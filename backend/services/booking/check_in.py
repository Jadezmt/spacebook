"""
PUT /bookings/{bookingId}/checkin {"code": "123456"} — check in, from shortly before the start
until the grace period ends. `code` is the one on the room's display, where the space asks for it.
"""
from common import auth, bookings
from common.http import api, body_of, path_parameter, respond


@api
def handler(event, context):
    booking = bookings.check_in(
        path_parameter(event, "bookingId"), by=auth.principal(event), code=str(body_of(event).get("code", "")))
    return respond(200, {"booking": booking})
