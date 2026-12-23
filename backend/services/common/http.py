"""Request and response helpers for the API Gateway proxy integration."""
import functools
import json
import time
from decimal import Decimal

from common import log, metrics
from common.db import TransactionBusy
from common.errors import ApiError

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Authorization,Idempotency-Key",
    "Content-Type": "application/json",
}


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"can not serialise {type(value)}")


def respond(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": CORS_HEADERS, "body": json.dumps(body, default=_plain)}


def body_of(event: dict) -> dict:
    try:
        body = json.loads(event.get("body") or "{}")
    except (TypeError, ValueError):
        raise ApiError("The request body is not valid JSON") from None
    if not isinstance(body, dict):
        raise ApiError("The request body must be a JSON object")
    return body


def header(event: dict, name: str) -> str:
    for key, value in (event.get("headers") or {}).items():
        if key.lower() == name.lower():
            return (value or "").strip()
    return ""


def path_parameter(event: dict, name: str) -> str:
    return (event.get("pathParameters") or {}).get(name, "") or ""


def query_parameter(event: dict, name: str) -> str:
    return (event.get("queryStringParameters") or {}).get(name, "") or ""


def _request_line(event: dict, reply: dict, started: float, failed: dict) -> None:
    """
    The one line every request leaves behind: what was asked, by whom, what was answered and
    how long it took. It names the route and the ids in the path, never the body or a header.
    """
    status = reply.get("statusCode")
    code = None
    if isinstance(status, int) and status >= 400:
        try:
            code = json.loads(reply.get("body") or "{}").get("code")
        except (TypeError, ValueError, AttributeError):
            pass
    code = code if isinstance(code, str) else None
    counted = {metrics.REQUESTS_REFUSED: 1} if code in metrics.REFUSALS_COUNTED else None
    caller = (event.get("requestContext") or {}).get("authorizer") or {}
    log.write(
        "error" if failed else "warning" if isinstance(status, int) and status >= 500 else "info",
        "request",
        metrics=counted, dimensions=("code",) if counted else (),
        method=event.get("httpMethod"), route=event.get("resource"), params=event.get("pathParameters") or None,
        status=status, durationMs=round((time.perf_counter() - started) * 1000, 1),
        code=code, userId=caller.get("userId"), **failed,
    )


def api(handler):
    """
    Turn ApiError into its HTTP response and anything unexpected into a 500 that says nothing
    about the cause, and write the request line. Every function behind the API goes through
    here, so the line is written once per request whatever the outcome.
    """

    @functools.wraps(handler)
    def wrapped(event, context):
        log.begin(context)
        started = time.perf_counter()
        failed = {}
        try:
            reply = handler(event, context)
        except ApiError as error:
            body = {"error": error.message, "code": error.code}
            body.update(error.details)
            reply = respond(error.status, body)
        except TransactionBusy:
            reply = respond(503, {"error": "The system is busy, please try again", "code": "BUSY"})
        except Exception:
            failed = log.failure()      # the traceback goes on the request line, not to the caller
            reply = respond(500, {"error": "Internal error", "code": "INTERNAL"})
        _request_line(event, reply, started, failed)
        return reply

    return wrapped
