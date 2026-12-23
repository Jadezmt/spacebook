"""POST /users/verify-email/resend — mail the signed-in user a new confirmation link."""
from common import auth, users
from common.http import api, respond


@api
def handler(event, context):
    return respond(200, users.resend_verification(auth.principal(event).user_id))
