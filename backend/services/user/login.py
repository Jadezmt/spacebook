"""
POST /users/login — exchange an email and password for a session.

A program gets the token in the answer and sends it in the Authorization header from then on.
The web app sends `"session": "cookie"` and gets the same token as a cookie its scripts can not
read; the answer then carries who signed in and no token at all.
"""
from common import auth, users
from common.http import api, body_of, respond


@api
def handler(event, context):
    body = body_of(event)
    session = users.login(body.get("email"), body.get("password"))
    if body.get("session") != "cookie":
        return respond(200, session)
    token = session.pop("token")
    return respond(200, session, cookie=auth.session_cookie(token, session["expiresAt"]))
