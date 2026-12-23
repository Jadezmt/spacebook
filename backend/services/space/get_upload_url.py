"""GET /spaces/{spaceId}/upload-url — a short-lived URL to upload the space's photo (its creator or an admin)."""
import os

import boto3
from botocore.config import Config

from common import auth, clock, spaces
from common.http import api, path_parameter, query_parameter, respond

BUCKET_NAME = os.environ.get("BUCKET_NAME", "")
REGION = os.environ.get("AWS_REGION", "us-west-2")
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}

_s3 = None


def s3_client():
    global _s3
    if _s3 is None:
        _s3 = boto3.client(
            "s3", region_name=REGION,
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
        )
    return _s3


@api
def handler(event, context):
    space_id = path_parameter(event, "spaceId")
    spaces.require_manager(space_id, auth.principal(event))
    content_type = query_parameter(event, "contentType") or "image/jpeg"
    if content_type not in EXTENSIONS:
        content_type = "image/jpeg"
    photo_key = f"spaces/{space_id}/{clock.epoch()}.{EXTENSIONS[content_type]}"
    upload_url = s3_client().generate_presigned_url(
        "put_object",
        Params={"Bucket": BUCKET_NAME, "Key": photo_key, "ContentType": content_type},
        ExpiresIn=300,
    )
    return respond(200, {"uploadUrl": upload_url, "photoKey": photo_key})
