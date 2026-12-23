"""
Consumer of the Bookings table stream.

For every committed status change it (1) publishes the business events to SNS and (2) arms or
clears the booking's timers. Both steps are idempotent, so if this function fails part-way the
stream simply delivers the record again; nothing is lost and nothing is applied twice.
"""
import json
import os
import traceback

from common import aws, bookings, clock, events, schedules, slots
from lifecycle import deadline


def _arm(kind: str, booking_id: str, when) -> None:
    if not schedules.at(kind, booking_id, when):
        deadline.run(kind, booking_id)  # already due


def _handle(record: dict) -> None:
    if record["eventName"] == "REMOVE":
        return
    old = events.image(record["dynamodb"].get("OldImage"))
    new = events.image(record["dynamodb"].get("NewImage"))
    types = events.from_change(old, new)
    before, after = (old or {}).get("status"), new.get("status")
    if before == after:
        return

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
        _arm(schedules.OFFER, booking_id, slots.parse(new["offerExpiresAt"]))
    if before == "offered":
        schedules.cancel(schedules.OFFER, booking_id)
    if before == "confirmed" and after in ("cancelled", "checked_in"):
        schedules.cancel(schedules.NO_SHOW, booking_id)


def handler(event, context):
    for record in event["Records"]:
        try:
            _handle(record)
        except Exception:
            traceback.print_exc()
            # Records of a shard are processed in order: report the first failure and the
            # stream redelivers from there.
            return {"batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}
