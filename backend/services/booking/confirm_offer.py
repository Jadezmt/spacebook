"""PUT /bookings/{bookingId}/confirm — accept a waitlist offer before it expires."""
from common import auth, bookings
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    booking = bookings.confirm_offer(path_parameter(event, "bookingId"), by=auth.principal(event))
    return respond(200, {"booking": booking})
