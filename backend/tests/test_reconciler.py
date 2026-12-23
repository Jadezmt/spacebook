"""
The reconciler: deadlines are applied even when their timer never existed.

Found on AWS: bookings written in the first minute after a deployment were never delivered to
the stream consumer, so no timer was armed and they stayed `confirmed` for good. These tests
use the `quiet` fixture, where nothing reads the streams, which is exactly that situation.
"""
from common import bookings, clock
from lifecycle import sweep
from tests.support import DAY, instant


def test_a_no_show_is_released_without_a_timer(quiet, time):
    api = quiet
    booking = api.booked("alice", "09:00", "10:00")
    assert api.stack.scheduler.schedules == {}, "no timer was armed"

    time.set(f"{DAY}T09:05:30")
    assert sweep.handler({}, None) == {"overdue": 0, "applied": 0}, "the timer gets a minute's head start"
    time.set(f"{DAY}T09:06:01")
    assert sweep.handler({}, None) == {"overdue": 1, "applied": 1}
    assert api.booking(booking["bookingId"])["status"] == "released"
    assert sweep.handler({}, None) == {"overdue": 0, "applied": 0}, "a finished booking leaves the index"


def test_a_session_is_completed_and_an_offer_expired_without_timers(quiet, time):
    api = quiet
    session = api.booked("alice", "09:00", "09:30")
    held = api.booked("bob", "11:00", "11:30")
    api.join("carol", "11:00", "11:30")
    api.cancel(held["bookingId"])
    from common import waitlist
    (offer,) = waitlist.promote("room-a", DAY, freed=[f"{DAY}T11:00"])

    time.set(f"{DAY}T09:00:00")
    api.check_in(session["bookingId"])
    time.set(f"{DAY}T09:31:01")
    assert sweep.handler({}, None) == {"overdue": 2, "applied": 2}
    assert api.booking(session["bookingId"])["status"] == "completed"
    assert api.booking(offer["bookingId"])["status"] == "offer_expired"


def test_bookings_that_are_not_due_or_already_handled_are_left_alone(quiet, time):
    api = quiet
    later = api.booked("alice", "15:00", "15:30")
    cancelled = api.booked("bob", "09:00", "09:30")
    api.cancel(cancelled["bookingId"])
    time.set(f"{DAY}T12:00:00")
    assert sweep.handler({}, None) == {"overdue": 0, "applied": 0}
    assert api.booking(later["bookingId"])["status"] == "confirmed"


def test_yesterdays_missed_deadlines_are_found_after_midnight(quiet, time):
    api = quiet
    booking = api.booked("alice", "18:30", "19:00")
    time.set("2026-04-21T00:10:00")
    assert sweep.handler({}, None) == {"overdue": 1, "applied": 1}
    assert api.booking(booking["bookingId"])["status"] == "released"


def test_the_index_only_holds_bookings_waiting_for_a_deadline(quiet, time):
    api = quiet
    waiting = api.booked("alice", "09:00", "09:30")
    done = api.booked("bob", "10:00", "10:30")
    api.cancel(done["bookingId"])
    assert api.booking(waiting["bookingId"])["deadlineAt"] == instant("09:05")
    assert "deadlineAt" not in api.booking(done["bookingId"])

    time.set(f"{DAY}T09:00:00")
    api.check_in(waiting["bookingId"])
    assert api.booking(waiting["bookingId"])["deadlineAt"] == instant("09:30"), "now waiting for the session to end"
    time.set(f"{DAY}T23:00:00")
    assert bookings.overdue(clock.now()) == [waiting["bookingId"]]
