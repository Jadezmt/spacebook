"""
PUT /spaces/{spaceId}/presence {"required": true|false, "rotate": false}

Turn proof of presence at check-in on or off for a space (its creator or an admin). While it
is on, the answer includes `displayKey`: the key the room's display computes its codes from.
Open /display/<spaceId>#<displayKey> once on the screen by the door.

`rotate` replaces the key, for when the old one may have been copied. The display then shows
codes that no longer work until it is set up again with the new key.
"""
import base64

from common import auth, aws, config, presence, spaces
from common.errors import ApiError
from common.http import api, body_of, path_parameter, respond


@api
def handler(event, context):
    space_id = path_parameter(event, "spaceId")
    space = spaces.require_manager(space_id, auth.principal(event))
    body = body_of(event)
    if not isinstance(body.get("required"), bool):
        raise ApiError("required must be true or false")
    current = presence.settings(space)
    version = current["keyVersion"] or 1
    if body.get("rotate") is True and current["keyVersion"]:
        version += 1
    settings = {"required": body["required"], "keyVersion": version}
    aws.ddb().update_item(
        TableName=config.spaces_table(),
        Key={"spaceId": space_id},
        UpdateExpression="SET presence = :p",
        ConditionExpression="attribute_exists(spaceId)",
        ExpressionAttributeValues={":p": settings},
    )
    answer = dict(settings, spaceId=space_id, codeSeconds=config.CHECKIN_CODE_SECONDS)
    if settings["required"]:
        key = presence.space_key(space_id, version)
        answer["displayKey"] = base64.urlsafe_b64encode(key).rstrip(b"=").decode()
    return respond(200, answer)
