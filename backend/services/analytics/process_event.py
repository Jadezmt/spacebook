"""
Consumer of the analytics queue: turns each business event into counter increments.

Counting each event exactly once
--------------------------------
SQS delivers at least once, and the events themselves can be published more than once. So every
event carries an id, and this function writes a marker for that id **in the same transaction** as
all of the event's counter increments:

  * marker already there  -> the transaction is rejected, the event was counted before: skip it
  * anything fails        -> nothing was written, not even the marker; SQS delivers the event
                             again and it is counted then

The earlier version wrote the marker first and then updated the counters one by one. A failure
in between left the marker in place, the retry was skipped as a duplicate, and the counts stayed
short for good.

Failures are reported per message (batchItemFailures), so one bad event does not make the other
nine in its batch run again.
"""
import json
import time
from datetime import datetime

from common import clock, config, db, log, metrics

COUNTER_MAP = {
    "booking_created": "totalBookings",
    "booking_cancelled": "totalCancellations",
    "booking_checked_in": "totalCheckIns",
    "booking_completed": "totalCompleted",
    "booking_released": "totalReleased",
    "review_created": "totalReviews",
    "waitlist_offer_created": "totalOffers",
    "waitlist_offer_accepted": "totalOffersAccepted",
    "waitlist_offer_declined": "totalOffersDeclined",
    "waitlist_offer_expired": "totalOffersExpired",
}


def _increment(metric_type: str, metric_key: str, counter: str, now_iso: str, rating=None, names=None) -> dict:
    expression = "ADD #counter :inc"
    values = {":inc": 1, ":now": now_iso}
    if rating is not None:
        expression += ", totalRatingSum :rating"
        values[":rating"] = rating
    expression += " SET updatedAt = :now"
    for index, (name, value) in enumerate((names or {}).items()):
        expression += f", {name} = if_not_exists({name}, :n{index})"
        values[f":n{index}"] = value
    return {"Update": {
        "TableName": config.analytics_table(),
        "Key": {"metricType": metric_type, "metricKey": metric_key},
        "UpdateExpression": expression,
        "ExpressionAttributeNames": {"#counter": counter},
        "ExpressionAttributeValues": values,
    }}


def operations_for(message: dict, now_iso: str) -> list:
    """Every write one event causes: the marker first, then one increment per dashboard dimension."""
    event_type = message["eventType"]
    counter = COUNTER_MAP[event_type]
    space_id = message.get("spaceId", "")
    start_time = message.get("startTime", "")
    user_id = message.get("userId", "")
    booking_id = message.get("bookingId", "")
    event_id = message.get("eventId") or (f"{booking_id}#{event_type}" if booking_id else "")
    rating = message.get("rating", 0) if event_type == "review_created" else None

    operations = []
    if event_id:
        operations.append({"Put": {
            "TableName": config.analytics_table(),
            "Item": {
                "metricType": "PROCESSED",
                "metricKey": event_id,
                "at": now_iso,
                "expiresAt": int(time.time()) + config.PROCESSED_MARKER_DAYS * 86400,
            },
            "ConditionExpression": "attribute_not_exists(metricKey)",
        }})

    if space_id:
        operations.append(_increment(
            "SPACE", space_id, counter, now_iso, rating,
            names={"spaceName": message.get("spaceName", ""), "spaceType": message.get("spaceType", "")},
        ))
    operations.append(_increment("SUMMARY", "ALL", counter, now_iso, rating))

    if start_time:
        moment = datetime.fromisoformat(start_time.replace("Z", "").split("+")[0])
        date = start_time.split("T")[0]
        if event_type in ("booking_created", "booking_checked_in"):
            operations.append(_increment("TIMESLOT", moment.strftime("%H:%M"), counter, now_iso))
        if event_type == "booking_created":
            operations.append(_increment("DAYOFWEEK", str(moment.weekday()), counter, now_iso))
            operations.append(_increment("HEATMAP", f"{moment.weekday()}#{moment.hour}", counter, now_iso))
            if space_id:
                operations.append(_increment("SPACEDATE", f"{space_id}#{date}", counter, now_iso))
        if event_type in ("booking_created", "booking_cancelled", "booking_checked_in"):
            operations.append(_increment("DATE", date, counter, now_iso))
    if user_id:
        operations.append(_increment("USER", user_id, counter, now_iso))
    return operations


def process(message: dict) -> str:
    """Count one event. Returns "counted", "duplicate" or "ignored"."""
    if message.get("eventType") not in COUNTER_MAP:
        log.warning("analytics_event_ignored", eventType=str(message.get("eventType"))[:60])
        return "ignored"
    operations = operations_for(message, clock.iso(clock.now()))
    try:
        # Concurrent consumers all touch the SUMMARY item, so conflicts are expected under load
        # and are retried inside transact().
        db.transact(operations, attempts=12)
    except db.TransactionFailed:
        return "duplicate"
    return "counted"


@log.invocation
def handler(event, context):
    failures = []
    outcomes = {"counted": 0, "duplicate": 0, "ignored": 0}
    for record in event["Records"]:
        try:
            envelope = json.loads(record["body"])
            outcomes[process(json.loads(envelope["Message"]))] += 1
        except Exception:
            log.error("analytics_event_failed", messageId=record["messageId"])
            failures.append({"itemIdentifier": record["messageId"]})
    log.info("analytics_batch", messages=len(event["Records"]), **outcomes,
             metrics={metrics.ANALYTICS_EVENTS_FAILED: len(failures)})
    return {"batchItemFailures": failures}
