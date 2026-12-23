"""POST /users/login — exchange an email and password for a token."""
from common import users
from common.http import api, body_of, respond


@api
def handler(event, context):
    body = body_of(event)
    return respond(200, users.login(body.get("email"), body.get("password")))
