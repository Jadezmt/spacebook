"""
Experiment 3: do the dashboard counters stay right when things go wrong?

EVENTS booking events go through the queue in batches of ten, the way SQS feeds the function.
Two kinds of trouble are injected, with fixed seeds so both implementations face the same:

  * redelivery   a share of successfully handled messages is delivered again (SQS is at-least-once)
  * faults       each DynamoDB write call fails with a small probability (throttling, a timeout,
                 the function being recycled)

As in the stack, a message that fails three times goes to the dead-letter queue.
Afterwards every counter is compared with the truth.

  before   marker written first, then eight separate counter updates; a failed batch is retried whole
  after    marker and all counters in one transaction; failures reported per message
"""
import json
import random

from bench import harness
from analytics import process_event
from common import aws, config, db

EVENTS = 3000
REDELIVERY = 0.10
FAULT_PER_CALL = 0.01
MAX_RECEIVES = 3
SPACES, USERS, DAYS = 20, 150, 30


def make_events(seed: int = 11) -> list:
    rng = random.Random(seed)
    events = []
    for n in range(EVENTS):
        space, user, day, index = rng.randrange(SPACES), rng.randrange(USERS), rng.randrange(DAYS), rng.randrange(20)
        start = f"2030-03-{1 + day:02d}T{9 + index // 2:02d}:{'30' if index % 2 else '00'}:00"
        events.append({
            "eventId": f"b{n}#booking_created", "eventType": "booking_created", "bookingId": f"b{n}",
            "spaceId": f"space-{space}", "spaceName": f"Space {space}", "spaceType": "Study Room",
            "startTime": start, "userId": f"user-{user}", "timestamp": start,
        })
    return events


def run_queue(handler, partial_failures: bool, seed: int = 5) -> dict:
    """Feed the events through an at-least-once queue until it is empty."""
    rng = random.Random(seed)
    queue = [{"messageId": f"m{n}", "receives": 0, "body": json.dumps({"Message": json.dumps(e)})}
             for n, e in enumerate(make_events())]
    dead, invocations, failed_invocations = [], 0, 0
    while queue:
        batch, queue = queue[:10], queue[10:]
        for message in batch:
            message["receives"] += 1
        invocations += 1
        try:
            reply = handler({"Records": batch}, None) or {}
            failed = {f["itemIdentifier"] for f in reply.get("batchItemFailures", [])} if partial_failures else set()
        except Exception:
            failed = {m["messageId"] for m in batch}
        failed_invocations += bool(failed)
        for message in batch:
            if message["messageId"] in failed:
                (dead if message["receives"] >= MAX_RECEIVES else queue).append(message)
            elif rng.random() < REDELIVERY:
                queue.append(message)
    return {"invocations": invocations, "invocations_with_failures": failed_invocations, "dead_lettered": len(dead)}


def totals() -> dict:
    """Sum of totalBookings over every item of each dashboard dimension."""
    sums, kwargs = {}, {"TableName": config.analytics_table(), "ConsistentRead": True}
    while True:
        page = aws.ddb().scan(**kwargs)
        for item in page["Items"]:
            if item["metricType"] != "PROCESSED":
                sums[item["metricType"]] = sums.get(item["metricType"], 0) + int(item.get("totalBookings", 0))
        if "LastEvaluatedKey" not in page:
            return sums
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def report(label: str, delivery: dict) -> dict:
    sums = totals()
    errors = {dimension: value - EVENTS for dimension, value in sorted(sums.items())}
    result = {"label": label, "events": EVENTS, "delivery": delivery, "totals": sums, "error": errors,
              "worst_error": min(errors.values(), key=lambda e: -abs(e)),
              "dimensions_wrong": sum(1 for e in errors.values() if e)}
    print(label, delivery, "error per dimension:", errors)
    return result


def before() -> dict:
    harness.fresh_tables()
    old = harness.previous("backend/services/analytics/process_event.py", "process_event",
                           {"ANALYTICS_TABLE_NAME": config.analytics_table()})
    rng = random.Random(23)
    table = old.analytics_table

    def flaky(call):
        def wrapped(*args, **kwargs):
            if rng.random() < FAULT_PER_CALL:
                raise RuntimeError("injected fault")
            return call(*args, **kwargs)
        return wrapped

    table.put_item, table.update_item = flaky(table.put_item), flaky(table.update_item)
    return report("before", run_queue(old.handler, partial_failures=False))


def after() -> dict:
    harness.fresh_tables()
    rng = random.Random(23)
    real = db.transact

    def flaky(operations, attempts=8):
        # One transaction replaces about nine calls; give it the same chance of trouble, half of
        # it before the write and half after the write but before the acknowledgement.
        chance = 1 - (1 - FAULT_PER_CALL) ** len(operations)
        roll = rng.random()
        if roll < chance / 2:
            raise RuntimeError("injected fault before the write")
        real(operations, attempts)
        if roll < chance:
            raise RuntimeError("injected fault after the write")

    process_event.db.transact = flaky
    try:
        return report("after", run_queue(process_event.handler, partial_failures=True))
    finally:
        process_event.db.transact = real


if __name__ == "__main__":
    import contextlib
    import io
    results = {"redelivery": REDELIVERY, "fault_per_call": FAULT_PER_CALL}
    for name, run in (("before", before), ("after", after)):
        with contextlib.redirect_stdout(io.StringIO()) as noise, contextlib.redirect_stderr(io.StringIO()):
            outcome = run()
        print(noise.getvalue().strip().splitlines()[-1])
        results[name] = outcome
    harness.save("analytics_faults", results)
