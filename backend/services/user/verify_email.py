"""POST /users/verify-email — confirm an email address with the token from the link that was mailed to it."""
from common import users
from common.http import api, body_of, respond


@api
def handler(event, context):
    users.verify_email(body_of(event).get("token"))
    return respond(200, {"emailVerified": True})
