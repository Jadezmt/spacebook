"""What one person may hold: hours per day, bookings at a time, rooms at one time, waitlists per day."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from common import config
from tests.support import DAY


def day_after(days: int) -> str:
    return (date.fromisoformat(DAY) + timedelta(days=days)).isoformat()


def refusal(answer) -> str:
    status, body = answer
    assert status == 409 and body["code"] == "LIMIT_REACHED", answer
    return body["reason"]


@pytest.fixture
def rooms(quiet):
    for letter in "bcdefghijklm":
        quiet.add_space(f"room-{letter}", f"Room {letter.upper()}")
    return quiet


def test_a_day_is_capped_at_four_hours(rooms):
    api = rooms
    api.booked("alice", "09:00", "11:00")
    api.booked("alice", "13:00", "15:00", space="room-b")
    assert refusal(api.book("alice", "16:00", "16:30", space="room-c")) == "DAILY_LIMIT"
    assert api.book("bob", "16:00", "16:30", space="room-c")[0] == 201, "someone else is not affected"
    assert api.limits("alice")["slotsUsed"] == 8
    # ... and the refused request left nothing behind.
    assert api.availability("room-c")["booked"] == ["16:00"]
    assert len(api.bookings_of("alice")) == 2


def test_nobody_holds_two_rooms_at_the_same_time(rooms):
    api = rooms
    api.booked("alice", "09:00", "10:00")
    assert refusal(api.book("alice", "09:30", "10:30", space="room-b")) == "OVERLAP"
    assert api.book("alice", "10:00", "10:30", space="room-b")[0] == 201, "straight after is fine"
    assert api.availability("room-b")["booked"] == ["10:00"]


def test_at_most_three_unfinished_bookings_at_a_time(rooms, time):
    api = rooms
    first = api.booked("alice", "09:00", "09:30")
    api.booked("alice", "09:00", "09:30", day=day_after(1))
    api.booked("alice", "09:00", "09:30", day=day_after(2))
    assert refusal(api.book("alice", "09:00", "09:30", day=day_after(3))) == "ACTIVE_LIMIT"
    assert api.limits("alice")["activeBookings"] == 3

    assert api.cancel(first["bookingId"])[0] == 200
    assert api.book("alice", "09:00", "09:30", day=day_after(3))[0] == 201


def test_a_finished_booking_no_longer_counts_as_one_being_held(api, stack, time):
    booking = api.booked("alice", "09:00", "09:30")
    time.set(f"{DAY}T09:00:00")
    assert api.check_in(booking["bookingId"])[0] == 200
    assert api.limits("alice")["activeBookings"] == 1
    time.set(f"{DAY}T09:30:00")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "completed"
    use = api.limits("alice")
    assert (use["activeBookings"], use["held"], use["slotsUsed"]) == (0, [], 1)


def test_cancelling_ahead_of_time_gives_the_hours_back_and_cancelling_late_does_not(rooms, time):
    api = rooms
    morning = api.booked("alice", "09:00", "11:00")
    afternoon = api.booked("alice", "13:00", "15:00", space="room-b")
    assert api.cancel(afternoon["bookingId"])[0] == 200
    assert api.limits("alice")["slotsUsed"] == 4
    assert api.book("alice", "15:00", "17:00", space="room-c")[0] == 201

    time.set(f"{DAY}T09:02:00")                      # the morning booking has started
    assert api.cancel(morning["bookingId"])[0] == 200
    use = api.limits("alice")
    assert use["slotsUsed"] == 8, "a booking cancelled after it started stays counted"
    assert use["held"] == ["15:00", "15:30", "16:00", "16:30"]
    assert refusal(api.book("alice", "11:00", "11:30", space="room-d")) == "DAILY_LIMIT"


def test_a_no_show_frees_the_room_but_not_the_allowance(api, stack, time):
    booking = api.booked("alice", "09:00", "11:00")
    time.set(f"{DAY}T09:06:00")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "released"
    use = api.limits("alice")
    assert (use["slotsUsed"], use["held"], use["activeBookings"]) == (4, [], 0)
    assert api.book("bob", "09:30", "10:00")[0] == 201, "the room itself is bookable again"


def test_requests_sent_all_at_once_can_not_add_up_to_more_than_the_limit(rooms, monkeypatch):
    api = rooms
    spaces = ["room-a"] + [f"room-{letter}" for letter in "bcdefghijklm"]

    def book_all(user, times, day=DAY):
        with ThreadPoolExecutor(len(spaces)) as pool:
            return list(pool.map(lambda pair: api.book(user, *pair[1], space=pair[0], day=day), zip(spaces, times)))

    # Twelve different rooms at twelve different times: three go through.
    half_hours = [(f"{9 + n // 2:02d}:{'30' if n % 2 else '00'}", f"{9 + (n + 1) // 2:02d}:{'00' if n % 2 else '30'}")
                  for n in range(12)]
    answers = book_all("alice", half_hours)
    assert sorted(status for status, _ in answers) == [201] * 3 + [409] * 9
    assert {body.get("reason") for status, body in answers if status == 409} == {"ACTIVE_LIMIT"}
    assert len(api.all_slots()) == 3

    # Twelve rooms at the same time: one.
    answers = book_all("bob", [("15:00", "16:00")] * 12)
    assert sorted(status for status, _ in answers) == [201] + [409] * 11
    assert {body.get("reason") for status, body in answers if status == 409} == {"OVERLAP"}

    # Twelve one-hour bookings in a row, with the count of bookings out of the way: four hours.
    monkeypatch.setattr(config, "MAX_ACTIVE_BOOKINGS", 100)
    hours = [(f"{8 + n:02d}:00", f"{9 + n:02d}:00") for n in range(12)]
    answers = book_all("carol", hours, day=day_after(1))      # a day on which every room is free
    assert sorted(status for status, _ in answers) == [201] * 4 + [409] * 8
    assert {body.get("reason") for status, body in answers if status == 409} == {"DAILY_LIMIT"}
    assert api.limits("carol", day_after(1))["slotsUsed"] == 8


def test_a_repeated_request_is_counted_once(quiet):
    api = quiet
    first = api.book("alice", "09:00", "10:00", key="tap-1")
    again = api.book("alice", "09:00", "10:00", key="tap-1")
    assert (first[0], again[0]) == (201, 200) and again[1]["bookingId"] == first[1]["bookingId"]
    use = api.limits("alice")
    assert (use["slotsUsed"], use["activeBookings"]) == (2, 1)


def test_admins_are_not_limited(rooms):
    api = rooms
    for index, space in enumerate(["room-a", "room-b", "room-c", "room-d", "room-e"]):
        assert api.book("admin", "09:00", "13:00", space=space)[0] == 201, index
    assert api.limits("admin")["limited"] is False
    assert api.all_limits() == []


def test_bookings_open_two_weeks_ahead(quiet):
    api = quiet
    assert api.book("alice", "09:00", "09:30", day=day_after(config.BOOKING_HORIZON_DAYS))[0] == 201
    status, body = api.book("alice", "09:00", "09:30", day=day_after(config.BOOKING_HORIZON_DAYS + 1))
    assert status == 400 and "14 days" in body["error"]


def test_at_most_three_waitlists_for_one_day(rooms):
    api = rooms
    for space in ("room-a", "room-b", "room-c", "room-d"):
        api.booked(f"holder-{space}", "09:00", "09:30", space=space)
    entries = [api.join("alice", "09:00", "09:30", space=space) for space in ("room-a", "room-b", "room-c")]
    assert [status for status, _ in entries] == [201, 201, 201]
    assert refusal(api.join("alice", "09:00", "09:30", space="room-d")) == "WAITLIST_LIMIT"
    assert len(api.waiting("alice")) == 3

    assert api.leave("alice", entries[0][1]["entry"]["waitlistId"])[0] == 200
    assert api.join("alice", "09:00", "09:30", space="room-d")[0] == 201
    assert api.limits("alice")["waiting"] == 3


def test_an_offer_counts_only_once_it_is_accepted_and_stays_open_if_it_does_not_fit(api, stack, time):
    for letter in "bc":
        api.add_space(f"room-{letter}", f"Room {letter.upper()}")
    theirs = api.booked("bob", "16:00", "16:30")
    api.booked("alice", "09:00", "11:00", space="room-b")
    afternoon = api.booked("alice", "13:00", "15:00", space="room-c")
    assert api.join("alice", "16:00", "16:30")[0] == 201

    api.cancel(theirs["bookingId"])
    stack.settle()
    (offer,) = [b for b in api.bookings_of("alice") if b["status"] == "offered"]
    assert api.limits("alice")["slotsUsed"] == 8, "the offer itself costs nothing"

    assert refusal(api.confirm(offer["bookingId"])) == "DAILY_LIMIT"
    assert api.booking(offer["bookingId"])["status"] == "offered", "the offer is still there"

    api.cancel(afternoon["bookingId"])               # make room, then accept
    status, body = api.confirm(offer["bookingId"])
    assert (status, body["booking"]["status"]) == (200, "confirmed")
    use = api.limits("alice")
    assert (use["slotsUsed"], use["waiting"], use["activeBookings"]) == (5, 0, 2)
    assert "16:00" in use["held"]
