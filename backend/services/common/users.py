"""
Accounts.

Users table items:

    <userId>             the account
    email#<address>      a marker holding `ownerId`, written in the same transaction as the account.
                         It is what makes an email address unique: the table's key is the user id,
                         so a condition on the account item alone can not stop two registrations
                         with the same address.
"""
import re
import uuid
from datetime import timedelta

from botocore.exceptions import ClientError

from common import auth, aws, clock, config, db
from common.errors import ApiError, Conflict, Forbidden, NotFound, TooManyAttempts, Unauthenticated

PRIVATE = ("passwordHash", "loginAttempts", "loginWindowEnds", "tokenVersion")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _marker(email: str) -> str:
    return f"email#{email}"


def public(user: dict) -> dict:
    return {name: value for name, value in user.items() if name not in PRIVATE}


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
    user = {
        "userId": str(uuid.uuid4()),
        "email": email,
        "name": name,
        "passwordHash": auth.hash_password(password),
        "role": "user",
        "tokenVersion": 0,
        "createdAt": clock.iso(clock.now()),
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
    return public(user)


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
            ConditionExpression="attribute_not_exists(loginWindowEnds) OR loginWindowEnds <= :now",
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
    """Change name, email or password. Returns the account and whether its tokens were revoked."""
    user = require(user_id)
    sets, values, names = [], {}, {}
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
    if changes.get("newPassword"):
        matches, _ = auth.check_password(str(changes.get("currentPassword") or ""), user.get("passwordHash", ""))
        if not matches:
            raise Forbidden("Current password is incorrect")
        sets.append("passwordHash = :hash")
        values[":hash"] = auth.hash_password(_clean_password(changes["newPassword"]))
        # Tokens carry the version they were issued under; raising it signs every device out.
        update = " ADD tokenVersion :one"
        values[":one"] = 1
        revoked = True

    if not sets:
        raise ApiError("No fields to update")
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
        if by_email(new_email):
            raise Conflict("Email already in use", reason="EMAIL_TAKEN")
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
    return dict(public(require(user_id)), signedOut=revoked)
