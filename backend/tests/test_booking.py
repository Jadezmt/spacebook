"""Booking a slot: exclusivity under concurrency, atomic multi-slot bookings, safe retries."""
from concurrent.futures import ThreadPoolExecutor

from tests.support import DAY


def test_a_booking_takes_its_slots(api):
    status, booking = api.book("alice", "09:00", "10:00")
    assert status == 201
    assert booking["status"] == "confirmed"
    assert booking["spaceName"] == "Study Room A", "the name comes from the Spaces table, not the request"
    assert api.availability()["booked"] == ["09:00", "09:30"]


def test_the_second_booking_of_a_slot_is_refused(api):
    api.booked("alice", "09:00", "09:30")
    status, body = api.book("bob", "09:00", "09:30")
    assert (status, body["code"]) == (409, "SLOT_TAKEN")


def test_overlapping_ranges_conflict_and_adjacent_ones_do_not(api):
    api.booked("alice", "10:00", "11:00")
    assert api.book("bob", "09:30", "10:30")[0] == 409
    assert api.book("bob", "10:30", "11:30")[0] == 409
    assert api.book("bob", "09:00", "10:00")[0] == 201
    assert api.book("carol", "11:00", "11:30")[0] == 201


def test_a_refused_multi_slot_booking_leaves_nothing_behind(api):
    api.booked("alice", "10:00", "10:30")
    assert api.book("bob", "09:00", "11:00")[0] == 409
    assert api.availability()["booked"] == ["10:00"]
    assert api.bookings_of("bob") == []


def test_of_fifty_simultaneous_requests_for_one_slot_exactly_one_wins(api):
    with ThreadPoolExecutor(50) as pool:
        replies = list(pool.map(lambda n: api.book(f"user-{n}", "09:00", "09:30"), range(50)))
    statuses = sorted(status for status, _ in replies)
    assert statuses == [201] + [409] * 49
    holders = [b for b in api.all_bookings() if b["status"] == "confirmed"]
    assert len(holders) == 1
    assert [s["bookingId"] for s in api.all_slots()] == [holders[0]["bookingId"]]


def test_overlapping_simultaneous_requests_never_share_a_slot(api):
    # Ranges of one to four slots at random offsets, all at once.
    import random
    rng = random.Random(7)
    wanted = []
    for n in range(60):
        first = rng.randrange(0, 16)
        length = rng.randrange(1, 5)
        start = f"{9 + first // 2:02d}:{'30' if first % 2 else '00'}"
        last = first + length
        end = f"{9 + last // 2:02d}:{'30' if last % 2 else '00'}"
        wanted.append((f"user-{n}", start, end))
    with ThreadPoolExecutor(30) as pool:
        replies = list(pool.map(lambda w: api.book(*w), wanted))
    assert {status for status, _ in replies} <= {201, 409}
    confirmed = [body for status, body in replies if status == 201]
    covered = []
    for booking in confirmed:
        covered += [(booking["bookingId"], key) for key in _keys(booking)]
    assert len({key for _, key in covered}) == len(covered), "two bookings cover the same slot"
    assert sorted((s["bookingId"], s["slotStart"]) for s in api.all_slots()) == sorted(covered)


def _keys(booking):
    from common import slots
    return slots.keys_for(booking)


def test_a_retried_request_with_the_same_key_returns_the_first_booking(api):
    first_status, first = api.book("alice", "09:00", "09:30", key="k-1")
    again_status, again = api.book("alice", "09:00", "09:30", key="k-1")
    assert (first_status, again_status) == (201, 200)
    assert again["bookingId"] == first["bookingId"]
    assert len(api.bookings_of("alice")) == 1


def test_twenty_simultaneous_retries_make_one_booking(api):
    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(lambda _: api.book("alice", "09:00", "10:00", key="k-2"), range(20)))
    assert sorted(status for status, _ in replies) == [200] * 19 + [201]
    assert len({body["bookingId"] for _, body in replies}) == 1
    assert len(api.bookings_of("alice")) == 1


def test_a_key_reused_for_a_different_booking_is_rejected(api):
    api.book("alice", "09:00", "09:30", key="k-3")
    status, body = api.book("alice", "13:00", "13:30", key="k-3")
    assert (status, body["code"]) == (409, "CONFLICT")


def test_the_same_key_from_two_users_makes_two_bookings(api):
    assert api.book("alice", "09:00", "09:30", key="same")[0] == 201
    assert api.book("bob", "10:00", "10:30", key="same")[0] == 201


def test_invalid_requests_are_refused(api, time):
    assert api.book("alice", "09:10", "09:40")[0] == 400       # off the grid
    assert api.book("alice", "10:00", "09:00")[0] == 400       # ends before it starts
    assert api.book("alice", "09:00", "14:00")[0] == 400       # longer than four hours
    assert api.book("alice", "09:00", "09:30", space="nowhere")[0] == 404
    time.set(f"{DAY}T12:00:00")
    assert api.book("alice", "09:00", "09:30")[0] == 400       # already over


def test_cancelling_frees_the_slot_for_someone_else(api, stack):
    booking = api.booked("alice", "09:00", "09:30")
    status, body = api.cancel(booking["bookingId"])
    assert (status, body["booking"]["status"]) == (200, "cancelled")
    stack.settle()
    assert api.availability()["booked"] == []
    assert api.book("bob", "09:00", "09:30")[0] == 201


def test_cancelling_twice_is_refused_the_second_time(api):
    booking = api.booked("alice", "09:00", "09:30")
    assert api.cancel(booking["bookingId"])[0] == 200
    status, body = api.cancel(booking["bookingId"])
    assert (status, body["code"]) == (409, "WRONG_STATE")
