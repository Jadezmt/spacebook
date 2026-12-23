"""
Experiment 6: what the per-user limits add to a booking.

With the limits on, the booking transaction writes two more items (the user's day and the
user's list of unfinished bookings). The same requests are made twice, once as ordinary users
and once as admins, who are exempt:

  alone   one request at a time for a free slot
  free    CLIENTS simultaneous requests for one free slot
  taken   CLIENTS simultaneous requests for a slot booked a moment before

Every request is from a different user, so no limit is ever reached: this measures the cost
of checking the limits, not the effect of hitting them.
"""
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from bench import harness
from booking import create_booking

CLIENTS = 50
ROUNDS = 60
ALONE = 400
DAY = (date.today() + timedelta(days=2)).isoformat()
START, END = f"{DAY}T09:00:00", f"{DAY}T09:30:00"


def book(user: str, space: str, role: str):
    body = {"userId": user, "spaceId": space, "startTime": START, "endTime": END, "notes": ""}
    began = time.perf_counter()
    status = create_booking.handler(harness.api_event(body, role=role), None)["statusCode"]
    return status, time.perf_counter() - began


def alone(role: str) -> dict:
    harness.fresh_tables()
    latencies = []
    for n in range(ALONE + 20):
        harness.add_space(f"room-{n}")
        status, seconds = book(f"user-{n}", f"room-{n}", role)
        assert status == 201, status
        if n >= 20:                        # the first few warm the connection up
            latencies.append(seconds)
    return {"requests": ALONE, "latency": harness.latency_summary(latencies)}


def together(role: str, situation: str) -> dict:
    harness.fresh_tables()
    winners, latencies, statuses = [], [], Counter()
    with ThreadPoolExecutor(CLIENTS) as pool:
        for round_number in range(ROUNDS):
            space = f"room-{round_number}"
            harness.add_space(space)
            if situation == "taken":
                assert book(f"first-{round_number}", space, role)[0] == 201
            barrier = threading.Barrier(CLIENTS)

            def attempt(n):
                barrier.wait()
                return book(f"user-{round_number}-{n}", space, role)

            replies = list(pool.map(attempt, range(CLIENTS)))
            winners.append(sum(1 for status, _ in replies if status == 201))
            latencies += [seconds for _, seconds in replies]
            statuses.update(status for status, _ in replies)
    expected = 1 if situation == "free" else 0
    return {"clients": CLIENTS, "rounds": ROUNDS, "statuses": dict(statuses),
            "rounds_with_the_wrong_number_of_winners": sum(1 for w in winners if w != expected),
            "latency": harness.latency_summary(latencies)}


if __name__ == "__main__":
    results = {}
    for label, role in (("without limits", "admin"), ("with limits", "user")):
        results[label] = {"alone": alone(role), "free": together(role, "free"), "taken": together(role, "taken")}
        for situation, result in results[label].items():
            print(f"{label:15} {situation:6}", result)
    harness.save("limits_cost", results)
