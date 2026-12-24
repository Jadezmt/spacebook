"""
The addresses handed out for room photos must be ones a page of the web app is allowed to use:
the bucket's regional host, the only S3 host its content security policy names.
"""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from common import photos
from local import runtime

BUCKET, REGION = "spacebook-photos-123456789012", "eu-central-1"
HOST = f"{BUCKET}.s3.{REGION}.amazonaws.com"


@pytest.fixture
def bucket(monkeypatch):
    monkeypatch.setenv("BUCKET_NAME", BUCKET)
    monkeypatch.setenv("AWS_REGION", REGION)
    monkeypatch.setattr(photos, "_client", None)       # made for the region above, not reused from another test
    yield
    photos._client = None


def parts(url: str):
    split = urlsplit(url)
    return split.scheme, split.netloc, split.path, {name: values[0] for name, values in parse_qs(split.query).items()}


def test_a_photo_is_read_from_and_stored_at_the_buckets_regional_host(bucket):
    scheme, host, path, query = parts(photos.view_url("spaces/room-1/1.jpg"))
    assert (scheme, host, path) == ("https", HOST, "/spaces/room-1/1.jpg")
    # Signature Version 4, which names the region. The older kind is what signs for the global
    # host, the one S3 redirects away from while a bucket is new.
    assert query["X-Amz-Algorithm"] == "AWS4-HMAC-SHA256" and f"/{REGION}/s3/" in query["X-Amz-Credential"]
    assert query["X-Amz-Expires"] == "3600"

    scheme, host, path, query = parts(photos.upload_url("spaces/room-1/2.png", "image/png"))
    assert (scheme, host, path) == ("https", HOST, "/spaces/room-1/2.png")
    assert query["X-Amz-Expires"] == "300" and "content-type" in query["X-Amz-SignedHeaders"]


def test_only_a_stored_key_is_turned_into_an_address(bucket):
    assert photos.resolve({"photoUrl": ""}) == {"photoUrl": ""}
    assert photos.resolve({"name": "no photo"}) == {"name": "no photo"}
    assert photos.resolve({"photoUrl": "https://elsewhere.example/a.jpg"})["photoUrl"] == "https://elsewhere.example/a.jpg"
    assert urlsplit(photos.resolve({"photoUrl": "spaces/room-1/1.jpg"})["photoUrl"]).netloc == HOST


def test_every_route_that_shows_or_stores_a_photo_uses_that_host(http, bucket):
    _, token = http.sign_up("owner")
    status, room = http.call("POST", "/spaces", {"name": "Room", "type": "Study Room", "capacity": 4}, token=token)
    assert status == 201, room
    space = room["spaceId"]

    status, upload = http.call("GET", f"/spaces/{space}/upload-url", token=token, query={"contentType": "image/png"})
    assert status == 200 and upload["photoKey"].startswith(f"spaces/{space}/") and upload["photoKey"].endswith(".png")
    assert urlsplit(upload["uploadUrl"]).netloc == HOST and upload["photoKey"] in upload["uploadUrl"]

    assert http.call("PUT", f"/spaces/{space}", {"photoUrl": upload["photoKey"]}, token=token)[0] == 200
    one = http.call("GET", f"/spaces/{space}")[1]
    listed = [item for item in http.call("GET", "/spaces")[1]["spaces"] if item["spaceId"] == space][0]
    for shown in (one["photoUrl"], listed["photoUrl"]):
        scheme, host, path, _ = parts(shown)
        assert (scheme, host, path) == ("https", HOST, "/" + upload["photoKey"])


def test_the_pages_policy_names_that_host_and_no_other_of_s3():
    resources = json.loads(runtime.TEMPLATE.read_text())["Resources"]
    (headers,) = [r["Properties"] for r in resources.values() if r["Type"] == "AWS::CloudFront::ResponseHeadersPolicy"]
    policy = headers["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"]["ContentSecurityPolicy"]["ContentSecurityPolicy"]
    # The account, region and domain are filled in at deployment; put this test's in their place.
    fill = {"AWS::AccountId": "123456789012", "AWS::Region": REGION, "AWS::URLSuffix": "amazonaws.com"}
    text = "".join(piece if isinstance(piece, str) else fill[piece["Ref"]] for piece in policy["Fn::Join"][1])
    text = text.replace(".s3.us-east-1.", f".s3.{REGION}.")      # the region the template was synthesized for
    rules = dict(rule.strip().split(" ", 1) for rule in text.split(";"))
    for rule in ("img-src", "connect-src"):
        s3_hosts = [source for source in rules[rule].split() if ".s3" in source]
        assert s3_hosts == [f"https://{HOST}"], (rule, s3_hosts)
