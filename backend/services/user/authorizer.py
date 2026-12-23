"""
The API Gateway authorizer: every route that is not explicitly public calls this first.

It accepts a token we signed that has not expired, then reads the account to make sure it still
exists and that the token was issued under the account's current version (a password change
raises the version). The role it passes on is the one in the table now, not the one the user had
when they signed in.

API Gateway caches the answer per token for a few minutes, so this runs, and reads the account,
once per user per cache period rather than once per request; a revoked token or a changed role
takes effect within that period. Because the cached answer is reused for whatever route the
user calls next, the policy allows the whole API rather than the one route that happened to be
called first.

Refusing a token means raising, because that is the only way to make API Gateway answer 401, and
Lambda counts every raise as an error. So this function's Errors metric mostly counts expired
sessions. What an operator needs to know about is the other kind of failure (the key or the
Users table could not be read), which is logged as an error and counted in a metric of its own.
"""
from common import auth, log, metrics, users


class _Refused(Exception):
    """Not a failure: the token is not acceptable. `reason` is one of a few fixed phrases."""

    def __init__(self, reason: str, user_id: str = None):
        super().__init__(reason)
        self.reason, self.user_id = reason, user_id


def _whole_api(method_arn: str) -> str:
    # arn:aws:execute-api:<region>:<account>:<api id>/<stage>/<method>/<path>
    api, stage = method_arn.split("/")[:2]
    return f"{api}/{stage}/*/*"


def _answer(event: dict) -> dict:
    token = str(event.get("authorizationToken") or "")
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    try:
        claims = auth.verify(token)
    except auth.InvalidToken as problem:
        raise _Refused(str(problem)) from None
    user = users.get(claims["sub"])
    if not user:
        raise _Refused("account gone", claims["sub"])
    if int(user.get("tokenVersion", 0)) != int(claims.get("ver", 0)):
        raise _Refused("token revoked", claims["sub"])
    return {
        "principalId": user["userId"],
        "policyDocument": {
            "Version": "2012-10-17",
            "Statement": [{
                "Action": "execute-api:Invoke",
                "Effect": "Allow",
                "Resource": _whole_api(event["methodArn"]),
            }],
        },
        "context": {"userId": user["userId"], "role": user.get("role", "user")},
    }


def handler(event, context):
    log.begin(context)
    try:
        answer = _answer(event)
    except _Refused as refusal:
        log.info("authorizer", outcome="refused", reason=refusal.reason, userId=refusal.user_id)
        raise Exception("Unauthorized") from None      # API Gateway turns exactly this into a 401
    except Exception:
        log.error("authorizer", outcome="failed", metrics={metrics.AUTHORIZER_FAILURES: 1})
        raise
    log.info("authorizer", outcome="allowed", userId=answer["principalId"])
    return answer
