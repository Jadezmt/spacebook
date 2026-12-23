"""POST /users/register — create an account."""
from common import users
from common.http import api, body_of, respond


@api
def handler(event, context):
    body = body_of(event)
    user = users.register(body.get("name"), body.get("email"), body.get("password"))
    shown = ("userId", "name", "email", "createdAt", "emailVerified", "verificationMailSent")
    return respond(201, {name: user[name] for name in shown})
