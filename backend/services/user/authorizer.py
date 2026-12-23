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
"""
from common import auth, users


def _whole_api(method_arn: str) -> str:
    # arn:aws:execute-api:<region>:<account>:<api id>/<stage>/<method>/<path>
    api, stage = method_arn.split("/")[:2]
    return f"{api}/{stage}/*/*"


def handler(event, context):
    token = str(event.get("authorizationToken") or "")
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    try:
        claims = auth.verify(token)
    except auth.InvalidToken:
        raise Exception("Unauthorized") from None      # API Gateway turns exactly this into a 401
    user = users.get(claims["sub"])
    if not user or int(user.get("tokenVersion", 0)) != int(claims.get("ver", 0)):
        raise Exception("Unauthorized")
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
