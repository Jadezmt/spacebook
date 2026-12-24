"""POST /users/password-reset/confirm — set a new password with the token from a reset link. Signs every device out."""
from common import auth, users
from common.http import api, body_of, respond


@api
def handler(event, context):
    body = body_of(event)
    users.reset_password(body.get("token"), body.get("newPassword"))
    # Every session of the account has just ended, so a browser that was signed in drops its cookie.
    return respond(200, {"message": "The password was changed. Sign in with the new one."}, cookie=auth.no_session_cookie())
