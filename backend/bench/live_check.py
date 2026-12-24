"""
Checks against a running API (deployed on AWS, or `python -m local.server`), over HTTP.

    python -m bench.live_check https://<api-id>.execute-api.<region>.amazonaws.com/prod

  access       no token, a forged token, someone else's booking: all refused, and only the web
               app's origin (--origin) may read the answers; a password change revokes the old
               token (how long that takes is the authorizer's cache period)
  recovery     asking for a reset link is answered the same, after about the same time, for an
               address with an account and one without; a made-up link is refused
  contention   CLIENTS simultaneous requests for one free slot, ROUNDS times: one success each
  idempotency  the same request sent 10 times at once with one Idempotency-Key: one booking
  limits       one user asks for twelve rooms at once: no more than the limits allow
  waitlist     cancel a booking someone is waiting for: time until their offer appears
  presence     check in with the code a room's display would show, and without it
  release      book the slot that is running now and never check in: delay between the check-in
               deadline and the booking being released (takes the grace period, 5 minutes)
  site         only with --site <the web app's address>: the pages load, the API answers under
               /api, signing in there gives a cookie scripts can not read instead of a token,
               and that cookie changes things only for requests from the web app itself

It behaves like any other client: it registers its own accounts (with a password made up for
the run), signs in, and creates the rooms it books. Uses only the standard library. The rooms
are deleted at the end; the accounts and bookings stay.

Its accounts have addresses that do not exist (`...@check.example`). Run it against a deployment
without `mailFrom`: with a sender configured every registration would be mailed a confirmation
that bounces, and where a confirmed address is required to book, most checks would be refused.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import random
import secrets
import statistics
import struct
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# Appointment times are the venue's wall clock; this must be the deployment's VENUE_TIMEZONE.
VENUE = ZoneInfo(os.environ.get("VENUE_TIMEZONE", "America/Los_Angeles"))

CLIENTS = 50
ROUNDS = 20
PASSWORD = secrets.token_urlsafe(18)      # one made-up password for every account of this run
# Where the web app is served (--origin). The default is what a deployment allows when it was
# not told: the frontend's dev server.
ORIGIN = "http://localhost:5173"
ELSEWHERE = "https://not-the-web-app.example"


def call(method: str, url: str, body=None, headers=None, token: str = ""):
    """(status, parsed body, seconds, response headers)."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", **(headers or {})}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    for attempt in range(4):
        began = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                status, payload, sent = reply.status, reply.read(), dict(reply.headers.items())
        except urllib.error.HTTPError as error:
            status, payload, sent = error.code, error.read(), dict(error.headers.items())
        except urllib.error.URLError:
            # The connection could not be made or the request could not be sent (a failed
            # handshake, a reset): nothing was decided, so it is sent again. A timeout while
            # waiting for the answer is not caught here, because the request may have run.
            if attempt == 3:
                raise
            time.sleep(1 + attempt)
            continue
        break
    try:
        parsed = json.loads(payload or b"{}")
    except ValueError:
        parsed = {"raw": payload.decode(errors="replace")[:200]}
    return status, parsed, time.perf_counter() - began, sent


def venue_now() -> datetime:
    """What the venue's clock shows now, as appointment times are written (no offset)."""
    return datetime.now(VENUE).replace(tzinfo=None)


def instant(text: str) -> datetime:
    """A stored instant ("2026-04-20T16:05:00Z")."""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def allowed_origin(sent: dict) -> str:
    """The origin an answer's headers allow to read it, or ""."""
    return next((value for name, value in sent.items() if name.lower() == "access-control-allow-origin"), "")


def refused(status: int, payload: dict) -> bool:
    """
    The request was turned away without being decided, so it is safe to send again: the platform
    throttled it before a function ran (an answer without one of our error codes), or our own
    code reported that too many writers were on the same items.
    """
    if payload.get("code") == "BUSY" or status in (502, 504):
        return True
    return status in (429, 500, 503) and "code" not in payload


def steady(method: str, url: str, body=None, token: str = "", headers=None):
    """`call`, repeated while the request is refused. Returns (status, body, seconds, attempts)."""
    for attempt in range(1, 13):
        status, payload, seconds, _ = call(method, url, body, headers, token)
        if not refused(status, payload):
            break
        time.sleep(random.uniform(0, min(2.0, 0.1 * 2 ** attempt)))
    return status, payload, seconds, attempt


class Accounts:
    """Registers and signs in the people of this run, once each."""

    def __init__(self, api: str, run: str):
        self.api, self.run = api, run
        self._lock = threading.Lock()
        self._sessions = {}

    def email(self, name: str) -> str:
        return f"{name}-{self.run}@check.example"

    def sign_in(self, name: str, password: str = "") -> dict:
        status, session, _, _ = steady(
            "POST", f"{self.api}/users/login", {"email": self.email(name), "password": password or PASSWORD})
        assert status == 200, (status, session)
        return session

    def session(self, name: str) -> dict:
        with self._lock:
            known = self._sessions.get(name)
        if known:
            return known
        status, body, _, _ = steady(
            "POST", f"{self.api}/users/register", {"name": name, "email": self.email(name), "password": PASSWORD})
        assert status in (201, 409), (status, body)
        session = self.sign_in(name)
        with self._lock:
            self._sessions[name] = session
        return session

    def token(self, name: str) -> str:
        return self.session(name)["token"]

    def prepare(self, names: list) -> None:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(self.session, names))


class Rooms:
    """The rooms this run books, created as an ordinary user and removed at the end."""

    def __init__(self, api: str, accounts: Accounts):
        self.api, self.accounts, self.made = api, accounts, []

    def new(self, label: str) -> str:
        status, space, _, _ = steady(
            "POST", f"{self.api}/spaces", {"name": f"check {label} {self.accounts.run}", "type": "Study Room", "capacity": 4},
            token=self.accounts.token("owner"))
        assert status == 201, (status, space)
        self.made.append(space["spaceId"])
        return space["spaceId"]

    def remove_all(self) -> None:
        for space in self.made:
            steady("DELETE", f"{self.api}/spaces/{space}", token=self.accounts.token("owner"))


def book(api: str, token: str, body: dict, key: str):
    """POST /bookings with an Idempotency-Key, which is what makes sending it again safe."""
    return steady("POST", f"{api}/bookings", body, token, {"Idempotency-Key": key})


def holding(api: str, token: str, space: str, start: str) -> int:
    """How many bookings of this user hold the slot, according to the server."""
    _, payload, _, _ = steady("GET", f"{api}/bookings", token=token)
    return sum(1 for b in payload.get("bookings", [])
               if b["spaceId"] == space and b["startTime"] == start and b["status"] in ("confirmed", "checked_in"))


def slot_on(day: date, index: int):
    def clock(i):
        return f"{day}T{9 + i // 2:02d}:{'30' if i % 2 else '00'}:00"
    return clock(index), clock(index + 1)


def running_slot():
    now = venue_now()
    minutes = (now.hour * 60 + now.minute) // 30 * 30
    start = now.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)
    return start.strftime("%Y-%m-%dT%H:%M:%S"), (start + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%S")


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def spread(values) -> dict:
    return {"p50": round(percentile(values, 0.5), 1), "p95": round(percentile(values, 0.95), 1),
            "p99": round(percentile(values, 0.99), 1)}


# ───────────────────────── the checks ─────────────────────────

def access(api: str, accounts: Accounts, rooms: Rooms) -> dict:
    space = rooms.new("access")
    start, end = slot_on(venue_now().date() + timedelta(days=2), 0)
    alice, bob = accounts.session("alice"), accounts.session("bob")
    slot = {"spaceId": space, "startTime": start, "endTime": end}
    result = {}

    status, _, _, sent = call("GET", f"{api}/bookings", headers={"Origin": ORIGIN})
    result["no_token"] = status
    # A browser shows the page this answer only if the answer names the page's origin, so the
    # web app can tell that its session ended. The same must hold for an answer from a function.
    result["no_token_answer_has_cors_header"] = allowed_origin(sent) == ORIGIN
    result["function_answer_has_cors_header"] = allowed_origin(call("GET", f"{api}/spaces", headers={"Origin": ORIGIN})[3]) == ORIGIN
    # And a page from anywhere else must not be let in, by API Gateway or by a function.
    elsewhere = [allowed_origin(call("GET", f"{api}{path}", headers={"Origin": ELSEWHERE})[3]) for path in ("/bookings", "/spaces")]
    result["another_origin_is_allowed"] = any(value in (ELSEWHERE, "*") for value in elsewhere)
    forged = alice["token"].rsplit(".", 1)[0] + "." + "A" * 43
    result["forged_token"] = call("GET", f"{api}/bookings", token=forged)[0]
    result["unsigned_token"] = call("GET", f"{api}/bookings", token=alice["token"].rsplit(".", 1)[0] + ".")[0]

    status, booking, _, _ = book(api, alice["token"], dict(slot, userId=bob["userId"]), f"{accounts.run}-access")
    result["booking_belongs_to_the_signed_in_user"] = status == 201 and booking.get("userId") == alice["userId"]
    booking_id = booking["bookingId"]
    result["someone_elses_booking"] = {
        "read": steady("GET", f"{api}/bookings/{booking_id}", token=bob["token"])[0],
        "cancel": steady("PUT", f"{api}/bookings/{booking_id}/cancel", token=bob["token"])[0],
        "list": steady("GET", f"{api}/bookings?userId={alice['userId']}", token=bob["token"])[0],
        "list_by_room": steady("GET", f"{api}/bookings?spaceId={space}&date={start[:10]}", token=bob["token"])[0],
    }
    result["someone_elses_room"] = steady("PUT", f"{api}/spaces/{space}", {"name": "mine"}, token=bob["token"])[0]
    result["analytics_as_a_normal_user"] = steady("GET", f"{api}/analytics", token=bob["token"])[0]
    result["own_booking_cancel"] = steady("PUT", f"{api}/bookings/{booking_id}/cancel", token=alice["token"])[0]

    timings = [call("POST", f"{api}/users/login", {"email": accounts.email("alice"), "password": PASSWORD})[2] * 1000
               for _ in range(4)]
    result["sign_in_ms"] = {"median": round(statistics.median(timings), 1), "max": round(max(timings), 1)}
    wrong = [call("POST", f"{api}/users/login", {"email": accounts.email("bob"), "password": f"wrong-{n}"})[0]
             for n in range(7)]
    result["seven_wrong_passwords"] = wrong

    # Changing the password must end the old token's life. The authorizer's answer is cached
    # per token, so on AWS that takes up to the cache period.
    carol = accounts.session("carol")
    new_password = secrets.token_urlsafe(18)
    status, body, _, _ = steady("PUT", f"{api}/users/{carol['userId']}",
                                {"currentPassword": PASSWORD, "newPassword": new_password}, token=carol["token"])
    result["password_change"] = status
    began = time.perf_counter()
    revoked_after = None
    while time.perf_counter() - began < 400:
        if call("GET", f"{api}/bookings", token=carol["token"])[0] == 401:
            revoked_after = round(time.perf_counter() - began, 1)
            break
        time.sleep(5)
    result["old_token_refused_after_seconds"] = revoked_after
    result["new_password_signs_in"] = call(
        "POST", f"{api}/users/login", {"email": accounts.email("carol"), "password": new_password})[0]
    return result


def recovery(api: str, accounts: Accounts, rooms: Rooms) -> dict:
    """What can be seen of password recovery without reading anyone's mail."""
    dave = accounts.session("dave")
    result, answers, seconds = {}, {}, {}
    # Three each: an account is sent no more reset mails than that in an hour.
    for who, email in (("known", accounts.email("dave")), ("unknown", accounts.email("nobody"))):
        replies = [steady("POST", f"{api}/users/password-reset", {"email": email}) for _ in range(3)]
        answers[who] = {(status, json.dumps(payload, sort_keys=True)) for status, payload, _, _ in replies}
        seconds[who] = round(statistics.median(reply[2] for reply in replies), 3)
    result["same_answer_for_known_and_unknown"] = answers["known"] == answers["unknown"] and len(answers["known"]) == 1
    result["answer"] = sorted(answers["known"])[0][0]
    result["median_seconds"] = seconds
    status, payload, _, _ = steady(
        "POST", f"{api}/users/password-reset/confirm", {"token": f"{dave['userId']}.{'A' * 43}", "newPassword": PASSWORD})
    result["made_up_link"] = [status, payload.get("code")]
    result["old_password_still_signs_in"] = accounts.sign_in("dave")["userId"] == dave["userId"]
    status, payload, _, _ = steady("POST", f"{api}/users/verify-email/resend", token=dave["token"])
    result["send_confirmation_again"] = [status, payload.get("code", payload.get("sent"))]
    return result


def cookie_of(sent: dict):
    """(name, value, attributes in lower case) of the cookie an answer sets, or ("", "", set())."""
    header = next((value for name, value in sent.items() if name.lower() == "set-cookie"), "")
    first, *rest = [part.strip() for part in header.split(";")]
    name, _, value = first.partition("=")
    return name, value, {part.lower() for part in rest}


def site(api: str, accounts: Accounts, rooms: Rooms) -> dict:
    """The web app's address: the pages, the API under /api, and the session cookie."""
    if not SITE:
        return {"skipped": "give the web app's address with --site"}
    result = {}
    own, erin = {"Origin": SITE}, accounts.session("erin")

    def is_page(path: str) -> bool:
        status, body, _, sent = call("GET", f"{SITE}{path}")
        kind = next((value for name, value in sent.items() if name.lower() == "content-type"), "")
        return status == 200 and kind.startswith("text/html") and body.get("raw", "").lower().startswith("<!doctype html")

    result["pages_load"] = {path: is_page(path) for path in ("/", "/bookings", "/spaces/some-room", "/reset-password")}
    status, body, _, sent = call("GET", f"{SITE}/api/no/such/route")
    result["unknown_api_route_is_not_answered_with_a_page"] = status in (403, 404) and "raw" not in body
    headers = {name.lower(): value for name, value in call("GET", f"{SITE}/")[3].items()}
    policy = headers.get("content-security-policy", "")
    result["page_headers"] = {
        "only_own_scripts": "script-src 'self';" in policy and "unsafe" not in policy,
        "https_only": "max-age=" in headers.get("strict-transport-security", ""),
        "not_in_a_frame": headers.get("x-frame-options") == "DENY",
    }
    result["spaces_through_the_site"] = call("GET", f"{SITE}/api/spaces")[0]

    # Signing in as the web app does: the session comes as a cookie, the answer has no token.
    status, body, _, sent = steady_headers(
        "POST", f"{SITE}/api/users/login",
        {"email": accounts.email("erin"), "password": PASSWORD, "session": "cookie"}, own)
    name, value, flags = cookie_of(sent)
    result["sign_in"] = status
    result["answer_has_a_token"] = "token" in body
    result["cookie"] = {"name": name, "flags": sorted(flag for flag in flags if not flag.startswith("max-age"))}
    cookie = {"Cookie": f"{name}={value}"}

    result["read_with_cookie"] = call("GET", f"{SITE}/api/bookings", headers=cookie)[0]
    result["read_without_cookie"] = call("GET", f"{SITE}/api/bookings")[0]
    result["cookie_at_the_api_address"] = call("GET", f"{api}/bookings", headers=cookie)[0]
    result["token_through_the_site"] = call("GET", f"{SITE}/api/bookings", token=erin["token"])[0]

    # Changing something with the cookie: only a request that names the site as its origin.
    change = {"name": "erin (renamed)"}
    profile = f"{SITE}/api/users/{erin['userId']}"
    for label, origin in (("no_origin", {}), ("another_site", {"Origin": ELSEWHERE}), ("the_site", own)):
        status, body, _, _ = steady_headers("PUT", profile, change, {**cookie, **origin})
        result[f"write_with_cookie_from_{label}"] = [status, body.get("code", body.get("name"))]

    # A whole booking through the site, as the web app makes it.
    space = rooms.new("site")
    start, end = slot_on(venue_now().date() + timedelta(days=3), 2)
    status, booking, _, _ = steady_headers(
        "POST", f"{SITE}/api/bookings", {"spaceId": space, "startTime": start, "endTime": end},
        {**cookie, **own, "Idempotency-Key": f"{accounts.run}-site"})
    result["book_with_cookie"] = status
    if status == 201:
        result["booking_belongs_to_the_signed_in_user"] = booking.get("userId") == erin["userId"]
        result["cancel_with_cookie"] = steady_headers(
            "PUT", f"{SITE}/api/bookings/{booking['bookingId']}/cancel", None, {**cookie, **own})[0]

    # What the extra hop costs: the same public read at both addresses, one after the other.
    def median_ms(url: str) -> float:
        return round(statistics.median(call("GET", url)[2] for _ in range(15)) * 1000, 1)

    result["spaces_ms"] = {"api_address": median_ms(f"{api}/spaces"), "through_the_site": median_ms(f"{SITE}/api/spaces")}

    status, _, _, sent = steady_headers("POST", f"{SITE}/api/users/logout", None, {**cookie, **own})
    name, value, flags = cookie_of(sent)
    result["sign_out"] = [status, name, value == "" and "max-age=0" in flags]
    return result


def steady_headers(method: str, url: str, body=None, headers=None):
    """`call` with headers, repeated while the request is refused by the platform. (status, body, seconds, response headers)."""
    for attempt in range(1, 13):
        status, payload, seconds, sent = call(method, url, body, headers)
        if not refused(status, payload):
            break
        time.sleep(random.uniform(0, min(2.0, 0.1 * 2 ** attempt)))
    return status, payload, seconds, sent


def contention(api: str, accounts: Accounts, rooms: Rooms) -> dict:
    space = rooms.new("contention")
    names = [f"load-{n}" for n in range(CLIENTS)]
    accounts.prepare(names)
    tokens = [accounts.token(name) for name in names]
    base = venue_now().date() + timedelta(days=3)
    winners, held, latencies, statuses, sent = [], [], [], {}, 0
    with ThreadPoolExecutor(CLIENTS) as pool:
        for round_number in range(ROUNDS):
            start, end = slot_on(base + timedelta(days=round_number // 20), round_number % 20)
            barrier = threading.Barrier(CLIENTS)

            def attempt(n):
                body = {"spaceId": space, "startTime": start, "endTime": end}
                barrier.wait()
                return book(api, tokens[n], body, f"{accounts.run}-{round_number}-{n}")

            replies = list(pool.map(attempt, range(CLIENTS)))
            winners.append(sum(1 for status, *_ in replies if status == 201))
            # Ask the server, user by user, who holds the slot now.
            held.append(sum(pool.map(lambda token: holding(api, token, space, start), tokens)))
            latencies += [seconds * 1000 for _, _, seconds, _ in replies]
            sent += sum(tries for *_, tries in replies)
            for status, payload, *_ in replies:
                label = f"{status} {payload.get('code', '')}".strip()
                statuses[label] = statuses.get(label, 0) + 1
    return {
        "clients": CLIENTS, "rounds": ROUNDS, "answers": statuses, "winners_per_round": winners,
        "bookings_holding_each_slot": held,
        "rounds_with_exactly_one_winner": sum(1 for w, h in zip(winners, held) if w == 1 and h == 1),
        "requests_sent": sent, "requests_sent_again": sent - CLIENTS * ROUNDS,
        "latency_ms": spread(latencies),
    }


def idempotency(api: str, accounts: Accounts, rooms: Rooms, trials: int = 10) -> dict:
    """The same request sent 10 times at once with one key, `trials` times over."""
    space = rooms.new("idempotency")
    base = venue_now().date() + timedelta(days=4)
    outcomes, one_booking = {}, 0
    for trial in range(trials):
        token = accounts.token(f"retry-{trial}")
        start, end = slot_on(base, trial)
        body = {"spaceId": space, "startTime": start, "endTime": end}
        with ThreadPoolExecutor(10) as pool:
            replies = list(pool.map(lambda _: book(api, token, body, f"{accounts.run}-same-{trial}"), range(10)))
        pattern = str(sorted(status for status, *_ in replies))
        outcomes[pattern] = outcomes.get(pattern, 0) + 1
        ids = {payload.get("bookingId") for _, payload, *_ in replies}
        one_booking += len(ids) == 1 and None not in ids and holding(api, token, space, start) == 1
    return {"trials": trials, "trials_with_one_booking_returned_to_all": one_booking, "statuses": outcomes}


def limits(api: str, accounts: Accounts, rooms: Rooms, spaces: int = 12) -> dict:
    """One person asks for twelve rooms in the same instant."""
    made = [rooms.new(f"limits {n}") for n in range(spaces)]
    first_day = venue_now().date() + timedelta(days=5)
    # A day of its own for each burst, so the second finds every room free.
    second_day = first_day + timedelta(days=1)

    def burst(name: str, day, slots: list) -> dict:
        token = accounts.token(name)
        barrier = threading.Barrier(spaces)

        def attempt(n):
            start, end = slots[n]
            barrier.wait()
            return book(api, token, {"spaceId": made[n], "startTime": start, "endTime": end}, f"{accounts.run}-{name}-{n}")

        with ThreadPoolExecutor(spaces) as pool:
            replies = list(pool.map(attempt, range(spaces)))
        answers = {}
        for status, payload, *_ in replies:
            label = f"{status} {payload.get('reason') or payload.get('code') or ''}".strip()
            answers[label] = answers.get(label, 0) + 1
        _, use, _, _ = steady("GET", f"{api}/limits?date={day}", token=token)
        _, mine, _, _ = steady("GET", f"{api}/bookings", token=token)
        confirmed = [b for b in mine.get("bookings", []) if b["status"] == "confirmed"]
        return {"answers": answers, "bookings_the_server_holds": len(confirmed),
                "slots_counted": use.get("slotsUsed"), "active_counted": use.get("activeBookings")}

    return {
        "twelve_rooms_at_twelve_times": burst("greedy", first_day, [slot_on(first_day, n) for n in range(spaces)]),
        "twelve_rooms_at_the_same_time": burst("everywhere", second_day, [slot_on(second_day, 0)] * spaces),
        "limits": {"bookings_at_a_time": 3, "rooms_at_one_time": 1},
    }


def waitlist(api: str, accounts: Accounts, rooms: Rooms, repeats: int = 10) -> dict:
    space = rooms.new("waitlist")
    delays = []
    base = venue_now().date() + timedelta(days=6)
    for n in range(repeats):
        start, end = slot_on(base, n)
        holder, waiter = accounts.token(f"holder-{n}"), accounts.token(f"waiter-{n}")
        slot = {"spaceId": space, "startTime": start, "endTime": end}
        _, booking, _, _ = book(api, holder, slot, f"{accounts.run}-w{n}")
        status, body, _, _ = steady("POST", f"{api}/waitlist", slot, token=waiter)
        assert status == 201, (status, body)
        status, body, _, _ = steady("PUT", f"{api}/bookings/{booking['bookingId']}/cancel", token=holder)
        assert status == 200, (status, body)
        began = time.perf_counter()
        while time.perf_counter() - began < 30:
            _, mine, _, _ = steady("GET", f"{api}/bookings", token=waiter)
            if any(b["status"] == "offered" for b in mine.get("bookings", [])):
                delays.append((time.perf_counter() - began) * 1000)
                break
            time.sleep(0.05)
    return {"repeats": repeats, "offers_seen": len(delays),
            "cancel_to_offer_ms": {"median": round(statistics.median(delays), 1), "max": round(max(delays), 1)} if delays else None}


def display_code(display_key: str, seconds: int = 30, offset: int = 0) -> str:
    """What a display holding `display_key` shows now: the client side of the check-in code."""
    key = base64.urlsafe_b64decode(display_key + "=" * (-len(display_key) % 4))
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // seconds + offset), hashlib.sha256).digest()
    position = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[position:position + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def presence(api: str, accounts: Accounts, rooms: Rooms) -> dict:
    space = rooms.new("presence")
    owner, guest, other = accounts.token("owner"), accounts.token("guest"), accounts.token("bob")
    result = {"turned_on_by_someone_else": steady("PUT", f"{api}/spaces/{space}/presence", {"required": True}, token=other)[0]}
    status, setting, _, _ = steady("PUT", f"{api}/spaces/{space}/presence", {"required": True}, token=owner)
    assert status == 200, (status, setting)
    start, end = running_slot()
    status, booking, _, _ = book(api, guest, {"spaceId": space, "startTime": start, "endTime": end}, f"{accounts.run}-presence")
    assert status == 201, (status, booking)
    path = f"{api}/bookings/{booking['bookingId']}/checkin"

    status, body, _, _ = steady("PUT", path, {}, token=guest)
    result["without_a_code"] = f"{status} {body.get('code')}"
    shown = display_code(setting["displayKey"])
    wrong = "000000" if shown != "000000" else "111111"
    status, body, _, _ = steady("PUT", path, {"code": wrong}, token=guest)
    result["wrong_code"] = f"{status} {body.get('code')} ({body.get('attemptsLeft')} left)"
    status, body, _, _ = steady("PUT", path, {"code": display_code(setting["displayKey"], offset=-3)}, token=guest)
    result["code_from_ninety_seconds_ago"] = f"{status} {body.get('code')}"
    status, body, _, _ = steady("PUT", path, {"code": display_code(setting["displayKey"])}, token=guest)
    result["code_on_the_display"] = f"{status} {body.get('booking', {}).get('status')} by {body.get('booking', {}).get('checkInMethod')}"
    return result


def release(api: str, accounts: Accounts, rooms: Rooms, spaces: int = 5) -> dict:
    """Book the slot that is running right now in several rooms; each is due for release one grace period from now."""
    start, end = running_slot()
    made = {}
    for n in range(spaces):
        token = accounts.token(f"noshow-{n}")
        body = {"spaceId": rooms.new(f"release {n}"), "startTime": start, "endTime": end}
        status, booking, _, _ = book(api, token, body, f"{accounts.run}-noshow-{n}")
        if status == 201:
            made[booking["bookingId"]] = (booking, token)
    if not made:
        return {"error": "could not book the current slot in any room"}
    delays = {}
    deadline = max(instant(booking["checkInDeadline"]) for booking, _ in made.values())
    print(f"  {len(made)} bookings made; waiting for their deadline at {deadline.astimezone(VENUE).time()} ...", flush=True)
    while datetime.now(timezone.utc) < deadline + timedelta(seconds=420) and len(delays) < len(made):
        for booking_id, (booking, token) in made.items():
            if booking_id in delays:
                continue
            _, current, _, _ = steady("GET", f"{api}/bookings/{booking_id}", token=token)
            current = current.get("booking", current)
            if current.get("status") == "released":
                at = instant(current["statusHistory"][-1]["at"])
                delays[booking_id] = (at - instant(booking["checkInDeadline"])).total_seconds()
        time.sleep(1)
    values = sorted(delays.values())
    return {"bookings": len(made), "released": len(values),
            "seconds_after_deadline": {"min": values[0], "median": statistics.median(values), "max": values[-1]} if values else None}


CHECKS = {"access": access, "site": site, "recovery": recovery, "contention": contention, "idempotency": idempotency,
          "limits": limits, "waitlist": waitlist, "presence": presence, "release": release}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("api", help="base URL of the API, without a trailing slash")
    parser.add_argument("--only", nargs="*", default=list(CHECKS))
    parser.add_argument("--clients", type=int, default=CLIENTS, help="simultaneous requests per slot in `contention`")
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--out", default="")
    parser.add_argument("--site", default="", help="the web app's address (the stack's SiteUrl output), for the `site` check")
    parser.add_argument("--origin", default="", help="an origin whose pages may call the API (default: --site, else the dev server)")
    arguments = parser.parse_args()
    SITE = arguments.site.rstrip("/")
    CLIENTS, ROUNDS, ORIGIN = arguments.clients, arguments.rounds, (arguments.origin or SITE or ORIGIN).rstrip("/")
    base_url = arguments.api.rstrip("/")
    people = Accounts(base_url, uuid.uuid4().hex[:8])
    places = Rooms(base_url, people)
    report = {"run": people.run, "at": datetime.now().isoformat(timespec="seconds")}
    try:
        for name in arguments.only:
            print(name, "...", flush=True)
            report[name] = CHECKS[name](base_url, people, places)
            print(" ", json.dumps(report[name]), flush=True)
    finally:
        places.remove_all()
    if arguments.out:
        with open(arguments.out, "w") as out:
            json.dump(report, out, indent=2)
