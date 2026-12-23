"""What must be true of the tables whenever the system is at rest, whatever happened before."""
from collections import Counter, defaultdict

from common import clock, config, slots

HOLDING = {"confirmed", "checked_in", "offered"}


def check(api, stack) -> dict:
    bookings = {b["bookingId"]: b for b in api.all_bookings()}
    slot_items = api.all_slots()
    waitlist_items = api.all_waitlist()

    # 1. Every slot item belongs to a booking that holds (or, once completed, held) exactly that slot.
    for item in slot_items:
        assert item.get("state") == "taken", f"a slot was left pending: {item}"
        owner = bookings.get(item["bookingId"])
        assert owner is not None, f"slot held by an unknown booking: {item}"
        assert owner["status"] in HOLDING | {"completed"}, f"slot held by a {owner['status']} booking: {item}"
        assert owner["spaceId"] == item["spaceId"] and item["slotStart"] in slots.keys_for(owner)

    # 2. Every booking that holds the room has every one of its slot items, so no two can overlap.
    held = {(item["spaceId"], item["slotStart"]): item["bookingId"] for item in slot_items}
    for booking in bookings.values():
        if booking["status"] in HOLDING:
            for key in slots.keys_for(booking):
                assert held.get((booking["spaceId"], key)) == booking["bookingId"], (
                    f"{booking['status']} booking {booking['bookingId']} does not hold {key}")

    # 3. The status history of every booking is a path through the state machine.
    allowed = {
        ("confirmed", "checked_in"), ("confirmed", "cancelled"), ("confirmed", "released"),
        ("checked_in", "completed"), ("offered", "confirmed"), ("offered", "cancelled"),
        ("offered", "offer_expired"),
    }
    for booking in bookings.values():
        path = [h["status"] for h in booking["statusHistory"]]
        assert path[0] in ("confirmed", "offered") and path[-1] == booking["status"], path
        assert all(step in allowed for step in zip(path, path[1:])), f"impossible history {path}"

    # 3b. A booking is in the deadline index exactly while it is waiting for a deadline.
    waiting_for = {"confirmed": "checkInDeadline", "checked_in": "endTime", "offered": "offerExpiresAt"}
    for booking in bookings.values():
        if booking["status"] in waiting_for:
            deadline = booking[waiting_for[booking["status"]]]
            if booking["status"] == "checked_in":      # endTime is an appointment; the index holds instants
                deadline = clock.iso(slots.parse(deadline))
            assert (booking.get("deadlineDay"), booking.get("deadlineAt")) == (deadline[:10], deadline), booking
        else:
            assert "deadlineDay" not in booking and "deadlineAt" not in booking, booking

    # 4. Waitlist entries agree with the offers made from them, and markers exist exactly for open entries.
    entries = [w for w in waitlist_items if "waitlistId" in w]
    markers = {(w["spaceDate"], w["sk"]) for w in waitlist_items if "waitlistId" not in w}
    expected_markers = set()
    for entry in entries:
        offer = bookings.get(entry.get("offerBookingId", ""))
        if entry["status"] == "waiting":
            assert offer is None
        else:
            outcome = {"offered": "offered", "fulfilled": None, "declined": "cancelled", "expired": "offer_expired"}
            if entry["status"] in ("left",) or (entry["status"] == "expired" and offer is None):
                assert offer is None
            elif entry["status"] == "fulfilled":
                assert "offered" in [h["status"] for h in offer["statusHistory"]] and offer["status"] != "offered"
            else:
                assert offer["status"] == outcome[entry["status"]], (entry["status"], offer["status"])
        if entry["status"] in ("waiting", "offered"):
            expected_markers.add((entry["spaceDate"], entry["markerSk"]))
    assert markers == expected_markers

    # 4b. Each user's limits say exactly what the bookings and waitlist entries say they hold.
    expected_held, expected_active, expected_waiting = defaultdict(set), defaultdict(set), defaultdict(set)
    for booking in bookings.values():
        if booking.get("countedInLimits") and booking["status"] in ("confirmed", "checked_in"):
            day = (booking["userId"], booking["startTime"][:10])
            times = {key[11:] for key in slots.keys_for(booking)}
            assert not expected_held[day] & times, f"{booking['userId']} holds two rooms at once"
            expected_held[day] |= times
            expected_active[booking["userId"]].add(booking["bookingId"])
    for entry in entries:
        if entry["status"] in ("waiting", "offered"):
            expected_waiting[(entry["userId"], entry["startTime"][:10])].add(entry["waitlistId"])
    seen = set()
    for item in api.all_limits():
        user = item["userId"]
        if item["scope"] == "ACTIVE":
            assert set(item.get("bookings", ())) == expected_active[user], (item, expected_active[user])
            assert len(item.get("bookings", ())) <= config.MAX_ACTIVE_BOOKINGS
            seen.add(user)
        else:
            day = (user, item["scope"][4:])
            assert set(item.get("held", ())) == expected_held[day], (item, expected_held[day])
            assert set(item.get("held", ())) <= set(item.get("charged", ())), item
            assert len(item.get("charged", ())) <= config.MAX_SLOTS_PER_DAY, item
            assert set(item.get("waiting", ())) == expected_waiting[day], (item, expected_waiting[day])
            assert len(item.get("waiting", ())) <= config.MAX_WAITLIST_PER_DAY, item
            seen.add(day)
    for key, value in list(expected_held.items()) + list(expected_active.items()) + list(expected_waiting.items()):
        assert not value or key in seen, f"nothing in the limits table for {key}: {value}"

    # 5. The analytics counters equal what the bookings themselves say happened.
    expected = Counter()
    for booking in bookings.values():
        path = [h["status"] for h in booking["statusHistory"]]
        was_offer = path[0] == "offered"
        expected["totalOffers"] += was_offer
        expected["totalBookings"] += "confirmed" in path
        expected["totalCheckIns"] += "checked_in" in path
        expected["totalCompleted"] += "completed" in path
        expected["totalReleased"] += "released" in path
        expected["totalOffersExpired"] += "offer_expired" in path
        expected["totalOffersAccepted"] += was_offer and "confirmed" in path
        expected["totalOffersDeclined"] += path == ["offered", "cancelled"]
        expected["totalCancellations"] += "cancelled" in path and "confirmed" in path
    assert api.summary() == {name: count for name, count in expected.items() if count}

    # 6. Nothing was given up on.
    assert stack.dead_letters == []
    return dict(expected)
