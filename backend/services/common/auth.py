"""
Who is calling.

Signing in returns a token: a JSON Web Token signed with HMAC-SHA256, naming the user and expiring
after a few hours. API Gateway hands every request's token to the authorizer function
(user/authorizer.py), which checks it and passes the user's id and role on to the function behind
the route. Those functions never see the signing key or the token; they read `principal(event)`
and take the caller's identity from nowhere else, in particular not from the request body.

A program that calls the API sends the token itself, in the Authorization header. The web app
never holds it: it asks for the session as a cookie that the page's scripts can not read (see
"the browser's session" below), and the site's front door turns that cookie into the same
header before the request reaches API Gateway (edge/api_request.js).

Passwords are stored as salted scrypt hashes. Hashes made by the first version of the system
(unsalted SHA-256) still verify, and are replaced the next time their owner signs in.
"""
import base64
import hashlib
import hmac
import json
import os
from dataclasses import dataclass

from common import aws, clock, config, keys
from common.errors import Forbidden, Unauthenticated

# ───────────────────────── passwords ─────────────────────────

# Work factors (one of the settings OWASP lists for scrypt). They are written into every hash, so
# raising them later re-hashes each password at its owner's next sign-in.
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 5}
MAX_PASSWORD_LENGTH = 256


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=128 * 1024 * 1024)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = _scrypt(password, salt, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str):
    """(matches, outdated). `outdated` means the hash should be replaced with a current one."""
    if len(password) > MAX_PASSWORD_LENGTH or not stored:
        return False, False
    if stored.startswith("scrypt$"):
        try:
            _, n, r, p, salt, digest = stored.split("$")
            n, r, p = int(n), int(r), int(p)
            matches = hmac.compare_digest(_scrypt(password, _unb64(salt), n, r, p), _unb64(digest))
        except (ValueError, TypeError):
            return False, False
        return matches, {"n": n, "r": r, "p": p} != SCRYPT
    legacy = hashlib.sha256(password.encode()).hexdigest()
    return hmac.compare_digest(legacy, stored), True


def burn(password: str) -> None:
    """Do the work of a password check for an account that does not exist, so that the time a
    failed sign-in takes does not tell whether the email is registered."""
    _scrypt(password[:MAX_PASSWORD_LENGTH], b"\0" * 16, **SCRYPT)


# ───────────────────────── tokens ─────────────────────────

_HEADER = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())


class InvalidToken(Exception):
    pass


def _sign(message: str) -> str:
    return _b64(hmac.new(keys.get(keys.AUTH), message.encode(), hashlib.sha256).digest())


def issue(user_id: str, version: int = 0):
    """(token, the epoch second it expires)."""
    now = clock.epoch()
    expires = now + config.TOKEN_HOURS * 3600
    claims = {"sub": user_id, "ver": int(version), "iat": now, "exp": expires}
    body = f"{_HEADER}.{_b64(json.dumps(claims, separators=(',', ':')).encode())}"
    return f"{body}.{_sign(body)}", expires


def verify(token: str) -> dict:
    """The claims of a token we signed that has not expired, or InvalidToken."""
    parts = (token or "").split(".")
    # The header must be exactly the one we write: a token that names another algorithm (or
    # "none") is rejected without looking further.
    if len(parts) != 3 or parts[0] != _HEADER:
        raise InvalidToken("not one of our tokens")
    if not hmac.compare_digest(_sign(f"{parts[0]}.{parts[1]}"), parts[2]):
        raise InvalidToken("bad signature")
    try:
        claims = json.loads(_unb64(parts[1]))
    except (ValueError, TypeError):
        raise InvalidToken("unreadable claims") from None
    if not isinstance(claims.get("sub"), str) or not isinstance(claims.get("exp"), int):
        raise InvalidToken("incomplete claims")
    if claims["exp"] <= clock.epoch():
        raise InvalidToken("expired")
    return claims


# ───────────────────────── the browser's session ─────────────────────────
#
# A token kept where the page's scripts can read it (localStorage) can be copied by any script
# that gets to run in the page, and then used from anywhere until it expires. Handed over as a
# cookie instead:
#
#   HttpOnly          scripts can not read it, so an injected script can not carry it off
#   Secure            it is never sent over plain http
#   SameSite=Strict   it is not sent with a request that another site started
#   __Host- prefix    browsers accept such a cookie only over https, for exactly this host and
#                     Path=/, so no other host or page can plant or replace one
#
# The page and the API have to be one site for this, which is why the stack serves both from one
# address. A development machine serves them over plain http, where a browser refuses both
# Secure and the prefix, so there the cookie is called `session` and is not marked Secure.

def session_cookie_name() -> str:
    return "__Host-session" if aws.on_lambda() else "session"


def _cookie(value: str, seconds: int) -> str:
    parts = [f"{session_cookie_name()}={value}", "Path=/", f"Max-Age={int(seconds)}", "HttpOnly", "SameSite=Strict"]
    if aws.on_lambda():
        parts.append("Secure")
    return "; ".join(parts)


def session_cookie(token: str, expires: int) -> str:
    """The Set-Cookie value that gives a browser the session. It lasts as long as the token does."""
    return _cookie(token, max(0, expires - clock.epoch()))


def no_session_cookie() -> str:
    """The Set-Cookie value that makes a browser forget the session."""
    return _cookie("", 0)


# ───────────────────────── the caller of a request ─────────────────────────

@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str = "user"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def principal(event: dict) -> Principal:
    """
    The signed-in user, as established by the authorizer. A function reached without one (a
    route that was left open by mistake) refuses the request instead of trusting the caller.
    """
    context = (event.get("requestContext") or {}).get("authorizer") or {}
    user_id = context.get("userId")
    if not user_id:
        raise Unauthenticated("Sign in to continue")
    return Principal(user_id=str(user_id), role=str(context.get("role") or "user"))


def require_admin(event: dict) -> Principal:
    who = principal(event)
    if not who.is_admin:
        raise Forbidden("Admin access required")
    return who


def require_self(who: Principal, user_id: str, what: str = "This") -> None:
    """Only the owner, or an admin, may go on."""
    if who.user_id != user_id and not who.is_admin:
        raise Forbidden(f"{what} does not belong to you")
