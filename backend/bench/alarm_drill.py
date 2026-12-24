"""
An incident on purpose, against a deployment: break two functions, see who is told and when,
repair them, put the lost work back, and check that nothing was counted twice or not at all.

    python -m bench.alarm_drill <api url> --out bench/results/aws/alarm-drill.json

Unlike the other tools here this one needs AWS credentials for the deployment's account: it
changes two functions' configuration and reads alarms and queues. It puts everything back, also
after an error or Ctrl-C. It takes about 40 minutes, nearly all of it waiting for CloudWatch,
so the credentials have to last that long: with short-lived ones it stops while waiting for the
alarms to end, after the part that matters (the first run did, 8 minutes after the repair).

  1. A temporary queue is subscribed to the alarm topic, to record what a subscriber is sent.
  2. The analytics consumer and the dashboard function are pointed at a table that does not
     exist. From here on every analytics event fails, and the dashboard answers 500.
  3. For seven minutes a booking is made and cancelled every few seconds (two events each), and
     the dashboard is opened a few times.
  4. Expected: the events are delivered three times each and end up in the dead-letter queue;
     `AnalyticsDLQ-NotEmpty`, `ProcessAnalyticsEvent-Failing` and `Api-5xx` go to ALARM and the
     topic is notified. How long each takes from the first failure is recorded.
  5. The two functions are repaired, and the dead letters are moved back to the queue they came
     from, as OPERATIONS.md says to (`start-message-move-task`), repeatedly until the queue
     stays empty: messages keep arriving there for a minute or so after the repair.
  6. Expected: the queue empties, the dashboard's counters for the drill's room show exactly
     the bookings and cancellations made (each event counted once although every one was
     delivered at least four times), and the three alarms return to OK, which the topic is
     told as well.

The counters compared are those of the one room the drill creates, so other people using the
deployment meanwhile do not disturb it (their events fail and are put back like the drill's).
Its accounts have addresses that do not exist; where the deployment wants a confirmed address
before booking, the drill marks its own accounts confirmed in the table.
"""
import argparse
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import boto3

from bench import live_check
from bench.live_check import Accounts, Rooms, book, call, slot_on, steady, venue_now

STACK = "SpacebookStack"
ALARMS = ("SpaceBook-AnalyticsDLQ-NotEmpty", "SpaceBook-ProcessAnalyticsEvent-Failing", "SpaceBook-Api-5xx")
MISSING_TABLE = "SpaceBook-Analytics-not-there"
BROKEN_FOR = 7 * 60          # seconds: long enough for failures in two five-minute periods
EVERY = 6                    # seconds between bookings while broken


def seconds_since(began: float) -> int:
    return round(time.time() - began)


def note(text: str) -> None:
    print(f"{datetime.now().strftime('%H:%M:%S')}  {text}", flush=True)


class Deployment:
    """The parts of the stack the drill touches, found by their names in the stack."""

    def __init__(self):
        self.cloudformation, self.functions = boto3.client("cloudformation"), boto3.client("lambda")
        self.sqs, self.sns, self.cloudwatch = boto3.client("sqs"), boto3.client("sns"), boto3.client("cloudwatch")
        self.tables = boto3.resource("dynamodb")
        stack = self.cloudformation.describe_stacks(StackName=STACK)["Stacks"][0]
        self.topic = next(o["OutputValue"] for o in stack["Outputs"] if o["OutputKey"] == "AlarmTopicArn")
        resources = [
            resource
            for page in self.cloudformation.get_paginator("list_stack_resources").paginate(StackName=STACK)
            for resource in page["StackResourceSummaries"]
        ]

        def function(prefix: str) -> str:
            return next(r["PhysicalResourceId"] for r in resources
                        if r["ResourceType"] == "AWS::Lambda::Function" and r["LogicalResourceId"].startswith(prefix))

        self.consumer, self.dashboard = function("ProcessAnalyticsEventFn"), function("GetAnalyticsFn")
        self.dead_letters = self.sqs.get_queue_url(QueueName="SpaceBook-AnalyticsDLQ")["QueueUrl"]
        self.dead_letters_arn = self.attribute(self.dead_letters, "QueueArn")
        self.inbox = None
        self.subscription = None
        self.original = {}

    def attribute(self, queue: str, name: str) -> str:
        return self.sqs.get_queue_attributes(QueueUrl=queue, AttributeNames=[name])["Attributes"][name]

    def waiting(self, queue: str) -> int:
        attributes = self.sqs.get_queue_attributes(
            QueueUrl=queue, AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])
        return sum(int(value) for value in attributes["Attributes"].values())

    # ── a subscriber of our own ──

    def listen(self) -> None:
        self.inbox = self.sqs.create_queue(QueueName=f"SpaceBook-drill-{uuid.uuid4().hex[:8]}")["QueueUrl"]
        arn = self.attribute(self.inbox, "QueueArn")
        policy = {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": {"Service": "sns.amazonaws.com"}, "Action": "sqs:SendMessage",
            "Resource": arn, "Condition": {"ArnEquals": {"aws:SourceArn": self.topic}},
        }]}
        self.sqs.set_queue_attributes(QueueUrl=self.inbox, Attributes={"Policy": json.dumps(policy)})
        self.subscription = self.sns.subscribe(
            TopicArn=self.topic, Protocol="sqs", Endpoint=arn, ReturnSubscriptionArn=True)["SubscriptionArn"]

    def heard(self) -> list:
        """Every notification that has arrived since the last call: (alarm, new state, when CloudWatch says it changed)."""
        found = []
        while True:
            batch = self.sqs.receive_message(QueueUrl=self.inbox, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", [])
            if not batch:
                return found
            for message in batch:
                alarm = json.loads(json.loads(message["Body"])["Message"])
                found.append((alarm["AlarmName"], alarm["NewStateValue"], alarm["StateChangeTime"]))
                self.sqs.delete_message(QueueUrl=self.inbox, ReceiptHandle=message["ReceiptHandle"])

    def stop_listening(self) -> None:
        if self.subscription:
            self.sns.unsubscribe(SubscriptionArn=self.subscription)
        if self.inbox:
            self.sqs.delete_queue(QueueUrl=self.inbox)

    # ── breaking and repairing ──

    def _configure(self, function: str, variables: dict) -> None:
        self.functions.update_function_configuration(FunctionName=function, Environment={"Variables": variables})
        self.functions.get_waiter("function_updated_v2").wait(FunctionName=function)

    def break_analytics(self) -> None:
        for function in (self.consumer, self.dashboard):
            variables = self.functions.get_function_configuration(FunctionName=function)["Environment"]["Variables"]
            self.original[function] = variables
            self._configure(function, {**variables, "ANALYTICS_TABLE_NAME": MISSING_TABLE})

    def repair(self) -> None:
        for function, variables in list(self.original.items()):
            self._configure(function, variables)
            del self.original[function]

    # ── looking ──

    def states(self) -> dict:
        found = self.cloudwatch.describe_alarms(AlarmNames=list(ALARMS))["MetricAlarms"]
        return {alarm["AlarmName"]: alarm["StateValue"] for alarm in found}

    def changed(self, since: float) -> dict:
        """{alarm: (its state, seconds from `since` to the moment CloudWatch says it entered that state)}."""
        found = self.cloudwatch.describe_alarms(AlarmNames=list(ALARMS))["MetricAlarms"]
        return {alarm["AlarmName"]: (alarm["StateValue"], round(alarm["StateTransitionedTimestamp"].timestamp() - since))
                for alarm in found}

    def notified(self, alarm: str, since: datetime) -> list:
        """What the alarm did to its topic since then, from CloudWatch's own record of the alarm."""
        history = self.cloudwatch.describe_alarm_history(
            AlarmName=alarm, HistoryItemType="Action", StartDate=since, MaxRecords=20)["AlarmHistoryItems"]
        return sorted(item["HistorySummary"].split(" arn:")[0] for item in history)

    def counted(self, space: str) -> dict:
        """What the dashboard has counted for one room."""
        item = self.tables.Table("SpaceBook-Analytics").get_item(
            Key={"metricType": "SPACE", "metricKey": space}, ConsistentRead=True).get("Item", {})
        return {"bookings": int(item.get("totalBookings", 0)), "cancellations": int(item.get("totalCancellations", 0))}

    def set_on_account(self, user_id: str, name: str, value) -> None:
        self.tables.Table("SpaceBook-Users").update_item(
            Key={"userId": user_id}, UpdateExpression="SET #n = :v",
            ExpressionAttributeNames={"#n": name}, ExpressionAttributeValues={":v": value})


def wait_for(what: str, done, timeout: int, every: int = 15):
    """Poll `done()` until it returns something true. Returns (its value, seconds waited) or (None, seconds)."""
    began = time.time()
    while time.time() - began < timeout:
        value = done()
        if value:
            return value, seconds_since(began)
        time.sleep(every)
    note(f"gave up waiting for {what} after {timeout} s")
    return None, seconds_since(began)


def drill(api: str) -> dict:
    aws = Deployment()
    accounts = Accounts(api, uuid.uuid4().hex[:8])
    rooms = Rooms(api, accounts)
    report = {"at": datetime.now().isoformat(timespec="seconds"), "broken_for_s": BROKEN_FOR}
    began_at = datetime.now(timezone.utc)

    before_states = aws.states()
    report["alarms_before"] = before_states
    assert set(before_states.values()) == {"OK"}, f"start from a healthy deployment: {before_states}"
    assert aws.waiting(aws.dead_letters) == 0, "the dead-letter queue is not empty"

    # An admin to open the dashboard: made the only way there is, by editing the table, and
    # before the account's token is first used (the authorizer reads the role once per token).
    admin = accounts.session("drill-admin")
    aws.set_on_account(admin["userId"], "role", "admin")
    for name in ("drill-user", "owner"):
        aws.set_on_account(accounts.session(name)["userId"], "emailVerified", True)
    token = accounts.token("drill-user")
    space = rooms.new("drill")
    assert call("GET", f"{api}/analytics", token=admin["token"])[0] == 200, "the dashboard works before the drill"
    before = aws.counted(space)
    assert before == {"bookings": 0, "cancellations": 0}, before
    made = cancelled = 0

    try:
        aws.listen()
        note("breaking the analytics consumer and the dashboard function")
        aws.break_analytics()
        broken = time.time()

        dashboard_answers = []
        day = venue_now().date() + timedelta(days=4)
        index = 0
        while time.time() - broken < BROKEN_FOR:
            start, end = slot_on(day + timedelta(days=index // 16), index % 16)
            status, booking, _, _ = book(
                api, token, {"spaceId": space, "startTime": start, "endTime": end}, f"{accounts.run}-drill-{index}")
            if status == 201:
                made += 1
                if steady("PUT", f"{api}/bookings/{booking['bookingId']}/cancel", token=token)[0] == 200:
                    cancelled += 1
            if index % 10 == 0:
                dashboard_answers.append(call("GET", f"{api}/analytics", token=admin["token"])[0])
            index += 1
            time.sleep(EVERY)
        report["while_broken"] = {"bookings_made": made, "cancelled": cancelled, "dashboard_answers": dashboard_answers}
        note(f"{made} bookings made and {cancelled} cancelled while broken; dashboard answered {sorted(set(dashboard_answers))}")

        note("waiting for the three alarms")
        reached = {}

        def all_alarming():
            # The time is CloudWatch's own, not the moment this loop happened to look.
            for name, (state, after) in aws.changed(broken).items():
                if state == "ALARM" and name not in reached:
                    reached[name] = after
                    note(f"  {name}: ALARM, {after} s after the functions were broken")
            return len(reached) == len(ALARMS)

        wait_for("the alarms", all_alarming, timeout=25 * 60)
        report["seconds_until_alarm"] = reached
        report["dead_letters"] = aws.waiting(aws.dead_letters)
        report["counted_while_broken"] = aws.counted(space)

        note(f"repairing; {report['dead_letters']} messages are in the dead-letter queue")
        aws.repair()
        repaired = time.time()
        report["dashboard_after_repair"] = steady("GET", f"{api}/analytics", token=admin["token"])[0]
        # One move is not enough. A message that used up its deliveries while the function was
        # broken is put in the dead-letter queue only when the queue next tries to hand it out,
        # which can be up to a visibility timeout after the repair: it arrives after the first
        # move has finished. So: move, wait until nothing has arrived for a while, and move
        # again if something has.
        moved = []
        while len(moved) < 6:
            aws.sqs.start_message_move_task(SourceArn=aws.dead_letters_arn)
            wait_for("the move to finish", lambda: aws.sqs.list_message_move_tasks(
                SourceArn=aws.dead_letters_arn, MaxResults=1)["Results"][0]["Status"] != "RUNNING", timeout=5 * 60, every=5)
            moved.append(aws.sqs.list_message_move_tasks(
                SourceArn=aws.dead_letters_arn, MaxResults=1)["Results"][0].get("ApproximateNumberOfMessagesMoved"))
            note(f"moved {moved[-1]} messages back")
            quiet_since = time.time()
            while time.time() - quiet_since < 150 and aws.waiting(aws.dead_letters) == 0:
                time.sleep(10)
            if aws.waiting(aws.dead_letters) == 0:
                break
        report["redrive"] = {"messages_moved_per_task": moved, "seconds_until_queue_stayed_empty": seconds_since(repaired)}

        expected = {"bookings": made, "cancellations": cancelled}
        wait_for("the counters", lambda: aws.counted(space) == expected, timeout=5 * 60, every=5)
        after = aws.counted(space)
        report["counters"] = {
            "expected": expected, "counted": after,
            "exact": after == expected, "seconds_after_repair": seconds_since(repaired),
        }
        note(f"counters: {report['counters']}")

        note("waiting for the alarms to end")
        ended = {}

        def all_ok():
            for name, (state, after) in aws.changed(repaired).items():
                if state == "OK" and name not in ended:
                    ended[name] = after
                    note(f"  {name}: OK, {after} s after the repair")
            return len(ended) == len(ALARMS)

        wait_for("the alarms to end", all_ok, timeout=30 * 60)
        report["seconds_until_ok_after_repair"] = ended
        time.sleep(30)
        heard = sorted(set(aws.heard()), key=lambda entry: entry[2])
        report["what_a_subscriber_was_sent"] = [{"alarm": name, "state": state} for name, state, _ in heard]
        report["actions_in_cloudwatch_history"] = {name: aws.notified(name, began_at) for name in ALARMS}
    finally:
        aws.repair()
        aws.stop_listening()
        rooms.remove_all()
    report["alarms_after"] = aws.states()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("api", help="base URL of the API, without a trailing slash")
    parser.add_argument("--out", default="")
    arguments = parser.parse_args()
    live_check.ORIGIN = ""
    result = drill(arguments.api.rstrip("/"))
    print(json.dumps(result, indent=2))
    if arguments.out:
        with open(arguments.out, "w") as out:
            json.dump(result, out, indent=2)
