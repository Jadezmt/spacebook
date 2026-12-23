"""Check-in, no-show release and completion: driven by per-booking timers, safe against races."""
from concurrent.futures import ThreadPoolExecutor

from common import clock
from lifecycle import deadline
from tests.support import DAY, instant


def test_a_booking_that_is_checked_into_completes_at_its_end_time(api, stack, time):
    booking = api.booked("alice", "09:00", "10:00")
    time.set(f"{DAY}T08:55:00")
    status, body = api.check_in(booking["bookingId"])
    assert (status, body["booking"]["status"]) == (200, "checked_in")

    time.set(f"{DAY}T09:59:00")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "checked_in"

    time.set(f"{DAY}T10:00:00")
    stack.settle()
    done = api.booking(booking["bookingId"])
    assert done["status"] == "completed"
    assert [h["status"] for h in done["statusHistory"]] == ["confirmed", "checked_in", "completed"]


def test_a_booking_nobody_checks_into_is_released_five_minutes_after_the_start(api, stack, time):
    booking = api.booked("alice", "09:00", "10:00")
    time.set(f"{DAY}T09:04:59")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "confirmed"

    time.set(f"{DAY}T09:05:00")
    stack.settle()
    released = api.booking(booking["bookingId"])
    assert released["status"] == "released"
    assert released["statusHistory"][-1]["reason"] == "no_show"
    assert api.availability()["booked"] == []
    assert api.book("bob", "09:30", "10:00")[0] == 201, "the rest of the released time can be booked"


def test_check_in_is_only_possible_inside_its_window(api, stack, time):
    booking = api.booked("alice", "09:00", "10:00")
    # Let the timer be armed before the clock moves: a consumer that first sees the booking
    # after its deadline applies the deadline itself, which is right, and not what is tested here.
    stack.settle()
    time.set(f"{DAY}T08:49:00")
    assert api.check_in(booking["bookingId"])[0] == 400
    time.set(f"{DAY}T09:05:01")
    status, body = api.check_in(booking["bookingId"])
    assert (status, body["code"]) == (410, "EXPIRED")
    time.set(f"{DAY}T09:05:00")
    assert api.check_in(booking["bookingId"])[0] == 200
    assert api.check_in(booking["bookingId"])[0] == 409


def test_a_booking_made_after_the_slot_started_gets_five_minutes_from_then(api, stack, time):
    time.set(f"{DAY}T09:12:00")
    booking = api.booked("alice", "09:00", "10:00")
    assert booking["checkInDeadline"] == instant("09:17")
    time.set(f"{DAY}T09:16:00")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "confirmed"
    time.set(f"{DAY}T09:17:00")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "released"


def test_timers_are_armed_from_the_table_and_removed_when_no_longer_needed(api, stack, time):
    booking = api.booked("alice", "09:00", "10:00")
    stack.settle()
    assert set(stack.scheduler.schedules) == {f"noshow-{booking['bookingId']}"}
    when, payload = stack.scheduler.schedules[f"noshow-{booking['bookingId']}"]
    assert clock.iso(when) == instant("09:05")
    assert payload == {"kind": "noshow", "bookingId": booking["bookingId"]}

    api.cancel(booking["bookingId"])
    stack.settle()
    assert stack.scheduler.schedules == {}


def test_a_timer_that_fires_late_or_twice_or_for_a_changed_booking_does_nothing(quiet, time):
    api = quiet
    kept = api.booked("alice", "09:00", "10:00")
    gone = api.booked("bob", "11:00", "12:00")
    time.set(f"{DAY}T09:00:00")
    api.check_in(kept["bookingId"])
    api.cancel(gone["bookingId"])
    time.set(f"{DAY}T11:30:00")
    for _ in range(2):
        assert deadline.handler({"kind": "noshow", "bookingId": kept["bookingId"]}, None)["applied"] is False
        assert deadline.handler({"kind": "noshow", "bookingId": gone["bookingId"]}, None)["applied"] is False
        assert deadline.handler({"kind": "noshow", "bookingId": "no-such-booking"}, None)["applied"] is False
    assert api.booking(kept["bookingId"])["status"] == "checked_in"
    assert api.booking(gone["bookingId"])["status"] == "cancelled"

    assert deadline.handler({"kind": "complete", "bookingId": kept["bookingId"]}, None)["applied"] is True
    assert deadline.handler({"kind": "complete", "bookingId": kept["bookingId"]}, None)["applied"] is False


def test_a_timer_that_fires_early_does_nothing(api, time):
    booking = api.booked("alice", "09:00", "10:00")
    time.set(f"{DAY}T09:03:00")
    assert deadline.handler({"kind": "noshow", "bookingId": booking["bookingId"]}, None)["applied"] is False
    assert api.booking(booking["bookingId"])["status"] == "confirmed"


def test_check_in_and_release_at_the_same_instant_never_both_take_effect(quiet, time):
    """The old code released a booking with an unconditional write, so a user who had just checked in could lose the room."""
    api = quiet
    outcomes = {"checked_in": 0, "released": 0}
    for round_number in range(25):
        hour = 9 + round_number % 10
        space = f"room-{round_number}"
        api.add_space(space, space)
        time.set(f"{DAY}T08:00:00")
        booking = api.booked(f"user-{round_number}", f"{hour:02d}:00", f"{hour:02d}:30", space=space)
        time.set(f"{DAY}T{hour:02d}:05:00")  # the deadline itself: both actions are allowed
        with ThreadPoolExecutor(2) as pool:
            check = pool.submit(api.check_in, booking["bookingId"])
            release = pool.submit(deadline.handler, {"kind": "noshow", "bookingId": booking["bookingId"]}, None)
            checked_in = check.result()[0] == 200
            released = release.result()["applied"]
        assert checked_in != released, "exactly one of the two must win"
        final = api.booking(booking["bookingId"])
        assert final["status"] == ("checked_in" if checked_in else "released")
        holders = [s for s in api.all_slots() if s.get("bookingId") == booking["bookingId"]]
        assert bool(holders) == checked_in, "the slot is held exactly when the booking is"
        outcomes[final["status"]] += 1
    print(outcomes)


def test_cancel_and_check_in_at_the_same_instant_never_both_take_effect(quiet, time):
    api = quiet
    winners = set()
    for round_number in range(25):
        space = f"room-{round_number}"
        api.add_space(space, space)
        time.set(f"{DAY}T08:00:00")
        # A different person each round: whoever wins by checking in still holds 09:00, and
        # could not book it again in the next room.
        booking = api.booked(f"user-{round_number}", "09:00", "09:30", space=space)
        time.set(f"{DAY}T09:00:00")
        with ThreadPoolExecutor(2) as pool:
            check = pool.submit(api.check_in, booking["bookingId"])
            cancel = pool.submit(api.cancel, booking["bookingId"])
            statuses = sorted([check.result()[0], cancel.result()[0]])
        assert statuses == [200, 409]
        winners.add(api.booking(booking["bookingId"])["status"])
    print(winners)


def test_simultaneous_cancels_succeed_once(quiet):
    api = quiet
    booking = api.booked("alice", "09:00", "09:30")
    with ThreadPoolExecutor(10) as pool:
        statuses = sorted(pool.map(lambda _: api.cancel(booking["bookingId"])[0], range(10)))
    assert statuses == [200] + [409] * 9
    history = api.booking(booking["bookingId"])["statusHistory"]
    assert [h["status"] for h in history] == ["confirmed", "cancelled"]
