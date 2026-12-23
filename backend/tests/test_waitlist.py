"""The waitlist: first come first served, one offer per freed slot, no queue-jumping."""
from concurrent.futures import ThreadPoolExecutor

from common import waitlist
from tests.support import DAY, instant


def offers_of(api, user):
    return [b for b in api.bookings_of(user) if b["status"] == "offered"]


def test_you_can_only_wait_for_a_time_that_is_taken(api):
    status, body = api.join("bob", "09:00", "09:30")
    assert (status, body["reason"]) == (409, "SLOT_AVAILABLE")
    api.booked("alice", "09:00", "09:30")
    status, body = api.join("bob", "09:00", "09:30")
    assert (status, body["entry"]["status"]) == (201, "waiting")
    assert [e["startTime"] for e in api.waiting("bob")] == [f"{DAY}T09:00:00"]


def test_joining_twice_for_the_same_time_is_refused(api):
    api.booked("alice", "09:00", "09:30")
    assert api.join("bob", "09:00", "09:30")[0] == 201
    status, body = api.join("bob", "09:00", "09:30")
    assert (status, body["reason"]) == (409, "ALREADY_WAITING")
    assert api.join("bob", "09:00", "10:00")[0] == 201, "a different range is a different request"


def test_a_cancelled_slot_is_offered_to_the_first_person_waiting(api, stack):
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    api.join("carol", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()

    (offer,) = offers_of(api, "bob")
    assert offer["source"] == "waitlist"
    assert offer["offerExpiresAt"] == instant("08:10")
    assert offers_of(api, "carol") == []
    assert [e["status"] for e in api.waiting("bob")] == ["offered"]
    assert [e["status"] for e in api.waiting("carol")] == ["waiting"]
    assert api.availability()["booked"] == ["09:00"], "the offer holds the slot"
    assert api.book("dave", "09:00", "09:30")[0] == 409


def test_confirming_an_offer_makes_it_a_normal_booking(api, stack, time):
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()
    (offer,) = offers_of(api, "bob")

    status, body = api.confirm(offer["bookingId"])
    assert (status, body["booking"]["status"]) == (200, "confirmed")
    stack.settle()
    assert api.waiting("bob") == []
    assert f"noshow-{offer['bookingId']}" in stack.scheduler.schedules
    assert api.confirm(offer["bookingId"])[0] == 409

    time.set(f"{DAY}T09:00:00")
    assert api.check_in(offer["bookingId"])[0] == 200


def test_an_offer_nobody_confirms_passes_to_the_next_person(api, stack, time):
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    api.join("carol", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()
    (first,) = offers_of(api, "bob")

    time.advance(minutes=9, seconds=59)
    stack.settle()
    assert api.booking(first["bookingId"])["status"] == "offered"

    time.advance(seconds=1)
    stack.settle()
    assert api.booking(first["bookingId"])["status"] == "offer_expired"
    status, body = api.confirm(first["bookingId"])
    assert status == 409
    (second,) = offers_of(api, "carol")
    assert second["offerExpiresAt"] == instant("08:20")
    assert api.waiting("bob") == []
    assert api.join("bob", "09:00", "09:30")[0] == 201, "after an expired offer you may queue again"


def test_an_offer_can_not_be_confirmed_after_it_expired_even_before_the_timer_fires(quiet, time):
    api = quiet
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    waitlist.promote("room-a", DAY)
    (offer,) = offers_of(api, "bob")
    time.advance(minutes=10)
    status, body = api.confirm(offer["bookingId"])
    assert (status, body["code"]) == (410, "EXPIRED")


def test_declining_an_offer_passes_it_on(api, stack):
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    api.join("carol", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()
    (offer,) = offers_of(api, "bob")
    assert api.cancel(offer["bookingId"])[0] == 200
    stack.settle()
    assert len(offers_of(api, "carol")) == 1


def test_someone_who_left_the_queue_is_skipped(api, stack):
    booking = api.booked("alice", "09:00", "09:30")
    _, joined = api.join("bob", "09:00", "09:30")
    api.join("carol", "09:00", "09:30")
    status, body = api.leave("bob", joined["entry"]["waitlistId"])
    assert (status, body["entry"]["status"]) == (200, "left")
    api.cancel(booking["bookingId"])
    stack.settle()
    assert offers_of(api, "bob") == []
    assert len(offers_of(api, "carol")) == 1


def test_leaving_with_an_open_offer_declines_it(api, stack):
    booking = api.booked("alice", "09:00", "09:30")
    _, joined = api.join("bob", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    stack.settle()
    (offer,) = offers_of(api, "bob")
    api.leave("bob", joined["entry"]["waitlistId"])
    stack.settle()
    assert api.booking(offer["bookingId"])["status"] == "cancelled"
    assert api.availability() == {"date": DAY, "slotMinutes": 30, "booked": [], "held": []}


def test_a_released_no_show_is_offered_too(api, stack, time):
    api.booked("alice", "09:00", "10:00")
    api.join("bob", "09:00", "10:00")
    time.set(f"{DAY}T09:05:00")
    stack.settle()
    (offer,) = offers_of(api, "bob")
    assert offer["offerExpiresAt"] == instant("09:15")
    api.confirm(offer["bookingId"])
    assert api.booking(offer["bookingId"])["checkInDeadline"] == instant("09:10")


def test_a_slot_with_too_little_time_left_is_not_offered(api, stack, time):
    api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    time.set(f"{DAY}T09:21:00")
    assert api.waiting("bob") != []
    booking = [b for b in api.bookings_of("alice")][0]
    # nobody checked in; pretend the release ran this late
    from lifecycle import deadline
    deadline.handler({"kind": "noshow", "bookingId": booking["bookingId"]}, None)
    stack.settle()
    assert offers_of(api, "bob") == []
    assert [e["status"] for e in api.all_waitlist() if "waitlistId" in e] == ["expired"]


def test_someone_waiting_for_a_longer_range_is_served_only_when_all_of_it_is_free(api, stack):
    first = api.booked("alice", "09:00", "09:30")
    second = api.booked("alice", "09:30", "10:00")
    api.join("bob", "09:00", "10:00")     # wants both slots, joined first
    api.join("carol", "09:00", "09:30")   # wants only the first
    api.cancel(first["bookingId"])
    stack.settle()
    assert offers_of(api, "bob") == [], "half of what bob asked for is not an offer"
    assert len(offers_of(api, "carol")) == 1

    api.cancel(second["bookingId"])
    stack.settle()
    assert offers_of(api, "bob") == [], "09:00 is now held by carol's offer"
    assert api.book("dave", "09:30", "10:00")[0] == 201, "a slot nobody on the list can use is bookable again"


def test_a_freed_slot_is_held_for_the_waitlist_until_the_promoter_has_run(quiet, time):
    """Without this hold, anyone refreshing the page could take the slot before the queue is served."""
    api = quiet
    booking = api.booked("alice", "09:00", "09:30")
    api.cancel(booking["bookingId"])
    assert api.availability() == {"date": DAY, "slotMinutes": 30, "booked": [], "held": ["09:00"]}
    status, body = api.book("dave", "09:00", "09:30")
    assert (status, body["code"]) == (409, "SLOT_TAKEN")

    time.advance(seconds=31)  # the promoter never came: the hold lapses by itself
    assert api.availability()["held"] == []
    assert api.book("dave", "09:00", "09:30")[0] == 201


def test_nobody_can_jump_the_queue_when_a_slot_is_freed(api, stack):
    booking = api.booked("alice", "09:00", "09:30")
    api.join("bob", "09:00", "09:30")
    with ThreadPoolExecutor(21) as pool:
        cancel = pool.submit(api.cancel, booking["bookingId"])
        grabs = [pool.submit(api.book, f"grabber-{n}", "09:00", "09:30") for n in range(20)]
        assert cancel.result()[0] == 200
        assert {grab.result()[0] for grab in grabs} == {409}
    stack.settle()
    assert len(offers_of(api, "bob")) == 1


def test_promoters_running_at_once_make_one_offer(quiet):
    api = quiet
    booking = api.booked("alice", "09:00", "09:30")
    for user in ("bob", "carol", "dave"):
        api.join(user, "09:00", "09:30")
    api.cancel(booking["bookingId"])
    with ThreadPoolExecutor(12) as pool:
        made = list(pool.map(lambda _: waitlist.promote("room-a", DAY, freed=[f"{DAY}T09:00"]), range(12)))
    assert sum(len(offers) for offers in made) == 1
    offered = [b for b in api.all_bookings() if b["status"] == "offered"]
    assert [b["userId"] for b in offered] == ["bob"]
    assert [s["bookingId"] for s in api.all_slots()] == [offered[0]["bookingId"]]


def test_joining_just_as_the_slot_is_freed_still_gets_served(quiet):
    """The promoter may have run before the entry existed; joining serves the queue once more."""
    api = quiet
    booking = api.booked("alice", "09:00", "09:30")
    api.cancel(booking["bookingId"])            # slot is pending; nobody was waiting
    status, body = api.join("bob", "09:00", "09:30")
    assert (status, body["entry"]["status"]) == (201, "offered")


def test_someone_who_leaves_after_the_promoter_read_the_queue_gets_no_offer(quiet):
    api = quiet
    booking = api.booked("alice", "09:00", "09:30")
    _, joined = api.join("bob", "09:00", "09:30")
    stale = dict(joined["entry"])                     # what a promoter read a moment ago
    api.leave("bob", stale["waitlistId"])
    api.cancel(booking["bookingId"])
    from common import clock
    assert waitlist._offer(stale, clock.now()) is None
    assert [b for b in api.all_bookings() if b["status"] == "offered"] == []
