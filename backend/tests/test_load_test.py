"""
The load generator's own logic: the schedule, the mix, how answers are classified, how samples
become a report, and that the workload stays inside the per-user limits. The last tests run the
sending engine against a small HTTP server in this process.
"""
import json
import random
import threading
import time
from collections import Counter
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bench import live_check, load_test
from bench.load_test import Phase, Sample, Workload


def sample(due, latency_ms, kind="success", label="200", phase=0, operation="spaces", attempts=1, refusals=0, send_delay=0.0):
    if kind == "not_sent":
        return Sample(phase, operation, due, 0.0, True, None, None, None, kind, "not sent", 0, 0)
    return Sample(phase, operation, due, send_delay, send_delay > 0, due + latency_ms / 1000, latency_ms, latency_ms,
                  kind, label, attempts, refusals)


# ───────────────────────── percentiles ─────────────────────────

def test_percentiles_are_the_ones_live_check_reports():
    rng = random.Random(7)
    for size in (1, 2, 10, 99, 100, 101, 1000):
        values = [rng.uniform(1, 500) for _ in range(size)]
        result = load_test.spread(values)
        for name, q in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99)):
            assert result[name] == round(live_check.percentile(values, q), 1)
        assert result["max"] == round(max(values), 1)


def test_percentiles_of_known_values():
    result = load_test.spread(range(1, 101))
    assert (result["p50"], result["p90"], result["p95"], result["p99"], result["max"]) == (51, 91, 96, 100, 100)
    assert result["mean"] == 50.5
    assert load_test.spread([42.0])["p99"] == 42.0


def test_no_values_give_no_percentiles():
    assert set(load_test.spread([]).values()) == {None}


# ───────────────────────── the schedule ─────────────────────────

def test_requests_are_due_at_fixed_times():
    phases = [Phase("warm-up", 5, 2, measured=False), Phase("5 req/s", 5, 2), Phase("10 req/s", 10, 1)]
    due = load_test.schedule(phases)
    assert [phase for _, phase in due] == [0] * 10 + [1] * 10 + [2] * 10
    times = [moment for moment, _ in due]
    assert times == sorted(times)
    assert times[0] == -2.0 and times[10] == 0.0 and times[20] == 2.0     # the measured part starts at zero
    assert times[11] - times[10] == pytest.approx(0.2)
    assert times[21] - times[20] == pytest.approx(0.1)
    assert times[-1] < 3.0


def test_a_fractional_rate_is_scheduled():
    due = load_test.schedule([Phase("slow", 0.5, 10)])
    assert [moment for moment, _ in due] == [0.0, 2.0, 4.0, 6.0, 8.0]


def test_poisson_arrivals_keep_the_rate_and_the_phase():
    phases = [Phase("a", 50, 20), Phase("b", 200, 10)]
    due = load_test.schedule(phases, "poisson", random.Random(3))
    first = [moment for moment, phase in due if phase == 0]
    second = [moment for moment, phase in due if phase == 1]
    assert 900 < len(first) < 1100 and 1800 < len(second) < 2200
    assert 0 <= min(first) and max(first) < 20 <= min(second) and max(second) < 30
    assert due == load_test.schedule(phases, "poisson", random.Random(3))      # the seed fixes the schedule
    gaps = [b - a for a, b in zip(first, first[1:])]
    assert max(gaps) > 3 * (sum(gaps) / len(gaps))                             # not evenly spaced


# ───────────────────────── the mix ─────────────────────────

def test_the_default_mix_is_sent_exactly():
    weights = load_test.parse_mix(load_test.DEFAULT_MIX)
    assert sum(weights.values()) == 100
    names = load_test.interleave(weights)
    sequence = [next(names) for _ in range(1000)]
    for start in (0, 100, 437):
        assert Counter(sequence[start:start + 100]) == {name: int(weight) for name, weight in weights.items()}


def test_a_cancellation_never_runs_ahead_of_the_bookings():
    names = load_test.interleave(load_test.parse_mix(load_test.DEFAULT_MIX))
    booked = cancelled = 0
    for _ in range(5000):
        name = next(names)
        booked += name == "book"
        cancelled += name == "cancel"
        assert 0 <= booked - cancelled <= 1


def test_the_mix_is_checked():
    assert load_test.parse_mix("spaces=3, book=1,cancel=0") == {"spaces": 3.0, "book": 1.0}
    with pytest.raises(ValueError, match="unknown operation"):
        load_test.parse_mix("spaces=1,reviews=1")
    with pytest.raises(ValueError):
        load_test.parse_mix("spaces=0")
    with pytest.raises(ValueError):
        load_test.parse_mix("spaces=-1")


# ───────────────────────── answers ─────────────────────────

@pytest.mark.parametrize("operation, status, payload, kind, label", [
    ("spaces", 200, {"spaces": []}, "success", "200"),
    ("book", 201, {"bookingId": "b"}, "success", "201"),
    ("book", 200, {"bookingId": "b"}, "success", "200"),                     # a repeat of a request that had been decided
    ("cancel", 200, {"booking": {}}, "success", "200"),
    ("contend", 409, {"code": "SLOT_TAKEN"}, "expected_refusal", "409 SLOT_TAKEN"),
    ("contend", 201, {"bookingId": "b"}, "error", "201"),                    # the slot was meant to be taken
    ("book", 409, {"code": "SLOT_TAKEN"}, "error", "409 SLOT_TAKEN"),        # ... and here it was meant to be free
    ("book", 409, {"code": "LIMIT_REACHED", "reason": "ACTIVE_LIMIT"}, "error", "409 LIMIT_REACHED ACTIVE_LIMIT"),
    ("cancel", 409, {"code": "WRONG_STATE"}, "error", "409 WRONG_STATE"),
    ("limits", 401, {"message": "Unauthorized"}, "error", "401"),
    ("limits", 429, {"message": "Too Many Requests"}, "platform_refusal", "429"),
    ("limits", 500, {"message": "Internal server error"}, "platform_refusal", "500"),
    ("limits", 503, {"message": "Service Unavailable"}, "platform_refusal", "503"),
    ("limits", 504, {"message": "Endpoint request timed out"}, "platform_refusal", "504"),
    ("limits", 502, {"raw": "<html>"}, "platform_refusal", "502"),
    ("limits", 429, {"code": "TOO_MANY_ATTEMPTS"}, "error", "429 TOO_MANY_ATTEMPTS"),   # the application's own 429
    ("book", 500, {"code": "INTERNAL"}, "error", "500 INTERNAL"),
    ("book", 503, {"code": "BUSY"}, "error", "503 BUSY"),
    ("spaces", 0, {"transport": "timeout"}, "error", "timeout"),
])
def test_answers_are_classified(operation, status, payload, kind, label):
    assert load_test.classify(operation, status, payload) == (kind, label)


def test_a_platform_refusal_is_what_live_check_would_send_again():
    for status, payload in ((429, {}), (500, {"message": "x"}), (502, {}), (503, {}), (504, {})):
        assert live_check.refused(status, payload)
        assert load_test.classify("limits", status, payload)[0] == "platform_refusal"
    assert live_check.refused(503, {"code": "BUSY"})            # sent again, but it is the application's answer
    assert load_test.classify("book", 503, {"code": "BUSY"})[0] == "error"


# ───────────────────────── from samples to the report ─────────────────────────

def test_a_summary_counts_each_request_once():
    samples = [sample(n * 0.1, 20.0) for n in range(90)]
    samples += [sample(9.0 + n * 0.1, 400.0, attempts=3, refusals=2) for n in range(5)]                   # answered after two re-sends
    samples += [sample(9.5 + n * 0.1, 900.0, "platform_refusal", "500", attempts=3, refusals=3) for n in range(3)]
    samples += [sample(9.8, 30.0, "expected_refusal", "409 SLOT_TAKEN"), sample(9.9, 5.0, "error", "timeout")]
    result = load_test.summarize(samples, (0.0, 10.0))
    assert result["sent"] == result["scheduled"] == 100
    assert (result["success"], result["expected_refusal"], result["platform_refusal"], result["error"]) == (95, 1, 3, 1)
    assert result["answers"]["platform_refusal"] == {"500": 3}
    assert result["answers"]["expected_refusal"] == {"409 SLOT_TAKEN": 1}
    assert result["sent_again"] == 16 and result["requests_sent_again"] == 8       # extra sends are not requests
    assert result["attempts_refused_by_platform"] == 19
    assert result["intended_per_s"] == 10.0
    assert result["latency_ms"]["p50"] == 20.0 and result["latency_ms"]["max"] == 900.0


def test_answers_after_the_window_do_not_count_as_achieved():
    # 10 requests a second for 10 s; from the fifth second on every answer takes 8 s.
    samples = [sample(n * 0.1, 50.0 if n < 50 else 8000.0) for n in range(100)]
    result = load_test.summarize(samples, (0.0, 10.0))
    assert result["intended_per_s"] == 10.0
    assert result["achieved_per_s"] == 5.0
    assert result["latency_ms"]["p99"] == 8000.0


def test_requests_that_were_never_sent_are_reported_not_hidden():
    samples = [sample(n * 0.1, 10.0) for n in range(60)] + [sample(6 + n * 0.1, None, "not_sent") for n in range(40)]
    result = load_test.summarize(samples, (0.0, 10.0))
    assert (result["scheduled"], result["sent"], result["not_sent"]) == (100, 60, 40)
    assert result["intended_per_s"] == 10.0 and result["achieved_per_s"] == 6.0


def test_the_time_series_shows_a_stall_and_the_backlog_draining():
    # 10 requests a second for 30 s. The server stops answering from t=10 to t=20: a request
    # due then is answered at t=20 plus a little.
    samples = []
    for n in range(300):
        due = n / 10
        if 10 <= due < 20:
            samples.append(sample(due, (20 - due) * 1000 + 50, refusals=1 if n % 10 == 0 else 0))
        else:
            samples.append(sample(due, 50.0))
    samples.append(sample(29.95, 4000.0, "error", "timeout"))
    buckets = load_test.time_series(samples, 10.0, 30.0)
    assert [bucket["t"] for bucket in buckets] == [0.0, 10.0, 20.0, 30.0]
    assert [bucket["scheduled_per_s"] for bucket in buckets] == [10.0, 10.0, 10.1, 0.0]
    assert [bucket["completed_per_s"] for bucket in buckets] == [10.0, 0.0, 20.0, 0.1]     # nothing, then the backlog at once
    assert buckets[1]["p50_ms"] > 5000 and buckets[0]["p99_ms"] == 50.0
    assert [bucket["platform_refusals"] for bucket in buckets] == [0, 10, 0, 0]
    assert [bucket["errors"] for bucket in buckets] == [0, 0, 1, 0]


def test_the_last_bucket_of_a_schedule_may_be_short():
    # 15 s of schedule in 10 s buckets; the last answers arrive 2 s after it ended.
    samples = [sample(n * 0.1, 10.0) for n in range(140)] + [sample(14 + n * 0.1, 3000.0) for n in range(10)]
    buckets = load_test.time_series(samples, 10.0, 15.0)
    assert [(bucket["t"], bucket["seconds"]) for bucket in buckets] == [(0.0, 10.0), (10.0, 5.0), (15.0, 10.0)]
    assert [bucket["scheduled_per_s"] for bucket in buckets] == [10.0, 10.0, 0.0]
    assert [bucket["completed_per_s"] for bucket in buckets] == [10.0, 8.0, 1.0]


def test_steps_are_reported_one_by_one():
    phases = [Phase("warm-up", 10, 5, measured=False), Phase("10 req/s", 10, 10), Phase("20 req/s", 20, 10)]
    samples = [sample(-5 + n * 0.1, 3000.0, phase=0) for n in range(50)]                       # slow, but not measured
    samples += [sample(n * 0.1, 20.0, phase=1) for n in range(100)]
    samples += [sample(10 + n * 0.05, 6000.0, phase=2, send_delay=0.5) for n in range(200)]    # saturated
    report = load_test.build_report(samples, phases, 10.0)
    assert report["overall"]["sent"] == 300
    first, second = report["steps"]
    assert (first["label"], first["sent"], first["achieved_per_s"], first["held"]) == ("10 req/s", 100, 10.0, True)
    assert second["sent"] == 200 and second["intended_per_s"] == 20.0
    assert second["achieved_per_s"] == 8.0 and second["sent_late"] == 200 and second["held"] is False
    assert first["latency_ms"]["p99"] == 20.0 and second["latency_ms"]["p50"] == 6000.0


def test_an_interrupted_run_is_reported_over_the_time_it_covered():
    phases = [Phase("warm-up", 10, 5, measured=False), Phase("10 req/s", 10, 10), Phase("20 req/s", 20, 10), Phase("40 req/s", 40, 10)]
    stopped = load_test.clipped(phases, 14.0)
    assert [(phase.label, phase.seconds) for phase in stopped] == [("warm-up", 5), ("10 req/s", 10), ("20 req/s", 4.0), ("40 req/s", 0.0)]
    samples = [sample(n * 0.1, 20.0, phase=1) for n in range(100)] + [sample(10 + n * 0.05, 20.0, phase=2) for n in range(80)]
    report = load_test.build_report(samples, stopped, 10.0)
    assert [(step["label"], step["intended_per_s"], step["achieved_per_s"]) for step in report["steps"]] == [
        ("10 req/s", 10.0, 10.0), ("20 req/s", 20.0, 20.0)]
    assert report["overall"]["intended_per_s"] == round(180 / 14, 2)
    assert [bucket["seconds"] for bucket in report["time_series"]["buckets"]] == [10.0, 4.0]


def test_a_step_that_keeps_pace_but_has_become_slow_did_not_hold():
    phases = [Phase("10 req/s", 10, 10), Phase("20 req/s", 20, 10), Phase("40 req/s", 40, 10)]
    samples = [sample(n * 0.1, 50.0, phase=0) for n in range(100)]
    samples += [sample(10 + n * 0.05, 50.0 if n % 10 else 120.0, phase=1) for n in range(200)]       # a little slower: p95 120
    samples += [sample(20 + n * 0.025, 50.0 if n % 10 else 900.0, phase=2) for n in range(400)]      # every tenth takes 900 ms
    steps = load_test.build_report(samples, phases, 10.0)["steps"]
    assert [step["achieved_per_s"] >= 0.95 * step["intended_per_s"] for step in steps] == [True, True, True]
    assert [step["latency_ms"]["p95"] for step in steps] == [50.0, 120.0, 900.0]
    assert [step["held"] for step in steps] == [True, True, False]


def test_a_step_with_platform_refusals_did_not_hold():
    good = load_test.summarize([sample(n * 0.1, 20.0) for n in range(100)], (0.0, 10.0))
    refused = load_test.summarize(
        [sample(n * 0.1, 20.0, "platform_refusal" if n % 20 == 0 else "success", "500") for n in range(100)], (0.0, 10.0))
    assert load_test.step_held(good) and not load_test.step_held(refused)


# ───────────────────────── the workload ─────────────────────────

def make_workload(users=3, rooms=2, hold=2.0):
    return Workload([f"token-{n}" for n in range(users)], [f"room-{n}" for n in range(rooms)],
                    [("taken-room", 2, 0)], "run", hold, seed=1, today=date(2026, 4, 20))


def test_bookings_stay_inside_the_per_user_limits():
    work = make_workload(users=3)
    requests = [work.next("book", now=0.0) for _ in range(8)]
    made = [request for request in requests if request.operation == "book"]
    assert load_test.OPEN_PER_USER == 2                         # below the three the API allows
    assert len(made) == 3 * 2
    assert [request.operation for request in requests[6:]] == ["availability"] * 2 and work.fallbacks["book"] == 2
    assert max(Counter(request.user for request in made).values()) == load_test.OPEN_PER_USER
    assert len({request.slot for request in made}) == len(made)                       # no slot handed out twice
    assert len({request.key for request in made}) == len(made)                        # one Idempotency-Key each
    for request in made:
        start = datetime.fromisoformat(request.body["startTime"])
        assert timedelta(days=2) <= start - datetime(2026, 4, 20) < timedelta(days=13)     # inside the 14-day horizon
        assert datetime.fromisoformat(request.body["endTime"]) - start == timedelta(minutes=30)
        assert start.minute in (0, 30)


def test_a_user_never_holds_two_rooms_at_the_same_time():
    work = make_workload(users=1, rooms=40)
    work.free = type(work.free)(place for place in work.free if place[1:] == (2, 0))      # only one time of day is left
    first, second = work.next("book", 0.0), work.next("book", 0.0)
    assert first.operation == "book" and second.operation == "availability"


def test_a_booking_is_cancelled_after_the_hold_and_its_slot_rests():
    work = make_workload(users=1, rooms=1, hold=2.0)
    booking = work.next("book", now=0.0)
    assert work.next("cancel", now=0.1).operation == "bookings"          # nothing confirmed yet: a read instead
    work.done(booking, "success", 201, {"bookingId": "b-1"}, now=0.2)
    assert work.next("cancel", now=1.0).operation == "bookings"          # held for less than the hold
    cancel = work.next("cancel", now=2.3)
    assert (cancel.method, cancel.path, cancel.token) == ("PUT", "/bookings/b-1/cancel", "token-0")
    assert work.users[0].open == 1                                       # still counted until the answer
    work.done(cancel, "success", 200, {}, now=2.4)
    assert work.users[0].open == 0 and not work.users[0].times
    assert booking.slot not in work.free and work.cooling[0][1] == booking.slot
    while work.free:                                                      # use up every other slot
        work.free.popleft()
    assert work.next("book", now=2.4 + load_test.COOLDOWN - 1).operation == "availability"
    assert work.next("book", now=2.4 + load_test.COOLDOWN + 1).slot == booking.slot


def test_a_cancellation_that_was_refused_is_tried_again():
    work = make_workload(users=1)
    booking = work.next("book", 0.0)
    work.done(booking, "success", 201, {"bookingId": "b-1"}, 0.0)
    cancel = work.next("cancel", 5.0)
    work.done(cancel, "platform_refusal", 500, {}, 5.1)
    again = work.next("cancel", 5.2)
    assert again.booking == "b-1" and work.cancelled == 0
    work.done(again, "success", 200, {}, 5.3)
    assert work.cancelled == 1 and work.leftovers() == ([], [])


def test_a_refused_booking_gives_its_slot_back_and_an_unclear_one_does_not():
    work = make_workload(users=2)
    refused, lost = work.next("book", 0.0), work.next("book", 0.0)
    slots = len(work.free)
    work.done(refused, "platform_refusal", 500, {"message": "Internal server error"}, 0.1)
    assert len(work.free) == slots + 1 and work.users[refused.user].open == (refused.user == lost.user)
    work.done(lost, "error", 0, {"transport": "timeout"}, 30.0)           # it may have been made
    assert len(work.free) == slots + 1 and work.users[lost.user].unsure
    assert work.leftovers() == ([], [f"token-{lost.user}"])               # the clean-up looks at this user's bookings
    assert all(work.next("book", 31.0).user != lost.user for _ in range(2))


def test_contended_requests_ask_for_the_taken_slot():
    work = make_workload()
    request = work.next("contend", 0.0)
    assert request.operation == "contend" and request.body["spaceId"] == "taken-room" and request.key
    assert request.body["startTime"] == "2026-04-22T09:00:00"
    work.done(request, "expected_refusal", 409, {"code": "SLOT_TAKEN"}, 0.1)
    assert all(user.open == 0 for user in work.users)


def test_the_sizing_keeps_users_and_rooms_ahead_of_the_bookings():
    weights = load_test.parse_mix(load_test.DEFAULT_MIX)
    need = load_test.sizing(100, weights, hold=2.0)
    held_at_once = 12 * (2.0 + 2)                                # 12 bookings a second, each held for the hold and a little
    assert need["users"] * load_test.OPEN_PER_USER >= held_at_once
    assert need["rooms"] * len(load_test.DAYS_AHEAD) * load_test.SLOTS_PER_DAY >= 12 * (4 + load_test.COOLDOWN)
    assert load_test.sizing(100, {"spaces": 1.0}, 2.0) == {"users": 1, "rooms": 1}


# ───────────────────────── the command line ─────────────────────────

def arguments_for(*words):
    return load_test.parser().parse_args(["run", "http://localhost:1", *words])


def test_rates_and_durations_are_capped_unless_raised():
    with pytest.raises(ValueError, match="--max-rate 500"):
        load_test.build_phases(arguments_for("--rate", "500"))
    with pytest.raises(ValueError, match="--max-seconds 4000"):
        load_test.build_phases(arguments_for("--steps", "5,10,20,40", "--step-duration", "1000"))
    phases = load_test.build_phases(arguments_for("--rate", "500", "--max-rate", "500", "--warmup", "0"))
    assert [(phase.rate, phase.seconds) for phase in phases] == [(500.0, 60.0)]
    assert load_test.main(["run", "http://localhost:1", "--rate", "500"]) == 2
    with pytest.raises(SystemExit):
        load_test.parser().parse_args(["run", "--rate", "5"])            # no address, no run


def test_profiles():
    steps = load_test.build_phases(arguments_for("--steps", "5,10,20", "--step-duration", "30"))
    assert [(p.label, p.rate, p.seconds, p.measured) for p in steps] == [
        ("warm-up", 5.0, 10.0, False), ("5 req/s", 5.0, 30.0, True), ("10 req/s", 10.0, 30.0, True), ("20 req/s", 20.0, 30.0, True)]
    spike = load_test.build_phases(
        arguments_for("--rate", "10", "--duration", "100", "--spike", "60", "--spike-duration", "20", "--warmup", "0"))
    assert [(p.rate, p.seconds) for p in spike] == [(10.0, 40.0), (60.0, 20.0), (10.0, 40.0)]
    with pytest.raises(ValueError):
        load_test.build_phases(arguments_for())


def test_a_result_file_does_not_name_the_api():
    target = load_test.Target.parse("https://abc123xyz.execute-api.us-west-2.amazonaws.com/prod")
    assert (target.host, target.port, target.prefix) == ("abc123xyz.execute-api.us-west-2.amazonaws.com", 443, "/prod")
    described = target.described()
    assert described == {"api": "<api url>", "target": "remote", "region": "us-west-2"}
    assert "abc123xyz" not in json.dumps(described)
    assert load_test.Target.parse("http://localhost:3000").described() == {"api": "<api url>", "target": "local"}
    with pytest.raises(ValueError):
        load_test.Target.parse("localhost:3000")


# ───────────────────────── sending, against a server in this process ─────────────────────────

class Stub:
    """
    An HTTP server whose answers a test decides: answer(method, path, headers) -> (status, body),
    after `delay` seconds. With `hang_up` it closes the connection after every answer without
    saying so, as a server does with a connection that has been idle too long.
    """

    def __init__(self, answer, delay: float = 0.0, hang_up: bool = False):
        stub = self
        self.seen = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                stub.seen.append((self.command, self.path, dict(self.headers.items())))
                time.sleep(delay)
                status, body = answer(self.command, self.path, self.headers)
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                self.close_connection = hang_up

            do_GET = do_POST = do_PUT = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/prod"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def drive(stub, weights, rate, seconds, connections, users=20, resend=0, max_backlog=30.0, timeout=5.0):
    work = make_workload(users=users, rooms=4, hold=0.0)
    engine = load_test.Engine(load_test.Target.parse(stub.url), work, connections, resend, timeout, max_backlog)
    engine.open()
    phases = [Phase("test", rate, seconds)]
    try:
        ending = engine.run(load_test.schedule(phases), load_test.interleave(weights))
    finally:
        engine.close()
    return ending, list(engine.samples), work, engine, phases


def test_a_refused_booking_is_sent_again_with_its_key_and_counted_once():
    attempts = Counter()

    def answer(method, path, headers):
        key = headers["Idempotency-Key"]
        attempts[key] += 1
        if attempts[key] == 1:
            return 500, {"message": "Internal server error"}             # what API Gateway says when no function ran
        return 201, {"bookingId": f"booking-{key}"}

    stub = Stub(answer)
    try:
        ending, samples, work, _, phases = drive(stub, {"book": 1.0}, rate=40, seconds=0.5, connections=8, resend=2)
    finally:
        stub.close()
    assert ending == "completed" and len(samples) == 20
    assert all((s.kind, s.attempts, s.refusals) == ("success", 2, 1) for s in samples)
    assert len(attempts) == 20 and set(attempts.values()) == {2}         # the same key both times, a new one per booking
    assert all(path == "/prod/bookings" and headers["Authorization"].startswith("Bearer token-") for _, path, headers in stub.seen)
    overall = load_test.build_report(samples, phases, 10.0)["overall"]
    assert (overall["sent"], overall["success"], overall["sent_again"], overall["attempts_refused_by_platform"]) == (20, 20, 20, 20)
    assert work.made == 20


def test_by_default_a_refused_request_is_not_sent_again():
    assert arguments_for("--rate", "5").resend == 0
    stub = Stub(lambda *_: (500, {"message": "Internal server error"}))
    try:
        _, samples, work, _, _ = drive(stub, {"book": 1.0}, rate=20, seconds=0.5, connections=4)
    finally:
        stub.close()
    assert len(samples) == len(stub.seen) == 10                          # what reached the server is the schedule
    assert all((s.kind, s.attempts, s.refusals) == ("platform_refusal", 1, 1) for s in samples)
    assert work.leftovers() == ([], []) and all(user.open == 0 for user in work.users)     # no function ran: nothing is held


def test_a_request_that_stays_refused_is_a_platform_refusal():
    stub = Stub(lambda *_: (429, {"message": "Too Many Requests"}))
    try:
        _, samples, _, _, _ = drive(stub, {"limits": 1.0}, rate=20, seconds=0.5, connections=4, resend=1)
    finally:
        stub.close()
    assert len(samples) == 10 and all((s.kind, s.label, s.attempts, s.refusals) == ("platform_refusal", "429", 2, 2) for s in samples)
    assert len(stub.seen) == 20


def test_a_slow_server_shows_in_the_latency_and_in_the_client_report():
    # 100 requests a second for half a second into one connection that answers one every 20 ms.
    stub = Stub(lambda *_: (200, {"spaces": []}), delay=0.02)
    try:
        ending, samples, _, engine, phases = drive(stub, {"spaces": 1.0}, rate=100, seconds=0.5, connections=1)
    finally:
        stub.close()
    assert ending == "completed" and len(samples) == 50 and all(s.kind == "success" for s in samples)
    report = load_test.build_report(samples, phases, 10.0)
    # Each answer took about 20 ms on the wire, but the last requests waited behind the others.
    assert report["overall"]["wire_ms"]["p50"] < 100
    assert report["overall"]["latency_ms"]["max"] > 400
    assert report["overall"]["achieved_per_s"] < 0.75 * report["overall"]["intended_per_s"]
    client = load_test.client_report(samples, engine)
    assert client["sent_late"] >= 40 and client["late_for_want_of_a_connection"] >= 40
    assert client["kept_to_schedule"] is False and report["steps"][0]["held"] is False


def test_a_run_whose_backlog_keeps_growing_is_cut_short_and_says_so():
    stub = Stub(lambda *_: (200, {"spaces": []}), delay=0.05)
    try:
        ending, samples, _, engine, _ = drive(stub, {"spaces": 1.0}, rate=100, seconds=2, connections=1, max_backlog=0.2)
    finally:
        stub.close()
    assert ending.startswith("cut short")
    assert len(samples) == 200                                           # every scheduled request is accounted for
    unsent = sum(1 for s in samples if s.kind == "not_sent")
    assert unsent > 100 and load_test.client_report(samples, engine)["not_sent"] == unsent


def test_a_low_rate_keeps_to_a_few_connections_and_a_closed_one_is_reopened_and_counted():
    stub = Stub(lambda *_: (200, {"spaces": []}))
    work = make_workload()
    engine = load_test.Engine(load_test.Target.parse(stub.url), work, 16, 0, 5.0, 30.0)
    engine.open()
    try:
        for line in engine.lines:
            line.connection.sock.close()          # as if the other side had closed every idle connection
            line.connection.sock = None
        phases = [Phase("test", 20, 1)]
        engine.run(load_test.schedule(phases), load_test.interleave({"spaces": 1.0}))
        samples = list(engine.samples)
    finally:
        engine.close()
        stub.close()
    assert len(samples) == 20 and all(s.kind == "success" for s in samples)
    used = [line for line in engine.lines if line.opened > 1]
    assert 1 <= len(used) <= 3                    # one request at a time: the same connection again and again
    assert sum(s.connects for s in samples) == len(used) == engine.reopened()
    assert load_test.build_report(samples, phases, 10.0)["overall"]["opened_a_connection"] == len(used)


def test_a_connection_the_server_closed_costs_a_reconnect_not_the_request():
    stub = Stub(lambda *_: (201, {"bookingId": "b"}), hang_up=True)
    try:
        ending, samples, _, engine, _ = drive(stub, {"book": 1.0}, rate=20, seconds=0.5, connections=1)
    finally:
        stub.close()
    assert ending == "completed" and [(s.kind, s.attempts) for s in samples] == [("success", 1)] * 10
    assert len(stub.seen) == 10                                          # each booking reached the server once
    assert sum(s.connects for s in samples) == engine.reopened() >= 8


def test_a_request_without_an_answer_is_an_error_not_a_refusal():
    stub = Stub(lambda *_: (200, {}), delay=1.0)
    try:
        _, samples, work, _, _ = drive(stub, {"book": 1.0}, rate=10, seconds=0.2, connections=2, timeout=0.3)
    finally:
        stub.close()
    assert [(s.kind, s.label, s.attempts) for s in samples] == [("error", "timeout", 1)] * 2
    assert len(work.leftovers()[1]) == 2                                 # the bookings may exist: these users are checked
