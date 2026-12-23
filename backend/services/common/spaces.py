"""Looking up a space. Its name and type are taken from the table, not from the request."""
from common import aws, config
from common.errors import Forbidden, NotFound


def find(space_id: str):
    reply = aws.ddb().get_item(
        TableName=config.spaces_table(),
        Key={"spaceId": space_id},
        ProjectionExpression="spaceId, #n, #t, createdBy, presence",
        ExpressionAttributeNames={"#n": "name", "#t": "type"},
    )
    return reply.get("Item")


def require(space_id: str) -> dict:
    space = find(space_id) if space_id else None
    if not space:
        raise NotFound("Can not find the space")
    return space


def require_manager(space_id: str, who) -> dict:
    """The space, if the caller created it or is an admin."""
    space = require(space_id)
    if not who.is_admin and space.get("createdBy") != who.user_id:
        raise Forbidden("Only the person who created this space, or an admin, can change it")
    return space
