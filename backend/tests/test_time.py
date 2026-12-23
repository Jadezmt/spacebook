"""
Instants and appointments (common/clock.py, common/slots.py), and the two nights a year the
venue's clock jumps. The venue is in America/Los_Angeles: on 2026-03-08 the hour from 02:00 does
not exist, and on 2026-11-01 the hour from 01:00 happens twice.
"""
import pytest

from common import clock, config, slots
from tests.support import DAY, at, instant

SPRING, AUTUMN = "2026-03-08", "2026-11-01"


def offers_of(api, user):
    return [b for b in api.bookings_of(user) if b["status"] == "offered"]


# ───────────────────────── the two representations ─────────────────────────

def test_a_booking_stores_wall_clock_appointments_and_utc_instants(api):
    booking = api.booked("alice", "09:00", "10:00")
    assert (booking["startTime"], booking["endTime"]) == (at("09:00"), at("10:00"))
    assert (booking["startAt"], booking["endAt"]) == ("2026-04-20T16:00:00Z", "2026-04-20T17:00:00Z")
    assert booking["createdAt"] == "2026-04-20T15:00:00Z", "the test clock starts at 08:00 at the venue"
    assert booking["checkInDeadline"] == "2026-04-20T16:05:00Z"
    assert booking["deadlineAt"] == booking["checkInDeadline"] and booking["deadlineDay"] == "2026-04-20"


def test_the_deadline_index_holds_instants_for_every_status(api, time, stack):
    booking = api.booked("alice", "09:00", "09:30")
    time.set(at("09:00"))
    api.check_in(booking["bookingId"])
    assert api.booking(booking["bookingId"])["deadlineAt"] == "2026-04-20T16:30:00Z", "the end of the session, as an instant"


def test_the_venue_zone_is_a_setting_not_the_machines_zone(monkeypatch):
    monkeypatch.setattr(config, "VENUE_TIMEZONE", "Asia/Tokyo")
    assert clock.iso(slots.parse("2026-04-20T09:00:00")) == "2026-04-20T00:00:00Z"
    assert slots.stored(clock.parse("2026-04-20T00:00:00Z")) == "2026-04-20T09:00:00"
    monkeypatch.setattr(config, "VENUE_TIMEZONE", "UTC")
    assert clock.iso(slots.parse("2026-04-20T09:00:00")) == "2026-04-20T09:00:00Z"


def test_an_instant_written_before_utc_is_read_as_venue_time():
    assert clock.parse("2026-04-20T09:05:00") == clock.parse("2026-04-20T16:05:00Z")
    assert clock.parse("2026-04-20T16:05:00+00:00") == clock.parse("2026-04-20T16:05:00Z")


def test_a_day_is_the_venues_day(api, time):
    """23:00 at the venue is already tomorrow in UTC; it still counts against today's allowance."""
    booking = api.booked("alice", "23:00", "23:30")
    assert booking["startAt"] == "2026-04-21T06:00:00Z"
    assert api.limits("alice")["held"] == ["23:00"]
    assert api.limits("alice", day="2026-04-21")["held"] == []
    time.set(at("23:10"))
    assert api.limits("alice", day=None)["date"] == DAY, "asked without a date, today is the venue's today"


# ───────────────────────── when the clocks change ─────────────────────────

@pytest.mark.parametrize("day, start, end, why", [
    (SPRING, "02:00", "02:30", "that half hour does not exist"),
    (SPRING, "01:30", "02:30", "it would end at a time that does not exist"),
    (AUTUMN, "01:00", "01:30", "that half hour happens twice"),
    (AUTUMN, "01:30", "02:00", "it starts in the repeated hour"),
    (AUTUMN, "00:30", "02:30", "it runs across the repeated hour"),
])
def test_a_booking_may_not_touch_the_hour_the_clock_skips_or_repeats(day, start, end, why):
    with pytest.raises(slots.InvalidRange, match="clocks change"):
        slots.validate_range(at(start, day), at(end, day))


def test_a_booking_across_the_skipped_hour_has_only_the_half_hours_that_exist():
    start, end = slots.validate_range(at("01:00", SPRING), at("03:30", SPRING))
    assert slots.keys_between(start, end) == [f"{SPRING}T01:00", f"{SPRING}T01:30", f"{SPRING}T03:00"]
    assert (end - start).total_seconds() == 90 * 60, "an hour and a half of real time"


def test_the_api_refuses_a_slot_in_the_repeated_hour_and_takes_the_one_after(api, time):
    time.set(at("20:00", "2026-10-31"))
    assert api.book("alice", "01:00", "01:30", day=AUTUMN)[0] == 400
    status, booking = api.book("alice", "02:00", "02:30", day=AUTUMN)
    assert status == 201
    assert booking["startAt"] == "2026-11-01T10:00:00Z", "02:00 after the change is UTC-8"


def test_an_offer_expires_on_time_while_the_wall_clock_runs_backwards(api, stack, time):
    """
    An offer made at 01:50, ten minutes before the clock goes back to 01:00, is over ten minutes
    later, when the wall clock reads 01:00 again. Compared as wall-clock times it would have
    looked valid for another hour.
    """
    time.set(at("20:00", "2026-10-31"))
    booking = api.booked("alice", "03:00", "03:30", day=AUTUMN)
    api.join("bob", "03:00", "03:30", day=AUTUMN)

    time.set("2026-11-01T08:50:00Z")                      # 01:50 PDT
    assert slots.stored(time.now()) == f"{AUTUMN}T01:50:00"
    api.cancel(booking["bookingId"])
    stack.settle()
    (offer,) = offers_of(api, "bob")
    assert offer["offerExpiresAt"] == "2026-11-01T09:00:00Z"

    time.set("2026-11-01T09:01:00Z")                      # 01:01 PST: earlier on the wall clock, later in time
    assert slots.stored(time.now()) == f"{AUTUMN}T01:01:00"
    stack.settle()
    assert api.booking(offer["bookingId"])["status"] == "offer_expired"
    assert api.confirm(offer["bookingId"])[0] in (409, 410)


def test_a_no_show_is_released_at_the_right_moment_after_the_clock_went_back(api, stack, time):
    time.set(at("20:00", "2026-10-31"))
    booking = api.booked("alice", "02:00", "02:30", day=AUTUMN)      # 10:00Z
    assert booking["checkInDeadline"] == "2026-11-01T10:05:00Z"

    time.set("2026-11-01T09:30:00Z")                      # 01:30 for the second time
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "confirmed"
    time.set("2026-11-01T10:06:00Z")
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "released"


def test_instants_sort_as_strings_across_the_change():
    before, after = clock.parse("2026-11-01T08:59:00Z"), clock.parse("2026-11-01T09:01:00Z")
    assert slots.stored(before) > slots.stored(after), "the wall clock went backwards"
    assert clock.iso(before) < clock.iso(after), "the stored instants did not"
    assert instant("01:30", "2026-10-31") < instant("02:00", AUTUMN)
