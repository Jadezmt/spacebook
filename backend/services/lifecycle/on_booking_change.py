"""
Consumer of the Bookings table stream.

For every committed status change it (1) publishes the business events to SNS and (2) arms or
clears the booking's timers. Both steps are idempotent, so if this function fails part-way the
stream simply delivers the record again; nothing is lost and nothing is applied twice.
"""
import json
import os
from collections import Counter

from common import aws, bookings, clock, events, log, metrics, schedules, slots
from lifecycle import deadline


def _arm(kind: str, booking_id: str, when) -> None:
    if not schedules.at(kind, booking_id, when):
        deadline.run(kind, booking_id)  # already due


def _handle(record: dict) -> list:
    """Publish and arm for one change. Returns the events it stands for."""
    if record["eventName"] == "REMOVE":
        return []
    old = events.image(record["dynamodb"].get("OldImage"))
    new = events.image(record["dynamodb"].get("NewImage"))
    types = events.from_change(old, new)
    before, after = (old or {}).get("status"), new.get("status")
    if before == after:
        return []

    topic = os.environ.get("SNS_TOPIC_ARN", "")
    timestamp = new["statusHistory"][-1]["at"] if new.get("statusHistory") else clock.iso(clock.now())
    for event_type in types:
        aws.sns().publish(
            TopicArn=topic,
            Message=json.dumps(events.message(event_type, new, timestamp)),
            Subject=event_type,
        )

    booking_id = new["bookingId"]
    if after == "confirmed":
        _arm(schedules.NO_SHOW, booking_id, bookings.checkin_deadline(new))
    elif after == "checked_in":
        _arm(schedules.COMPLETE, booking_id, slots.parse(new["endTime"]))
    elif after == "offered":
        _arm(schedules.OFFER, booking_id, clock.parse(new["offerExpiresAt"]))
    if before == "offered":
        schedules.cancel(schedules.OFFER, booking_id)
    if before == "confirmed" and after in ("cancelled", "checked_in"):
        schedules.cancel(schedules.NO_SHOW, booking_id)
    return types


@log.invocation
def handler(event, context):
    records = event["Records"]
    happened = Counter()
    failures = []
    for record in records:
        try:
            happened.update(_handle(record))
        except Exception:
            sequence = record["dynamodb"]["SequenceNumber"]
            keys = events.image(record["dynamodb"].get("Keys")) or {}
            log.error("stream_record_failed", bookingId=keys.get("bookingId"), sequenceNumber=sequence)
            # Records of a shard are processed in order: report the first failure and the
            # stream redelivers from there.
            failures = [{"itemIdentifier": sequence}]
            break
    # A change is counted when its record has been handled completely, so one that is being
    # retried is not counted once per attempt.
    counted = {name: happened[event_type] for event_type, name in metrics.OF_EVENT.items()}
    counted[metrics.STREAM_RECORDS_FAILED] = len(failures)
    log.info("bookings_stream_batch", records=len(records), metrics=counted)
    return {"batchItemFailures": failures}
