"""PUT /spaces/{spaceId} — change a space (its creator or an admin)."""
from botocore.exceptions import ClientError

from common import auth, aws, config, spaces
from common.errors import ApiError, NotFound
from common.http import api, body_of, path_parameter, respond

ALLOWED_FIELDS = ["name", "type", "capacity", "amenities", "description", "photoUrl", "active"]


@api
def handler(event, context):
    space_id = path_parameter(event, "spaceId")
    spaces.require_manager(space_id, auth.principal(event))
    body = body_of(event)
    fields = [field for field in ALLOWED_FIELDS if field in body]
    if not fields:
        raise ApiError("No valid fields to update")
    try:
        reply = aws.ddb().update_item(
            TableName=config.spaces_table(),
            Key={"spaceId": space_id},
            UpdateExpression="SET " + ", ".join(f"#{field} = :{field}" for field in fields),
            ExpressionAttributeNames={f"#{field}": field for field in fields},
            ExpressionAttributeValues={f":{field}": body[field] for field in fields},
            ConditionExpression="attribute_exists(spaceId)",
            ReturnValues="ALL_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        raise NotFound("Space not found") from None
    return respond(200, reply["Attributes"])
