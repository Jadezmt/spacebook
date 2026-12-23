"""GET /bookings/{bookingId} — one booking, for its owner or an admin."""
from common import auth, bookings
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    booking = bookings.require(path_parameter(event, "bookingId"))
    auth.require_self(auth.principal(event), booking["userId"], "This booking")
    return respond(200, {"booking": booking})
