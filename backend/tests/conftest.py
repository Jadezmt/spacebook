"""Every test gets empty tables, a clock it controls, and the local stack running."""
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from local import runtime  # noqa: E402  (sets the environment and the import path)
from common import auth, aws, clock, config, slots  # noqa: E402

auth.SCRYPT.update(n=2 ** 8, p=1)   # real password hashing takes a quarter of a second; tests do not need it
config.RESET_REQUEST_FLOOR_SECONDS = 0.0   # nor the second every reset request is made to take (one test turns it on)

from tests.support import Api  # noqa: E402


class FakeClock:
    """A clock the test moves. Times given without an offset are the venue's wall clock; with Z, UTC."""

    def __init__(self, text: str):
        self.set(text)

    def now(self) -> datetime:
        return self.moment

    def set(self, text: str) -> None:
        self.moment = clock.parse(text) if text.endswith("Z") else slots.parse(text)

    def advance(self, **delta) -> None:
        self.moment += timedelta(**delta)


@pytest.fixture
def time():
    fake = FakeClock("2026-04-20T08:00:00")  # a Monday, an hour before the first slot
    clock.set_source(fake.now)
    yield fake
    clock.reset()


@pytest.fixture
def stack(time):
    tables = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")
    running = runtime.LocalStack().start()
    yield running
    running.stop()
    aws.reset()
    runtime.drop_tables(tables)


@pytest.fixture
def api(stack, time):
    return Api(stack, time)


@pytest.fixture
def quiet(time):
    """Tables and stand-ins, but nothing reads the change streams: only what the API calls did has happened."""
    tables = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")
    running = runtime.LocalStack().start(streams=False)
    yield Api(running, time)
    running.stop()
    aws.reset()
    runtime.drop_tables(tables)


SITE_HOST = "localhost:5173"     # where a development machine serves the web app


class Http:
    """Whole requests: through the route table of the synthesized stack and, where a route is protected, the authorizer."""

    def __init__(self, routes, mailbox=None):
        self.routes = routes
        self.mailbox = mailbox      # what the functions "sent" by mail

    def raw(self, method, path, body=None, token=None, query=None, headers=None):
        """(status, response headers, parsed body)."""
        import json
        from local import server
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        status, sent, text = server.dispatch(
            self.routes, method, path, headers, query, json.dumps(body) if body is not None else None)
        return status, sent, json.loads(text)

    def call(self, method, path, body=None, token=None, query=None, headers=None):
        status, _, answer = self.raw(method, path, body, token, query, headers)
        return status, answer

    def site(self, method, path, body=None, cookie=None, origin=None, headers=None):
        """
        A request to the web app's address under /api, as a browser sends it: with the cookie it
        was given, if any, and for anything but a read with the origin of the page that sent it
        (the site's own unless `origin` says otherwise; "" for none). (status, headers, body).
        """
        import json
        from local import server
        headers = {"Host": SITE_HOST, **(headers or {})}
        if cookie:
            headers["Cookie"] = cookie
        if origin is None and method not in server.READ_ONLY:
            origin = f"http://{SITE_HOST}"
        if origin:
            headers["Origin"] = origin
        status, sent, text = server.through_site(
            self.routes, method, path, headers, None, json.dumps(body) if body is not None else None)
        return status, sent, json.loads(text)

    def sign_up(self, name: str, password: str = "correct horse", admin: bool = False):
        """Register and sign in. Returns (user id, token)."""
        email = f"{name}@example.com"
        status, body = self.call("POST", "/users/register", {"name": name, "email": email, "password": password})
        assert status == 201, body
        if admin:
            aws.ddb().update_item(
                TableName=config.users_table(), Key={"userId": body["userId"]},
                UpdateExpression="SET #r = :r", ExpressionAttributeNames={"#r": "role"},
                ExpressionAttributeValues={":r": "admin"})
        status, session = self.call("POST", "/users/login", {"email": email, "password": password})
        assert status == 200, session
        return session["userId"], session["token"]


@pytest.fixture
def http(quiet):
    import importlib
    from local import server
    routes = server.load_routes()
    importlib.import_module("review.create_review").sns_client = quiet.stack.queue
    return Http(routes, quiet.stack.mailbox)
