"""
One-off migration for bookings made by an earlier version of the code: create their slot
items, and enter them in the deadline index so the reconciler can see them.

    python tools/backfill_slots.py            # report only
    python tools/backfill_slots.py --write    # create the missing slot items

Every booking that currently holds its room (confirmed, checked_in, offered) gets one slot item
per 30 minutes. A slot is only written if nobody holds it, so running this twice is harmless.
Where two old bookings overlap (the double bookings the old code allowed) the earlier-created
one keeps the slot and the other is listed for a person to resolve.

A booking that is still waiting for a deadline (check-in, end of session, offer expiry) but has
no `deadlineAt` is given one. If that deadline has already passed, the reconciler applies it on
its next run.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services"))

from botocore.exceptions import ClientError  # noqa: E402

from common import aws, bookings, clock, config, slots  # noqa: E402


def holding_bookings() -> list:
    found, kwargs = [], {"TableName": config.bookings_table()}
    while True:
        page = aws.ddb().scan(**kwargs)
        found += [b for b in page["Items"] if b.get("status") in bookings.HOLDING]
        if "LastEvaluatedKey" not in page:
            return sorted(found, key=lambda b: b.get("createdAt", ""))
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def index_deadline(booking: dict, write: bool) -> bool:
    """Give a waiting booking its deadline index keys. True if it lacked them."""
    if booking.get("deadlineAt"):
        return False
    if not booking.get(bookings.DEADLINE_OF[booking["status"]]) and booking["status"] != "confirmed":
        return False
    # Old rows wrote every time as venue wall-clock time; the index holds instants.
    if booking["status"] == "confirmed":
        moment = clock.iso(bookings.checkin_deadline(booking))
    else:
        moment = clock.iso(clock.parse(booking[bookings.DEADLINE_OF[booking["status"]]]))
    if write:
        try:
            aws.ddb().update_item(
                TableName=config.bookings_table(), Key={"bookingId": booking["bookingId"]},
                UpdateExpression="SET deadlineDay = :d, deadlineAt = :t",
                ConditionExpression="#s = :s AND attribute_not_exists(deadlineAt)",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":d": moment[:10], ":t": moment, ":s": booking["status"]},
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            return False   # it moved on while we were looking
    return True


def main(write: bool) -> int:
    created = already = indexed = 0
    conflicts = []
    planned = {}   # slots this run has assigned, so a dry run finds the same conflicts as a real one
    for booking in holding_bookings():
        indexed += index_deadline(booking, write)
        try:
            keys = slots.keys_for(booking)
        except slots.InvalidRange:
            conflicts.append((booking["bookingId"], "unreadable times"))
            continue
        for key in keys:
            item = {"spaceId": booking["spaceId"], "slotStart": key, "state": "taken",
                    "bookingId": booking["bookingId"], "ttl": int(slots.slot_end(key).timestamp()) + 86400}
            existing = planned.get((item["spaceId"], key)) or aws.ddb().get_item(
                TableName=config.slots_table(), Key={"spaceId": item["spaceId"], "slotStart": key}).get("Item")
            planned.setdefault((item["spaceId"], key), existing or item)
            if existing:
                if existing.get("bookingId") == booking["bookingId"]:
                    already += 1
                else:
                    conflicts.append((booking["bookingId"], f"{key} is held by {existing.get('bookingId')}"))
                continue
            if write:
                try:
                    aws.ddb().put_item(TableName=config.slots_table(), Item=item,
                                       ConditionExpression="attribute_not_exists(spaceId)")
                except ClientError as error:
                    if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                        raise
                    conflicts.append((booking["bookingId"], f"{key} was taken meanwhile"))
                    continue
            created += 1
    verb = "" if write else "to be "
    print(f"slots {verb}created: {created}, already present: {already}, conflicts: {len(conflicts)}, "
          f"bookings {verb}entered in the deadline index: {indexed}")
    for booking_id, reason in conflicts:
        print(f"  CONFLICT {booking_id}: {reason}")
    return 1 if conflicts else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    sys.exit(main(parser.parse_args().write))
