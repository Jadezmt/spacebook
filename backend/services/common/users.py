"""
Accounts.

Users table items:

    <userId>             the account
    email#<address>      a marker holding `ownerId`, written in the same transaction as the account.
                         It is what makes an email address unique: the table's key is the user id,
                         so a condition on the account item alone can not stop two registrations
                         with the same address.

Links sent by mail (reset a password, confirm an address) carry a token `<userId>.<secret>`; the
secret is 32 random bytes. The account keeps the SHA-256 of the secret and the epoch second it
stops working, never the secret itself, so reading the table does not give anyone a usable link.
A token is used up by one conditional write that requires the stored hash to be the token's and
removes it: of two uses at the same moment, one finds it gone.

    resetTokenHash,  resetTokenExpires     the one password-reset link that currently works
    verifyTokenHash, verifyTokenExpires    the one confirmation link that currently works
    emailVerified                          the address was confirmed; absent on older accounts,
                                           which counts as not confirmed
    resetRequests,   resetWindowEnds       reset mails asked for in the current window
    verifyRequests,  verifyWindowEnds      confirmation mails asked for in the current window
"""
import hashlib
import hmac
import re
import secrets
import time
import uuid
from datetime import timedelta
from urllib.parse import quote

from botocore.exceptions import ClientError

from common import auth, aws, clock, config, db, mail
from common.errors import (
    ApiError,
    Conflict,
    EmailNotVerified,
    Forbidden,
    InvalidLink,
    MailUnavailable,
    NotFound,
    TooManyAttempts,
    Unauthenticated,
)

PRIVATE = (
    "passwordHash", "loginAttempts", "loginWindowEnds", "tokenVersion",
    "resetTokenHash", "resetTokenExpires", "resetRequests", "resetWindowEnds",
    "verifyTokenHash", "verifyTokenExpires", "verifyRequests", "verifyWindowEnds",
)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _marker(email: str) -> str:
    return f"email#{email}"


def public(user: dict) -> dict:
    shown = {name: value for name, value in user.items() if name not in PRIVATE}
    shown["emailVerified"] = bool(user.get("emailVerified"))
    return shown


def get(user_id: str):
    if not user_id or user_id.startswith("email#"):
        return None
    return aws.ddb().get_item(
        TableName=config.users_table(), Key={"userId": user_id}, ConsistentRead=True
    ).get("Item")


def require(user_id: str) -> dict:
    user = get(user_id)
    if not user:
        raise NotFound("User not found")
    return user


def by_email(email: str):
    marker = aws.ddb().get_item(
        TableName=config.users_table(), Key={"userId": _marker(email)}, ConsistentRead=True
    ).get("Item")
    if marker:
        return get(marker["ownerId"])
    # Accounts older than the markers are found through the index.
    found = aws.ddb().query(
        TableName=config.users_table(), IndexName="EmailIndex",
        KeyConditionExpression="email = :e", ExpressionAttributeValues={":e": email},
    ).get("Items", [])
    return get(found[0]["userId"]) if found else None


def _clean_email(value) -> str:
    email = str(value or "").strip().lower()
    if len(email) > 254 or not EMAIL.match(email):
        raise ApiError("A valid email address is required")
    return email


def _clean_password(value) -> str:
    password = value if isinstance(value, str) else ""
    if not config.MIN_PASSWORD_LENGTH <= len(password) <= auth.MAX_PASSWORD_LENGTH:
        raise ApiError(f"The password must have at least {config.MIN_PASSWORD_LENGTH} characters")
    return password


def register(name, email, password) -> dict:
    name = str(name or "").strip()
    if not name or len(name) > 100:
        raise ApiError("name, email, and password are required")
    email, password = _clean_email(email), _clean_password(password)
    taken = Conflict("An account with this email already exists", reason="EMAIL_TAKEN")
    if by_email(email):
        raise taken
    user_id = str(uuid.uuid4())
    token, link = _new_link(user_id, VERIFY)
    user = {
        "userId": user_id,
        "email": email,
        "name": name,
        "passwordHash": auth.hash_password(password),
        "role": "user",
        "tokenVersion": 0,
        "createdAt": clock.iso(clock.now()),
        "emailVerified": False,
        **link,
        # The mail sent below is the first of this window's confirmation mails.
        "verifyRequests": 1,
        "verifyWindowEnds": clock.epoch() + config.MAIL_WINDOW_MINUTES * 60,
    }
    table = config.users_table()
    try:
        db.transact([
            {"Put": {"TableName": table, "Item": user, "ConditionExpression": "attribute_not_exists(userId)"}},
            {"Put": {
                "TableName": table,
                "Item": {"userId": _marker(email), "ownerId": user["userId"]},
                "ConditionExpression": "attribute_not_exists(userId)",
            }},
        ])
    except db.TransactionFailed:
        raise taken from None
    return dict(public(user), verificationMailSent=_mail_link(email, VERIFY, token))


# ───────────────────────── signing in ─────────────────────────

def _count_attempt(user: dict) -> None:
    """
    Count one sign-in attempt against the account before looking at the password, and refuse
    when the window's allowance is used up. Counting first means that any number of guesses sent
    at the same moment still get only the allowed number of answers.
    """
    now = clock.now()
    table, key = config.users_table(), {"userId": user["userId"]}
    try:
        aws.ddb().update_item(
            TableName=table, Key=key,
            UpdateExpression="SET loginAttempts = :one, loginWindowEnds = :ends",
            # attribute_exists: counting must never create an item for an account that is gone.
            ConditionExpression="attribute_exists(userId) AND (attribute_not_exists(loginWindowEnds) OR loginWindowEnds <= :now)",
            ExpressionAttributeValues={
                ":one": 1, ":now": clock.iso(now),
                ":ends": clock.iso(now + timedelta(minutes=config.LOGIN_WINDOW_MINUTES)),
            },
        )
        return
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    try:
        aws.ddb().update_item(
            TableName=table, Key=key,
            UpdateExpression="ADD loginAttempts :one",
            ConditionExpression="loginAttempts < :max",
            ExpressionAttributeValues={":one": 1, ":max": config.MAX_LOGIN_ATTEMPTS},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        raise TooManyAttempts(
            "Too many sign-in attempts for this account. Try again later.",
            retryAfter=(get(user["userId"]) or {}).get("loginWindowEnds", ""),
        ) from None


def login(email, password) -> dict:
    email = str(email or "").strip().lower()
    password = password if isinstance(password, str) else ""
    if not email or not password:
        raise ApiError("email and password are required")
    wrong = Unauthenticated("Invalid email or password")
    user = by_email(email)
    if not user:
        auth.burn(password)
        raise wrong
    _count_attempt(user)
    matches, outdated = auth.check_password(password, user.get("passwordHash", ""))
    if not matches:
        raise wrong

    # A correct password gives the account its attempts back; an old-style hash is replaced now,
    # while we have the password, unless it was changed in the meantime.
    update = "REMOVE loginAttempts, loginWindowEnds"
    values = None
    if outdated:
        update = "SET passwordHash = :new " + update
        values = {":new": auth.hash_password(password), ":old": user["passwordHash"]}
    try:
        aws.ddb().update_item(
            TableName=config.users_table(), Key={"userId": user["userId"]}, UpdateExpression=update,
            **({"ConditionExpression": "passwordHash = :old", "ExpressionAttributeValues": values} if values else {}),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    if outdated:
        _write_marker(user)

    token, expires = auth.issue(user["userId"], int(user.get("tokenVersion", 0)))
    return {
        "token": token,
        "expiresAt": expires,
        "userId": user["userId"],
        "name": user["name"],
        "email": user["email"],
        "role": user.get("role", "user"),
        "emailVerified": bool(user.get("emailVerified")),
        "emailVerification": verification_mode(),
    }


def _write_marker(user: dict) -> None:
    try:
        aws.ddb().put_item(
            TableName=config.users_table(),
            Item={"userId": _marker(user["email"]), "ownerId": user["userId"]},
            ConditionExpression="attribute_not_exists(userId)",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise


# ───────────────────────── changing an account ─────────────────────────

def update(user_id: str, changes: dict) -> dict:
    """
    Change name, email or password. Returns the account and whether its tokens were revoked.

    A new address or a new password needs the current password: a reset link goes to whatever
    address the account has, so whoever could change the address with a borrowed session alone
    could then take the account for good. A new address is unconfirmed until its own link is
    opened, and the links mailed to the old address stop working in the same transaction.
    """
    user = require(user_id)
    sets, values, names, removes = [], {}, {}, []
    name = str(changes.get("name") or "").strip()
    if name and name != user.get("name"):
        if len(name) > 100:
            raise ApiError("That name is too long")
        sets.append("#n = :name")
        names["#n"], values[":name"] = "name", name

    new_email = None
    if str(changes.get("email") or "").strip():
        email = _clean_email(changes["email"])
        if email != user["email"]:
            new_email = email
            sets.append("email = :email")
            values[":email"] = email

    revoked = False
    update = ""
    if new_email or changes.get("newPassword"):
        # Guesses at the current password draw on the same allowance as guesses at sign-in:
        # otherwise a borrowed session could try passwords here without limit.
        _count_attempt(user)
        matches, _ = auth.check_password(str(changes.get("currentPassword") or ""), user.get("passwordHash", ""))
        if not matches:
            raise Forbidden("Current password is incorrect")
        removes += ["resetTokenHash", "resetTokenExpires", "loginAttempts", "loginWindowEnds"]
    if changes.get("newPassword"):
        sets.append("passwordHash = :hash")
        values[":hash"] = auth.hash_password(_clean_password(changes["newPassword"]))
        # Tokens carry the version they were issued under; raising it signs every device out.
        update = " ADD tokenVersion :one"
        values[":one"] = 1
        revoked = True

    if not sets:
        raise ApiError("No fields to update")
    token = None
    if new_email:
        if by_email(new_email):
            raise Conflict("Email already in use", reason="EMAIL_TAKEN")
        # Each new address is sent a mail, so changing it draws on the same allowance as asking
        # for the confirmation again.
        if not _reserve(user_id, VERIFY):
            raise TooManyAttempts("Too many confirmation mails for this account. Try again later.")
        token, link = _new_link(user_id, VERIFY)
        sets += ["emailVerified = :unverified", "verifyTokenHash = :link", "verifyTokenExpires = :linkEnds"]
        values.update({
            ":unverified": False, ":link": link["verifyTokenHash"], ":linkEnds": link["verifyTokenExpires"],
        })
    if removes:
        update += " REMOVE " + ", ".join(removes)
    table = config.users_table()
    values[":was"] = user["email"]
    operation = {
        "TableName": table,
        "Key": {"userId": user_id},
        "UpdateExpression": "SET " + ", ".join(sets) + update,
        "ConditionExpression": "email = :was",
        "ExpressionAttributeValues": values,
    }
    if names:
        operation["ExpressionAttributeNames"] = names
    operations = [{"Update": operation}]
    if new_email:
        operations += [
            {"Put": {
                "TableName": table,
                "Item": {"userId": _marker(new_email), "ownerId": user_id},
                "ConditionExpression": "attribute_not_exists(userId)",
            }},
            {"Delete": {"TableName": table, "Key": {"userId": _marker(user["email"])}}},
        ]
    try:
        db.transact(operations)
    except db.TransactionFailed as failure:
        if new_email and failure.failed(1):
            raise Conflict("Email already in use", reason="EMAIL_TAKEN") from None
        raise Conflict("The account was changed at the same time, try again") from None
    if new_email:
        _mail_link(new_email, VERIFY, token)
    return dict(public(require(user_id)), signedOut=revoked)


# ───────────────────────── links sent by mail ─────────────────────────

RESET, VERIFY = "reset", "verify"

# kind: (page of the web app, seconds the link works, mails per window, subject, text)
_LINKS = {
    RESET: (
        "reset-password", config.RESET_TOKEN_MINUTES * 60, config.MAX_RESET_MAILS,
        "Reset your SpaceBook password",
        "Someone asked to reset the password of the SpaceBook account with this email address.\n\n"
        "To choose a new password, open this link:\n\n{link}\n\n"
        f"It works once, for {config.RESET_TOKEN_MINUTES} minutes. If it was not you, ignore this mail: "
        "the password stays as it is.\n",
    ),
    VERIFY: (
        "verify-email", config.VERIFY_TOKEN_HOURS * 3600, config.MAX_VERIFY_MAILS,
        "Confirm your SpaceBook email address",
        "This email address was given for a SpaceBook account.\n\n"
        "To confirm that it is yours, open this link:\n\n{link}\n\n"
        f"It works once, for {config.VERIFY_TOKEN_HOURS} hours. If it was not you, ignore this mail: "
        "the address is not confirmed unless the link is opened.\n",
    ),
}

_INVALID = "This link is not valid or has expired. Ask for a new one."


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _new_link(user_id: str, kind: str):
    """(the token to mail, the attributes to store for it)."""
    secret = secrets.token_urlsafe(32)
    stored = {f"{kind}TokenHash": _digest(secret), f"{kind}TokenExpires": clock.epoch() + _LINKS[kind][1]}
    return f"{user_id}.{secret}", stored


def _parse(token):
    """(user id, hash of the secret) of a token from a link, whoever made it."""
    user_id, _, secret = (token if isinstance(token, str) else "").rpartition(".")
    if not user_id or not secret or len(token) > 500:
        raise InvalidLink(_INVALID)
    return user_id, _digest(secret)


def _mail_link(address: str, kind: str, token: str) -> bool:
    """
    Mail the link. It points at the web app and carries the token after the "#": that part of
    an address stays in the browser, so it is not sent to the server that hosts the app and does
    not end up in its access log. The text contains nothing the account's owner typed.
    """
    page, _, _, subject, text = _LINKS[kind]
    link = f"{config.web_origins()[0]}/{page}#token={quote(token, safe='')}"
    return mail.send(address, subject, text.format(link=link))


def _reserve(user_id: str, kind: str) -> bool:
    """
    Count one mail of this kind against the account before anything is sent, and say whether
    the window's allowance covers it. Counting first, with a conditional write, is what holds
    the limit when many requests arrive together: each one that gets a True has its own place
    in the count, so at most the allowed number go on to send.
    """
    count, window = f"{kind}Requests", f"{kind}WindowEnds"
    now = clock.epoch()
    table, key = config.users_table(), {"userId": user_id}
    try:
        aws.ddb().update_item(
            TableName=table, Key=key,
            UpdateExpression="SET #count = :one, #window = :ends",
            ConditionExpression="attribute_exists(userId) AND (attribute_not_exists(#window) OR #window <= :now)",
            ExpressionAttributeNames={"#count": count, "#window": window},
            ExpressionAttributeValues={":one": 1, ":now": now, ":ends": now + config.MAIL_WINDOW_MINUTES * 60},
        )
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    try:
        aws.ddb().update_item(
            TableName=table, Key=key,
            UpdateExpression="ADD #count :one",
            ConditionExpression="#count < :max",
            ExpressionAttributeNames={"#count": count},
            ExpressionAttributeValues={":one": 1, ":max": _LINKS[kind][2]},
        )
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return False


def _issue(user: dict, kind: str):
    """
    Replace the account's link of this kind and return the new token, or None if the account's
    address changed since `user` was read: the mail would go to an address that is no longer
    the account's.
    """
    token, stored = _new_link(user["userId"], kind)
    try:
        aws.ddb().update_item(
            TableName=config.users_table(), Key={"userId": user["userId"]},
            UpdateExpression="SET #hash = :hash, #ends = :ends",
            ConditionExpression="email = :email",
            ExpressionAttributeNames={"#hash": f"{kind}TokenHash", "#ends": f"{kind}TokenExpires"},
            ExpressionAttributeValues={
                ":hash": stored[f"{kind}TokenHash"], ":ends": stored[f"{kind}TokenExpires"], ":email": user["email"],
            },
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return None
    return token


def _consume(token, kind: str, update: str, values: dict) -> None:
    """
    Apply `update` to the account the token names, on condition that the token is the one the
    account holds and has not run out; the update removes it. Every way this can fail (no such
    account, another token, a used one, an old one) gives the same refusal.
    """
    user_id, digest = _parse(token)
    try:
        aws.ddb().update_item(
            TableName=config.users_table(), Key={"userId": user_id},
            UpdateExpression=update,
            ConditionExpression="#hash = :token AND #ends > :now",
            ExpressionAttributeNames={"#hash": f"{kind}TokenHash", "#ends": f"{kind}TokenExpires"},
            ExpressionAttributeValues={":token": digest, ":now": clock.epoch(), **values},
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        raise InvalidLink(_INVALID) from None


# ───────────────────────── a forgotten password ─────────────────────────

def request_password_reset(email) -> None:
    """
    Mail a reset link to the address, if it has an account. The caller learns nothing either
    way: there is one answer, and it is given no sooner than a fixed time after the request
    arrived, whether an account was found, a mail was sent or the allowance was used up.
    """
    began = time.monotonic()
    email = _clean_email(email)
    try:
        user = by_email(email)
        # An account found through the index may have moved to another address since.
        if user and user["email"] == email and _reserve(user["userId"], RESET):
            token = _issue(user, RESET)
            if token:
                _mail_link(email, RESET, token)
    finally:
        time.sleep(max(0.0, config.RESET_REQUEST_FLOOR_SECONDS - (time.monotonic() - began)))


def reset_password(token, new_password) -> None:
    """
    Set a new password with the token from a reset link. Every existing sign-in ends, the
    wrong-password count is cleared, and the address counts as confirmed: the token arrived
    by mail there.
    """
    password = _clean_password(new_password)
    user_id, digest = _parse(token)
    # Hashing is the expensive step; a token that is plainly not the account's does not get it.
    user = get(user_id) or {}
    if not hmac.compare_digest(str(user.get("resetTokenHash", "")), digest):
        raise InvalidLink(_INVALID)
    _consume(
        token, RESET,
        "SET passwordHash = :hash, emailVerified = :yes ADD tokenVersion :one "
        "REMOVE resetTokenHash, resetTokenExpires, verifyTokenHash, verifyTokenExpires, loginAttempts, loginWindowEnds",
        {":hash": auth.hash_password(password), ":yes": True, ":one": 1},
    )


# ───────────────────────── a confirmed address ─────────────────────────

def verification_mode() -> str:
    """What the web app tells an unconfirmed account: "required" to book, "optional", or "off" (no mail is sent)."""
    if config.require_verified_email():
        return "required"
    return "optional" if config.mail_from() else "off"


def verify_email(token) -> None:
    _consume(token, VERIFY, "SET emailVerified = :yes REMOVE verifyTokenHash, verifyTokenExpires", {":yes": True})


def resend_verification(user_id: str) -> dict:
    user = require(user_id)
    if user.get("emailVerified"):
        return {"emailVerified": True, "sent": False}
    if not _reserve(user_id, VERIFY):
        raise TooManyAttempts("Too many confirmation mails for this account. Try again later.")
    token = _issue(user, VERIFY)
    if not token:
        raise Conflict("The account was changed at the same time, try again")
    if not _mail_link(user["email"], VERIFY, token):
        raise MailUnavailable("The confirmation mail could not be sent")
    return {"emailVerified": False, "sent": True}


def require_verified(user_id: str) -> None:
    """
    Refuse unless the caller's address is confirmed, where the deployment asks for that.

    Read from the table at the moment of the request, not passed on by the authorizer: its
    answer is cached per token for minutes, and someone who has just opened the link in their
    mail would be told for that long that they had not.
    """
    if not config.require_verified_email():
        return
    if not (get(user_id) or {}).get("emailVerified"):
        raise EmailNotVerified("Confirm your email address before booking: open the link we sent you")
