"""
Serve the API on http://localhost:3000 against DynamoDB Local, with streams, timers and the
analytics queue running in-process. The frontend's default API URL already points here.

    python -m local.server            # from backend/, after `npx cdk synth -q`
    python -m local.server --fresh    # start from empty tables with demo data

Routes, handlers, each function's environment and which routes need a signed-in user are read
from the synthesized CloudFormation template, so what answers here is what the stack would
deploy. A protected route goes through the authorizer function first, as it does on API Gateway
(without the caching). Preflight requests and the refusals API Gateway would produce itself get
the CORS headers API Gateway would give them.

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
        self._send(*dispatch(
            self.routes, self.command, url.path, dict(self.headers.items()), dict(parse_qsl(url.query)), body))

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = _handle


def seed() -> None:
    """Two users (one admin) and three spaces, so the UI has something to show."""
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
    for space_id, name, kind, capacity in (
        ("study-a", "Sunny Study Room A", "Study Room", 4),
        ("meeting-1", "Meeting Room 1", "Meeting Room", 8),
        ("gym-1", "Gym Slot 1", "Gym Slot", 2),
    ):
        ddb.put_item(TableName=config.spaces_table(), Item={
            "spaceId": space_id, "name": name, "type": kind, "capacity": capacity,
            "description": f"{name} (demo data)", "amenities": ["Wi-Fi"], "createdBy": "demo-admin",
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
