"""GET /spaces/{spaceId}/upload-url — a short-lived URL to upload the space's photo (its creator or an admin)."""
from common import auth, clock, photos, spaces
from common.http import api, path_parameter, query_parameter, respond

EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}


@api
def handler(event, context):
    space_id = path_parameter(event, "spaceId")
    spaces.require_manager(space_id, auth.principal(event))
    content_type = query_parameter(event, "contentType") or "image/jpeg"
    if content_type not in EXTENSIONS:
        content_type = "image/jpeg"
    photo_key = f"spaces/{space_id}/{clock.epoch()}.{EXTENSIONS[content_type]}"
    upload_url = photos.upload_url(photo_key, content_type)
    return respond(200, {"uploadUrl": upload_url, "photoKey": photo_key})
