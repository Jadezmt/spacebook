"""Shared pieces of the experiments: tables, the previous implementation, capacity metering, statistics."""
import atexit
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from local import runtime  # noqa: E402  (sets the environment and the import path)
from botocore.client import BaseClient  # noqa: E402
from common import aws, config, log  # noqa: E402

# The experiments print their own results; a log line per request would bury them.
log.write = lambda *args, **kwargs: None

RESULTS = HERE / "results" / "local"
BASELINE = HERE / "_baseline"          # the previous implementation, checked out of git
REPO = HERE.parent.parent

READS = {"GetItem", "Query", "Scan", "BatchGetItem", "TransactGetItems"}
WRITES = {"PutItem", "UpdateItem", "DeleteItem", "BatchWriteItem", "TransactWriteItems"}


_tables = []


def drop_tables() -> None:
    """Remove the tables of the previous run: DynamoDB Local keeps everything in memory and slows down as it fills."""
    global _tables
    if _tables:
        runtime.drop_tables(_tables)
    _tables = []


def fresh_tables() -> list:
    global _tables
    drop_tables()
    aws.reset()
    _tables = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")
    return _tables


atexit.register(drop_tables)


def previous(path: str, name: str, environment: dict = None):
    """Import a file as it was in the first version (the repository's first commit), e.g. the old create_booking handler."""
    BASELINE.mkdir(exist_ok=True)
    first = subprocess.run(["git", "rev-list", "--max-parents=0", "HEAD"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()[0]
    source = subprocess.run(["git", "show", f"{first}:{path}"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    target = BASELINE / f"{name}.py"
    target.write_text(source)
    os.environ.update(environment or {})
    spec = importlib.util.spec_from_file_location(f"baseline_{name}_{uuid.uuid4().hex[:6]}", target)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Meter:
    """Counts the read and write capacity units DynamoDB reports for every call made inside the block."""

    def __init__(self):
        self.read = 0.0
        self.write = 0.0
        self.calls = {}

    def __enter__(self):
        self._original = BaseClient._make_api_call
        meter = self

        def metered(client, operation, parameters):
            is_ddb = client.meta.service_model.service_name == "dynamodb"
            if is_ddb and operation in READS | WRITES:
                parameters = dict(parameters, ReturnConsumedCapacity="TOTAL")
            reply = meter._original(client, operation, parameters)
            if is_ddb and operation in READS | WRITES:
                consumed = reply.get("ConsumedCapacity") or []
                units = sum(c.get("CapacityUnits", 0) for c in (consumed if isinstance(consumed, list) else [consumed]))
                if operation in READS:
                    meter.read += units
                else:
                    meter.write += units
                meter.calls[operation] = meter.calls.get(operation, 0) + 1
            return reply

        BaseClient._make_api_call = metered
        return self

    def __exit__(self, *exc):
        BaseClient._make_api_call = self._original


def percentile(values: list, q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * q
    low, high = int(position), min(int(position) + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def latency_summary(seconds: list) -> dict:
    ms = [s * 1000 for s in seconds]
    return {"n": len(ms), "p50_ms": round(percentile(ms, 0.5), 2), "p95_ms": round(percentile(ms, 0.95), 2),
            "p99_ms": round(percentile(ms, 0.99), 2), "mean_ms": round(sum(ms) / len(ms), 2) if ms else 0}


def save(name: str, data: dict) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(data, indent=2))
    print(f"wrote {RESULTS / (name + '.json')}")


def api_event(body: dict = None, headers: dict = None, role: str = "admin") -> dict:
    """
    A request as the function receives it once the authorizer has accepted the caller, who is
    the `userId` in the body. The experiments that compare with the code this work started from
    run as admins, so that the per-user limits (which that code did not have) stay out of the
    comparison; bench/limits_cost.py measures what the limits add.
    """
    event = {"body": json.dumps(body) if body is not None else None, "headers": headers or {},
             "pathParameters": None, "queryStringParameters": None}
    if body and body.get("userId"):
        event["requestContext"] = {"authorizer": {"userId": body["userId"], "role": role}}
    return event


def add_space(space_id: str) -> None:
    aws.ddb().put_item(TableName=config.spaces_table(),
                       Item={"spaceId": space_id, "name": space_id, "type": "Study Room"})


def old_create_booking():
    return previous("backend/services/booking/create_booking.py", "create_booking",
                    {"TABLE_NAME": config.bookings_table(), "SNS_TOPIC_ARN": ""})
