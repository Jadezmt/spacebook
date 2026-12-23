"""DELETE /spaces/{spaceId} — remove a space (its creator or an admin)."""
from common import auth, aws, config, spaces
from common.http import api, path_parameter, respond


@api
def handler(event, context):
    space_id = path_parameter(event, "spaceId")
    spaces.require_manager(space_id, auth.principal(event))
    aws.ddb().delete_item(TableName=config.spaces_table(), Key={"spaceId": space_id})
    return respond(200, {"message": "Space deleted", "spaceId": space_id})
