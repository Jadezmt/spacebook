"""PUT /bookings/{bookingId}/cancel — cancel a booking, or decline a waitlist offer."""
from common import auth, bookings
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    booking = bookings.cancel(path_parameter(event, "bookingId"), by=auth.principal(event))
    return respond(200, {"booking": booking})
