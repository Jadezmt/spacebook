"""
Consumer of the Slots table stream: when slots become `pending` (their booking was cancelled,
released or its offer ran out), offer them to the waitlist.
"""
from collections import defaultdict

from common import events, log, waitlist


@log.invocation
def handler(event, context):
    freed = defaultdict(list)
    for record in event["Records"]:
        new = events.image(record["dynamodb"].get("NewImage"))
        if record["eventName"] == "REMOVE" or not new or new.get("state") != "pending":
            continue
        old = events.image(record["dynamodb"].get("OldImage")) or {}
        if old.get("state") == "pending":
            continue
        freed[(new["spaceId"], new["slotStart"][:10])].append(new["slotStart"])

    offers = 0
    for (space_id, date), keys in freed.items():
        # Any error propagates: the batch is retried, and promote() is safe to repeat.
        offers += len(waitlist.promote(space_id, date, freed=sorted(set(keys))))
    log.info("slots_stream_batch", records=len(event["Records"]), groups=len(freed), offers=offers)
    return {"groups": len(freed), "offers": offers}
