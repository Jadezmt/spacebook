"""
PUT /users/{userId} — change name, email or password. A new email or password needs the current
password; a new password signs every device out; a new email must be confirmed again.
"""
from common import auth, users
from common.errors import Forbidden
from common.http import api, body_of, path_parameter, respond


@api
def handler(event, context):
    user_id = path_parameter(event, "userId")
    if auth.principal(event).user_id != user_id:      # not even an admin edits someone else's account
        raise Forbidden("This account does not belong to you")
    user = users.update(user_id, body_of(event))
    shown = ("userId", "name", "email", "role", "emailVerified", "signedOut")
    # A new password ended every session; the cookie this browser holds is one of them.
    cookie = auth.no_session_cookie() if user.get("signedOut") else None
    return respond(200, {name: user.get(name) for name in shown}, cookie=cookie)
