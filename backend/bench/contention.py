"""
Experiment 1: many people ask for the same slot at the same moment.

Each round, CLIENTS threads are released together and each tries to book the same slot of a
fresh room. Two situations:

  free   the slot is free: exactly one request should succeed
  taken  the slot was booked a moment before: every request should be refused

and three implementations:

  before          read the room's bookings, then write (the code this work started from)
  transaction     booking and slot in one conditional transaction
  read + transaction   the same, with one read first that refuses visibly taken slots
"""
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from bench import harness
from booking import create_booking
from common import config, db

CLIENTS = 50
ROUNDS = 100
START, END = "2030-01-07T09:00:00", "2030-01-07T09:30:00"


def body_for(user: str, space: str) -> dict:
    return {"userId": user, "spaceId": space, "spaceName": space, "startTime": START, "endTime": END, "notes": ""}


def measure(make_handler, label: str, situation: str) -> dict:
    harness.fresh_tables()
    handler = make_handler()   # after the tables exist: the old handler binds its table when imported
    for key in db.stats:
        db.stats[key] = 0
    winners, latencies, statuses = [], [], Counter()
    with harness.Meter() as meter, ThreadPoolExecutor(CLIENTS) as pool:
        for round_number in range(ROUNDS):
            space = f"room-{round_number}"   # a new room every round: every round starts from the same history
            harness.add_space(space)
            if situation == "taken":
                assert handler(harness.api_event(body_for("first", space)), None)["statusCode"] == 201
            barrier = threading.Barrier(CLIENTS)

            def attempt(n):
                barrier.wait()
                began = time.perf_counter()
                status = handler(harness.api_event(body_for(f"user-{n}", space)), None)["statusCode"]
                return status, time.perf_counter() - began

            replies = list(pool.map(attempt, range(CLIENTS)))
            winners.append(sum(1 for status, _ in replies if status == 201))
            latencies += [seconds for _, seconds in replies]
            statuses.update(status for status, _ in replies)
    requests = CLIENTS * ROUNDS
    expected = 1 if situation == "free" else 0
    result = {
        "label": label, "situation": situation, "clients": CLIENTS, "rounds": ROUNDS,
        "statuses": dict(statuses),
        "rounds_with_double_booking": sum(1 for w in winners if w > expected),
        "bookings_for_the_slot_max": max(winners) + (1 - expected),
        "extra_bookings": sum(winners) - expected * ROUNDS,
        "winners_distribution": dict(sorted(Counter(winners).items())),
        "latency": harness.latency_summary(latencies),
        "read_units_per_request": round(meter.read / requests, 2),
        "write_units_per_request": round(meter.write / requests, 2),
        "transactions": dict(db.stats),
    }
    print(f"{situation:5} {label:20}", {k: result[k] for k in (
        "statuses", "extra_bookings", "latency", "read_units_per_request", "write_units_per_request", "transactions")})
    return result


if __name__ == "__main__":
    results = {}
    for situation in ("free", "taken"):
        results[situation] = {"before": measure(lambda: harness.old_create_booking().handler, "before", situation)}
        config.PRECHECK_SLOTS = False
        results[situation]["transaction"] = measure(lambda: create_booking.handler, "transaction", situation)
        config.PRECHECK_SLOTS = True
        results[situation]["read_transaction"] = measure(lambda: create_booking.handler, "read + transaction", situation)
    harness.save("contention", results)
