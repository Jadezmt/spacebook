"""
Serve the API on http://localhost:3000 against DynamoDB Local, with streams, timers and the
analytics queue running in-process. The frontend's dev server passes /api on to here.

    python -m local.server            # from backend/, after `npx cdk synth -q`
    python -m local.server --fresh    # start from empty tables with demo data

Routes, handlers, each function's environment and which routes need a signed-in user are read
from the synthesized CloudFormation template, so what answers here is what the stack would
deploy. A protected route goes through the authorizer function first, as it does on API Gateway
(without the caching). Preflight requests and the refusals API Gateway would produce itself get
the CORS headers API Gateway would give them.

A deployment has two addresses: API Gateway's own, where a caller sends a token, and the web
app's, where everything under /api first passes the site's front door, which turns a signed-in
browser's cookie into that token (edge/api_request.js). Here they are one port: a path under
/api gets the front door's treatment (`front_door` below, the same rules), any other path is
API Gateway's own address and ignores cookies as it does there.

Mail goes to an in-process mailbox and is printed here, so that a reset or confirmation link can
be opened. Which origins may call (WEB_ORIGINS, default the frontend's dev server) and whether
booking needs a confirmed address (REQUIRE_VERIFIED_EMAIL, default off) come from this process's
environment, not from the template.
"""
import argparse
import importlib
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlparse

from local import runtime
from common import aws, clock, config


def _resolve(value, resources):
    """Turn a template value into a string: table names for Refs, a placeholder for anything else."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and "Ref" in value:
        resource = resources.get(value["Ref"], {})
        properties = resource.get("Properties", {})
        if resource.get("Type") == "AWS::DynamoDB::Table":
            return properties["TableName"] + runtime.current_suffix
        name = properties.get("TopicName") or properties.get("Name")
        return name if isinstance(name, str) else f"local-{value['Ref']}"
    return "local"


# Deployment settings that are decided on this machine (see runtime.py), whatever the stack was
# synthesized with.
SET_LOCALLY = ("MAIL_FROM", "REQUIRE_VERIFIED_EMAIL", "WEB_ORIGINS")


def gateway_headers() -> dict:
    """What API Gateway puts on the answers it produces itself: the first allowed origin, whoever asks."""
    from common.http import cors_headers
    return {**cors_headers(), "Content-Type": "application/json"}


def preflight_headers(origin: str) -> dict:
    """What API Gateway answers a preflight request with: the asking origin if it is allowed, else the first."""
    from common.http import cors_headers
    return {**cors_headers(origin), "Vary": "Origin", "Access-Control-Allow-Methods": "OPTIONS,GET,PUT,POST,DELETE,PATCH,HEAD"}


def load_routes() -> list:
    """[(method, path regex, parameter names, handler function, needs sign-in, path)] from the template."""
    resources = json.loads(runtime.TEMPLATE.read_text())["Resources"]

    def path_of(logical_id) -> str:
        resource = resources[logical_id]["Properties"]
        parent = resource["ParentId"]
        prefix = path_of(parent["Ref"]) if "Ref" in parent else ""
        return f"{prefix}/{resource['PathPart']}"

    routes = []
    for resource in resources.values():
        if resource["Type"] != "AWS::ApiGateway::Method" or resource["Properties"]["HttpMethod"] == "OPTIONS":
            continue
        properties = resource["Properties"]
        path = path_of(properties["ResourceId"]["Ref"])
        uri = json.dumps(properties["Integration"]["Uri"])
        function = resources[re.search(r'"Fn::GetAtt": \["(\w+)", "Arn"\]', uri).group(1)]["Properties"]

        # The older handlers read their table names when they are imported, so give each
        # function its own environment before importing it.
        for name, value in function.get("Environment", {}).get("Variables", {}).items():
            # The secrets come from the environment here (see runtime.py), not from an ARN.
            if name != "TZ" and not name.endswith("_ARN") and name not in SET_LOCALLY:
                os.environ[name] = _resolve(value, resources)
        module_name, function_name = function["Handler"].rsplit(".", 1)
        module = importlib.reload(importlib.import_module(module_name))
        names = re.findall(r"{(\w+)}", path)
        pattern = re.compile("^" + re.sub(r"{\w+}", r"([^/]+)", path) + "$")
        protected = properties.get("AuthorizationType") == "CUSTOM"
        routes.append((properties["HttpMethod"], pattern, names, getattr(module, function_name), protected, path))
    return routes


def authorize(headers: dict):
    """What API Gateway does with the authorizer: the context it returned, or None for a 401."""
    from user import authorizer
    token = next((value for name, value in headers.items() if name.lower() == "authorization"), "")
    if not token:
        return None
    try:
        reply = authorizer.handler({
            "type": "TOKEN",
            "authorizationToken": token,
            "methodArn": "arn:aws:execute-api:local:000000000000:local/prod/GET/",
        }, None)
    except Exception as refusal:
        if str(refusal) != "Unauthorized":
            raise
        return None
    allowed = reply["policyDocument"]["Statement"][0]["Effect"] == "Allow"
    return reply.get("context", {}) if allowed else None


READ_ONLY = ("GET", "HEAD", "OPTIONS")


def front_door(method: str, headers: dict):
    """
    What the site's front door does to a request under /api before API Gateway sees it:
    (the headers to pass on, None), or (None, the refusal to answer with). The rules are those
    of edge/api_request.js, except that a development machine has no https and its cookie has
    the plain name (see common/auth.py).
    """
    from http.cookies import CookieError, SimpleCookie

    from common import auth
    passed = {name: value for name, value in headers.items() if name.lower() != "cookie"}
    sent = {name.lower(): value for name, value in headers.items()}
    if sent.get("authorization"):
        return passed, None
    if method not in READ_ONLY:
        host, origin = sent.get("host", ""), sent.get("origin", "")
        if not host or origin.partition("://")[2] != host:
            refusal = {"error": "This request did not come from the SpaceBook web app", "code": "CROSS_SITE"}
            return None, (403, {"Content-Type": "application/json", "Cache-Control": "no-store"}, json.dumps(refusal))
    try:
        cookie = SimpleCookie(sent.get("cookie", "")).get(auth.session_cookie_name())
    except CookieError:
        cookie = None
    if cookie is not None and cookie.value:
        passed["Authorization"] = f"Bearer {cookie.value}"
    return passed, None


def through_site(routes: list, method: str, path: str, headers: dict, query: dict = None, body: str = None):
    """Answer one request made to the web app's address: `path` is what follows /api."""
    passed, refusal = front_door(method, headers)
    return refusal or dispatch(routes, method, path or "/", passed, query, body)


def dispatch(routes: list, method: str, path: str, headers: dict, query: dict = None, body: str = None):
    """Answer one request: (status, headers, body text)."""
    for route_method, pattern, names, function, protected, resource in routes:
        match = pattern.match(path)
        if route_method != method or not match:
            continue
        event = {
            "httpMethod": method,
            "resource": resource,
            "path": path,
            "headers": dict(headers),
            "pathParameters": dict(zip(names, match.groups())) or None,
            "queryStringParameters": query or None,
            "body": body,
        }
        if protected:
            context = authorize(headers)
            if context is None:
                return 401, gateway_headers(), json.dumps({"message": "Unauthorized"})
            event["requestContext"] = {"authorizer": context}
        reply = function(event, None)
        return reply["statusCode"], reply.get("headers", {}), reply.get("body", "")
    return 404, gateway_headers(), json.dumps({"error": "No such route"})


class Handler(BaseHTTPRequestHandler):
    routes = []
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status: int, headers: dict, body: str) -> None:
        payload = body.encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _handle(self) -> None:
        url = urlparse(self.path)
        if self.command == "OPTIONS":
            return self._send(204, preflight_headers(self.headers.get("Origin") or ""), "")
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else None
        headers, query = dict(self.headers.items()), dict(parse_qsl(url.query))
        if url.path == "/api" or url.path.startswith("/api/"):
            return self._send(*through_site(self.routes, self.command, url.path[4:], headers, query, body))
        self._send(*dispatch(self.routes, self.command, url.path, headers, query, body))

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = _handle


def seed() -> None:
    """Two users (one admin) and six spaces, so the UI has something to show."""
    from common import auth
    ddb = aws.ddb()
    for user_id, name, role in (("demo-admin", "Ada Admin", "admin"), ("demo-user", "Sam Student", "user")):
        email = f"{user_id}@example.com"
        ddb.put_item(TableName=config.users_table(), Item={
            "userId": user_id, "name": name, "email": email, "role": role, "tokenVersion": 0,
            "passwordHash": auth.hash_password("password"), "createdAt": clock.iso(clock.now()),
            "emailVerified": True,
        })
        ddb.put_item(TableName=config.users_table(), Item={"userId": f"email#{email}", "ownerId": user_id})
    for space_id, name, kind, capacity, amenities, description in (
        ("study-a", "Sunny Study Room A", "Study Room", 4, ["Wi-Fi", "Whiteboard", "Power Outlets"],
         "A bright room on the south side with a wall-length whiteboard."),
        ("study-b", "Quiet Booth 2", "Study Room", 2, ["Wi-Fi", "Power Outlets"],
         "A two-seat booth at the end of the corridor. No calls."),
        ("meeting-1", "Meeting Room 1", "Meeting Room", 8, ["Wi-Fi", "Projector", "Whiteboard"],
         "The standard meeting room next to the stairs."),
        ("meeting-2", "Skyline Boardroom", "Meeting Room", 12, ["Wi-Fi", "Projector", "Video Conferencing"],
         "The long table on the top floor, with the view."),
        ("gym-1", "Weights Bay", "Gym Slot", 2, ["Free Weights", "Lockers"],
         "One rack and one bench, booked by the half hour."),
        ("gym-2", "Yoga Studio", "Gym Slot", 10, ["Mirrors", "Yoga Mats", "Sound System"],
         "A mirrored room with mats for ten."),
    ):
        ddb.put_item(TableName=config.spaces_table(), Item={
            "spaceId": space_id, "name": name, "type": kind, "capacity": capacity,
            "description": description, "amenities": amenities, "createdBy": "demo-admin",
            "rating": 0, "reviewCount": 0,
        })


def serve(port: int = 3000, fresh: bool = False, quiet: bool = False):
    existing = set(runtime._client("dynamodb").list_tables()["TableNames"])
    if fresh or config.bookings_table() not in existing:
        runtime.create_tables()
        seed()
    stack = runtime.LocalStack(consumers=2).start()
    stack.mailbox.echo = not quiet
    Handler.routes = load_routes()
    # The review function publishes its own event; send it to the local queue as well.
    importlib.import_module("review.create_review").sns_client = stack.queue

    def ticker():
        while not stack.stopping.is_set():
            stack.scheduler.run_due(clock.now())
            time.sleep(0.25)

    threading.Thread(target=ticker, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    if not quiet:
        print(f"SpaceBook API on http://localhost:{port}  ({len(Handler.routes)} routes)")
        print("log in as demo-user@example.com or demo-admin@example.com, password: password")
        print(f"pages from {', '.join(config.web_origins())} may call; mail is printed here, not sent")
    return server, stack


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--fresh", action="store_true", help="recreate the tables with demo data")
    arguments = parser.parse_args()
    http_server, _ = serve(arguments.port, arguments.fresh)
    try:
        http_server.serve_forever()
    except KeyboardInterrupt:
        pass
