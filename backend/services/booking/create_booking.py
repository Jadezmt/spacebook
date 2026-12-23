"""POST /bookings — book a time range. Send an Idempotency-Key header to make retries safe."""
from common import auth, bookings, slots, spaces, users
from common.errors import ApiError
from common.http import api, body_of, header, respond


@api
def handler(event, context):
    who = auth.principal(event)      # the booking is for whoever is signed in, whatever the body says
    users.require_verified(who.user_id)
    body = body_of(event)
    space_id = str(body.get("spaceId", "")).strip()
    if not space_id or not body.get("startTime") or not body.get("endTime"):
        raise ApiError("spaceId, startTime and endTime are required")
    try:
        start, end = slots.validate_range(body["startTime"], body["endTime"])
    except slots.InvalidRange as problem:
        raise ApiError(str(problem)) from None

    key = header(event, "Idempotency-Key") or str(body.get("idempotencyKey", "")).strip()
    booking, created = bookings.create(
        who.user_id, spaces.require(space_id), start, end,
        notes=str(body.get("notes", ""))[:500], idempotency_key=key, limited=not who.is_admin,
    )
    return respond(201 if created else 200, booking)
