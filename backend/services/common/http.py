"""Request and response helpers for the API Gateway proxy integration."""
import functools
import json
import traceback
from decimal import Decimal

from common import config
from common.db import TransactionBusy
from common.errors import ApiError

ALLOW_HEADERS = "Content-Type,Authorization,Idempotency-Key"


def cors_headers(origin: str = "") -> dict:
    """
    The headers that let a page read an answer, for a request from `origin`.

    Only the origins the deployment lists are ever named (config.web_origins), never "*": the
    request's own origin if it is on the list, otherwise the first of the list, which a browser
    on any other page takes as a refusal. API Gateway follows the same rule for preflight
    requests; for the answers it produces itself (a rejected token, throttling) it can only
    name a fixed origin, the first.
    """
    allowed = config.web_origins()
    headers = {
        "Access-Control-Allow-Origin": origin if origin in allowed else allowed[0],
        "Access-Control-Allow-Headers": ALLOW_HEADERS,
    }
    if len(allowed) > 1:
        headers["Vary"] = "Origin"      # the answer differs by origin, so a cache must not share it
    return headers


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(f"can not serialise {type(value)}")


def respond(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body, default=_plain)}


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


def with_cors(handler):
    """
    Put the CORS headers for the request's origin on whatever the handler answers. `api` does
    this for every handler it wraps; the older handlers that build their responses by hand use
    it directly.
    """

    @functools.wraps(handler)
    def wrapped(event, context):
        reply = handler(event, context)
        reply["headers"] = {**(reply.get("headers") or {}), **cors_headers(header(event, "Origin"))}
        return reply

    return wrapped


def api(handler):
    """Turn ApiError into its HTTP response, and anything unexpected into a logged 500."""

    @with_cors
    @functools.wraps(handler)
    def wrapped(event, context):
        try:
            return handler(event, context)
        except ApiError as error:
            body = {"error": error.message, "code": error.code}
            body.update(error.details)
            return respond(error.status, body)
        except TransactionBusy:
            return respond(503, {"error": "The system is busy, please try again", "code": "BUSY"})
        except Exception:
            traceback.print_exc()
            return respond(500, {"error": "Internal error", "code": "INTERNAL"})

    return wrapped
