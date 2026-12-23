"""DELETE /waitlist/{waitlistId} — stop waiting (declines the offer if one is open)."""
from common import auth, waitlist
from common.errors import ApiError
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    waitlist_id = path_parameter(event, "waitlistId")
    if not waitlist_id:
        raise ApiError("waitlistId is required")
    # Entries are looked up under the caller's id, so nobody can remove someone else's.
    return respond(200, {"entry": waitlist.leave(auth.principal(event).user_id, waitlist_id)})
