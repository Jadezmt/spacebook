"""
The whole backend on one machine.

DynamoDB Local is the real database engine (conditional writes, transactions, streams). The rest
of AWS is replaced by small in-process stand-ins that keep the delivery guarantees the code has
to cope with:

    DynamoDB Streams -> Lambda     StreamPump: polls the table's stream, calls the handler,
                                   redelivers on failure (at least once, in order)
    SNS -> SQS -> Lambda           LocalQueue: at-least-once delivery with optional duplicates
    EventBridge Scheduler          LocalScheduler: named one-time timers, fired by the test or a ticker
    Amazon SES                     LocalMailbox: keeps every message it is handed, for the tests to read

Tables are created from the synthesized CloudFormation template, so the keys, indexes and streams
under test are exactly the ones the stack deploys.

    cd backend && npx cdk synth -q        # writes cdk.out/SpacebookStack.template.json
    docker run -d -p 8000:8000 amazon/dynamodb-local -jar DynamoDBLocal.jar -inMemory -sharedDb
"""
import json
import os
import random
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
TEMPLATE = BACKEND / "cdk.out" / "SpacebookStack.template.json"
ENDPOINT = os.environ.get("DYNAMODB_ENDPOINT", "http://localhost:8000")

os.environ.update({
    "AWS_ENDPOINT_URL_DYNAMODB": ENDPOINT,
    "AWS_ACCESS_KEY_ID": "local",
    "AWS_SECRET_ACCESS_KEY": "local",
    "AWS_DEFAULT_REGION": "us-west-2",
    "SNS_TOPIC_ARN": "arn:aws:sns:local:000000000000:SpaceBook-AnalyticsEvents",
    "DEADLINE_FUNCTION_ARN": "arn:aws:lambda:local:000000000000:function:deadline",
    "SCHEDULER_ROLE_ARN": "arn:aws:iam::000000000000:role/scheduler",
    # Stand-ins for the two Secrets Manager secrets. Never used outside this machine.
    "AUTH_SECRET": "local-only-token-signing-key-0123456789abcdef",
    "CHECKIN_KEY": "local-only-checkin-code-key-0123456789abcdef",
    # Mail is "sent" from this address into the LocalMailbox. Should a message ever be sent while
    # no stand-in is plugged in, the request goes to this machine and fails; it can not reach SES.
    "MAIL_FROM": "no-reply@spacebook.local",
    "AWS_ENDPOINT_URL_SES": ENDPOINT,
})
# Having a sender would turn this on (see common/config.py). Locally it is opt-in, so that the
# demo accounts and the tests that do not care about it can book.
os.environ.setdefault("REQUIRE_VERIFIED_EMAIL", "false")
if str(BACKEND / "services") not in sys.path:
    sys.path.insert(0, str(BACKEND / "services"))

import boto3  # noqa: E402
from botocore.config import Config  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402

from common import aws, clock, config  # noqa: E402


def _client(service: str):
    return boto3.client(service, endpoint_url=ENDPOINT, config=Config(max_pool_connections=64))


def table_definitions() -> list:
    if not TEMPLATE.exists():
        raise RuntimeError(f"{TEMPLATE} not found: run `npx cdk synth -q` in backend/ first")
    resources = json.loads(TEMPLATE.read_text())["Resources"]
    wanted = ("TableName", "KeySchema", "AttributeDefinitions", "GlobalSecondaryIndexes",
              "BillingMode", "StreamSpecification")
    definitions = []
    for resource in resources.values():
        if resource["Type"] != "AWS::DynamoDB::Table":
            continue
        definition = {k: v for k, v in resource["Properties"].items() if k in wanted}
        if "StreamSpecification" in definition:
            definition["StreamSpecification"] = {"StreamEnabled": True, **definition["StreamSpecification"]}
        definitions.append(definition)
    return definitions


# Environment variable each function reads its table name from.
TABLE_ENV = {
    "SpaceBook-Bookings": ["BOOKINGS_TABLE", "TABLE_NAME"],
    "SpaceBook-Slots": ["SLOTS_TABLE"],
    "SpaceBook-Waitlist": ["WAITLIST_TABLE"],
    "SpaceBook-Spaces": ["SPACES_TABLE"],
    "SpaceBook-Analytics": ["ANALYTICS_TABLE_NAME"],
    "SpaceBook-Users": ["USERS_TABLE_NAME", "USERS_TABLE"],
    "SpaceBook-UserLimits": ["LIMITS_TABLE"],
    "SpaceBook-Reviews": ["REVIEWS_TABLE"],
}


current_suffix = ""
STOP_TIMEOUT = 300           # seconds a stopped stack waits for its workers (see LocalStack.stop)


def create_tables(suffix: str = "") -> list:
    """
    Create every table of the stack, empty, as "<name><suffix>", and point the functions at them.
    A fresh suffix per test gives each test its own tables and streams.
    """
    global current_suffix
    current_suffix = suffix
    client = _client("dynamodb")
    existing = set(client.list_tables()["TableNames"])
    names = []
    for definition in table_definitions():
        base = definition["TableName"]
        definition = dict(definition, TableName=base + suffix)
        if definition["TableName"] in existing:
            client.delete_table(TableName=definition["TableName"])
        client.create_table(**definition)
        for variable in TABLE_ENV.get(base, []):
            os.environ[variable] = definition["TableName"]
        names.append(definition["TableName"])
    return names


def drop_tables(names: list) -> None:
    client = _client("dynamodb")
    for name in names:
        client.delete_table(TableName=name)


def _error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


class LocalScheduler:
    """Stands in for EventBridge Scheduler: named one-time schedules that invoke the deadline function."""

    def __init__(self):
        self._lock = threading.Lock()
        self.schedules = {}
        self.created = 0
        self.fired = 0

    def create_schedule(self, **kwargs):
        expression = kwargs["ScheduleExpression"]
        zone = ZoneInfo(kwargs.get("ScheduleExpressionTimezone", "UTC"))
        when = datetime.fromisoformat(expression[len("at("):-1]).replace(tzinfo=zone)
        with self._lock:
            if kwargs["Name"] in self.schedules:
                raise _error("ConflictException", "CreateSchedule")
            self.schedules[kwargs["Name"]] = (when, json.loads(kwargs["Target"]["Input"]))
            self.created += 1
        return {"ScheduleArn": f"arn:aws:scheduler:local:000000000000:schedule/{kwargs['GroupName']}/{kwargs['Name']}"}

    def delete_schedule(self, **kwargs):
        with self._lock:
            if self.schedules.pop(kwargs["Name"], None) is None:
                raise _error("ResourceNotFoundException", "DeleteSchedule")
        return {}

    def run_due(self, now) -> int:
        """Fire every schedule whose time has come. Returns how many fired."""
        from lifecycle import deadline
        with self._lock:
            due = sorted((when, name) for name, (when, _) in self.schedules.items() if when <= now)
            payloads = [self.schedules.pop(name)[1] for _, name in due]
        for payload in payloads:
            deadline.handler(payload, None)
            self.fired += 1
        return len(payloads)


class LocalMailbox:
    """
    Stands in for Amazon SES: `send_email` is the call the code makes. Nothing leaves the
    process; every message is kept in `sent` as {"from", "to", "subject", "text"}.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.sent = []
        self.fail_send = 0             # make the next N sends fail (the address is rejected, SES is down)
        self.echo = False              # the dev server prints each message, so its link can be opened

    def send_email(self, **kwargs):
        message = {
            "from": kwargs["Source"],
            "to": kwargs["Destination"]["ToAddresses"][0],
            "subject": kwargs["Message"]["Subject"]["Data"],
            "text": kwargs["Message"]["Body"]["Text"]["Data"],
        }
        with self._lock:
            if self.fail_send > 0:
                self.fail_send -= 1
                raise _error("MessageRejected", "SendEmail")
            self.sent.append(message)
        if self.echo:
            print(f"\n--- mail to {message['to']}: {message['subject']}\n{message['text']}---", flush=True)
        return {"MessageId": "local"}

    def to(self, address: str) -> list:
        with self._lock:
            return [message for message in self.sent if message["to"] == address]


class LocalQueue:
    """
    Stands in for the SNS topic and its SQS queue in front of the analytics function.

    `publish` is the SNS call the code makes. Messages are delivered in batches; a message whose
    handler failed is delivered again, and `duplicate_rate` re-delivers successful ones too.
    """

    def __init__(self, stack, consumers: int = 1, duplicate_rate: float = 0.0, seed: int = 0):
        self.stack = stack
        self.consumers = consumers
        self.duplicate_rate = duplicate_rate
        self.fail_publish = 0          # make the next N publishes fail (SNS unavailable)
        self._random = random.Random(seed)
        self._lock = threading.Lock()
        self._messages = []
        self._in_flight = 0
        self.published = 0
        self.delivered = 0

    def publish(self, **kwargs):
        with self._lock:
            if self.fail_publish > 0:
                self.fail_publish -= 1
                raise _error("InternalError", "Publish")
            self._messages.append({"messageId": str(uuid.uuid4()), "body": json.dumps({"Message": kwargs["Message"]})})
            self.published += 1
        return {"MessageId": "local"}

    def idle(self) -> bool:
        with self._lock:
            return not self._messages and self._in_flight == 0

    def _take(self) -> list:
        with self._lock:
            batch, self._messages = self._messages[:10], self._messages[10:]
            self._in_flight += len(batch)
            return batch

    def work(self) -> None:
        from analytics import process_event
        while not self.stack.stopping.is_set():
            batch = self._take()
            if not batch:
                time.sleep(0.005)
                continue
            try:
                reply = process_event.handler({"Records": batch}, None)
                failed = {f["itemIdentifier"] for f in reply.get("batchItemFailures", [])}
            except Exception:
                traceback.print_exc()
                failed = {m["messageId"] for m in batch}
            with self._lock:
                for message in batch:
                    if message["messageId"] in failed or self._random.random() < self.duplicate_rate:
                        self._messages.append(message)
                self._in_flight -= len(batch)
                self.delivered += len(batch)
            self.stack.bump()


class StreamPump:
    """Delivers a table's change stream to a handler the way a Lambda event source mapping does."""

    def __init__(self, stack, table: str, handler, batch_size: int = 25, max_attempts: int = 10):
        self.stack = stack
        self.table = table
        self.handler = handler
        self.batch_size = batch_size
        self.max_attempts = max_attempts
        self.streams = _client("dynamodbstreams")
        self.arn = _client("dynamodb").describe_table(TableName=table)["Table"]["LatestStreamArn"]
        self.seen_generation = -1
        self.empty_polls = 0
        self.dead = []
        self.last_sequence = {}

    def idle_at(self, generation: int) -> bool:
        return self.seen_generation == generation and self.empty_polls >= 3

    def _shards(self) -> list:
        return [shard["ShardId"] for shard in
                self.streams.describe_stream(StreamArn=self.arn)["StreamDescription"]["Shards"]]

    def _iterator(self, shard: str) -> str:
        """Continue after the last record delivered from this shard, or start at its beginning."""
        position = {"ShardIteratorType": "TRIM_HORIZON"}
        if shard in self.last_sequence:
            position = {"ShardIteratorType": "AFTER_SEQUENCE_NUMBER", "SequenceNumber": self.last_sequence[shard]}
        return self.streams.get_shard_iterator(StreamArn=self.arn, ShardId=shard, **position)["ShardIterator"]

    def _deliver(self, records: list) -> None:
        for record in records:  # the event a Lambda receives has JSON-friendly timestamps
            record["dynamodb"].pop("ApproximateCreationDateTime", None)
        remaining = records
        for _ in range(self.max_attempts):
            try:
                reply = self.handler({"Records": remaining}, None) or {}
                failures = reply.get("batchItemFailures", [])
                if not failures:
                    return
                first = failures[0]["itemIdentifier"]
                position = next(i for i, r in enumerate(remaining) if r["dynamodb"]["SequenceNumber"] == first)
                remaining = remaining[position:]
            except Exception:
                traceback.print_exc()
            time.sleep(0.01)
        self.dead.extend(remaining)

    def work(self) -> None:
        iterators = {shard: self._iterator(shard) for shard in self._shards()}
        while not self.stack.stopping.is_set():
            got_any = False
            for shard, iterator in list(iterators.items()):
                try:
                    reply = self.streams.get_records(ShardIterator=iterator, Limit=self.batch_size)
                except ClientError as error:
                    # DynamoDB Local invalidates open iterators when a stream gets its first
                    # record; real streams expire them after 15 minutes. Either way: resume
                    # from the last record we delivered.
                    if error.response["Error"]["Code"] not in ("TrimmedDataAccessException", "ExpiredIteratorException"):
                        raise
                    iterators[shard] = self._iterator(shard)
                    continue
                iterators[shard] = reply.get("NextShardIterator") or self._iterator(shard)
                if reply["Records"]:
                    got_any = True
                    last = reply["Records"][-1]["dynamodb"]["SequenceNumber"]
                    self._deliver(reply["Records"])
                    self.last_sequence[shard] = last
                    self.stack.bump()
            if got_any:
                continue
            generation = self.stack.generation
            if generation != self.seen_generation:
                self.seen_generation, self.empty_polls = generation, 1
            else:
                self.empty_polls += 1
            time.sleep(0.01)


class LocalStack:
    """Wires the functions together the way the CDK stack does."""

    def __init__(self, consumers: int = 1, duplicate_rate: float = 0.0, seed: int = 0):
        self.stopping = threading.Event()
        self.generation = 0
        self._generation_lock = threading.Lock()
        self.scheduler = LocalScheduler()
        self.queue = LocalQueue(self, consumers=consumers, duplicate_rate=duplicate_rate, seed=seed)
        self.mailbox = LocalMailbox()
        self.pumps = []
        self.threads = []

    def bump(self) -> None:
        with self._generation_lock:
            self.generation += 1

    def start(self, streams: bool = True):
        """`streams=False` leaves the change streams unread, to test what holds before they are."""
        from lifecycle import on_booking_change
        from waitlist import promote
        aws.reset()
        aws.override("scheduler", self.scheduler)
        aws.override("sns", self.queue)
        aws.override("ses", self.mailbox)
        self.pumps = [
            StreamPump(self, config.bookings_table(), on_booking_change.handler),
            StreamPump(self, config.slots_table(), promote.handler),
        ] if streams else []
        workers = [pump.work for pump in self.pumps] + [self.queue.work] * self.queue.consumers
        self.threads = [threading.Thread(target=work, daemon=True) for work in workers]
        for thread in self.threads:
            thread.start()
        return self

    def stop(self) -> None:
        """
        Stop the workers and wait until each has finished what it was in the middle of.

        The wait must not be cut short. A worker resolves the tables' names when it uses them,
        so one that is still running after its stack was "stopped" goes on to write into
        whatever tables exist by then: the next test's. That happened (with a five-second limit
        here and a database slowed down by other work) and showed up as a test whose counters
        did not match its own bookings. A worker that does not finish at all is an error to
        report, not something to leave behind.
        """
        self.stopping.set()
        for thread in self.threads:
            thread.join(timeout=STOP_TIMEOUT)
        if any(thread.is_alive() for thread in self.threads):
            raise RuntimeError(f"a worker of the local stack was still running {STOP_TIMEOUT} s after it was stopped")

    def drain(self, timeout: float = 30.0) -> None:
        """Wait until every stream record and queued message has been handled, including the ones they cause."""
        self.bump()
        deadline = time.time() + timeout
        while time.time() < deadline:
            generation = self.generation
            if self.queue.idle() and all(pump.idle_at(generation) for pump in self.pumps):
                if generation == self.generation and self.queue.idle():
                    return
            time.sleep(0.005)
        raise TimeoutError("the local stack did not become idle")

    def settle(self) -> None:
        """Drain, fire the timers that are due at the current clock time, and repeat until nothing moves."""
        while True:
            self.drain()
            if self.scheduler.run_due(clock.now()) == 0:
                return

    @property
    def dead_letters(self) -> list:
        return [record for pump in self.pumps for record in pump.dead]
