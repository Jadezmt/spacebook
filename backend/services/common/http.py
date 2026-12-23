"""Request and response helpers for the API Gateway proxy integration."""
import functools
import json
import traceback
from decimal import Decimal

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


def api(handler):
    """Turn ApiError into its HTTP response, and anything unexpected into a logged 500."""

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
