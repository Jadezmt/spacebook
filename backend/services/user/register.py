"""POST /users/register — create an account."""
from common import users
from common.http import api, body_of, respond


@api
def handler(event, context):
    body = body_of(event)
    user = users.register(body.get("name"), body.get("email"), body.get("password"))
    return respond(201, {name: user[name] for name in ("userId", "name", "email", "createdAt")})
