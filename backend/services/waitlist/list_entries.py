"""GET /waitlist — the caller's open waitlist entries."""
from common import auth, waitlist
from common.http import api, respond


@api
def handler(event, context):
    return respond(200, {"entries": waitlist.for_user(auth.principal(event).user_id)})
