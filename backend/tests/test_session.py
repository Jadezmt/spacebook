"""
The browser's session: a cookie that scripts can not read, turned into the Authorization header
by the site's front door. The deployed front door is edge/api_request.js (tested in
frontend/src/__tests__/edge.test.js); these tests run its local counterpart, local/server.py's
`front_door`, in front of the real routes and the real authorizer, and check that the
synthesized stack puts the real one in front of the real API.
"""
import json
import re

import pytest

from common import auth, config
from local import runtime, server
from tests.conftest import SITE_HOST

PASSWORD = "correct horse"


def attributes(set_cookie: str):
    """(name, value, {attribute in lower case: value or True}) of a Set-Cookie value."""
    first, *rest = [part.strip() for part in set_cookie.split(";")]
    name, _, value = first.partition("=")
    return name, value, {part.partition("=")[0].lower(): part.partition("=")[2] or True for part in rest}


def sign_in(http, name="alice"):
    """Register, then sign in as the web app does. Returns (user id, the Cookie header a browser would send)."""
    email = f"{name}@example.com"
    assert http.call("POST", "/users/register", {"name": name, "email": email, "password": PASSWORD})[0] == 201
    status, headers, body = http.site("POST", "/users/login", {"email": email, "password": PASSWORD, "session": "cookie"})
    assert status == 200, body
    cookie_name, value, _ = attributes(headers["Set-Cookie"])
    return body["userId"], f"{cookie_name}={value}"


# ───────────────────────── signing in ─────────────────────────

def test_the_web_app_gets_its_session_as_a_cookie_and_never_sees_the_token(http, time):
    http.sign_up("alice")
    status, headers, body = http.site(
        "POST", "/users/login", {"email": "alice@example.com", "password": PASSWORD, "session": "cookie"})
    assert status == 200
    assert "token" not in body and body["email"] == "alice@example.com" and body["role"] == "user"
    name, value, attrs = attributes(headers["Set-Cookie"])
    assert name == auth.session_cookie_name()
    assert auth.verify(value)["sub"] == body["userId"], "the cookie holds a token this server signed"
    assert value not in json.dumps(body)
    assert attrs["httponly"] is True, "scripts must not be able to read it"
    assert attrs["samesite"] == "Strict", "it must not travel with requests other sites start"
    assert attrs["path"] == "/"
    assert "domain" not in attrs, "it belongs to this host and no other"
    assert int(attrs["max-age"]) == config.TOKEN_HOURS * 3600 == body["expiresAt"] - int(time.now().timestamp())
    assert headers["Cache-Control"] == "no-store"


def test_a_program_still_gets_the_token_and_no_cookie(http):
    http.sign_up("alice")
    for body in ({}, {"session": "token"}, {"session": True}, {"session": None}):
        status, headers, session = http.raw(
            "POST", "/users/login", {"email": "alice@example.com", "password": PASSWORD, **body})
        assert status == 200 and auth.verify(session["token"])
        assert "Set-Cookie" not in headers


def test_a_wrong_password_sets_no_cookie(http):
    http.sign_up("alice")
    status, headers, _ = http.site(
        "POST", "/users/login", {"email": "alice@example.com", "password": "not this one", "session": "cookie"})
    assert status == 401 and "Set-Cookie" not in headers


def test_on_aws_the_cookie_is_secure_and_bound_to_the_host(monkeypatch, time):
    local = attributes(auth.session_cookie("t.o.k", int(time.now().timestamp()) + 60))
    assert local[0] == "session" and "secure" not in local[2], "plain http on a development machine"

    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "SpaceBook-LoginFn")
    name, value, attrs = attributes(auth.session_cookie("t.o.k", int(time.now().timestamp()) + 60))
    # A browser accepts a __Host- cookie only over https, with Path=/ and without Domain.
    assert name == "__Host-session" and value == "t.o.k"
    assert attrs == {"path": "/", "max-age": "60", "httponly": True, "samesite": "Strict", "secure": True}
    gone = attributes(auth.no_session_cookie())
    assert gone[:2] == ("__Host-session", "") and gone[2]["max-age"] == "0" and gone[2]["secure"] is True
    assert {key: value for key, value in gone[2].items() if key != "max-age"} == \
        {key: value for key, value in attrs.items() if key != "max-age"}, "or the browser keeps the old one"


def test_a_cookie_never_outlives_its_token(time):
    now = int(time.now().timestamp())
    assert attributes(auth.session_cookie("t", now + 5))[2]["max-age"] == "5"
    assert attributes(auth.session_cookie("t", now - 5))[2]["max-age"] == "0"


# ───────────────────────── using the session ─────────────────────────

def test_the_cookie_signs_requests_to_the_site_and_means_nothing_to_the_api_itself(http):
    user_id, cookie = sign_in(http)
    status, _, body = http.site("GET", "/bookings", cookie=cookie)
    assert status == 200 and body["bookings"] == []
    assert http.site("GET", f"/users/{user_id}", cookie=cookie)[2]["email"] == "alice@example.com"

    # API Gateway's own address reads the Authorization header and nothing else.
    assert http.raw("GET", "/bookings", headers={"Cookie": cookie})[0] == 401
    assert http.site("GET", "/bookings")[0] == 401, "no cookie, no session"


def test_only_the_session_cookie_counts_and_only_with_a_token_we_signed(http):
    _, cookie = sign_in(http)
    token = cookie.partition("=")[2]
    assert http.site("GET", "/bookings", cookie=f"other={token}")[0] == 401
    assert http.site("GET", "/bookings", cookie=f"{auth.session_cookie_name()}=")[0] == 401
    assert http.site("GET", "/bookings", cookie=f"{auth.session_cookie_name()}={token[:-2]}xx")[0] == 401
    assert http.site("GET", "/bookings", cookie=f"theme=dark; {cookie}; other=1")[0] == 200
    assert http.site("GET", "/bookings", cookie="this is not; a cookie header=;;")[0] == 401


def test_the_function_behind_a_route_never_sees_the_cookie(http, monkeypatch):
    _, cookie = sign_in(http)
    seen = {}
    real = server.dispatch

    def watching(routes, method, path, headers, query=None, body=None):
        seen.update(headers)
        return real(routes, method, path, headers, query, body)

    monkeypatch.setattr(server, "dispatch", watching)
    assert http.site("GET", "/bookings", cookie=f"{cookie}; other=1")[0] == 200
    assert not any(name.lower() == "cookie" for name in seen)
    assert seen["Authorization"] == f"Bearer {cookie.partition('=')[2]}"


def test_the_session_changes_things_only_for_requests_from_the_web_app_itself(http):
    user_id, cookie = sign_in(http)
    rename = {"name": "Alice A."}
    for origin in ("", "https://evil.example", f"https://{SITE_HOST}.evil.example", f"http://evil.example/{SITE_HOST}", "null"):
        status, headers, body = http.site("PUT", f"/users/{user_id}", rename, cookie=cookie, origin=origin)
        assert (status, body["code"]) == (403, "CROSS_SITE"), origin
        assert "Set-Cookie" not in headers
    assert http.site("GET", f"/users/{user_id}", cookie=cookie)[2]["name"] == "alice", "nothing was changed"

    status, _, body = http.site("PUT", f"/users/{user_id}", rename, cookie=cookie)
    assert status == 200 and body["name"] == "Alice A."
    # A read carries no origin, and needs none.
    assert http.site("GET", f"/users/{user_id}", cookie=cookie, origin="")[2]["name"] == "Alice A."


def test_a_caller_with_its_own_token_is_not_asked_for_an_origin(http):
    user_id, token = http.sign_up("alice")
    own = {"Authorization": f"Bearer {token}"}
    status, _, body = http.site("PUT", f"/users/{user_id}", {"name": "Al"}, origin="", headers=own)
    assert status == 200 and body["name"] == "Al"
    # ... and its header is the one that counts, whatever cookie comes along
    _, other = sign_in(http, "bob")
    assert http.site("GET", f"/users/{user_id}", cookie=other, headers=own)[0] == 200
    assert http.site("GET", f"/users/{user_id}", cookie=other)[0] == 403


def test_another_site_can_not_sign_its_visitor_in_here(http):
    # Otherwise a page elsewhere could give a visitor the session of an account it controls,
    # and whatever the visitor then did here would be done in that account.
    http.sign_up("mallory")
    body = {"email": "mallory@example.com", "password": PASSWORD, "session": "cookie"}
    for origin in ("", "https://evil.example"):
        status, headers, answer = http.site("POST", "/users/login", body, origin=origin)
        assert (status, answer["code"]) == (403, "CROSS_SITE") and "Set-Cookie" not in headers
    assert http.site("POST", "/users/login", body)[0] == 200
    # A program signs in at the API's own address, where no cookie is involved.
    assert http.call("POST", "/users/login", body)[0] == 200


# ───────────────────────── ending it ─────────────────────────

def expired(headers) -> bool:
    name, value, attrs = attributes(headers["Set-Cookie"])
    return name == auth.session_cookie_name() and value == "" and attrs["max-age"] == "0" and attrs["path"] == "/"


def test_signing_out_expires_the_cookie_and_works_without_a_session(http):
    _, cookie = sign_in(http)
    status, headers, body = http.site("POST", "/users/logout", cookie=cookie)
    assert status == 200 and expired(headers) and body == {"message": "Signed out"}
    for late in (None, f"{auth.session_cookie_name()}=expired.or.garbage"):
        status, headers, _ = http.site("POST", "/users/logout", cookie=late)
        assert status == 200 and expired(headers)


def test_a_new_password_ends_the_session_and_takes_the_cookie_back(http):
    user_id, cookie = sign_in(http)
    status, headers, _ = http.site("PUT", f"/users/{user_id}", {"name": "Al"}, cookie=cookie)
    assert status == 200 and "Set-Cookie" not in headers, "a change that ends nothing leaves the cookie alone"

    change = {"currentPassword": PASSWORD, "newPassword": "a better one"}
    status, headers, body = http.site("PUT", f"/users/{user_id}", change, cookie=cookie)
    assert status == 200 and body["signedOut"] is True and expired(headers)
    assert http.site("GET", "/bookings", cookie=cookie)[0] == 401, "the old cookie is worthless even if kept"


def test_a_password_reset_takes_the_cookie_back(http):
    user_id, cookie = sign_in(http)
    assert http.call("POST", "/users/password-reset", {"email": "alice@example.com"})[0] == 202
    link = [mail for mail in http.mailbox.sent if "reset" in mail["subject"].lower()][-1]["text"]
    token = re.search(r"#token=(\S+)", link).group(1)
    from urllib.parse import unquote
    status, headers, _ = http.site(
        "POST", "/users/password-reset/confirm", {"token": unquote(token), "newPassword": "a better one"}, cookie=cookie)
    assert status == 200 and expired(headers)
    assert http.site("GET", "/bookings", cookie=cookie)[0] == 401


# ───────────────────────── the local server's two addresses ─────────────────────────

def test_the_local_server_treats_a_path_under_api_as_the_site_and_any_other_as_the_api(http):
    import http.client as client
    import threading
    from http.server import ThreadingHTTPServer

    user_id, cookie = sign_in(http)
    server.Handler.routes = http.routes
    listening = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=listening.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{listening.server_port}"

    def ask(method, path, body=None, **headers):
        connection = client.HTTPConnection(host, timeout=10)
        connection.request(method, path, json.dumps(body) if body is not None else None, headers)
        answer = connection.getresponse()
        text = answer.read()
        connection.close()
        return answer.status, json.loads(text)

    try:
        assert ask("GET", "/api/bookings", Cookie=cookie)[0] == 200
        assert ask("GET", "/bookings", Cookie=cookie)[0] == 401
        assert ask("GET", "/api/spaces")[0] == ask("GET", "/spaces")[0] == 200
        assert ask("GET", "/apispaces")[0] == 404
        login = {"email": "alice@example.com", "password": PASSWORD, "session": "cookie"}
        assert ask("POST", "/api/users/login", login)[1]["code"] == "CROSS_SITE"
        assert ask("POST", "/users/login", login)[0] == 200
        rename = {"name": "Al"}
        assert ask("PUT", f"/api/users/{user_id}", rename, Cookie=cookie)[1]["code"] == "CROSS_SITE"
        assert ask("PUT", f"/api/users/{user_id}", rename, Cookie=cookie, Origin="http://localhost:5173")[1]["code"] == "CROSS_SITE"
        assert ask("PUT", f"/api/users/{user_id}", rename, Cookie=cookie, Origin=f"http://{host}")[0] == 200
    finally:
        listening.shutdown()
        listening.server_close()


# ───────────────────────── the stack ─────────────────────────

@pytest.fixture(scope="module")
def resources():
    return json.loads(runtime.TEMPLATE.read_text())["Resources"]


def only(resources, kind):
    found = [resource["Properties"] for resource in resources.values() if resource["Type"] == kind]
    assert len(found) == 1, f"{len(found)} of {kind}"
    return found[0]


def edge_function(resources, association):
    """The source of the CloudFront function a behaviour runs on each request."""
    assert association["EventType"] == "viewer-request"
    function = resources[association["FunctionARN"]["Fn::GetAtt"][0]]["Properties"]
    assert function["FunctionConfig"]["Runtime"] == "cloudfront-js-2.0" and function["AutoPublish"] is True
    return function["FunctionCode"]


def test_one_address_serves_the_pages_and_under_api_the_api(resources):
    distribution = only(resources, "AWS::CloudFront::Distribution")["DistributionConfig"]
    origins = {origin["Id"]: origin for origin in distribution["Origins"]}

    pages = distribution["DefaultCacheBehavior"]
    assert "S3OriginConfig" in origins[pages["TargetOriginId"]], "the pages come from the bucket"
    assert pages["ViewerProtocolPolicy"] == "redirect-to-https"
    (association,) = pages["FunctionAssociations"]
    assert edge_function(resources, association) == (runtime.BACKEND / "edge" / "page_request.js").read_text()

    (api,) = distribution["CacheBehaviors"]
    assert api["PathPattern"] == "/api/*" and api["ViewerProtocolPolicy"] == "https-only"
    assert set(api["AllowedMethods"]) == {"GET", "HEAD", "OPTIONS", "PUT", "PATCH", "POST", "DELETE"}
    origin = origins[api["TargetOriginId"]]
    assert origin["CustomOriginConfig"]["OriginProtocolPolicy"] == "https-only"
    assert origin["OriginPath"] == "/prod" == "/" + only(resources, "AWS::ApiGateway::Stage")["StageName"]
    domain = json.dumps(origin["DomainName"])
    assert ".execute-api." in domain and only_id(resources, "AWS::ApiGateway::RestApi") in domain
    (association,) = api["FunctionAssociations"]
    assert edge_function(resources, association) == (runtime.BACKEND / "edge" / "api_request.js").read_text()
    # An answer of the API is its caller's own: nothing may be kept and handed to someone else.
    assert api["CachePolicyId"] == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad", "CloudFront's managed CachingDisabled"


def only_id(resources, kind) -> str:
    (logical_id,) = [name for name, resource in resources.items() if resource["Type"] == kind]
    return logical_id


def test_the_bucket_with_the_pages_can_be_read_through_the_distribution_only(resources):
    buckets = {name: bucket for name, bucket in resources.items() if bucket["Type"] == "AWS::S3::Bucket"}
    (site_id,) = [name for name in buckets if name.startswith("SiteBucket")]
    block = buckets[site_id]["Properties"]["PublicAccessBlockConfiguration"]
    assert all(block[key] is True for key in ("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls", "RestrictPublicBuckets"))
    policies = [policy["Properties"] for policy in resources.values()
                if policy["Type"] == "AWS::S3::BucketPolicy" and policy["Properties"]["Bucket"] == {"Ref": site_id}]
    readers = [statement for policy in policies for statement in policy["PolicyDocument"]["Statement"]
               if statement["Effect"] == "Allow" and "s3:GetObject" in json.dumps(statement["Action"])]
    assert readers, "nothing may read the pages"
    for statement in readers:
        assert statement["Principal"] == {"Service": "cloudfront.amazonaws.com"}
        assert "AWS:SourceArn" in json.dumps(statement["Condition"]), "this distribution, not any"


def test_the_pages_may_run_only_their_own_scripts(resources):
    headers = only(resources, "AWS::CloudFront::ResponseHeadersPolicy")["ResponseHeadersPolicyConfig"]["SecurityHeadersConfig"]
    policy = headers["ContentSecurityPolicy"]["ContentSecurityPolicy"]
    # The text is joined from pieces: the account, region and domain suffix are filled in at deployment.
    pieces = policy["Fn::Join"][1] if isinstance(policy, dict) else [policy]
    text = "".join(piece if isinstance(piece, str) else "x" for piece in pieces)
    rules = dict(rule.strip().split(" ", 1) for rule in text.split(";"))
    assert rules["script-src"] == "'self'", "no inline script, no script from anywhere else"
    assert rules["default-src"] == "'self'" and rules["object-src"] == "'none'" and rules["frame-ancestors"] == "'none'"
    assert rules["base-uri"] == "'self'" and rules["form-action"] == "'self'"
    # Data leaves the page only towards the site itself and the photo bucket.
    assert re.fullmatch(r"'self' https://spacebook-photos-x\.s3\.[a-z0-9-]+\.x https://spacebook-photos-x\.s3\.x", rules["connect-src"])
    # Pictures come from the site and the photo bucket like everything else: no third party at all.
    assert re.fullmatch(r"'self' data: blob: https://spacebook-photos-x\.s3\.[a-z0-9-]+\.x https://spacebook-photos-x\.s3\.x", rules["img-src"])
    hosts = set(re.findall(r"https://[^\s;]+", text))
    assert all(host.startswith(("https://spacebook-photos-x.s3.", "https://fonts.g")) for host in hosts), hosts
    assert "unsafe" not in text and "*" not in text
    assert headers["StrictTransportSecurity"]["AccessControlMaxAgeSec"] >= 365 * 86400
    assert headers["FrameOptions"]["FrameOption"] == "DENY" and headers["ContentTypeOptions"]["Override"] is True
    pages = only(resources, "AWS::CloudFront::Distribution")["DistributionConfig"]["DefaultCacheBehavior"]
    assert "ResponseHeadersPolicyId" in pages


def test_mail_links_and_allowed_origins_point_at_the_site(resources):
    distribution = only_id(resources, "AWS::CloudFront::Distribution")
    login = next(resource["Properties"] for name, resource in resources.items()
                 if resource["Type"] == "AWS::Lambda::Function" and name.startswith("RegisterFn"))
    origins = login["Environment"]["Variables"]["WEB_ORIGINS"]
    assert origins == {"Fn::Join": ["", ["https://", {"Fn::GetAtt": [distribution, "DomainName"]}]]}
    outputs = json.loads(runtime.TEMPLATE.read_text())["Outputs"]
    assert outputs["SiteUrl"]["Value"] == origins
    assert {"SiteBucketName", "SiteDistributionId", "ApiUrl"} <= set(outputs)
