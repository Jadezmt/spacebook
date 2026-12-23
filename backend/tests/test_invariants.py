"""
A random, concurrent day: many users booking, cancelling, checking in, queueing and answering
offers at once, with time moving forward and the queue delivering duplicates. After every step
the tables must satisfy every invariant in tests/invariants.py.
"""
import random
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from common import aws, clock, slots
from local import runtime
from tests import invariants
from tests.support import DAY, Api

SPACES = ["room-a", "room-b", "room-c"]
USERS = [f"user-{n}" for n in range(12)]


def hhmm(index: int) -> str:
    return f"{9 + index // 2:02d}:{'30' if index % 2 else '00'}"


def random_action(api, rng: random.Random, first_open: int):
    """One thing a user might do. Any API answer is acceptable; only the invariants matter."""
    user = rng.choice(USERS)
    space = rng.choice(SPACES)
    start = rng.randrange(first_open, 20)
    end = min(start + rng.choice([1, 1, 2, 3]), 20)
    roll = rng.random()
    if roll < 0.40:
        return lambda: api.book(user, hhmm(start), hhmm(end), space=space, key=rng.choice([None, f"k{start}"]))
    if roll < 0.60:
        return lambda: api.join(user, hhmm(start), hhmm(end), space=space)

    mine = api.bookings_of(user)
    if roll < 0.75:
        target = [b for b in mine if b["status"] in ("confirmed", "offered")]
        return (lambda: api.cancel(rng.choice(target)["bookingId"])) if target else None
    if roll < 0.90:
        # Usually someone whose booking is about to start; sometimes a booking picked blindly.
        now = slots.stored(clock.now())
        due = [b for b in api.all_bookings() if b["status"] == "confirmed" and b["startTime"][:13] == now[:13]]
        target = due if due and rng.random() < 0.8 else [b for b in mine if b["status"] == "confirmed"]
        return (lambda: api.check_in(rng.choice(target)["bookingId"])) if target else None
    if roll < 0.97:
        target = [b for b in mine if b["status"] == "offered"]
        return (lambda: api.confirm(rng.choice(target)["bookingId"])) if target else None
    waiting = api.waiting(user)
    return (lambda: api.leave(user, rng.choice(waiting)["waitlistId"])) if waiting else None


@pytest.mark.parametrize("seed", [1, 2])
def test_a_random_concurrent_day_keeps_every_invariant(time, seed):
    tables = runtime.create_tables(suffix=f"-{uuid.uuid4().hex[:8]}")
    stack = runtime.LocalStack(consumers=3, duplicate_rate=0.2, seed=seed).start()
    api = Api(stack, time)
    for space in SPACES[1:]:
        api.add_space(space, space)
    rng = random.Random(seed)
    statuses, refusals = set(), set()
    try:
        time.set(f"{DAY}T08:30:00")
        for _ in range(44):                          # 08:30 to 19:30 in 15-minute steps
            now = slots.local(time.now())
            first_open = max(0, ((now.hour - 9) * 60 + now.minute) // 30)
            actions = [a for a in (random_action(api, rng, min(first_open, 19)) for _ in range(30)) if a]
            with ThreadPoolExecutor(16) as pool:
                for status, body in pool.map(lambda action: action(), actions):
                    statuses.add(status)
                    if body.get("code") == "LIMIT_REACHED":
                        refusals.add(body["reason"])
            stack.settle()
            invariants.check(api, stack)
            time.advance(minutes=15)
            stack.settle()
            invariants.check(api, stack)

        time.set(f"{DAY}T23:00:00")
        stack.settle()
        totals = invariants.check(api, stack)
        print(seed, totals, sorted(statuses))
        assert 500 not in statuses, "no request may fail with an internal error"
        # Which refusals a random day produces depends on thread timing. These two always occur;
        # DAILY_LIMIT occurs in some runs only and has its own tests in test_limits.py.
        assert {"OVERLAP", "ACTIVE_LIMIT"} <= refusals, f"the limits were not exercised: {refusals}"
        assert totals["totalBookings"] > 50 and totals["totalOffersAccepted"] > 0
        assert totals["totalReleased"] > 0 and totals["totalCompleted"] > 5
        assert {b["status"] for b in api.all_bookings()} <= {"completed", "cancelled", "released", "offer_expired"}
        assert stack.scheduler.schedules == {}, "every timer has fired or was removed"
    finally:
        stack.stop()
        aws.reset()
        runtime.drop_tables(tables)
