"""
POST /users/logout — make this browser forget its session.

Anyone may call it: all it does is answer with a cookie that has run out. The token the cookie
held is not cancelled, because nothing on the server remembers individual tokens; it stops
working when it expires (config.TOKEN_HOURS). Since the page's scripts could never read it, the
browser was the only place it existed. Changing the password is what ends every session of an
account at once.
"""
from common import auth
from common.http import api, respond


@api
def handler(event, context):
    return respond(200, {"message": "Signed out"}, cookie=auth.no_session_cookie())
