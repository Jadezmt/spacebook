"""POST /waitlist — queue for a time that is currently taken."""
from common import auth, slots, spaces, users, waitlist
from common.errors import ApiError
from common.http import api, body_of, respond


@api
def handler(event, context):
    who = auth.principal(event)
    users.require_verified(who.user_id)
    body = body_of(event)
    space_id = str(body.get("spaceId", "")).strip()
    if not space_id or not body.get("startTime") or not body.get("endTime"):
        raise ApiError("spaceId, startTime and endTime are required")
    try:
        start, end = slots.validate_range(body["startTime"], body["endTime"])
    except slots.InvalidRange as problem:
        raise ApiError(str(problem)) from None
    entry = waitlist.join(who.user_id, spaces.require(space_id), start, end, limited=not who.is_admin)
    return respond(201, {"entry": entry})
