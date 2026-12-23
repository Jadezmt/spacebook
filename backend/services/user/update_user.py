"""PUT /users/{userId} — change name, email or password. A new password signs every device out."""
from common import auth, users
from common.errors import Forbidden
from common.http import api, body_of, path_parameter, respond


@api
def handler(event, context):
    user_id = path_parameter(event, "userId")
    if auth.principal(event).user_id != user_id:      # not even an admin edits someone else's account
        raise Forbidden("This account does not belong to you")
    user = users.update(user_id, body_of(event))
    return respond(200, {name: user.get(name) for name in ("userId", "name", "email", "role", "signedOut")})
