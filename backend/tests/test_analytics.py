"""The analytics pipeline counts every committed change once: no more (duplicates), no fewer (failures)."""
import uuid

import pytest

from analytics import process_event
from common import aws
from local import runtime
from tests import invariants
from tests.support import DAY, Api


def test_the_counters_follow_what_happened(api, stack, time):
    kept = api.booked("alice", "09:00", "10:00")
    dropped = api.booked("bob", "10:00", "10:30")
    api.booked("carol", "11:00", "11:30")
    api.cancel(dropped["bookingId"])
    time.set(f"{DAY}T09:00:00")
    api.check_in(kept["bookingId"])
    time.set(f"{DAY}T12:00:00")   # alice's session is over; carol never came
    stack.settle()

    assert api.summary() == {
        "totalBookings": 3, "totalCancellations": 1, "totalCheckIns": 1,
        "totalCompleted": 1, "totalReleased": 1,
    }
    room = api.metric("SPACE", "room-a")
    assert (room["spaceName"], room["spaceType"], int(room["totalBookings"])) == ("Study Room A", "Study Room", 3)
    assert int(api.metric("USER", "alice")["totalCheckIns"]) == 1
    assert int(api.metric("TIMESLOT", "09:00")["totalBookings"]) == 1
    assert int(api.metric("DATE", DAY)["totalCancellations"]) == 1
    assert int(api.metric("DAYOFWEEK", "0")["totalBookings"]) == 3     # a Monday
    assert int(api.metric("HEATMAP", "0#11")["totalBookings"]) == 1
    assert int(api.metric("SPACEDATE", f"room-a#{DAY}")["totalBookings"]) == 3
    invariants.check(api, stack)


def test_waitlist_outcomes_are_counted(api, stack, time):
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    api.join("carol", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()
    time.advance(minutes=10)      # bob lets it lapse
    stack.settle()
    (offer,) = [b for b in api.bookings_of("carol") if b["status"] == "offered"]
    api.confirm(offer["bookingId"])
    stack.settle()
    assert api.summary() == {
        "totalBookings": 2, "totalCancellations": 1,
        "totalOffers": 2, "totalOffersExpired": 1, "totalOffersAccepted": 1,
    }
    invariants.check(api, stack)


@pytest.fixture
def duplicating(time):
    """A stack whose queue delivers every message, on average, twice."""
    tables = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")
    running = runtime.LocalStack(duplicate_rate=0.5, seed=3).start()
    yield Api(running, time), running
    running.stop()
    aws.reset()
    runtime.drop_tables(tables)


def test_events_delivered_more_than_once_are_counted_once(duplicating, time):
    api, stack = duplicating
    made = [api.booked(f"user-{n}", f"{9 + n // 2:02d}:{'30' if n % 2 else '00'}",
                       f"{9 + (n + 1) // 2:02d}:{'30' if (n + 1) % 2 else '00'}") for n in range(12)]
    for booking in made[:5]:
        api.cancel(booking["bookingId"])
    stack.settle()
    assert stack.queue.delivered > stack.queue.published, "the queue really did redeliver"
    assert api.summary() == {"totalBookings": 12, "totalCancellations": 5}
    assert int(api.metric("SPACE", "room-a")["totalBookings"]) == 12
    invariants.check(api, stack)


def test_a_consumer_that_dies_after_writing_does_not_count_twice(api, stack, monkeypatch):
    """The classic at-least-once case: the work was done, the acknowledgement was not."""
    real = process_event.process
    crashed = []

    def process_then_crash_once(message):
        outcome = real(message)
        if message["eventId"] not in crashed:
            crashed.append(message["eventId"])
            raise RuntimeError("consumer died before acknowledging")
        return outcome

    monkeypatch.setattr(process_event, "process", process_then_crash_once)
    booking = api.booked("alice", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()
    assert len(crashed) == 2
    assert api.summary() == {"totalBookings": 1, "totalCancellations": 1}


def test_a_consumer_that_fails_before_writing_counts_on_the_retry(api, stack, monkeypatch):
    real = process_event.db.transact
    failures = {"left": 3}

    def flaky(operations, attempts=8):
        if failures["left"] and any(o.get("Put", {}).get("Item", {}).get("metricType") == "PROCESSED" for o in operations):
            failures["left"] -= 1
            raise RuntimeError("the database was unreachable")
        return real(operations, attempts)

    monkeypatch.setattr(process_event.db, "transact", flaky)
    api.booked("alice", "09:00", "09:30")
    stack.settle()
    assert failures["left"] == 0
    assert api.summary() == {"totalBookings": 1}
    assert int(api.metric("USER", "alice")["totalBookings"]) == 1


def test_an_event_is_not_lost_when_publishing_fails(api, stack):
    """The old handlers published after writing and ignored a failure, so the count went missing."""
    stack.queue.fail_publish = 4
    booking = api.booked("alice", "09:00", "09:30")
    stack.settle()
    assert stack.queue.fail_publish == 0
    assert api.summary() == {"totalBookings": 1}
    assert f"noshow-{booking['bookingId']}" in stack.scheduler.schedules, "the timer is armed after the retry too"


def test_one_bad_message_does_not_fail_its_batch(api):
    good = {"eventId": "b1#booking_created", "eventType": "booking_created", "bookingId": "b1",
            "spaceId": "room-a", "spaceName": "A", "spaceType": "Study Room",
            "startTime": f"{DAY}T09:00:00", "userId": "alice"}
    import json
    records = [
        {"messageId": "m1", "body": json.dumps({"Message": json.dumps(good)})},
        {"messageId": "m2", "body": "not json"},
        {"messageId": "m3", "body": json.dumps({"Message": json.dumps({"eventType": "something_else"})})},
    ]
    reply = process_event.handler({"Records": records}, None)
    assert reply == {"batchItemFailures": [{"itemIdentifier": "m2"}]}
    assert api.summary() == {"totalBookings": 1}


def test_review_events_keep_working(api):
    import json
    event = {"eventType": "review_created", "bookingId": "b1", "spaceId": "room-a", "spaceName": "A",
             "userId": "alice", "rating": 4}
    record = {"messageId": "m1", "body": json.dumps({"Message": json.dumps(event)})}
    for _ in range(2):  # delivered twice
        assert process_event.handler({"Records": [record]}, None) == {"batchItemFailures": []}
    room = api.metric("SPACE", "room-a")
    assert (int(room["totalReviews"]), int(room["totalRatingSum"])) == (1, 4)
