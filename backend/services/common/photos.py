"""
Addresses for room photos.

Photos live in a private bucket. A function hands out a short-lived signed address, to put one
file there or to read one, and the browser talks to the bucket directly.

Every address is made for the bucket's own regional host (`<bucket>.s3.<region>.amazonaws.com`)
and signed with Signature Version 4. Left to its defaults the client signs for the global host
`<bucket>.s3.amazonaws.com`, which S3 answers with a redirect to a third host for as long as a
bucket is new. A program follows the redirect; a page whose content security policy names the
hosts it may load from does not, and shows no picture. The policy (lib/spacebook-stack.ts)
names the regional host and nothing else of S3.
"""
import os

import boto3
from botocore.config import Config

VIEW_SECONDS = 3600      # how long a link to look at a photo works
UPLOAD_SECONDS = 300     # how long a link to store one works

_client = None


def bucket() -> str:
    return os.environ.get("BUCKET_NAME", "")


def client():
    global _client
    if _client is None:
        _client = boto3.client(
            "s3", region_name=os.environ.get("AWS_REGION", "us-west-2"),
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
        )
    return _client


def view_url(key: str) -> str:
    return client().generate_presigned_url(
        "get_object", Params={"Bucket": bucket(), "Key": key}, ExpiresIn=VIEW_SECONDS)


def upload_url(key: str, content_type: str) -> str:
    return client().generate_presigned_url(
        "put_object", Params={"Bucket": bucket(), "Key": key, "ContentType": content_type}, ExpiresIn=UPLOAD_SECONDS)


def resolve(item: dict) -> dict:
    """Replace a stored photo key (it starts with "spaces/") by an address the browser can load."""
    photo = item.get("photoUrl", "")
    if photo and photo.startswith("spaces/"):
        item["photoUrl"] = view_url(photo)
    return item
