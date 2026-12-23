"""
POST /users/password-reset — ask for a reset link by mail.

The answer is the same whether or not the address has an account, so this can not be used to find
out who is registered.
"""
from common import users
from common.http import api, body_of, respond


@api
def handler(event, context):
    users.request_password_reset(body_of(event).get("email"))
    return respond(202, {"message": "If that address has an account, a mail with a reset link is on its way."})
