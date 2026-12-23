"""GET /users/{userId} — an account, for its owner or an admin."""
from common import auth, users
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    user_id = path_parameter(event, "userId")
    auth.require_self(auth.principal(event), user_id, "This account")
    return respond(200, dict(users.public(users.require(user_id)), emailVerification=users.verification_mode()))
