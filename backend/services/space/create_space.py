"""POST /spaces — add a space. It belongs to whoever is signed in."""
import uuid

from common import auth, aws, clock, config
from common.errors import ApiError
from common.http import api, body_of, respond


@api
def handler(event, context):
    who = auth.principal(event)
    body = body_of(event)
    name = str(body.get("name", "")).strip()
    space_type = str(body.get("type", "")).strip()
    if not name or not space_type:
        raise ApiError("name and type are required")
    item = {
        "spaceId": str(uuid.uuid4()),
        "name": name,
        "type": space_type,
        "capacity": body.get("capacity", 0),
        "amenities": body.get("amenities", []),
        "description": body.get("description", ""),
        "photoUrl": body.get("photoUrl", ""),
        "rating": 0,
        "reviewCount": 0,
        "active": True,
        "createdBy": who.user_id,
        "createdAt": clock.iso(clock.now()),
    }
    aws.ddb().put_item(TableName=config.spaces_table(), Item=item)
    return respond(201, item)
