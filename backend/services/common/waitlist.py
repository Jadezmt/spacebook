"""
The waitlist: who is waiting for a taken slot, and handing freed slots to them in order.

Table layout (partition `spaceDate` = "<spaceId>#<date>", sort key `sk`):

    Q#<joinedAt>#<waitlistId>        one entry; sorting by sk is first-come-first-served
    U#<userId>#<start>#<end>         a marker that stops one user queueing twice for the same time

How a freed slot reaches the next person:
  1. Whatever frees a booking (cancel, no-show, expired offer) marks its slots `pending` instead
     of deleting them. A pending slot can not be booked directly while its lease lasts, so nobody
     can jump the queue in the gap between the room being freed and the waitlist being served.
  2. That change arrives on the Slots table's stream and runs `promote`.
  3. `promote` walks the queue in order. For each person, one transaction marks their entry
     `offered`, creates a booking in status `offered`, and takes every slot they asked for. If a
     slot is unavailable the transaction fails as a whole and the next person is tried.
  4. Pending slots nobody wanted are deleted, which makes them bookable again.

Two promoters running at once can not double-offer: the entry must still be `waiting` and each
slot must still be free, and both checks are part of the transaction.
"""
import uuid
from datetime import timedelta

from botocore.exceptions import ClientError

from common import aws, bookings, clock, config, db, limits, slots
from common.errors import ApiError, Conflict, LimitReached, NotFound

OPEN = ("waiting", "offered")


def _pk(space_id: str, date: str) -> str:
    return f"{space_id}#{date}"


# ───────────────────────── slots ─────────────────────────

def availability(space_id: str, date: str) -> dict:
    """Which slots of the day can not be booked: `booked` by someone, or `held` for the waitlist."""
    now_iso = clock.iso(clock.now())
    booked, held = [], []
    for item in bookings.slot_items(space_id, f"{date}T00:00", f"{date}T23:59"):
        if item.get("state") == "pending":
            if not bookings.is_free(item, now_iso):
                held.append(item["slotStart"][11:])
        else:
            booked.append(item["slotStart"][11:])
    return {"date": date, "slotMinutes": config.SLOT_MINUTES, "booked": booked, "held": held}


# ───────────────────────── joining and leaving ─────────────────────────

def join(user_id: str, space: dict, start, end, limited: bool = True) -> dict:
    now = clock.now()
    if now >= end - timedelta(minutes=config.MIN_USABLE_MINUTES):
        raise ApiError("That time has already passed")
    keys = slots.keys_between(start, end)
    now_iso = clock.iso(now)
    blocking = [item for item in bookings.slot_items(space["spaceId"], keys[0], keys[-1])
                if not bookings.is_free(item, now_iso)]
    if not blocking:
        raise Conflict("The time slot is available, you can book it directly", reason="SLOT_AVAILABLE")

    waitlist_id = str(uuid.uuid4())
    date = slots.date_of(slots.stored(start))
    entry = {
        "spaceDate": _pk(space["spaceId"], date),
        "sk": f"Q#{now.isoformat(timespec='microseconds')}#{waitlist_id}",
        "waitlistId": waitlist_id,
        "userId": user_id,
        "spaceId": space["spaceId"],
        "spaceName": space.get("name", ""),
        "spaceType": space.get("type", ""),
        "startTime": slots.stored(start),
        "endTime": slots.stored(end),
        "status": "waiting",
        "joinedAt": now_iso,
    }
    entry["markerSk"] = f"U#{user_id}#{entry['startTime']}#{entry['endTime']}"
    table = config.waitlist_table()
    operations = [
        {"Put": {"TableName": table, "Item": entry}},
        {"Put": {
            "TableName": table,
            "Item": {"spaceDate": entry["spaceDate"], "sk": entry["markerSk"]},
            "ConditionExpression": "attribute_not_exists(spaceDate)",
        }},
    ]
    if limited:
        # Every offer holds a room for several minutes, so the number of queues one person can
        # stand in at once is bounded, in the same transaction as joining.
        operations.append(limits.start_waiting(user_id, date, waitlist_id))
    try:
        db.transact(operations)
    except db.TransactionFailed as failure:
        if failure.failed(1):
            raise Conflict("You are already on the waitlist for this time", reason="ALREADY_WAITING") from None
        raise LimitReached(
            f"You can be on at most {config.MAX_WAITLIST_PER_DAY} waitlists for one day",
            reason="WAITLIST_LIMIT") from None

    # The slot may have been freed between the check above and the write. Its stream event may
    # already have been handled without this entry, so serve the queue once more ourselves.
    promote(space["spaceId"], date)
    return get_entry(entry["spaceDate"], entry["sk"]) or entry


def get_entry(pk: str, sk: str):
    reply = aws.ddb().get_item(
        TableName=config.waitlist_table(), Key={"spaceDate": pk, "sk": sk}, ConsistentRead=True
    )
    return reply.get("Item")


def for_user(user_id: str, only_open: bool = True) -> list:
    entries = db.query_all(
        TableName=config.waitlist_table(),
        IndexName="UserIndex",
        KeyConditionExpression="userId = :u",
        ExpressionAttributeValues={":u": user_id},
    )
    if only_open:
        now_iso = clock.iso(clock.now())
        entries = [e for e in entries if e["status"] in OPEN and e["endTime"] > now_iso]
    return sorted(entries, key=lambda e: e["startTime"])


def _close(entry: dict, to: str) -> bool:
    """Take a waiting entry out of the queue. False if it is no longer waiting."""
    table = config.waitlist_table()
    key = {"spaceDate": entry["spaceDate"], "sk": entry["sk"]}
    try:
        db.transact([
            {"Update": {
                "TableName": table,
                "Key": key,
                "UpdateExpression": "SET #s = :to, closedAt = :now",
                "ConditionExpression": "#s = :waiting",
                "ExpressionAttributeNames": {"#s": "status"},
                "ExpressionAttributeValues": {":to": to, ":waiting": "waiting", ":now": clock.iso(clock.now())},
            }},
            {"Delete": {"TableName": table, "Key": {"spaceDate": entry["spaceDate"], "sk": entry["markerSk"]}}},
            limits.stop_waiting(entry["userId"], slots.date_of(entry["startTime"]), entry["waitlistId"]),
        ])
        return True
    except db.TransactionFailed:
        return False


def leave(user_id: str, waitlist_id: str) -> dict:
    found = aws.ddb().query(
        TableName=config.waitlist_table(),
        IndexName="UserIndex",
        KeyConditionExpression="userId = :u AND waitlistId = :w",
        ExpressionAttributeValues={":u": user_id, ":w": waitlist_id},
    ).get("Items", [])
    if not found:
        raise NotFound("Can not find the waitlist entry")
    entry = get_entry(found[0]["spaceDate"], found[0]["sk"])
    if entry["status"] == "waiting" and _close(entry, "left"):
        return dict(entry, status="left")
    entry = get_entry(entry["spaceDate"], entry["sk"])
    if entry["status"] == "offered":
        bookings.cancel(entry["offerBookingId"])  # leaving with an open offer declines it
        return dict(entry, status="declined")
    return entry


# ───────────────────────── promotion ─────────────────────────

def promote(space_id: str, date: str, freed=()) -> list:
    """
    Offer whatever is free on this day to the people waiting, oldest entry first. `freed` are
    the pending slot keys that triggered the call; those still unclaimed afterwards are deleted.
    Returns the offers made. Safe to call any number of times, from any number of places.
    """
    now = clock.now()
    queue = db.query_all(
        TableName=config.waitlist_table(),
        KeyConditionExpression="spaceDate = :p AND begins_with(sk, :q)",
        ExpressionAttributeValues={":p": _pk(space_id, date), ":q": "Q#"},
        ConsistentRead=True,
    )
    offers = []
    for entry in queue:
        if entry["status"] != "waiting":
            continue
        if now >= slots.parse(entry["endTime"]) - timedelta(minutes=config.MIN_USABLE_MINUTES):
            _close(entry, "expired")
            continue
        offer = _offer(entry, now)
        if offer:
            offers.append(offer)

    for key in freed:
        try:
            aws.ddb().delete_item(
                TableName=config.slots_table(),
                Key={"spaceId": space_id, "slotStart": key},
                ConditionExpression="#st = :pending",
                ExpressionAttributeNames={"#st": "state"},
                ExpressionAttributeValues={":pending": "pending"},
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
    return offers


def _offer(entry: dict, now):
    """Try to give this person every slot they asked for. None if any of them is unavailable."""
    start, end = slots.parse(entry["startTime"]), slots.parse(entry["endTime"])
    now_iso = clock.iso(now)
    # Derived from the entry, so a repeated attempt can never create a second booking for it.
    booking_id = str(uuid.uuid5(bookings.ID_NAMESPACE, f"offer:{entry['waitlistId']}"))
    expires = min(now + timedelta(minutes=config.OFFER_MINUTES), end)
    space = {"spaceId": entry["spaceId"], "name": entry.get("spaceName", ""), "type": entry.get("spaceType", "")}
    booking = bookings.new_item(
        booking_id, entry["userId"], space, start, end, "offered", now,
        notes="", source="waitlist", offerExpiresAt=clock.iso(expires),
        waitlistId=entry["waitlistId"], waitlistPk=entry["spaceDate"],
        waitlistSk=entry["sk"], waitlistMarkerSk=entry["markerSk"],
    )
    operations = [
        {"Update": {
            "TableName": config.waitlist_table(),
            "Key": {"spaceDate": entry["spaceDate"], "sk": entry["sk"]},
            "UpdateExpression": "SET #s = :offered, offerBookingId = :b, offeredAt = :now",
            "ConditionExpression": "#s = :waiting",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {
                ":offered": "offered", ":waiting": "waiting", ":b": booking_id, ":now": now_iso},
        }},
        {"Put": {
            "TableName": config.bookings_table(),
            "Item": booking,
            "ConditionExpression": "attribute_not_exists(bookingId)",
        }},
    ]
    operations += [
        bookings.claim_slot(entry["spaceId"], key, booking_id, now_iso, for_waitlist=True)
        for key in slots.keys_between(start, end)
    ]
    try:
        db.transact(operations)
    except db.TransactionFailed:
        return None
    return booking
