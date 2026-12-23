"""
What the system says about itself: the log lines, the metrics inside them, and the alarms the
stack builds on both.

The handlers are driven the way the other tests drive them and their stdout is read back, which
is all CloudWatch Logs would get. The alarm tests read the synthesized template, like the tests
of the route table: an alarm that is missing, or that watches a metric no function writes, fails
here and not on the night it was needed.
"""
import calendar
import json
import re
import sys
import time as real_time

import pytest

from analytics import process_event
from common import bookings, log, metrics, users
from lifecycle import sweep
from local import runtime, server
from tests.support import DAY, at
from user import authorizer

TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
BOOKING = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("10:00")}
INTERNAL = {"error": "Internal error", "code": "INTERNAL"}


def written(capsys) -> list:
    """The lines written to stdout since the last call. Every one of them has to be a JSON object."""
    return [json.loads(text) for text in capsys.readouterr().out.splitlines() if text]


def of(found: list, event: str) -> list:
    return [line for line in found if line["event"] == event]


def embedded(line: dict) -> dict:
    """Check a line against CloudWatch's Embedded Metric Format and return its metrics as {name: value}."""
    directive = line["_aws"]
    # Milliseconds of the real time, not of the clock the test moves (which is months away).
    assert isinstance(directive["Timestamp"], int) and abs(directive["Timestamp"] / 1000 - real_time.time()) < 3600
    (declared,) = directive["CloudWatchMetrics"]
    assert declared["Namespace"] == metrics.NAMESPACE
    (dimensions,) = declared["Dimensions"]
    assert all(isinstance(line[name], str) for name in dimensions)
    values = {}
    for metric in declared["Metrics"]:
        assert metric["Name"] in metrics.NAMES and metric["Unit"] == "Count"
        assert type(line[metric["Name"]]) is int
        values[metric["Name"]] = line[metric["Name"]]
    return values


def broken(*args, **kwargs):
    raise RuntimeError("table SpaceBook-Internal-Name is on fire")


class Broken:
    """Stands in for a table of the older functions: whatever is called on it fails."""

    def __getattr__(self, name):
        return broken


# ───────────────────────── the request line ─────────────────────────

def test_a_request_leaves_one_line_saying_what_was_asked_by_whom_and_how_it_ended(http, capsys, time):
    alice, token = http.sign_up("alice")
    capsys.readouterr()
    started = int(real_time.time())
    status, booking = http.call("POST", "/bookings", BOOKING, token=token)
    assert status == 201
    (line,) = of(written(capsys), "request")
    assert (line["level"], line["method"], line["route"], line["status"], line["userId"]) == ("info", "POST", "/bookings", 201, alice)
    assert type(line["durationMs"]) is float and 0 <= line["durationMs"] < 60_000
    assert "code" not in line and "_aws" not in line

    # The test's clock says April 2026. A log line carries the real time, in UTC.
    assert TIMESTAMP.match(line["timestamp"])
    logged = calendar.timegm(real_time.strptime(line["timestamp"][:19], "%Y-%m-%dT%H:%M:%S"))
    assert started <= logged <= real_time.time()

    status, _ = http.call("PUT", f"/bookings/{booking['bookingId']}/cancel", token=token)
    (line,) = of(written(capsys), "request")
    assert (line["method"], line["route"], line["status"]) == ("PUT", "/bookings/{bookingId}/cancel", 200)
    assert line["params"] == {"bookingId": booking["bookingId"]}


def test_a_refusal_is_one_line_with_its_code(http, capsys):
    alice, alice_token = http.sign_up("alice")
    bob, bob_token = http.sign_up("bob")
    assert http.call("POST", "/bookings", BOOKING, token=alice_token)[0] == 201
    capsys.readouterr()

    refusals = [
        # (request, status, code, who the line names)
        (("POST", "/bookings", BOOKING, bob_token), 409, "SLOT_TAKEN", bob),
        (("POST", "/bookings", {"spaceId": "room-a"}, bob_token), 400, "INVALID_REQUEST", bob),
        (("GET", f"/users/{alice}", None, bob_token), 403, "FORBIDDEN", bob),
        (("GET", "/bookings/no-such-booking", None, bob_token), 404, "NOT_FOUND", bob),
        (("POST", "/users/login", {"email": "bob@example.com", "password": "not this one"}, None), 401, "UNAUTHENTICATED", None),
        # Two of the older functions, which build their answers themselves and give no code.
        (("GET", "/reviews", None, None), 400, None, None),
        (("GET", "/spaces/no-such-space", None, None), 404, None, None),
    ]
    for (method, path, body, token), status, code, who in refusals:
        assert http.call(method, path, body, token=token)[0] == status, path
        (line,) = of(written(capsys), "request")
        assert (line["level"], line["status"], line.get("code"), line.get("userId")) == ("info", status, code, who), path
        if code == "SLOT_TAKEN":
            assert embedded(line) == {"RequestsRefused": 1}
            assert line["_aws"]["CloudWatchMetrics"][0]["Dimensions"] == [["code"]]
        else:
            assert "_aws" not in line, "only the refusals in metrics.REFUSALS_COUNTED are metrics"


def test_a_request_that_ran_out_of_retries_is_a_warning_and_is_counted(http, capsys, monkeypatch):
    from common import db
    _, token = http.sign_up("alice")
    capsys.readouterr()

    def busy(*args, **kwargs):
        raise db.TransactionBusy("gave up")

    monkeypatch.setattr(bookings, "create", busy)
    status, body = http.call("POST", "/bookings", BOOKING, token=token)
    assert (status, body["code"]) == (503, "BUSY")
    (line,) = of(written(capsys), "request")
    assert (line["level"], line["status"], line["code"]) == ("warning", 503, "BUSY")
    assert embedded(line) == {"RequestsRefused": 1}


def test_an_unexpected_exception_is_one_error_line_with_its_traceback_and_a_500_that_says_nothing(http, capsys, monkeypatch):
    alice, token = http.sign_up("alice")
    monkeypatch.setattr(bookings, "create", broken)
    capsys.readouterr()

    status, body = http.call("POST", "/bookings", BOOKING, token=token)
    assert (status, body) == (500, INTERNAL)
    found = written(capsys)
    (line,) = of(found, "request")
    assert (line["level"], line["status"], line["code"], line["userId"]) == ("error", 500, "INTERNAL", alice)
    assert line["exception"] == "RuntimeError"
    assert "create_booking.py" in line["traceback"] and "is on fire" in line["traceback"]
    assert [entry for entry in found if entry["level"] == "error"] == [line], "logged once"


@pytest.mark.parametrize("method, path, body, module, table, admin", [
    ("GET", "/spaces", None, "space.list_spaces", "table", False),
    ("GET", "/spaces/room-a", None, "space.get_space", "table", False),
    ("GET", "/reviews", None, "review.list_reviews", "table", False),
    ("POST", "/reviews", {"spaceId": "room-a", "bookingId": "b1"}, "review.create_review", "review_table", False),
    ("GET", "/analytics", None, "analytics.get_analytics", "analytics_table", True),
])
def test_the_older_functions_answer_an_unexpected_exception_the_same_way(
        http, capsys, monkeypatch, method, path, body, module, table, admin):
    """They used to answer 500 with the text of the exception, and wrote nothing to the log."""
    _, token = http.sign_up("root", admin=admin)
    monkeypatch.setattr(sys.modules[module], table, Broken())
    capsys.readouterr()

    status, answer = http.call(method, path, body, token=token, query={"spaceId": "room-a"} if path == "/reviews" else None)
    assert (status, answer) == (500, INTERNAL)
    (line,) = of(written(capsys), "request")
    assert (line["level"], line["status"], line["exception"]) == ("error", 500, "RuntimeError")
    assert "is on fire" in line["traceback"]


# ───────────────────────── what is never written ─────────────────────────

def test_nothing_secret_is_written_whatever_the_requests_carry(http, quiet, capsys, time):
    api = quiet
    password, new_password = "correct horse", "a much better battery"
    alice, token = http.sign_up("alice", password)
    _, admin_token = http.sign_up("root", admin=True)
    assert http.call("POST", "/users/login", {"email": "alice@example.com", "password": "wrong staple"})[0] == 401
    assert http.call("POST", "/users/register", {"name": "A", "email": "alice@example.com", "password": password})[0] == 409

    status, setting = http.call("PUT", "/spaces/room-a/presence", {"required": True}, token=admin_token)
    assert status == 200
    booking_id = http.call("POST", "/bookings", BOOKING, token=token)[1]["bookingId"]
    time.set(f"{DAY}T09:00:00")
    code = api.display_code()
    wrong_code = "000000" if code != "000000" else "111111"
    assert http.call("PUT", f"/bookings/{booking_id}/checkin", {"code": wrong_code}, token=token)[0] == 403
    assert http.call("PUT", f"/bookings/{booking_id}/checkin", {"code": code}, token=token)[0] == 200

    old_hash = users.get(alice)["passwordHash"]
    change = {"currentPassword": password, "newPassword": new_password, "email": "alice@new.example"}
    assert http.call("PUT", f"/users/{alice}", change, token=token)[0] == 200
    new_hash = users.get(alice)["passwordHash"]
    assert http.call("GET", "/bookings", token=token)[0] == 401, "the old token is refused, and the refusal is logged"
    assert http.call("GET", "/bookings", token="not-a-token-at-all")[0] == 401

    text = capsys.readouterr().out
    found = [json.loads(line) for line in text.splitlines() if line]
    assert len(of(found, "request")) >= 10 and len(of(found, "authorizer")) >= 5, "the handlers did write"
    assert {entry["reason"] for entry in of(found, "authorizer") if entry["outcome"] == "refused"} == {
        "token revoked", "not one of our tokens"}

    secrets = {
        "password": password, "new password": new_password, "wrong password": "wrong staple",
        "token": token, "token signature": token.split(".")[2], "garbage token": "not-a-token-at-all",
        "display key": setting["displayKey"],
        "password hash": old_hash.split("$")[-1], "new password hash": new_hash.split("$")[-1],
        "email": "alice@example.com", "new email": "alice@new.example", "any address": "@",
    }
    for what, secret in secrets.items():
        assert secret not in text, f"the {what} was written to the log"
    # The codes are six digits, which an id or a timestamp may contain by chance: look outside those.
    rest = re.sub(r'"Timestamp":\d+', "", UUID.sub("", text))
    assert code not in rest and wrong_code not in rest, "a check-in code was written to the log"


def test_a_failure_while_signing_in_does_not_write_the_credentials(http, capsys, monkeypatch):
    http.sign_up("alice")
    monkeypatch.setattr(users, "by_email", broken)
    capsys.readouterr()
    status, body = http.call("POST", "/users/login", {"email": "alice@example.com", "password": "correct horse"})
    assert (status, body) == (500, INTERNAL)
    text = capsys.readouterr().out
    assert '"traceback"' in text and "alice@example.com" not in text and "correct horse" not in text


def test_a_field_with_a_forbidden_name_is_blanked_whatever_it_holds(capsys):
    log.info("anything", password="hunter2hunter2", Token="eyJhbGciOi", email="someone@example.com",
             displayKey="c2VjcmV0", userId="u-1", nothing=None)
    (line,) = written(capsys)
    assert {name: line[name] for name in ("password", "Token", "email", "displayKey")} == dict.fromkeys(
        ("password", "Token", "email", "displayKey"), "[redacted]")
    assert line["userId"] == "u-1" and "nothing" not in line


# ───────────────────────── on Lambda ─────────────────────────

class Context:
    aws_request_id = "0d7a1f5e-an-invocation"


def test_on_lambda_a_line_names_the_function_the_invocation_and_the_trace(quiet, capsys, monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "SpacebookStack-DeadlineSweepFn-abc123")
    monkeypatch.setenv("_X_AMZN_TRACE_ID", "Root=1-67891233-abcdef012345678912345678;Parent=53995c3f42cd8ad8;Sampled=1")
    sweep.handler({}, Context())
    (line,) = written(capsys)
    assert line["function"] == "SpacebookStack-DeadlineSweepFn-abc123"
    assert line["requestId"] == Context.aws_request_id
    assert line["traceId"] == "1-67891233-abcdef012345678912345678"

    monkeypatch.setenv("_X_AMZN_TRACE_ID", "Root=1-67891233-abcdef012345678912345678;Parent=53995c3f42cd8ad8;Sampled=0")
    sweep.handler({}, None)
    (line,) = written(capsys)
    assert "traceId" not in line and "requestId" not in line, "no trace was recorded, so there is none to point at"


# ───────────────────────── the functions nobody is waiting for ─────────────────────────

def test_the_reconciler_reports_every_run_and_names_what_it_had_to_apply(quiet, time, capsys):
    api = quiet
    assert sweep.handler({}, None) == {"overdue": 0, "applied": 0}
    (line,) = written(capsys)
    assert (line["event"], line["level"]) == ("reconciler_run", "info")
    assert embedded(line) == {"ReconcilerOverdue": 0, "ReconcilerApplied": 0}, "zeros are written too"
    assert line["_aws"]["CloudWatchMetrics"][0]["Dimensions"] == [[]]

    booking = api.booked("alice", "09:00", "10:00")
    time.set(f"{DAY}T09:06:01")
    capsys.readouterr()
    sweep.handler({}, None)
    reconciled, run = written(capsys)
    assert (reconciled["event"], reconciled["level"], reconciled["bookingId"], reconciled["kind"]) == (
        "deadline_reconciled", "warning", booking["bookingId"], "noshow")
    assert (run["event"], run["level"]) == ("reconciler_run", "warning")
    assert embedded(run) == {"ReconcilerOverdue": 1, "ReconcilerApplied": 1}


def test_a_background_function_that_raises_writes_one_error_line_and_still_raises(quiet, capsys, monkeypatch):
    monkeypatch.setattr(bookings, "overdue", broken)
    with pytest.raises(RuntimeError):
        sweep.handler({}, None)
    (line,) = written(capsys)
    assert (line["event"], line["level"], line["handler"], line["exception"]) == (
        "invocation_failed", "error", "lifecycle.sweep", "RuntimeError")
    assert "sweep.py" in line["traceback"]


def test_the_stream_consumer_counts_a_change_once_however_often_its_record_is_retried(api, stack, time, capsys):
    stack.queue.fail_publish = 2            # SNS is down for the first two attempts
    booking = api.booked("alice", "09:00", "10:00")
    stack.settle()
    time.set(f"{DAY}T09:05:00")             # nobody checks in
    stack.settle()
    assert api.booking(booking["bookingId"])["status"] == "released"

    found = written(capsys)
    failed = of(found, "stream_record_failed")
    assert len(failed) == 2
    assert all(entry["level"] == "error" and entry["bookingId"] == booking["bookingId"] and "traceback" in entry
               for entry in failed)
    totals = {}
    for line in of(found, "bookings_stream_batch"):
        assert line["records"] >= 1
        for name, value in embedded(line).items():
            totals[name] = totals.get(name, 0) + value
    assert totals == {"BookingsCreated": 1, "NoShowReleases": 1, "OffersMade": 0, "OffersExpired": 0,
                      "StreamRecordsFailed": 2}
    assert of(found, "slots_stream_batch") and of(found, "deadline") and of(found, "analytics_batch")


def test_the_analytics_consumer_reports_the_messages_it_could_not_count(quiet, capsys):
    good = {"eventId": "b1#booking_created", "eventType": "booking_created", "bookingId": "b1", "spaceId": "room-a",
            "startTime": f"{DAY}T09:00:00", "userId": "alice"}
    records = [
        {"messageId": "m1", "body": json.dumps({"Message": json.dumps(good)})},
        {"messageId": "m2", "body": "not json"},
        {"messageId": "m3", "body": json.dumps({"Message": json.dumps({"eventType": "something_else"})})},
    ]
    capsys.readouterr()
    assert process_event.handler({"Records": records}, None) == {"batchItemFailures": [{"itemIdentifier": "m2"}]}
    failed, ignored, summary = written(capsys)
    assert (failed["event"], failed["level"], failed["messageId"]) == ("analytics_event_failed", "error", "m2")
    assert (ignored["event"], ignored["level"], ignored["eventType"]) == ("analytics_event_ignored", "warning", "something_else")
    assert (summary["event"], summary["messages"], summary["counted"], summary["ignored"]) == ("analytics_batch", 3, 1, 1)
    assert embedded(summary) == {"AnalyticsEventsFailed": 1}


def test_the_authorizer_tells_a_refused_token_from_a_failure_of_its_own(http, capsys, monkeypatch):
    """Lambda counts both as errors, because refusing means raising. Only the second one is a problem."""
    alice, token = http.sign_up("alice")
    capsys.readouterr()

    assert http.call("GET", "/bookings", token=token)[0] == 200
    (allowed,) = of(written(capsys), "authorizer")
    assert (allowed["level"], allowed["outcome"], allowed["userId"]) == ("info", "allowed", alice)

    assert http.call("GET", "/bookings", token=token + "x")[0] == 401
    (refused,) = written(capsys)
    assert (refused["event"], refused["level"], refused["outcome"], refused["reason"]) == (
        "authorizer", "info", "refused", "bad signature")
    assert "_aws" not in refused, "a refusal is not counted as a failure"

    monkeypatch.setattr(users, "get", broken)
    with pytest.raises(RuntimeError):
        authorizer.handler({"authorizationToken": f"Bearer {token}", "methodArn": "arn:aws:execute-api:x:1:a/prod/GET/b"}, None)
    text = capsys.readouterr().out
    (failed,) = [json.loads(line) for line in text.splitlines()]
    assert (failed["level"], failed["outcome"], failed["exception"]) == ("error", "failed", "RuntimeError")
    assert embedded(failed) == {"AuthorizerFailures": 1}
    assert token not in text


# ───────────────────────── the stack ─────────────────────────

@pytest.fixture(scope="module")
def resources() -> dict:
    return json.loads(runtime.TEMPLATE.read_text())["Resources"]


def of_type(resources: dict, kind: str) -> dict:
    return {name: resource["Properties"] for name, resource in resources.items() if resource["Type"] == kind}


def watched(alarm: dict) -> list:
    """Every metric an alarm reads, as (namespace, name, {dimension: value}), through its expression if it has one."""
    if "MetricName" in alarm:
        found = [alarm]
    else:
        found = [entry["MetricStat"]["Metric"] for entry in alarm["Metrics"] if "MetricStat" in entry]
    return [(metric["Namespace"], metric["MetricName"], {d["Name"]: d["Value"] for d in metric.get("Dimensions", [])})
            for metric in found]


def alarms_on(resources: dict, namespace: str, name: str, **dimensions) -> list:
    return [alarm for alarm in of_type(resources, "AWS::CloudWatch::Alarm").values()
            if any(found == (namespace, name, dimensions) for found in watched(alarm))]


def test_every_dead_letter_queue_has_an_alarm(resources):
    """A dead-letter queue nobody watches is a place where work disappears quietly."""
    dead_letter_queues = set()
    for queue in of_type(resources, "AWS::SQS::Queue").values():
        if "RedrivePolicy" in queue:
            dead_letter_queues.add(queue["RedrivePolicy"]["deadLetterTargetArn"]["Fn::GetAtt"][0])
    for mapping in of_type(resources, "AWS::Lambda::EventSourceMapping").values():
        if "DestinationConfig" in mapping:
            dead_letter_queues.add(mapping["DestinationConfig"]["OnFailure"]["Destination"]["Fn::GetAtt"][0])
    assert len(dead_letter_queues) == 2

    for queue in dead_letter_queues:
        (alarm,) = alarms_on(resources, "AWS/SQS", "ApproximateNumberOfMessagesVisible",
                             QueueName={"Fn::GetAtt": [queue, "QueueName"]})
        assert (alarm["ComparisonOperator"], alarm["Threshold"]) == ("GreaterThanOrEqualToThreshold", 1), "one message is enough"
        assert alarm["TreatMissingData"] == "notBreaching", "an idle queue reports nothing, which is not a breach"


def test_every_alarm_tells_someone(resources):
    topics = of_type(resources, "AWS::SNS::Topic")
    alarms = of_type(resources, "AWS::CloudWatch::Alarm")
    assert len(alarms) >= 10
    for name, alarm in alarms.items():
        assert alarm.get("ActionsEnabled") is not False, name
        assert alarm.get("AlarmActions"), f"{name} changes state and nobody hears about it"
        assert all(action["Ref"] in topics for action in alarm["AlarmActions"] + alarm.get("OKActions", [])), name
        assert alarm["AlarmDescription"] and alarm["AlarmName"].startswith("SpaceBook-"), name
        assert alarm.get("TreatMissingData") in ("notBreaching", "breaching"), f"{name} leaves missing data to the default"


def test_no_address_is_in_the_stack_unless_one_is_given_when_deploying(resources):
    protocols = {subscription["Protocol"] for subscription in of_type(resources, "AWS::SNS::Subscription").values()}
    assert "email" not in protocols
    assert "@" not in json.dumps(of_type(resources, "AWS::SNS::Subscription"))


def our_functions(resources: dict) -> dict:
    """The stack's own functions (not the helper CDK adds to empty the photo bucket on deletion)."""
    return {name: function for name, function in of_type(resources, "AWS::Lambda::Function").items()
            if str(function.get("Runtime", "")).startswith("python")}


def test_every_function_has_a_log_group_that_expires_and_goes_with_the_stack(resources):
    functions = our_functions(resources)
    assert len(functions) >= 30, "the filter above should find the stack's own functions"
    seen = set()
    for name, function in functions.items():
        group = resources[function["LoggingConfig"]["LogGroup"]["Ref"]]
        assert group["Type"] == "AWS::Logs::LogGroup", name
        assert 1 <= group["Properties"]["RetentionInDays"] <= 365, f"{name} keeps its logs for ever"
        assert group["DeletionPolicy"] == "Delete" and group["UpdateReplacePolicy"] == "Delete", f"{name}'s logs outlive the stack"
        seen.add(group["Properties"]["LogGroupName"])
    assert len(seen) == len(functions), "one group each"


def test_every_function_and_the_api_stage_are_traced(resources):
    for name, function in our_functions(resources).items():
        assert function.get("TracingConfig") == {"Mode": "Active"}, name
    (stage,) = of_type(resources, "AWS::ApiGateway::Stage").values()
    assert stage["TracingEnabled"] is True


def test_the_functions_whose_failures_nobody_sees_have_alarms(resources):
    functions = of_type(resources, "AWS::Lambda::Function")

    def named(handler: str) -> dict:
        (name,) = [name for name, function in functions.items() if function.get("Handler") == handler]
        return {"Ref": name}

    # Whatever is fed by a stream or a queue, found from the template so that a new consumer
    # without an alarm fails here.
    consumers = [mapping["FunctionName"] for mapping in of_type(resources, "AWS::Lambda::EventSourceMapping").values()]
    assert len(consumers) == 3
    quiet = consumers + [named("lifecycle.deadline.handler"), named("lifecycle.sweep.handler")]
    for function in quiet:
        assert alarms_on(resources, "AWS/Lambda", "Errors", FunctionName=function), function
        assert alarms_on(resources, "AWS/Lambda", "Throttles", FunctionName=function), function
    assert alarms_on(resources, "AWS/Lambda", "Throttles", FunctionName=named("user.authorizer.handler"))
    # The authorizer's Errors count refused tokens; its alarm is on the failures it counts itself.
    assert alarms_on(resources, metrics.NAMESPACE, metrics.AUTHORIZER_FAILURES)
    assert not alarms_on(resources, "AWS/Lambda", "Errors", FunctionName=named("user.authorizer.handler"))

    streams = [mapping["FunctionName"] for mapping in of_type(resources, "AWS::Lambda::EventSourceMapping").values()
               if "StartingPosition" in mapping]
    assert len(streams) == 2
    for function in streams:
        (alarm,) = alarms_on(resources, "AWS/Lambda", "IteratorAge", FunctionName=function)
        assert alarm["Statistic"] == "Maximum" and alarm["TreatMissingData"] == "notBreaching"

    # The consumers that report failures per record never raise, so their alarms must also read
    # the failures the functions count themselves.
    for handler, counted in (("lifecycle.on_booking_change.handler", metrics.STREAM_RECORDS_FAILED),
                             ("analytics.process_event.handler", metrics.ANALYTICS_EVENTS_FAILED)):
        (alarm,) = alarms_on(resources, "AWS/Lambda", "Errors", FunctionName=named(handler))
        assert (metrics.NAMESPACE, counted, {}) in watched(alarm), handler

    (api_alarm,) = alarms_on(resources, "AWS/ApiGateway", "5XXError", ApiName="SpaceBook API")
    assert api_alarm["Statistic"] == "Sum"


def test_the_reconciler_is_watched_for_what_it_applies_and_for_going_quiet(resources):
    (applied,) = alarms_on(resources, metrics.NAMESPACE, metrics.RECONCILER_APPLIED)
    assert (applied["Statistic"], applied["ComparisonOperator"], applied["Threshold"], applied["EvaluationPeriods"]) == (
        "Sum", "GreaterThanOrEqualToThreshold", 1, 1), "the normal number is zero, so one is news"
    by_missing = {alarm["TreatMissingData"]: alarm for alarm in alarms_on(resources, metrics.NAMESPACE, metrics.RECONCILER_OVERDUE)}
    assert set(by_missing) == {"notBreaching", "breaching"}
    silent = by_missing["breaching"]
    assert (silent["Statistic"], silent["ComparisonOperator"], silent["Threshold"]) == ("SampleCount", "LessThanThreshold", 1)
    assert silent["Period"] >= 3 * 300, "the reconciler runs every five minutes; one late run is not silence"


def test_the_alarms_and_the_dashboard_read_only_metrics_that_a_function_writes(resources):
    """The names exist twice, in metrics.py and in the stack. A misspelt one is an alarm that can never fire."""
    read = set()
    for alarm in of_type(resources, "AWS::CloudWatch::Alarm").values():
        read |= {(name, tuple(sorted(dimensions))) for namespace, name, dimensions in watched(alarm)
                 if namespace == metrics.NAMESPACE}
    (dashboard,) = of_type(resources, "AWS::CloudWatch::Dashboard").values()
    body = json.loads("".join(part if isinstance(part, str) else "REF" for part in dashboard["DashboardBody"]["Fn::Join"][1]))
    refused = set()
    for widget in body["widgets"]:
        for metric in widget["properties"].get("metrics", []):
            if metric[0] != metrics.NAMESPACE:
                continue
            dimensions = dict(zip(metric[2::2], metric[3::2])) if len(metric) > 2 and isinstance(metric[2], str) else {}
            dimensions = {name: value for name, value in dimensions.items() if isinstance(value, str)}
            read.add((metric[1], tuple(sorted(dimensions))))
            if metric[1] == metrics.REQUESTS_REFUSED:
                refused.add(dimensions["code"])

    assert {name for name, _ in read} == metrics.NAMES, "every metric written is looked at, and nothing else is"
    for name, dimensions in read:
        assert dimensions == (("code",) if name == metrics.REQUESTS_REFUSED else ()), name
    assert refused == metrics.REFUSALS_COUNTED


def test_the_template_stays_well_inside_the_cloudformation_limit(resources):
    assert len(resources) <= 400, "CloudFormation allows 500 resources in a stack; split it before it gets there"


def test_a_review_with_a_body_that_is_not_json_is_a_bad_request_not_a_server_error(http):
    """Otherwise any signed-in client could write error lines and push the 5XX alarm towards its threshold."""
    _, token = http.sign_up("alice")
    for body in ("{not json", "[1, 2]", None):
        status, _, text = server.dispatch(http.routes, "POST", "/reviews", {"Authorization": f"Bearer {token}"}, None, body)
        assert status == 400, (body, text)
