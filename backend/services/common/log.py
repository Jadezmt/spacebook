"""
Logs: one JSON object per line on stdout.

Lambda passes a function's stdout to CloudWatch Logs as it is, and Logs Insights reads the fields
of a JSON line without being told about them. So `filter level = "error"` or
`stats count() by code` works across every function, which the free-text lines this replaces did
not allow.

Every line has `timestamp` (UTC), `level` and `event`, a short fixed name for what happened. On
Lambda it also has the function's name, the request id of the invocation, and the X-Ray trace id
when the request was sampled. Everything else is the keyword fields of the call.

A line can also carry metrics. CloudWatch's Embedded Metric Format is a member named `_aws` that
says which of the line's fields are metrics; CloudWatch extracts them from the log, so counting
something needs no API call, no permission and no dependency. The names are in metrics.py.

What must never be written: tokens, passwords and their hashes, check-in codes, display keys and
email addresses. The rule that keeps them out is that callers pass named fields, never a request
body, a header or a table item, and that a person is logged as a `userId`. As a second line of
defence, a field with one of the names in NEVER is written as "[redacted]" whatever it holds.
An exception's message is written as it is, in the traceback.
"""
import contextvars
import functools
import json
import os
import sys
import time
import traceback

from common import metrics as metric_names

NEVER = {
    "password", "currentpassword", "newpassword", "passwordhash", "token", "authorization",
    "authorizationtoken", "secret", "displaykey", "checkincode", "email",
}
TRACEBACK_FRAMES = 20        # the innermost ones; enough to find the line, bounded for a deep recursion

_request_id = contextvars.ContextVar("request_id", default="")


def begin(context) -> None:
    """Call first in a handler: lines written during this invocation carry its request id."""
    _request_id.set(getattr(context, "aws_request_id", "") or "")


def _trace_id() -> str:
    """The X-Ray trace this invocation belongs to, if it was sampled (so there is a trace to open)."""
    parts = dict(part.split("=", 1) for part in os.environ.get("_X_AMZN_TRACE_ID", "").split(";") if "=" in part)
    return parts.get("Root", "") if parts.get("Sampled") == "1" else ""


def _timestamp(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds)) + f".{int(seconds % 1 * 1000):03d}Z"


def write(level: str, event: str, metrics: dict = None, dimensions: tuple = (), **fields) -> None:
    """
    Write one line. Fields that are None are left out. `metrics` maps metric names to values;
    `dimensions` names the fields of this line that are the metrics' dimensions.
    """
    now = time.time()
    line = {"timestamp": _timestamp(now), "level": level, "event": event}
    context = {
        "function": os.environ.get("AWS_LAMBDA_FUNCTION_NAME"),
        "requestId": _request_id.get(),
        "traceId": _trace_id(),
    }
    line.update({name: value for name, value in context.items() if value})
    for name, value in fields.items():
        if value is not None:
            line[name] = "[redacted]" if name.lower() in NEVER else value
    if metrics:
        line.update(metrics)
        line["_aws"] = {
            "Timestamp": int(now * 1000),
            "CloudWatchMetrics": [{
                "Namespace": metric_names.NAMESPACE,
                "Dimensions": [list(dimensions)],
                "Metrics": [{"Name": name, "Unit": "Count"} for name in metrics],
            }],
        }
    print(json.dumps(line, default=str, separators=(",", ":")), flush=True)


def info(event: str, **fields) -> None:
    write("info", event, **fields)


def warning(event: str, **fields) -> None:
    write("warning", event, **fields)


def failure() -> dict:
    """The exception being handled, as fields: its type and the end of its traceback."""
    kind = sys.exc_info()[0]
    if kind is None:
        return {}
    return {"exception": kind.__name__, "traceback": traceback.format_exc(limit=-TRACEBACK_FRAMES)}


def error(event: str, **fields) -> None:
    """Inside an `except` block this adds the exception and its traceback to the line."""
    write("error", event, **failure(), **fields)


def invocation(handler):
    """
    For the functions that are not behind the API (stream, queue and timer handlers): bind the
    request id, and when the handler raises, write one error line before the exception goes on
    to Lambda. Lambda still counts the error and its caller still retries; the line is there so
    that one query for `level = "error"` finds every failure, in the same shape.
    """

    @functools.wraps(handler)
    def wrapped(event, context):
        begin(context)
        try:
            return handler(event, context)
        except Exception:
            error("invocation_failed", handler=handler.__module__)
            raise

    return wrapped
