"""
GET /bookings — the caller's bookings.
GET /bookings?userId=…            someone else's (admins only)
GET /bookings?spaceId=…&date=…    whoever holds a space (admins only; everyone else reads
                                  /spaces/{spaceId}/availability, which names nobody)
"""
from common import auth, bookings, config, db
from common.http import api, query_parameter, respond


@api
def handler(event, context):
    who = auth.principal(event)
    space_id = query_parameter(event, "spaceId")
    if space_id:
        auth.require_admin(event)
        date = query_parameter(event, "date")
        items = db.query_all(
            TableName=config.bookings_table(), IndexName="SpaceIndex",
            KeyConditionExpression="spaceId = :s", ExpressionAttributeValues={":s": space_id},
        )
        items = [b for b in items if b.get("status") in bookings.HOLDING and b.get("startTime", "").startswith(date)]
    else:
        user_id = query_parameter(event, "userId") or who.user_id
        auth.require_self(who, user_id, "This list")
        items = db.query_all(
            TableName=config.bookings_table(), IndexName="UserIndex",
            KeyConditionExpression="userId = :u", ExpressionAttributeValues={":u": user_id},
        )
    return respond(200, {"bookings": items})
