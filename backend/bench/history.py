"""
Experiment 2: what happens to "is this slot free?" as a room accumulates history.

The previous implementation answered it by reading every booking the room ever had and filtering
in code. That read grows with the room's history, and DynamoDB returns at most 1 MB per query:
past that point the check silently stops seeing some bookings.

For rooms with 0 .. N past bookings this measures, per booking request:
  * latency and read units, before and after
  * whether a request for a slot that IS taken gets refused
"""
import time
from datetime import date, timedelta

from bench import harness
from booking import create_booking
from common import aws, config

SIZES = [0, 500, 1000, 2000, 4000, 8000]
PROBES = 60
SLOTS_PER_DAY = 20


def slot(n: int):
    """The n-th slot counting forward from 2029-01-01, 20 per day: (start, end, slot key)."""
    day = date(2029, 1, 1) + timedelta(days=n // SLOTS_PER_DAY)
    index = n % SLOTS_PER_DAY
    start = f"{day}T{9 + index // 2:02d}:{'30' if index % 2 else '00'}"
    index += 1
    end = f"{day}T{9 + index // 2:02d}:{'30' if index % 2 else '00'}"
    return f"{start}:00", f"{end}:00", start


def fill(space: str, count: int) -> None:
    """`count` past bookings for the room, most of them over and done, written directly."""
    statuses = ["completed", "completed", "completed", "released", "cancelled", "confirmed"]
    bookings, slot_rows = [], []
    for n in range(count):
        start, end, key = slot(n)
        status = statuses[n % len(statuses)]
        booking_id = f"{space}-b{n}"
        history = [{"status": "confirmed", "at": start}]
        if status != "confirmed":
            history.append({"status": status, "at": end})
        bookings.append({
            "bookingId": booking_id, "userId": f"user-{n % 300}", "spaceId": space, "spaceName": space,
            "spaceType": "Study Room", "startTime": start, "endTime": end, "status": status,
            "notes": "", "createdAt": start, "checkedIn": status == "completed", "statusHistory": history,
        })
        if status in ("confirmed", "completed"):
            slot_rows.append({"spaceId": space, "slotStart": key, "state": "taken", "bookingId": booking_id})
    for table, rows in ((config.bookings_table(), bookings), (config.slots_table(), slot_rows)):
        for first in range(0, len(rows), 25):
            aws.ddb().batch_write_item(RequestItems={
                table: [{"PutRequest": {"Item": row}} for row in rows[first:first + 25]]})


def probe(handler, space: str, count: int) -> dict:
    """PROBES requests for free slots after the history, then requests for slots that are taken."""
    latencies = []
    for n in range(5):   # warm up connections and caches; not measured
        start, end, _ = slot(count + 50 + n)
        handler(harness.api_event({"userId": "warm", "spaceId": space, "spaceName": space,
                                   "startTime": start, "endTime": end}), None)
    with harness.Meter() as meter:
        for n in range(PROBES):
            start, end, _ = slot(count + 100 + n)
            body = {"userId": "probe", "spaceId": space, "spaceName": space, "startTime": start, "endTime": end}
            began = time.perf_counter()
            status = handler(harness.api_event(body), None)["statusCode"]
            latencies.append(time.perf_counter() - began)
            assert status == 201, status
    # Slots held by `confirmed` bookings in the history: every one of these must be refused.
    taken = [n for n in range(count) if n % 6 == 5]
    sample = taken[:: max(1, len(taken) // 40)]
    wrongly_accepted = 0
    for n in sample:
        start, end, _ = slot(n)
        body = {"userId": "intruder", "spaceId": space, "spaceName": space, "startTime": start, "endTime": end}
        wrongly_accepted += handler(harness.api_event(body), None)["statusCode"] == 201
    return {
        "latency": harness.latency_summary(latencies),
        "read_units_per_request": round(meter.read / PROBES, 2),
        "taken_slots_tried": len(sample),
        "taken_slots_booked_again": wrongly_accepted,
    }


if __name__ == "__main__":
    harness.fresh_tables()
    old = harness.old_create_booking()
    results = {"sizes": SIZES, "before": [], "after": []}
    for size in SIZES:
        for label in ("before", "after"):
            space = f"room-{label}-{size}"
            harness.add_space(space)
            fill(space, size)
    for size in SIZES:   # all rooms exist before anything is timed
        for label, handler in (("before", old.handler), ("after", create_booking.handler)):
            outcome = probe(handler, f"room-{label}-{size}", size)
            results[label].append(outcome)
            print(f"{size:6} {label:7}", outcome, flush=True)
    harness.save("history", results)
