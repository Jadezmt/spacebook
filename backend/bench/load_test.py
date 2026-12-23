"""
A load test for a running API (deployed on AWS, or `python -m local.server`), over HTTP.

    python -m bench.load_test run <api url> --rate 20 --duration 120
    python -m bench.load_test run <api url> --steps 5,10,20,40,80 --step-duration 60
    python -m bench.load_test run <api url> --rate 10 --duration 120 --spike 60 --spike-duration 20
    python -m bench.load_test cold-auth <api url> --tokens 8

`live_check` asks whether the API gives the right answers when 50 clients collide on one slot.
This asks something else: how long requests take, and how many are turned away, when they keep
arriving at a given rate for minutes.

How the load is generated
  Open loop. Every request has a time at which it is due, fixed before the run starts (request
  i of a phase is due i / rate seconds into it), and it is sent then whether or not earlier
  requests have been answered. A closed loop (N clients, each sending its next request when the
  last answer arrives) slows down together with the server: during a two-second stall it sends
  N requests instead of the hundreds that real users would have sent, records N slow samples,
  and reports a p99 that looks fine. That is coordinated omission. Here the arrivals do not
  depend on the answers, and latency is counted from the moment a request was due, not from
  the moment it left, so time a request spends waiting behind a slow server is in its number.

  Requests are sent by a pool of threads, each with its own persistent connection, opened
  before the measurement. A request that leaves more than 20 ms after it was due is counted
  as sent late, and the report says how many did and why: every connection was busy (the
  answers were slower than the arrivals), or this program itself fell behind. A run with many
  late requests offered the server less at a time than the schedule says.

What is sent
  A mix of the calls a signed-in person's browser makes, by weight (`--mix`): mostly reads
  (the list of spaces, one room's availability for a day, my bookings, my limits), and writes
  (book a slot, cancel it later). Operations are interleaved evenly in the proportions given,
  so a run sends exactly the mix it was asked for.

  The writes are arranged so that the application refuses only what is meant to be refused:
    * each booking takes a (room, day, slot) that no other request of this run holds, drawn
      from every slot of the rooms the run created, between 2 and 12 days ahead;
    * a virtual user holds at most two bookings at a time (the API allows three), never two
      at the same time of day, and every booking is cancelled before it starts, which gives
      the day's allowance back;
    * a cancelled slot is not booked again for 45 s: the API reserves a freed slot for the
      waitlist for up to 30 s;
    * `contend` requests ask for a slot that was booked during the setup: they are meant to be
      answered 409 SLOT_TAKEN and are counted as expected refusals.
  Anything else the application refuses is reported as an error.

  Every booking carries an Idempotency-Key. By default a request is sent once, as the web
  client does, so the load on the server is the schedule and nothing more. With `--resend N`
  a request that the platform turned away before any function ran (see `live_check.refused`)
  is sent again with the same key, up to N times, as `live_check` does. It is still one
  request in every count: the extra sends are reported separately, and its latency runs from
  when it was due to its final answer.

Before and after
  Accounts (one per virtual user, with a password made up for the run), rooms and the taken
  slots are created before the measurement, and the first seconds of load are a warm-up that
  is not measured. Bookings still held at the end are cancelled and the rooms deleted, also
  after an error or Ctrl-C. The accounts stay.

  The authorizer's answer is cached per token for five minutes, so it runs once per virtual
  user every five minutes: `--users` decides how much of the load it sees. Tokens are first
  used as the requests happen to pick their users, which spreads those runs out. `--prime`
  uses every token during the setup instead; then no authorizer run falls in a short
  measurement, and all of them fall together five minutes later.

cold-auth
  A separate experiment for one question: what does the authorizer add to a request, when its
  answer is cached, when it has to run, and when it has to run on instances that do not exist
  yet. See `cold_auth` below for the cases and what they can and can not show.

Uses only the standard library.
"""
import argparse
import http.client
import json
import math
import queue
import random
import re
import sys
import textwrap
import threading
import time
import uuid
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from bench import live_check
from bench.live_check import refused, slot_on

LATE_MS = 20.0               # a request that leaves this long after it was due was sent late
OPEN_PER_USER = 2            # bookings one virtual user holds at a time; the API allows three
DAYS_AHEAD = range(2, 13)    # bookable days: clear of today and of the 14-day horizon in any time zone
SLOTS_PER_DAY = 20           # 09:00 to 19:00, the slots live_check uses
COOLDOWN = 45.0              # seconds before a cancelled slot is booked again (the waitlist lease is 30)
TAKEN_SLOTS = 3              # slots booked during the setup for `contend` requests: one account's allowance
SLOWDOWN = 3.0               # a step whose p95 is more than this many times the first step's did not hold
QUANTILES = (("p50", 0.5), ("p90", 0.9), ("p95", 0.95), ("p99", 0.99))

OPERATIONS = {
    "spaces": "GET /spaces",
    "availability": "GET /spaces/{id}/availability",
    "bookings": "GET /bookings",
    "limits": "GET /limits",
    "book": "POST /bookings",
    "cancel": "PUT /bookings/{id}/cancel",
    "contend": "POST /bookings, slot taken",
}
DEFAULT_MIX = "availability=30,spaces=20,bookings=14,limits=10,book=12,cancel=12,contend=2"
SUCCESS = {"spaces": {200}, "availability": {200}, "bookings": {200}, "limits": {200},
           "book": {200, 201}, "cancel": {200}, "contend": set()}
INTENDED_REFUSALS = {"contend": {"SLOT_TAKEN"}}
# What is sent instead when a write has nothing to work on (see Workload.next).
FALLBACK = {"book": "availability", "cancel": "bookings"}


# ───────────────────────── the pure parts ─────────────────────────

def percentile(ordered: list, q: float) -> float:
    """The same definition as live_check.percentile, on values that are already sorted."""
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def spread(values) -> dict:
    """p50, p90, p95, p99, max and mean of `values`, or None for each when there are none."""
    ordered = sorted(values)
    if not ordered:
        return dict.fromkeys([name for name, _ in QUANTILES] + ["max", "mean"])
    result = {name: round(percentile(ordered, q), 1) for name, q in QUANTILES}
    result["max"] = round(ordered[-1], 1)
    result["mean"] = round(sum(ordered) / len(ordered), 1)
    return result


@dataclass(frozen=True)
class Phase:
    label: str
    rate: float              # requests per second
    seconds: float
    measured: bool = True    # False for the warm-up


def schedule(phases: list, arrivals: str = "uniform", rng: random.Random = None) -> list:
    """
    When each request is due: [(seconds, index of its phase)], in order. Time zero is the start
    of the first measured phase, so a warm-up has negative times.

    `uniform` spaces a phase's requests evenly (request i at i / rate); `poisson` draws the gaps
    from an exponential distribution with the same mean, which is how independent users arrive.
    """
    begins = -sum(phase.seconds for phase in phases if not phase.measured)
    due = []
    for index, phase in enumerate(phases):
        if arrivals == "poisson":
            moment = rng.expovariate(phase.rate)
            while moment < phase.seconds:
                due.append((begins + moment, index))
                moment += rng.expovariate(phase.rate)
        else:
            due += [(begins + n / phase.rate, index) for n in range(round(phase.rate * phase.seconds))]
        begins += phase.seconds
    return due


def parse_mix(text: str) -> dict:
    """ "book=12,cancel=12,spaces=20" -> {"book": 12, ...}; operations with weight 0 are left out."""
    weights = {}
    for part in text.split(","):
        name, _, weight = part.strip().partition("=")
        if name not in OPERATIONS:
            raise ValueError(f"unknown operation {name!r}; the operations are {', '.join(OPERATIONS)}")
        if float(weight) < 0:
            raise ValueError(f"the weight of {name} is negative")
        if float(weight) > 0:
            weights[name] = float(weight)
    if not weights:
        raise ValueError("the mix is empty")
    return weights


def interleave(weights: dict):
    """
    An endless sequence of operation names in proportion to their weights, spread as evenly as
    the weights allow (smooth weighted round-robin). Any stretch as long as the sum of the
    weights contains each name exactly its weight's number of times, so a run sends the mix it
    was asked for, and bookings and cancellations alternate instead of drifting apart.
    """
    total = sum(weights.values())
    credit = dict.fromkeys(weights, 0.0)
    while True:
        for name, weight in weights.items():
            credit[name] += weight
        chosen = max(credit, key=credit.get)
        credit[chosen] -= total
        yield chosen


def classify(operation: str, status: int, payload: dict) -> tuple:
    """
    (kind, label) of an answer.

      success            what the operation is meant to get
      expected_refusal   a refusal by the application that the workload asked for
      platform_refusal   turned away before any function ran: a throttle or a 5xx that does not
                         carry one of the application's error codes
      error              anything else: a refusal by the application that the workload was
                         built to avoid, a 5xx with a code, no answer at all
    """
    if not status:
        return "error", str(payload.get("transport") or "no answer")
    label = " ".join(str(part) for part in (status, payload.get("code"), payload.get("reason")) if part)
    if "code" not in payload and refused(status, payload):
        return "platform_refusal", label
    if status in SUCCESS[operation]:
        return "success", label
    if payload.get("code") in INTENDED_REFUSALS.get(operation, ()):
        return "expected_refusal", label
    return "error", label


class Sample(NamedTuple):
    """One request, however many times it was sent."""
    phase: int
    operation: str
    due: float            # seconds after the measured part began
    send_delay: float     # seconds between being due and leaving
    crowded: bool         # every connection was busy when it was due
    finished: float       # seconds after the measured part began; None if it was never sent
    latency_ms: float     # from being due to the final answer; None if it was never sent
    wire_ms: float        # the final attempt alone, from sending it to its answer
    kind: str             # as in `classify`, or "not_sent"
    label: str
    attempts: int
    refusals: int         # attempts the platform refused
    connects: int = 0     # connections it had to open first: the other side had closed an idle one


def summarize(samples: list, window: tuple, finished_in_window: int = None) -> dict:
    """
    The requests in `samples` (those due in `window`, a (start, end) pair in seconds).
    `finished_in_window` is how many answers arrived inside the window, for the achieved rate;
    by default it is counted among `samples` themselves.
    """
    start, end = window
    seconds = end - start
    sent = [s for s in samples if s.kind != "not_sent"]
    if finished_in_window is None:
        finished_in_window = sum(1 for s in sent if start <= s.finished < end)
    answers = {kind: Counter() for kind in ("success", "expected_refusal", "platform_refusal", "error")}
    for s in sent:
        answers[s.kind][s.label] += 1
    return {
        "scheduled": len(samples),
        "sent": len(sent),
        "not_sent": len(samples) - len(sent),
        "intended_per_s": round(len(samples) / seconds, 2),
        "achieved_per_s": round(finished_in_window / seconds, 2),
        "success": sum(answers["success"].values()),
        "expected_refusal": sum(answers["expected_refusal"].values()),
        "platform_refusal": sum(answers["platform_refusal"].values()),
        "error": sum(answers["error"].values()),
        "answers": {kind: dict(sorted(counts.items())) for kind, counts in answers.items()},
        "sent_again": sum(s.attempts - 1 for s in sent),
        "requests_sent_again": sum(1 for s in sent if s.attempts > 1),
        "attempts_refused_by_platform": sum(s.refusals for s in sent),
        "sent_late": sum(1 for s in sent if s.send_delay * 1000 > LATE_MS),
        "opened_a_connection": sum(1 for s in sent if s.connects),
        "latency_ms": spread(s.latency_ms for s in sent),
        "wire_ms": spread(s.wire_ms for s in sent),
    }


def time_series(samples: list, width: float, scheduled_seconds: float) -> list:
    """
    The run in buckets of `width` seconds. A request counts where it was due (scheduled, p50,
    p99, refusals, errors); `completed_per_s` counts the answers that arrived in the bucket,
    whenever their requests were due. A bucket ends where the schedule ends, so the last one
    of the schedule may be shorter; the buckets after it show a backlog draining.
    """
    sent = [s for s in samples if s.kind != "not_sent"]
    last = max([scheduled_seconds] + [s.finished for s in sent])
    edges = [0.0]
    while edges[-1] < last - 1e-9:
        following = edges[-1] + width
        edges.append(scheduled_seconds if edges[-1] < scheduled_seconds < following + 1e-9 else following)
    buckets = []
    for start, end in zip(edges, edges[1:]):
        due = [s for s in samples if start <= s.due < end]
        answered = [s for s in due if s.kind != "not_sent"]
        latency = spread(s.latency_ms for s in answered)
        buckets.append({
            "t": start,
            "seconds": round(end - start, 3),
            "scheduled_per_s": round(len(due) / (end - start), 2),
            "completed_per_s": round(sum(1 for s in sent if start <= s.finished < end) / (end - start), 2),
            "p50_ms": latency["p50"],
            "p99_ms": latency["p99"],
            "platform_refusals": sum(s.refusals for s in answered),
            "errors": sum(1 for s in answered if s.kind == "error"),
            "not_sent": len(due) - len(answered),
        })
    return buckets


def clipped(phases: list, seconds: float) -> list:
    """The phases of a run that was stopped `seconds` into its measured part: later ones get no time."""
    result, begins = [], 0.0
    for phase in phases:
        if phase.measured:
            phase = replace(phase, seconds=max(0.0, min(phase.seconds, seconds - begins)))
            begins += phase.seconds
        result.append(phase)
    return result


def sizing(peak_rate: float, weights: dict, hold: float) -> dict:
    """
    The fewest virtual users and rooms with which the bookings of a run at `peak_rate` stay
    inside the per-user limits and always find a slot nobody holds, with half as much again.
    """
    booking_rate = peak_rate * weights.get("book", 0) / sum(weights.values())
    held_at_once = booking_rate * (hold + 2)                    # the hold, plus answers in flight
    slots_in_use = booking_rate * (hold + 2 + COOLDOWN)         # ... plus slots cooling down
    return {
        "users": max(1, math.ceil(1.5 * held_at_once / OPEN_PER_USER)),
        "rooms": max(1, math.ceil(1.5 * slots_in_use / (len(DAYS_AHEAD) * SLOTS_PER_DAY))),
    }


# ───────────────────────── what is sent ─────────────────────────

@dataclass
class Request:
    operation: str
    method: str
    path: str
    body: dict = None
    token: str = ""
    key: str = ""            # Idempotency-Key
    user: int = -1
    slot: tuple = None       # (room, days ahead, slot of the day)
    booking: str = ""


@dataclass
class _User:
    token: str
    open: int = 0                                   # bookings held or being made
    times: set = field(default_factory=set)         # (days ahead, slot of the day) of each
    unsure: bool = False                            # a booking's fate is unknown: no more bookings


class Workload:
    """
    Turns the name of an operation into a request, and keeps track of who holds what so that
    the next booking is for a free slot and a user who has room for it. No network here.
    """

    def __init__(self, tokens: list, rooms: list, taken: list, run: str, hold: float, seed: int, today: date = None):
        self.rooms, self.taken, self.run, self.hold = rooms, taken, run, hold
        self.today = today or date.today()
        self.rng = random.Random(seed)
        self.users = [_User(token) for token in tokens]
        self.free = deque((room, day, slot) for room in range(len(rooms)) for day in DAYS_AHEAD for slot in range(SLOTS_PER_DAY))
        self.rng.shuffle(self.free)
        self.cooling = deque()       # (bookable again at, slot)
        self.held = deque()          # (may be cancelled from, user, booking id, slot), oldest first
        self.fallbacks = Counter()
        self.made = self.cancelled = self.keys = 0
        self._lock = threading.Lock()

    def _day(self, days_ahead: int = None) -> date:
        return self.today + timedelta(days=self.rng.choice(DAYS_AHEAD) if days_ahead is None else days_ahead)

    def _booking(self, user: int, room: str, days_ahead: int, slot: int, operation: str, place: tuple = None) -> Request:
        start, end = slot_on(self._day(days_ahead), slot)
        self.keys += 1
        return Request(operation, "POST", "/bookings", {"spaceId": room, "startTime": start, "endTime": end},
                       self.users[user].token, f"{self.run}-{self.keys}", user, place)

    def _user_with_room(self):
        first = self.rng.randrange(len(self.users))
        for offset in range(len(self.users)):
            index = (first + offset) % len(self.users)
            if self.users[index].open < OPEN_PER_USER and not self.users[index].unsure:
                return index
        return None

    def _book(self, now: float):
        while self.cooling and self.cooling[0][0] <= now:
            self.free.append(self.cooling.popleft()[1])
        index = self._user_with_room()
        if index is None:
            return None
        user = self.users[index]
        for _ in range(min(len(self.free), 8)):
            place = self.free.popleft()
            if place[1:] in user.times:          # this user already holds a room at that time
                self.free.append(place)
                continue
            user.open += 1
            user.times.add(place[1:])
            return self._booking(index, self.rooms[place[0]], place[1], place[2], "book", place)
        return None

    def _cancel(self, now: float):
        if not self.held or self.held[0][0] > now:
            return None
        _, user, booking, place = self.held.popleft()
        return Request("cancel", "PUT", f"/bookings/{booking}/cancel", None, self.users[user].token, "", user, place, booking)

    def next(self, operation: str, now: float) -> Request:
        """
        The request for an arrival of `operation`. A booking that has no free user or slot, or a
        cancellation with nothing old enough to cancel, becomes a read (counted in `fallbacks`),
        so the arrival still happens.
        """
        with self._lock:
            request = None
            if operation == "book":
                request = self._book(now)
            elif operation == "cancel":
                request = self._cancel(now)
            elif operation == "contend":
                room, days_ahead, slot = self.rng.choice(self.taken)
                return self._booking(self.rng.randrange(len(self.users)), room, days_ahead, slot, "contend")
            if request:
                return request
            if operation in FALLBACK:
                self.fallbacks[operation] += 1
                operation = FALLBACK[operation]
            user = self.rng.randrange(len(self.users))
            token = self.users[user].token
            if operation == "spaces":
                return Request("spaces", "GET", "/spaces")
            if operation == "availability":
                return Request("availability", "GET", f"/spaces/{self.rng.choice(self.rooms)}/availability?date={self._day()}")
            if operation == "bookings":
                return Request("bookings", "GET", "/bookings", token=token, user=user)
            return Request("limits", "GET", f"/limits?date={self._day()}", token=token, user=user)

    def done(self, request: Request, kind: str, status: int, payload: dict, now: float) -> None:
        """Record what became of a booking or a cancellation."""
        if request.operation not in ("book", "cancel"):
            return
        with self._lock:
            user = self.users[request.user]
            if request.operation == "cancel":
                gone = kind == "success" or status == 404 or payload.get("code") == "WRONG_STATE"
                if not gone:        # still held: the next cancellation takes it
                    self.held.appendleft((0.0, request.user, request.booking, request.slot))
                    return
                self.cancelled += kind == "success"
                user.open -= 1
                user.times.discard(request.slot[1:])
                self.cooling.append((now + COOLDOWN, request.slot))
            elif kind == "success" and payload.get("bookingId"):
                self.made += 1
                self.held.append((now + self.hold, request.user, payload["bookingId"], request.slot))
            elif kind == "not_sent" or (kind == "platform_refusal" and status in (429, 500, 503)):
                # Never reached a function: the user and the slot are as they were.
                user.open -= 1
                user.times.discard(request.slot[1:])
                self.free.append(request.slot)
            else:
                # Refused by the application although the slot and the user should have been
                # free, or no clear answer (a timeout, a 502 or 504): the booking may exist.
                # The slot is not used again, and the user makes no more bookings; the clean-up
                # looks at what the user really holds.
                user.unsure = True

    def leftovers(self) -> tuple:
        """([(token, booking id)] still held, [tokens of users whose bookings are not known])."""
        with self._lock:
            return ([(self.users[user].token, booking) for _, user, booking, _ in self.held],
                    [user.token for user in self.users if user.unsure])


# ───────────────────────── sending ─────────────────────────

@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    prefix: str

    @classmethod
    def parse(cls, url: str) -> "Target":
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"{url!r} is not an http(s) URL")
        return cls(parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), parts.path.rstrip("/"))

    @property
    def local(self) -> bool:
        return self.host in ("localhost", "127.0.0.1", "::1")

    def described(self) -> dict:
        """What a result file says about where it was measured. Never the address itself."""
        where = {"api": "<api url>", "target": "local" if self.local else "remote"}
        region = re.search(r"\.execute-api\.([a-z0-9-]+)\.amazonaws\.com$", self.host)
        if region:
            where["region"] = region.group(1)
        return where


class Line:
    """One persistent connection."""

    def __init__(self, target: Target, timeout: float):
        factory = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        self.connection = factory(target.host, target.port, timeout=timeout)
        self.prefix = target.prefix
        self.opened = 0

    def open(self) -> None:
        if self.connection.sock is None:
            self.connection.connect()
            self.opened += 1

    def close(self) -> None:
        self.connection.close()

    def send(self, method: str, path: str, body: dict = None, token: str = "", key: str = "") -> tuple:
        """(status, parsed body, seconds). Status 0 means no answer; the body then says why."""
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if key:
            headers["Idempotency-Key"] = key
        data = json.dumps(body).encode() if body is not None else None
        began = time.perf_counter()
        for second_try in (False, True):
            reused = self.connection.sock is not None
            try:
                self.open()
                self.connection.request(method, self.prefix + path, body=data, headers=headers)
                reply = self.connection.getresponse()
                status, raw = reply.status, reply.read()
                break
            except (http.client.RemoteDisconnected, http.client.CannotSendRequest, BrokenPipeError, ConnectionResetError) as problem:
                # The server closed a connection that had been idle. Nothing was decided, so
                # the request goes out once more on a new one.
                self.close()
                if reused and not second_try:
                    continue
                return 0, {"transport": type(problem).__name__}, time.perf_counter() - began
            except TimeoutError:
                self.close()
                return 0, {"transport": "timeout"}, time.perf_counter() - began
            except Exception as problem:         # anything else that kept the answer from arriving
                self.close()
                return 0, {"transport": type(problem).__name__}, time.perf_counter() - began
        seconds = time.perf_counter() - began
        try:
            parsed = json.loads(raw or b"{}")
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict):
            parsed = {"raw": raw.decode(errors="replace")[:200]}
        return status, parsed, seconds


def wait_until(moment: float) -> None:
    """
    Sleep until `moment` (a time.perf_counter value). One long sleep wakes late by several per
    cent of its length (3 to 5 ms after 50 ms on macOS), which would be added to every latency;
    a few shrinking ones wake within about a tenth of a millisecond.
    """
    while True:
        remaining = moment - time.perf_counter()
        if remaining <= 0:
            return
        time.sleep(remaining * 0.7 if remaining > 0.0005 else remaining)


def allow_open_files(count: int) -> None:
    """Raise this process's limit on open files if it is below what the connections need (256 on macOS)."""
    try:
        import resource
    except ImportError:
        return
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = count + 128
    if soft != resource.RLIM_INFINITY and soft < wanted:
        ceiling = wanted if hard == resource.RLIM_INFINITY else min(wanted, hard)
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (ceiling, hard))
        except (ValueError, OSError):
            pass


class Engine:
    """
    Sends each request when it is due, on a pool of persistent connections, and keeps a Sample
    of each. A request goes to the connection that was used most recently, so at a low rate a
    few connections carry everything and none of them sits idle long enough for the other side
    to close it; the rest are there for when answers slow down or the rate goes up.
    """

    def __init__(self, target: Target, workload: Workload, connections: int, resend: int, timeout: float, max_backlog: float):
        self.workload, self.resend, self.timeout, self.max_backlog = workload, resend, timeout, max_backlog
        self.lines = [Line(target, timeout) for _ in range(connections)]
        self.samples = []
        self.abandon = threading.Event()
        self.peak = 0
        self.origin = self.reached = 0.0      # `reached`: how far into the schedule the run got, in seconds
        self._lock = threading.Lock()
        self._idle = []                       # inboxes of the threads with nothing to do, most recently used last
        self._waiting = deque()               # requests that found every connection busy, oldest first
        self._closing = False
        self._threads = []

    def open(self) -> None:
        """Open every connection before anything is measured."""
        allow_open_files(len(self.lines))
        with ThreadPoolExecutor(8) as pool:      # a few at a time: a small server has a short accept queue
            list(pool.map(Line.open, self.lines))
        self.opened_before = sum(line.opened for line in self.lines)
        self._threads = [threading.Thread(target=self._work, args=(line, queue.SimpleQueue()), daemon=True) for line in self.lines]
        for thread in self._threads:
            thread.start()
        while len(self._idle) < len(self.lines):
            time.sleep(0.01)

    def _hand_over(self, request: Request, phase: int, due: float) -> None:
        with self._lock:
            if self._idle:
                self._idle.pop().put((request, phase, due, False))
                self.peak = max(self.peak, len(self.lines) - len(self._idle))
            else:
                self._waiting.append((request, phase, due, True))
                self.peak = len(self.lines)

    def _next_job(self, inbox):
        """The oldest request that is waiting; otherwise wait to be handed one. None when the run is over."""
        with self._lock:
            if self._waiting:
                return self._waiting.popleft()
            if self._closing:
                return None
            self._idle.append(inbox)
        return inbox.get()

    def _work(self, line: Line, inbox) -> None:
        while True:
            job = self._next_job(inbox)
            if job is None:
                return
            request, phase, due, crowded = job
            began = time.perf_counter()
            if self.abandon.is_set():
                self.workload.done(request, "not_sent", 0, {}, began)
                self.samples.append(
                    Sample(phase, request.operation, due - self.origin, 0.0, True, None, None, None, "not_sent", "not sent", 0, 0))
                continue
            attempts = refusals = 0
            opened = line.opened
            while True:
                attempts += 1
                status, payload, wire = line.send(request.method, request.path, request.body, request.token, request.key)
                if not status or not refused(status, payload):
                    break
                refusals += "code" not in payload
                if attempts > self.resend or self.abandon.is_set():
                    break
                time.sleep(random.uniform(0, min(2.0, 0.1 * 2 ** attempts)))
            finished = time.perf_counter()
            kind, label = classify(request.operation, status, payload)
            self.workload.done(request, kind, status, payload, finished)
            self.samples.append(Sample(
                phase, request.operation, due - self.origin, began - due, crowded, finished - self.origin,
                (finished - due) * 1000, wire * 1000, kind, label, attempts, refusals, line.opened - opened))

    def run(self, due: list, operations) -> str:
        """
        Send the schedule. Returns how it ended: "completed", "interrupted", or why it was cut short.
        """
        usual = sys.getswitchinterval()
        sys.setswitchinterval(0.001)     # the thread that keeps the schedule should not wait long for the others
        warm_up = -min(0.0, due[0][0]) if due else 0.0
        self.origin = time.perf_counter() + 0.2 + warm_up
        ending, handed = "completed", 0
        try:
            for offset, phase in due:
                moment = self.origin + offset
                wait_until(moment)
                now = time.perf_counter()
                with self._lock:
                    oldest = self._waiting[0][2] if self._waiting else now
                if now - oldest > self.max_backlog:
                    ending = (f"cut short {max(0.0, offset):.0f} s into the measured part: requests had been waiting "
                              f"more than {self.max_backlog:.0f} s for a free connection")
                    break
                self._hand_over(self.workload.next(next(operations), now), phase, moment)
                handed, self.reached = handed + 1, offset
            if handed == len(due):
                self._drain(handed, self.timeout + 5)       # the last answers, and whatever is still waiting
        except KeyboardInterrupt:
            ending = "interrupted"
        # From here on a waiting request is recorded as not sent and nothing is sent again.
        self.abandon.set()
        if ending.startswith("cut short"):
            self.samples += [Sample(phase, next(operations), offset, 0.0, True, None, None, None, "not_sent", "not sent", 0, 0)
                             for offset, phase in due[handed:]]
            handed = len(due)
        try:
            self._drain(handed, 5 if ending == "interrupted" else self.timeout + 5)
        except KeyboardInterrupt:
            ending = "interrupted"
        with self._lock:
            self._closing = True
            for inbox in self._idle:
                inbox.put(None)
            self._idle.clear()
        sys.setswitchinterval(usual)
        return ending

    def _drain(self, expected: int, seconds: float) -> None:
        deadline = time.perf_counter() + seconds
        while len(self.samples) < expected and time.perf_counter() < deadline:
            time.sleep(0.05)

    def close(self) -> None:
        for line in self.lines:
            line.close()

    def reopened(self) -> int:
        """Connections that had to be opened again during the run."""
        return sum(line.opened for line in self.lines) - self.opened_before


# ───────────────────────── setup and clean-up ─────────────────────────

def in_parallel(function, items, workers: int) -> list:
    with ThreadPoolExecutor(max(1, workers)) as pool:
        return list(pool.map(function, items))


def set_up(api: str, accounts, rooms, users: int, room_count: int, kept: list, parallel: int, prime: bool) -> tuple:
    """
    Accounts, rooms and, if `kept` is a list, the taken slots, whose bookings are added to it as
    (token, booking id). Returns (tokens, room ids, taken slots). Signing in is
    throttled (20 requests a second on AWS) and costs a password hash, so `parallel` stays small;
    a throttled request is sent again by live_check.
    """
    began = time.perf_counter()
    names = [f"vu-{n}" for n in range(users)]
    in_parallel(accounts.session, names + ["owner"], parallel)
    tokens = [accounts.token(name) for name in names]
    print(f"  {users} accounts registered and signed in ({time.perf_counter() - began:.1f} s)", flush=True)

    made = [rooms.new(f"load {n}") for n in range(room_count)]
    taken = []
    if kept is not None:
        room = rooms.new("load taken")
        days_ahead = DAYS_AHEAD[0]
        for slot in range(TAKEN_SLOTS):
            start, end = slot_on(date.today() + timedelta(days=days_ahead), slot)
            status, booking, _, _ = live_check.book(
                api, accounts.token("holder"), {"spaceId": room, "startTime": start, "endTime": end}, f"{accounts.run}-taken-{slot}")
            assert status in (200, 201), (status, booking)
            kept.append((accounts.token("holder"), booking["bookingId"]))
            taken.append((room, days_ahead, slot))
    print(f"  {len(rooms.made)} rooms created", flush=True)

    if prime:
        began = time.perf_counter()
        statuses = Counter(in_parallel(lambda token: live_check.steady("GET", f"{api}/limits", token=token)[0], tokens, parallel))
        assert set(statuses) == {200}, dict(statuses)
        print(f"  every token used once ({time.perf_counter() - began:.1f} s)", flush=True)
    return tokens, made, taken


def clean_up(api: str, rooms, workload, kept: list, parallel: int) -> int:
    """
    Cancel what the run still holds (and the bookings in `kept`) and delete its rooms. Returns
    the number of the run's own bookings that had to be cancelled here.
    """
    def cancel(item) -> int:
        token, booking = item
        try:
            return live_check.steady("PUT", f"{api}/bookings/{booking}/cancel", token=token)[0] == 200
        except Exception:
            return 0

    def holdings(token) -> list:
        try:
            _, payload, _, _ = live_check.steady("GET", f"{api}/bookings", token=token)
        except Exception:
            return []
        return [(token, b["bookingId"]) for b in payload.get("bookings", [])
                if b.get("status") == "confirmed" and b.get("spaceId") in rooms.made]

    cancelled = 0
    try:
        held, unsure = workload.leftovers() if workload else ([], [])
        for found in in_parallel(holdings, unsure, parallel):
            held += [item for item in found if item not in held]
        cancelled = sum(in_parallel(cancel, held, parallel))
        in_parallel(cancel, kept or [], parallel)
    finally:
        rooms.remove_all()
    return cancelled


# ───────────────────────── the report ─────────────────────────

def client_report(samples: list, engine: Engine) -> dict:
    """Whether this program kept to its schedule."""
    sent = [s for s in samples if s.kind != "not_sent"]
    late = sum(1 for s in sent if s.send_delay * 1000 > LATE_MS)
    share = late / len(sent) if sent else 0.0
    return {
        "connections": len(engine.lines),
        "most_in_flight": engine.peak,
        "send_delay_ms": spread(s.send_delay * 1000 for s in sent),
        "sent_late": late,
        "sent_late_share": round(share, 4),
        "late_for_want_of_a_connection": sum(1 for s in sent if s.crowded and s.send_delay * 1000 > LATE_MS),
        "late_with_connections_free": sum(1 for s in sent if not s.crowded and s.send_delay * 1000 > LATE_MS),
        "not_sent": len(samples) - len(sent),
        "connections_reopened": engine.reopened(),
        "kept_to_schedule": share <= 0.01 and len(sent) == len(samples),
    }


def step_held(step: dict, first: dict = None) -> bool:
    """
    A step held if its answers kept pace with its arrivals (95%), under 1% of its requests were
    refused by the platform, failed or left late, and its p95 is within SLOWDOWN times that of
    `first`, the step at the lowest rate.
    """
    if not step["sent"] or step["not_sent"]:
        return False
    bad = step["platform_refusal"] + step["error"]
    slow = first is not None and step["latency_ms"]["p95"] > SLOWDOWN * first["latency_ms"]["p95"]
    return (step["achieved_per_s"] >= 0.95 * step["intended_per_s"] and not slow
            and bad <= 0.01 * step["sent"] and step["sent_late"] <= 0.01 * step["sent"])


def build_report(samples: list, phases: list, bucket: float) -> dict:
    """Everything the summary prints and the result file holds, from the samples of the measured phases."""
    measured = [s for s in samples if phases[s.phase].measured]
    sent = [s for s in measured if s.kind != "not_sent"]
    total = sum(phase.seconds for phase in phases if phase.measured)
    report = {
        "overall": summarize(measured, (0.0, total)),
        "endpoints": {
            name: dict(summarize([s for s in measured if s.operation == name], (0.0, total)), route=OPERATIONS[name])
            for name in OPERATIONS if any(s.operation == name for s in measured)},
        "steps": [],
        "time_series": {"bucket_seconds": bucket, "buckets": time_series(measured, bucket, total)},
    }
    start = 0.0
    for index, phase in enumerate(phases):
        if not phase.measured or not phase.seconds:
            continue
        window = (start, start + phase.seconds)
        # Answers that arrived during the step, whichever step their requests were due in.
        arrived = sum(1 for s in sent if window[0] <= s.finished < window[1])
        step = dict(summarize([s for s in measured if s.phase == index], window, arrived),
                    label=phase.label, rate=phase.rate, seconds=phase.seconds, starts_at=start)
        step["held"] = step_held(step, report["steps"][0] if report["steps"] else None)
        report["steps"].append(step)
        start += phase.seconds
    return report


def ms(value) -> str:
    if value is None:
        return "-"
    return f"{value:.1f}" if value < 100 else f"{value:,.0f}"


def table(headers: list, rows: list) -> str:
    cells = [[str(cell) for cell in row] for row in [headers] + rows]
    widths = [max(len(row[column]) for row in cells) for column in range(len(headers))]
    return "\n".join("  " + "  ".join(
        cell.ljust(width) if column == 0 else cell.rjust(width) for column, (cell, width) in enumerate(zip(row, widths))
    ).rstrip() for row in cells)


def _row(name: str, part: dict) -> list:
    latency = part["latency_ms"]
    return [name, f"{part['sent']:,}", f"{part['intended_per_s']:.1f}", f"{part['achieved_per_s']:.1f}", f"{part['success']:,}",
            f"{part['expected_refusal']:,}", f"{part['platform_refusal']:,}", f"{part['error']:,}",
            ms(latency["p50"]), ms(latency["p90"]), ms(latency["p95"]), ms(latency["p99"]), ms(latency["max"])]


COLUMNS = ["sent", "due/s", "done/s", "ok", "expected", "platform", "error", "p50", "p90", "p95", "p99", "max"]


def print_report(result: dict) -> None:
    overall, client = result["overall"], result["client"]
    print(f"\n{result['finished'].upper() if result['finished'] != 'completed' else 'Completed'}."
          f" Latency in ms, from the time a request was due to its final answer.\n")
    rows = [_row("all", overall)] + [_row(name, part) for name, part in result["endpoints"].items()]
    print(table(["endpoint"] + COLUMNS, rows))
    print("\n  ok: the intended answer. expected: a refusal the workload asked for. platform: turned away before"
          "\n  any function ran. error: anything else. due/s and done/s: requests due, and answers received, per second.")
    for kind, title in (("expected_refusal", "expected refusals"), ("platform_refusal", "platform refusals"), ("error", "errors")):
        found = {f"{name} {label}": count for name, part in result["endpoints"].items() for label, count in part["answers"][kind].items()}
        listed = ", ".join(f"{label} x {count:,}" for label, count in found.items()) or "none"
        print(f"  {title}: {listed}")
    print(f"  sent again after a platform refusal: {overall['requests_sent_again']:,} requests, {overall['sent_again']:,} extra sends"
          f" (not counted as requests above); {overall['attempts_refused_by_platform']:,} sends refused in all")
    if overall["not_sent"]:
        print(f"  never sent: {overall['not_sent']:,} of the {overall['scheduled']:,} scheduled")

    if len(result["steps"]) > 1:
        print("\nSteps\n")
        print(table(["step"] + COLUMNS + ["late", "held"], [
            _row(step["label"], step) + [f"{step['sent_late']:,}", "yes" if step["held"] else "no"] for step in result["steps"]]))
        rates = [step["rate"] for step in result["steps"] if step["held"]]
        print("\n  held: answers kept pace with arrivals (95%), under 1% were refused by the platform, failed or left late,"
              f"\n  and p95 stayed within {SLOWDOWN:g} times the first step's.")
        print(f"  highest rate that held: {max(rates):g} req/s" if rates else "  no step held")

    series = result["time_series"]
    print(f"\nOver time ({series['bucket_seconds']:g} s buckets; a request counts where it was due, an answer where it arrived)\n")
    print(table(["t (s)", "due/s", "done/s", "p50", "p99", "platform", "errors", "not sent"], [
        [f"{bucket['t']:g}-{bucket['t'] + bucket['seconds']:g}", f"{bucket['scheduled_per_s']:.1f}", f"{bucket['completed_per_s']:.1f}",
         ms(bucket["p50_ms"]), ms(bucket["p99_ms"]),
         f"{bucket['platform_refusals']:,}", f"{bucket['errors']:,}", f"{bucket['not_sent']:,}"] for bucket in series["buckets"]]))

    delay = client["send_delay_ms"]
    print(f"\nThe client: {client['connections']} connections, at most {client['most_in_flight']} in use at once;"
          f" requests left {ms(delay['p50'])} ms (median), {ms(delay['p99'])} ms (p99), {ms(delay['max'])} ms (max) after they were due.")
    if client["kept_to_schedule"]:
        print(f"  It kept to the schedule: {client['sent_late']:,} requests ({client['sent_late_share']:.2%})"
              f" left more than {LATE_MS:g} ms late.")
    else:
        print(f"  IT DID NOT KEEP TO THE SCHEDULE: {client['sent_late']:,} requests ({client['sent_late_share']:.1%}) left more than"
              f" {LATE_MS:g} ms late, {client['not_sent']:,} were never sent.")
        print(f"  {client['late_for_want_of_a_connection']:,} of the late ones found every connection busy: answers were coming"
              " back more slowly than requests fell due.")
        print(f"  {client['late_with_connections_free']:,} were late although connections were free: this program, or the machine"
              " it runs on, fell behind.")
        print("  Their latency still runs from when they were due, but the server was offered less at a time than the schedule says.")
    if overall["opened_a_connection"]:
        print(f"  {overall['opened_a_connection']:,} requests had to open a connection first (the other side had closed an idle one,"
              " or an answer had timed out); their latency includes that.")
    work = result["workload"]
    print(f"The workload, warm-up included: {work['bookings_made']:,} bookings made, {work['bookings_cancelled']:,} cancelled"
          f" during the run, {work['cancelled_in_clean_up']:,} in the clean-up.")
    for operation, count in work["sent_as_a_read_instead"].items():
        print(f"  {count:,} `{operation}` arrivals had nothing to work on and were sent as `{FALLBACK[operation]}` instead.")


# ───────────────────────── run ─────────────────────────

def build_phases(arguments) -> list:
    """The measured phases a command line asks for, preceded by the warm-up."""
    if arguments.steps:
        if arguments.rate or arguments.spike:
            raise ValueError("--steps goes with --step-duration, not with --rate or --spike")
        phases = [Phase(f"{float(rate):g} req/s", float(rate), arguments.step_duration) for rate in arguments.steps.split(",")]
    elif arguments.rate and arguments.spike:
        if not 0 < arguments.spike_duration < arguments.duration:
            raise ValueError("--spike-duration must be shorter than --duration")
        side = (arguments.duration - arguments.spike_duration) / 2
        phases = [Phase("before the spike", arguments.rate, side), Phase("spike", arguments.spike, arguments.spike_duration),
                  Phase("after the spike", arguments.rate, side)]
    elif arguments.rate:
        phases = [Phase(f"{arguments.rate:g} req/s", arguments.rate, arguments.duration)]
    else:
        raise ValueError("give --rate R --duration S, or --steps R1,R2,... --step-duration S")
    if any(phase.rate <= 0 or phase.seconds <= 0 for phase in phases):
        raise ValueError("rates and durations must be positive")
    peak, total = max(phase.rate for phase in phases), sum(phase.seconds for phase in phases)
    if peak > arguments.max_rate:
        raise ValueError(f"{peak:g} requests a second is above the limit of {arguments.max_rate:g}; "
                         f"pass --max-rate {peak:g} if that is what you mean")
    if total > arguments.max_seconds:
        raise ValueError(f"{total:g} seconds is above the limit of {arguments.max_seconds:g}; "
                         f"pass --max-seconds {total:g} if that is what you mean")
    if arguments.warmup > 0:
        phases.insert(0, Phase("warm-up", phases[0].rate, arguments.warmup, measured=False))
    return phases


def countdown(target: Target, skip: bool) -> None:
    if target.local or skip:
        return
    print("\nThis is not a local address. Starting in 5 seconds; Ctrl-C to stop.", flush=True)
    time.sleep(5)


def run(arguments) -> dict:
    target = Target.parse(arguments.api)
    phases = build_phases(arguments)
    weights = parse_mix(arguments.mix)
    due = schedule(phases, arguments.arrivals, random.Random(arguments.seed))
    planned = sum(1 for _, phase in due if phases[phase].measured)
    peak = max(phase.rate for phase in phases)
    need = sizing(peak, weights, arguments.hold)
    users = arguments.users or max(need["users"], min(300, max(30, math.ceil(2 * peak))))
    room_count = arguments.rooms or max(4, need["rooms"])
    if "book" in weights and (users < need["users"] or room_count < need["rooms"]):
        raise ValueError(f"at {peak:g} requests a second this mix needs at least {need['users']} users and {need['rooms']} rooms "
                         "to stay inside the per-user limits and keep finding free slots")
    connections = arguments.connections or min(512, max(32, math.ceil(4 * peak)))
    total_weight = sum(weights.values())
    measured_seconds = sum(phase.seconds for phase in phases if phase.measured)

    print(f"target       {arguments.api}  (shown here only; the result file does not contain it)")
    print("schedule     " + ", ".join(f"{phase.label} for {phase.seconds:g} s"
                                      f"{'' if phase.measured else f' at {phase.rate:g} req/s (not measured)'}"
                                      for phase in phases) + f"; {arguments.arrivals} arrivals")
    again = f"sent again up to {arguments.resend} times" if arguments.resend else "not sent again"
    print(f"requests     {planned:,} in the measured {measured_seconds:g} s, {len(due) - planned:,} in the warm-up;"
          f" one the platform refuses is {again}")
    print("mix          " + ", ".join(f"{name} {weight / total_weight:.0%}" for name, weight in weights.items()))
    extra = 1 + ("contend" in weights)       # the rooms' owner, and the holder of the taken slots
    print(f"setup        {users + extra} accounts ({2 * (users + extra)} sign-up and sign-in requests, {arguments.setup_parallel}"
          f" at a time), {room_count + ('contend' in weights)} rooms, {connections} connections")
    if weights.get("book", 0) > weights.get("cancel", 0):
        print("note         bookings outweigh cancellations: users will fill up, and bookings will then be sent as reads")
    countdown(target, arguments.yes)

    api = arguments.api
    accounts = live_check.Accounts(api, uuid.uuid4().hex[:8])
    rooms = live_check.Rooms(api, accounts)
    workload = engine = None
    kept = [] if "contend" in weights else None
    cancelled = 0
    print("\nsetting up ...", flush=True)
    try:
        tokens, made, taken = set_up(api, accounts, rooms, users, room_count, kept, arguments.setup_parallel, arguments.prime)
        workload = Workload(tokens, made, taken, accounts.run, arguments.hold, arguments.seed)
        engine = Engine(target, workload, connections, arguments.resend, arguments.timeout, arguments.max_backlog)
        engine.open()
        print(f"  {connections} connections open\nrunning ({sum(phase.seconds for phase in phases):g} s) ...", flush=True)
        ending = engine.run(due, interleave(weights))
    finally:
        print("cleaning up ...", flush=True)
        if engine:
            reopened = engine.reopened()
            engine.close()
        cancelled = clean_up(api, rooms, workload, kept, arguments.setup_parallel)
    samples = list(engine.samples)
    if ending == "interrupted":
        # Report the part that ran, with rates over the time it covered.
        phases = clipped(phases, engine.reached + 1e-6)      # the last request sent is inside
        if not any(phase.measured and phase.seconds for phase in phases):
            print("\nInterrupted before the measured part began; nothing to report.")
            return {"tool": "bench.load_test run", **target.described(), "run": accounts.run, "finished": "interrupted in the warm-up"}
    result = {
        "tool": "bench.load_test run", **target.described(), "run": accounts.run,
        "at": datetime.now().isoformat(timespec="seconds"), "finished": ending,
        "settings": {
            "phases": [{"label": p.label, "rate": p.rate, "seconds": p.seconds, "measured": p.measured} for p in phases],
            "arrivals": arguments.arrivals, "mix": weights, "users": users, "rooms": len(rooms.made), "connections": connections,
            "resend": arguments.resend, "timeout_s": arguments.timeout, "hold_s": arguments.hold, "seed": arguments.seed,
            "tokens_used_before_the_run": arguments.prime,
            "late_ms": LATE_MS,
        },
        "planned_requests": planned,
        **build_report(samples, phases, arguments.bucket),
        "client": dict(client_report([s for s in samples if phases[s.phase].measured], engine), connections_reopened=reopened),
        "workload": {"bookings_made": workload.made, "bookings_cancelled": workload.cancelled, "cancelled_in_clean_up": cancelled,
                     "sent_as_a_read_instead": dict(workload.fallbacks)},
    }
    print_report(result)
    return result


# ───────────────────────── cold-auth ─────────────────────────

READING = [
    "What the comparison can show. The cases differ in one thing at a time. `cached, one at a time` against `never used, one at a "
    "time` is the cost of running the authorizer when an instance of it is ready. `cached, K at once (later)` against `never used, "
    "K at once (first)` is the cost of the authorizer having to run K times at the same moment when it has one instance: the "
    "function behind the route already has K instances from the cached bursts, and the route, the connections and the concurrency "
    "are the same. If starting instances is what costs, one request of that first burst (the one that got the existing instance) "
    "is about as fast as a later burst and the others are slow together. `never used, K at once (later)` is that concurrency once "
    "the authorizer's instances exist. The public route shows the same request patterns with no authorizer in the path at all.",
    "What it can not show. The client sees only total time. That the extra time of the first burst is spent starting new "
    "authorizer instances and reading the signing key is an inference from when it appears and when it does not; the proof is "
    "`Init Duration` in the authorizer's log for those requests. There is one cold burst per run: once the instances exist they "
    "stay for minutes, so repeat the run after the deployment has been idle (or with more tokens) rather than trusting one. If the "
    "authorizer already had K instances when the run started, the first burst looks like the later ones and shows nothing. Requests "
    "the platform refused (an account with fewer than K free executions) are listed, not timed.",
]


def cold_auth(arguments) -> dict:
    """
    What the authorizer adds to a request. The same protected read (GET /limits) is timed:

      cached, one at a time          a token the authorizer has already answered for: it is not run
      never used, one at a time      it runs, on an instance that is ready
      cached, K at once              K requests in the same instant, authorizer not run. The first
                                     such burst makes the function behind the route start K
                                     instances; the later ones are the comparison for the next case
      never used, K at once, first   the authorizer has to run K times at once and has one instance
      never used, K at once, later   the same, once those instances exist
      public route                   GET /spaces/{id}/availability, which has no authorizer, one at
                                     a time and K at once: the cost of the pattern itself

    Every request goes over a connection that is already open and was used a moment before, so no
    handshake is in any number. One account per token: a token is new only the first time.
    """
    target = Target.parse(arguments.api)
    count, rounds, repeats = arguments.tokens, arguments.rounds, arguments.samples
    if count > arguments.max_tokens:
        raise ValueError(f"{count} simultaneous requests is above the limit of {arguments.max_tokens}; "
                         f"pass --max-tokens {count} if that is what you mean")
    people = count * (rounds + 2)
    requests = 2 * repeats + 2 * count + 3 + 2 * count * (3 * rounds + 5)     # each burst also touches its connections first
    print(f"target       {arguments.api}  (shown here only; the result file does not contain it)")
    print(f"plan         {people} accounts ({2 * people} sign-up and sign-in requests), then about {requests:,} requests,"
          f" at most {count} at the same time")
    countdown(target, arguments.yes)

    accounts = live_check.Accounts(arguments.api, uuid.uuid4().hex[:8])
    names = [f"cold-{n}" for n in range(people)]
    print("\nsetting up ...", flush=True)
    in_parallel(accounts.session, names, arguments.setup_parallel)
    tokens = [accounts.token(name) for name in names]
    known, after, fresh = tokens[:count], tokens[count:2 * count], tokens[2 * count:]
    lines = [Line(target, arguments.timeout) for _ in range(count)]
    day = date.today() + timedelta(days=DAYS_AHEAD[0])
    public, protected = f"/spaces/{uuid.uuid4()}/availability?date={day}", f"/limits?date={day}"
    cases, pool = {}, ThreadPoolExecutor(count)

    def record(name: str, operation: str, replies: list) -> None:
        case = cases.setdefault(name, {"latency_ms": [], "not_timed": Counter()})
        for status, payload, seconds in replies:
            kind, label = classify(operation, status, payload)
            if kind == "success":
                case["latency_ms"].append(round(seconds * 1000, 1))
            else:
                case["not_timed"][label] += 1

    def one_at_a_time(path: str, with_tokens: list) -> list:
        return [lines[0].send("GET", path, token=token) for token in with_tokens]

    def at_once(path: str, with_tokens: list) -> list:
        for line in lines:                       # make sure every connection is alive, off the clock
            line.send("GET", public)
        released = []
        barrier = threading.Barrier(count, action=lambda: released.append(time.perf_counter()))

        def one(n: int):
            barrier.wait()
            status, payload, _ = lines[n].send("GET", path, token=with_tokens[n])
            return status, payload, time.perf_counter() - released[0]      # from the common instant

        replies = list(pool.map(one, range(count)))
        time.sleep(1)
        return replies

    try:
        print("measuring ...", flush=True)
        at_once(public, [""] * count)            # opens the connections and starts the public function
        one_at_a_time(public, [""] * 3)
        record("public route, one at a time", "availability", one_at_a_time(public, [""] * repeats))
        for _ in range(rounds + 1):
            record(f"public route, {count} at once", "availability", at_once(public, [""] * count))

        first_use = time.perf_counter()
        record("first request with a token (may start the authorizer and the function)", "limits", one_at_a_time(protected, known[:1]))
        record("never used, one at a time", "limits", one_at_a_time(protected, known[1:]))
        record("cached, one at a time", "limits", one_at_a_time(protected, [known[n % count] for n in range(repeats)]))
        record(f"cached, {count} at once, first (the function starts instances)", "limits", at_once(protected, known))
        at_once(protected, known)
        for _ in range(rounds + 1):
            record(f"cached, {count} at once, later", "limits", at_once(protected, known))
        record(f"never used, {count} at once, first (the authorizer starts instances)", "limits", at_once(protected, fresh[:count]))
        for n in range(1, rounds):
            record(f"never used, {count} at once, later", "limits", at_once(protected, fresh[n * count:(n + 1) * count]))
        record("never used, one at a time, after the bursts", "limits", one_at_a_time(protected, after))
        cache_age = time.perf_counter() - first_use
    finally:
        pool.shutdown(wait=False)
        for line in lines:
            line.close()

    later, first = f"cached, {count} at once, later", f"never used, {count} at once, first (the authorizer starts instances)"
    rows = []
    for name, case in cases.items():
        values = case["latency_ms"] = sorted(case["latency_ms"])
        case.update(n=len(values), min=values[0] if values else None, **spread(values), not_timed=dict(case["not_timed"]))
        rows.append([name, case["n"], ms(case["min"]), ms(case["p50"]), ms(case["p90"]), ms(case["max"]),
                     ", ".join(f"{label} x {n}" for label, n in case["not_timed"].items()) or "-"])
    print("\nLatency in ms of GET /limits (and of the public route), over connections that were already open.\n")
    print(table(["case", "n", "min", "p50", "p90", "max", "not timed"], rows))

    def difference(name: str, cached: str):
        """The gap between two cases' medians, next to how much the cached one varies with nothing changed."""
        a, b = cases.get(name), cases.get(cached)
        if not a or not b or not a["n"] or not b["n"]:
            return None
        gap, varies = round(a["p50"] - b["p50"], 1), round(b["p90"] - b["min"], 1)
        return {"ms": gap, "cached_case_varies_by_ms": varies, "beyond_that": abs(gap) > varies}

    differences = {
        "authorizer_with_an_instance_ready": difference("never used, one at a time", "cached, one at a time"),
        "authorizer_starting_instances": difference(first, later),
        "authorizer_at_once_with_instances": difference(f"never used, {count} at once, later", later),
    }
    print(f"\nThe first burst of never-used tokens, request by request: {', '.join(ms(v) for v in cases[first]['latency_ms'])}")
    print("\nDifferences of medians. Next to each, how much the cached case it is compared with varies with nothing"
          "\nchanged (its minimum to its p90). A difference smaller than that is not evidence of anything.\n")
    print(table(["", "difference", "cached varies by", ""], [
        [text, "-" if found is None else f"{found['ms']:+,.1f} ms",
         "-" if found is None else f"{found['cached_case_varies_by_ms']:,.1f} ms",
         "" if found is None else "larger: a difference" if found["beyond_that"] else "smaller: no difference shown"]
        for text, found in (
            ("authorizer with an instance ready (never used - cached, one at a time)", differences["authorizer_with_an_instance_ready"]),
            (f"authorizer starting instances (first never-used burst - cached bursts of {count})",
             differences["authorizer_starting_instances"]),
            (f"authorizer at once, instances exist (later never-used bursts - cached bursts of {count})",
             differences["authorizer_at_once_with_instances"]))]))
    notes = list(READING)
    if target.local:
        notes.append("This was a local server: it runs the authorizer on every protected request (no cache) and has no instances "
                     "to start, so cached and never-used tokens cost the same here. A local run only checks the experiment itself.")
    if cache_age > 270:
        notes.append(f"The cached tokens were in use for {cache_age:.0f} s; the authorizer's cache lasts 300 s, so the cached "
                     "cases may include authorizer runs. Use fewer tokens or samples.")
    for note in notes:
        print("\n" + textwrap.fill(note, 100))
    return {"tool": "bench.load_test cold-auth", **target.described(), "run": accounts.run,
            "at": datetime.now().isoformat(timespec="seconds"),
            "settings": {"tokens_at_once": count, "bursts_of_new_tokens": rounds, "samples": repeats},
            "cases": cases, "differences": differences, "reading": notes}


# ───────────────────────── command line ─────────────────────────

def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip(), formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = top.add_subparsers(dest="command", required=True)

    def common(command):
        # There is no default address and none is read from the environment: the target is always typed out.
        command.add_argument("api", help="base URL of the API, without a trailing slash")
        command.add_argument("--out", default="", help="write the full result here as JSON (the URL is not written)")
        command.add_argument("--timeout", type=float, default=30.0, help="seconds to wait for an answer")
        command.add_argument("--setup-parallel", type=int, default=8, help="sign-ups and sign-ins at a time (they are throttled at 20/s)")
        command.add_argument("--yes", action="store_true", help="do not wait five seconds before a run against a non-local address")

    load = commands.add_parser("run", help="sustained load: steady, a staircase, or a spike")
    common(load)
    load.add_argument("--rate", type=float, default=0.0, help="requests per second")
    load.add_argument("--duration", type=float, default=60.0, help="seconds")
    load.add_argument("--steps", default="", help="rates of a staircase, e.g. 5,10,20,40,80")
    load.add_argument("--step-duration", type=float, default=60.0, help="seconds per step")
    load.add_argument("--spike", type=float, default=0.0, help="rate of a spike in the middle of a --rate run")
    load.add_argument("--spike-duration", type=float, default=20.0)
    load.add_argument("--warmup", type=float, default=10.0, help="seconds at the first rate before the measurement")
    load.add_argument("--prime", action="store_true",
                      help="use every token once during the setup, so that no authorizer run falls in a short measurement")
    load.add_argument("--mix", default=DEFAULT_MIX, help=f"weights of the operations (default {DEFAULT_MIX})")
    load.add_argument("--arrivals", choices=("uniform", "poisson"), default="uniform")
    load.add_argument("--users", type=int, default=0, help="virtual users (default: twice the peak rate, between 30 and 300)")
    load.add_argument("--rooms", type=int, default=0, help="rooms to book in (default: as many as the bookings need, at least 4)")
    load.add_argument("--connections", type=int, default=0, help="persistent connections (default: four times the peak rate)")
    load.add_argument("--resend", type=int, default=0,
                      help="times a request refused by the platform is sent again with the same key (default: never)")
    load.add_argument("--hold", type=float, default=2.0, help="seconds a booking is kept before it may be cancelled")
    load.add_argument("--max-backlog", type=float, default=30.0, help="stop when requests wait this long for a free connection")
    load.add_argument("--bucket", type=float, default=10.0, help="seconds per bucket of the time series")
    load.add_argument("--seed", type=int, default=1)
    load.add_argument("--max-rate", type=float, default=100.0, help="refuse a higher rate than this unless it is raised")
    load.add_argument("--max-seconds", type=float, default=900.0, help="refuse a longer run than this unless it is raised")
    load.set_defaults(function=run)

    cold = commands.add_parser("cold-auth", help="what the authorizer adds: cached, running, and starting")
    common(cold)
    cold.add_argument("--tokens", type=int, default=8, help="K: requests sent at the same instant (keep below the account's concurrency)")
    cold.add_argument("--rounds", type=int, default=3, help="bursts of never-used tokens; only the first finds the authorizer cold")
    cold.add_argument("--samples", type=int, default=30, help="requests in each one-at-a-time case")
    cold.add_argument("--max-tokens", type=int, default=50, help="refuse a larger K than this unless it is raised")
    cold.set_defaults(function=cold_auth)
    return top


def main(argv: list = None) -> int:
    arguments = parser().parse_args(argv)
    arguments.api = arguments.api.rstrip("/")
    try:
        result = arguments.function(arguments)
    except ValueError as problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    if arguments.out:
        Path(arguments.out).parent.mkdir(parents=True, exist_ok=True)
        with open(arguments.out, "w") as out:
            json.dump(result, out, indent=2)
        print(f"result written to {arguments.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
