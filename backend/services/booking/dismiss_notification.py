"""PUT /bookings/{bookingId}/dismiss — mark the booking's notification as read."""
from common import auth, aws, bookings, config
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    booking = bookings.require(path_parameter(event, "bookingId"))
    auth.require_self(auth.principal(event), booking["userId"], "This booking")
    aws.ddb().update_item(
        TableName=config.bookings_table(),
        Key={"bookingId": booking["bookingId"]},
        UpdateExpression="SET notificationRead = :r",
        ConditionExpression="attribute_exists(bookingId)",
        ExpressionAttributeValues={":r": True},
    )
    return respond(200, {"bookingId": booking["bookingId"], "notificationRead": True})
