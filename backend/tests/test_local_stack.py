"""The local stand-in for streams and queues must not outlive the test that started it."""
import json
import time
import uuid

from analytics import process_event
from common import aws, config
from local import runtime


def counted() -> dict:
    item = aws.ddb().get_item(
        TableName=config.analytics_table(), Key={"metricType": "SUMMARY", "metricKey": "ALL"}, ConsistentRead=True).get("Item", {})
    return {name: int(value) for name, value in item.items() if name.startswith("total")}


def test_a_stopped_stack_has_finished_its_work_and_writes_nothing_into_the_next_tests_tables(monkeypatch):
    # One slow event, as on an overloaded database: slower than the five seconds stop() used to wait.
    real, calls = process_event.process, []

    def slow_once(message):
        calls.append(message)
        if len(calls) == 1:
            time.sleep(6)
        return real(message)

    monkeypatch.setattr(process_event, "process", slow_once)
    first = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")
    stack = runtime.LocalStack(consumers=1).start(streams=False)
    for n in range(5):
        stack.queue.publish(TopicArn="events", Message=json.dumps({
            "eventType": "booking_created", "bookingId": f"earlier-{n}", "spaceId": "room-a", "userId": "u",
            "startTime": "2026-04-20T10:00:00"}))
    time.sleep(0.3)                     # the worker has taken the batch and is inside the slow event
    try:
        stack.stop()
        assert not any(thread.is_alive() for thread in stack.threads), "stop() returned while a worker was running"
        assert counted() == {"totalBookings": 5}, "the batch it was in the middle of was finished, in its own tables"
    finally:
        aws.reset()
        runtime.drop_tables(first)

    second = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")      # what the next test would do
    try:
        time.sleep(1)
        assert counted() == {}, "events of the earlier test were counted in the next test's tables"
    finally:
        aws.reset()
        runtime.drop_tables(second)
