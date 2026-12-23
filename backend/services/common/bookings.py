"""
The booking state machine.

    confirmed ──check in──▶ checked_in ──end time──▶ completed
        │ ├──cancel──▶ cancelled
        │ └──no check-in by the deadline──▶ released
    offered ──confirm──▶ confirmed          (an offer made to someone on the waitlist)
        ├──decline──▶ cancelled
        └──not confirmed in time──▶ offer_expired

Every arrow is one conditional write on the status it starts from, so when two things happen at
once (a check-in and the no-show release, two cancels, ...) exactly one of them takes effect.
Changes that free the room write the booking and its slot items in a single transaction, and so
do the changes that count against, or give back, what its owner may hold (common/limits.py).

The functions a person calls take `by`, the caller; they refuse a booking that is not the caller's.
"""
import uuid
from datetime import timedelta

from botocore.exceptions import ClientError

from common import aws, clock, config, db, limits, presence, slots, spaces
from common.errors import (ApiError, CodeRequired, Conflict, Expired, Forbidden, LimitReached, NotFound,
                           SlotTaken, TooManyAttempts, WrongCode, WrongState)

ID_NAMESPACE = uuid.UUID("6f1c7e0a-5b1d-4f0e-9c56-2a4f3d1b8e77")
HOLDING = ("confirmed", "checked_in", "offered")  # statuses that own slot items

# Every status that is waiting for something has a deadline, and which attribute holds it.
# While a booking is in one of them it carries `deadlineDay` and `deadlineAt`, the key of a
# sparse index that the reconciler reads to find deadlines whose timer never fired.
DEADLINE_OF = {"confirmed": "checkInDeadline", "checked_in": "endTime", "offered": "offerExpiresAt"}


def deadline_keys(booking: dict, status: str) -> dict:
    """Where `booking` sits in the deadline index while it is in `status`: the instant it is waiting for."""
    name = DEADLINE_OF[status]
    # endTime is an appointment (venue wall clock); the other two are stored as instants.
    moment_iso = clock.iso(slots.parse(booking[name])) if name == "endTime" else booking[name]
    return {"deadlineDay": moment_iso[:10], "deadlineAt": moment_iso}


# ───────────────────────── reading ─────────────────────────

def get(booking_id: str):
    reply = aws.ddb().get_item(
        TableName=config.bookings_table(), Key={"bookingId": booking_id}, ConsistentRead=True
    )
    return reply.get("Item")


def require(booking_id: str) -> dict:
    booking = get(booking_id) if booking_id else None
    if not booking:
        raise NotFound("Can not find the booking")
    return booking


def _owned(booking: dict, by, admin_too: bool = True) -> None:
    """Refuse unless `by` is the booking's owner (or an admin, where staff may act for a user)."""
    if by is None or by.user_id == booking["userId"] or (admin_too and by.is_admin):
        return
    raise Forbidden("This booking does not belong to you")


def checkin_deadline(booking: dict):
    if booking.get("checkInDeadline"):
        return clock.parse(booking["checkInDeadline"])
    return slots.parse(booking["startTime"]) + timedelta(minutes=config.CHECKIN_GRACE_MINUTES)


# ───────────────────────── slot items ─────────────────────────

def claim_slot(space_id: str, key: str, booking_id: str, now_iso: str, for_waitlist: bool = False) -> dict:
    """
    Take one slot, or fail the transaction if someone holds it.

    A slot that was just freed is `pending`: reserved for the waitlist for a short lease. Ordinary
    bookings may take it only after the lease has run out; the waitlist promoter may take it at once.
    """
    values = {":pending": "pending"}
    if for_waitlist:
        condition = "attribute_not_exists(spaceId) OR #st = :pending"
    else:
        condition = "attribute_not_exists(spaceId) OR (#st = :pending AND pendingUntil < :now)"
        values[":now"] = now_iso
    return {
        "Put": {
            "TableName": config.slots_table(),
            "Item": {
                "spaceId": space_id,
                "slotStart": key,
                "state": "taken",
                "bookingId": booking_id,
                "ttl": int(slots.slot_end(key).timestamp()) + 86400,
            },
            "ConditionExpression": condition,
            "ExpressionAttributeNames": {"#st": "state"},
            "ExpressionAttributeValues": values,
        }
    }


def free_slot(space_id: str, key: str, booking_id: str, now) -> dict:
    """Hand one slot back, as `pending`, only if this booking still holds it."""
    until = clock.iso(now + timedelta(seconds=config.PENDING_LEASE_SECONDS))
    return {
        "Update": {
            "TableName": config.slots_table(),
            "Key": {"spaceId": space_id, "slotStart": key},
            "UpdateExpression": "SET #st = :pending, pendingUntil = :until REMOVE bookingId",
            "ConditionExpression": "bookingId = :booking",
            "ExpressionAttributeNames": {"#st": "state"},
            "ExpressionAttributeValues": {":pending": "pending", ":until": until, ":booking": booking_id},
        }
    }


def slot_items(space_id: str, first_key: str, last_key: str) -> list:
    """The slot items of one space between two slot keys (inclusive), read consistently."""
    return db.query_all(
        TableName=config.slots_table(),
        KeyConditionExpression="spaceId = :s AND slotStart BETWEEN :a AND :b",
        ExpressionAttributeValues={":s": space_id, ":a": first_key, ":b": last_key},
        ConsistentRead=True,
    )


def is_free(item: dict, now_iso: str) -> bool:
    """An ordinary booking could take this existing slot item right now (its waitlist hold lapsed)."""
    return item.get("state") == "pending" and item.get("pendingUntil", "") < now_iso


def _held_keys(booking: dict) -> list:
    """The slot items this booking really holds (bookings made before slots existed hold none)."""
    keys = slots.keys_for(booking)
    found = slot_items(booking["spaceId"], keys[0], keys[-1])
    return [item["slotStart"] for item in found if item.get("bookingId") == booking["bookingId"]]


# ───────────────────────── creating ─────────────────────────

def new_item(booking_id, user_id, space, start, end, status, now, **extra) -> dict:
    now_iso = clock.iso(now)
    item = {
        "bookingId": booking_id,
        "userId": user_id,
        "spaceId": space["spaceId"],
        "spaceName": space.get("name", ""),
        "spaceType": space.get("type", ""),
        "startTime": slots.stored(start),
        "endTime": slots.stored(end),
        "startAt": clock.iso(start),          # the same two moments as instants, for clients
        "endAt": clock.iso(end),              # that are not in the venue's time zone
        "status": status,
        "checkedIn": False,
        "createdAt": now_iso,
        "statusHistory": [{"status": status, "at": now_iso}],
    }
    item.update(extra)
    if status in DEADLINE_OF:
        item.update(deadline_keys(item, status))
    return item


def first_checkin_deadline(start, now) -> str:
    return clock.iso(max(start, now) + timedelta(minutes=config.CHECKIN_GRACE_MINUTES))


def _limit_refusal(user_id: str, keys: list, day_failed: bool) -> LimitReached:
    """Say which rule stopped the booking. Reads the user's limits; only used after a refusal."""
    use = limits.usage(user_id, keys[0][:10])
    if day_failed:
        if {key[11:] for key in keys} & set(use["held"]):
            return LimitReached("You already have a booking at that time", reason="OVERLAP", usage=use)
        hours = config.MAX_SLOTS_PER_DAY * config.SLOT_MINUTES / 60
        return LimitReached(f"You can book at most {hours:g} hours in one day", reason="DAILY_LIMIT", usage=use)
    return LimitReached(
        f"You can hold at most {config.MAX_ACTIVE_BOOKINGS} bookings at a time", reason="ACTIVE_LIMIT", usage=use)


def create(user_id: str, space: dict, start, end, notes: str = "", idempotency_key: str = "",
           limited: bool = True):
    """
    Book [start, end) for the user. Returns (booking, created).

    The booking and one item per slot are written together; each slot write requires that nobody
    holds the slot, so of any number of simultaneous requests for the same slot exactly one
    succeeds and the rest get SlotTaken. With an idempotency key the booking id is derived from
    it, so a retried request finds the first attempt's booking instead of making a second one.

    Unless `limited` is off (admins), the same transaction also takes the booking's place in the
    user's limits, so simultaneous requests from one user can not add up to more than is allowed.
    """
    now = clock.now()
    if end <= now:
        raise ApiError("That time has already passed")
    if limited and slots.local_date(start) > slots.local_date(now + timedelta(days=config.BOOKING_HORIZON_DAYS)):
        raise ApiError(f"Bookings open {config.BOOKING_HORIZON_DAYS} days ahead")
    if idempotency_key:
        booking_id = str(uuid.uuid5(ID_NAMESPACE, f"{user_id}:{idempotency_key}"))
    else:
        booking_id = str(uuid.uuid4())
    now_iso = clock.iso(now)
    item = new_item(
        booking_id, user_id, space, start, end, "confirmed", now,
        notes=notes, source="direct", checkInDeadline=first_checkin_deadline(start, now),
    )
    keys = slots.keys_between(start, end)
    if limited:
        if limits.too_many_slots(len(keys)):
            raise _limit_refusal(user_id, keys, day_failed=True)
        item["countedInLimits"] = True

    def taken_by_someone_else() -> bool:
        blocking = [s for s in slot_items(space["spaceId"], keys[0], keys[-1]) if not is_free(s, now_iso)]
        return bool(blocking) and not any(s.get("bookingId") == booking_id for s in blocking)

    # Most refusals are for a slot that was taken a while ago. One read settles those; a failed
    # transaction would cost several times as much and can collide with other writers. The
    # transaction below remains the only thing that decides who gets a free slot.
    if config.PRECHECK_SLOTS and taken_by_someone_else():
        raise SlotTaken("Conflict: the time slot has been booked.")
    operations = [{
        "Put": {
            "TableName": config.bookings_table(),
            "Item": item,
            "ConditionExpression": "attribute_not_exists(bookingId)",
        }
    }]
    operations += [claim_slot(space["spaceId"], key, booking_id, now_iso) for key in keys]
    if limited:
        operations += limits.charge(user_id, booking_id, keys)
    try:
        db.transact(operations)
    except db.TransactionFailed as failure:
        if failure.failed(0):
            earlier = get(booking_id)
            same = earlier and (earlier["spaceId"], earlier["startTime"], earlier["endTime"]) == (
                item["spaceId"], item["startTime"], item["endTime"])
            if same:
                return earlier, False
            raise Conflict("This Idempotency-Key was already used for a different booking") from None
        if failure.any_failed(range(1, 1 + len(keys))):
            raise SlotTaken("Conflict: the time slot has been booked.") from None
        raise _limit_refusal(user_id, keys, day_failed=failure.failed(1 + len(keys))) from None
    except db.TransactionBusy:
        # So many simultaneous requests for these slots that ours never got a clear answer.
        # By now one of them has almost certainly won; look, rather than fail the request.
        earlier = get(booking_id)
        if earlier:
            return earlier, False
        if taken_by_someone_else():
            raise SlotTaken("Conflict: the time slot has been booked.") from None
        raise
    return item, True


# ───────────────────────── changing state ─────────────────────────

class _LimitsFailed(Exception):
    """The booking was as expected, but its owner's limits refused the change."""

    def __init__(self, day_failed: bool):
        super().__init__("limits")
        self.day_failed = day_failed


def _leaving_limits(booking: dict, refund: bool) -> list:
    """Take a booking that is ending out of its owner's limits (nothing to do if it never counted)."""
    if not booking.get("countedInLimits"):
        return []
    return limits.give_back(booking["userId"], booking["bookingId"], slots.keys_for(booking), refund)


def _change(booking: dict, to: str, *, reason: str = "", sets: dict = None, condition: str = "",
            values: dict = None, free_slots: bool = False, waitlist_to: str = "",
            limit_ops: list = (), limit_ops_close_waitlist: bool = False) -> dict:
    """
    Move `booking` from the status it was read with to `to`, or raise WrongState if it has moved on.
    `limit_ops` are writes to the owner's limits that must succeed or fail together with it;
    `limit_ops_close_waitlist` says they already take the waitlist entry out of the limits.
    """
    now = clock.now()
    now_iso = clock.iso(now)
    entry = {"status": to, "at": now_iso}
    if reason:
        entry["reason"] = reason
    sets = dict(sets or {})
    if to in DEADLINE_OF:
        sets.update(deadline_keys(dict(booking, **sets), to))
    expression = "SET #s = :to, statusHistory = list_append(if_not_exists(statusHistory, :empty), :entry)"
    expression_values = {":from": booking["status"], ":to": to, ":entry": [entry], ":empty": []}
    for index, (name, value) in enumerate(sets.items()):
        expression += f", {name} = :set{index}"
        expression_values[f":set{index}"] = value
    expression_values.update(values or {})
    if to not in DEADLINE_OF:
        expression += " REMOVE deadlineDay, deadlineAt"   # nothing left to wait for: leave the index
    update = {
        "TableName": config.bookings_table(),
        "Key": {"bookingId": booking["bookingId"]},
        "UpdateExpression": expression,
        "ConditionExpression": "#s = :from" + (f" AND {condition}" if condition else ""),
        "ExpressionAttributeNames": {"#s": "status"},
        "ExpressionAttributeValues": expression_values,
    }

    limit_ops = list(limit_ops)

    def others(slot_keys):
        # Order matters below: the owner's limits first, then slots, then the waitlist entry.
        operations = limit_ops + [
            free_slot(booking["spaceId"], key, booking["bookingId"], now) for key in slot_keys]
        if waitlist_to and booking.get("waitlistPk"):
            operations += _waitlist_closing(booking, waitlist_to, now_iso, not limit_ops_close_waitlist)
        return operations

    extra = others(slots.keys_for(booking) if free_slots else [])
    try:
        if not extra:
            aws.ddb().update_item(**update)
        else:
            try:
                db.transact([{"Update": update}] + extra)
            except db.TransactionFailed as failure:
                if failure.failed(0):
                    raise
                if failure.any_failed(range(1, 1 + len(limit_ops))):
                    raise _LimitsFailed(day_failed=failure.failed(1)) from None
                # The booking was as expected but a slot was not: a booking that predates the
                # Slots table. Release what it really holds.
                db.transact([{"Update": update}] + others(_held_keys(booking) if free_slots else []))
    except db.TransactionFailed:
        raise WrongState("The booking has changed", booking=get(booking["bookingId"])) from None
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        raise WrongState("The booking has changed", booking=get(booking["bookingId"])) from None

    changed = dict(booking, status=to, **sets)
    changed["statusHistory"] = list(booking.get("statusHistory", [])) + [entry]
    if to not in DEADLINE_OF:
        changed.pop("deadlineDay", None)
        changed.pop("deadlineAt", None)
    return changed


def _waitlist_closing(booking: dict, to: str, now_iso: str, in_limits: bool = True) -> list:
    """The waitlist entry behind an offer follows the offer's outcome, in the same transaction."""
    table = config.waitlist_table()
    operations = [
        {"Update": {
            "TableName": table,
            "Key": {"spaceDate": booking["waitlistPk"], "sk": booking["waitlistSk"]},
            "UpdateExpression": "SET #s = :to, closedAt = :now",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {":to": to, ":now": now_iso},
        }},
        {"Delete": {
            "TableName": table,
            "Key": {"spaceDate": booking["waitlistPk"], "sk": booking["waitlistMarkerSk"]},
        }},
    ]
    if in_limits:
        operations.append(
            limits.stop_waiting(booking["userId"], slots.date_of(booking["startTime"]), booking["waitlistId"]))
    return operations


def cancel(booking_id: str, by=None) -> dict:
    booking = require(booking_id)
    _owned(booking, by)
    if booking["status"] == "confirmed":
        # Cancelling ahead of time gives the day's allowance back; once the booking has started
        # it stays used, or cancelling at the last minute would be a free no-show.
        refund = clock.now() < slots.parse(booking["startTime"])
        return _change(booking, "cancelled", free_slots=True, limit_ops=_leaving_limits(booking, refund))
    if booking["status"] == "offered":
        return _change(booking, "cancelled", reason="offer_declined", free_slots=True, waitlist_to="declined")
    if booking["status"] == "cancelled":
        raise WrongState("Booking is already cancelled", booking=booking)
    raise WrongState(f"A booking that is {booking['status']} can not be cancelled", booking=booking)


def _count_code_attempt(booking: dict) -> int:
    """
    Use up one of the booking's code attempts and return how many are left. The attempt is
    counted before the code is looked at, so guesses sent all at once still get only
    MAX_CHECKIN_ATTEMPTS answers between them: with three codes valid at any moment, a guesser's
    chance per booking is 15 in a million.
    """
    try:
        reply = aws.ddb().update_item(
            TableName=config.bookings_table(),
            Key={"bookingId": booking["bookingId"]},
            UpdateExpression="ADD checkinAttempts :one",
            ConditionExpression="#s = :confirmed AND (attribute_not_exists(checkinAttempts) OR checkinAttempts < :max)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":one": 1, ":confirmed": "confirmed", ":max": config.MAX_CHECKIN_ATTEMPTS},
            ReturnValues="UPDATED_NEW",
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        current = require(booking["bookingId"])
        if current["status"] != "confirmed":
            raise WrongState("The booking has changed", booking=current) from None
        raise TooManyAttempts(
            "Too many wrong codes for this booking. Ask a staff member to check you in.") from None
    return config.MAX_CHECKIN_ATTEMPTS - int(reply["Attributes"]["checkinAttempts"])


def check_in(booking_id: str, by=None, code: str = "") -> dict:
    """
    Check in, from shortly before the start until the grace period ends. Where the space asks
    for proof of presence the caller must give the code on the room's display; an admin may
    check a user in without it (the display is broken, the user has no phone, ...).
    """
    booking = require(booking_id)
    _owned(booking, by)
    if booking["status"] == "checked_in":
        raise WrongState("Booking is already checked in", booking=booking)
    if booking["status"] != "confirmed":
        raise WrongState("Booking is not confirmed", booking=booking)
    now = clock.now()
    if config.enforce_checkin_window():
        opens = slots.parse(booking["startTime"]) - timedelta(minutes=config.CHECKIN_EARLY_MINUTES)
        if now < opens:
            raise ApiError("Booking has not started yet")
        if now > checkin_deadline(booking):
            raise Expired(
                f"Check-in window has expired (must check in within {config.CHECKIN_GRACE_MINUTES} minutes of start time)")

    method = "self"
    space = spaces.find(booking["spaceId"])
    if space and presence.required(space):
        if by is not None and by.is_admin and by.user_id != booking["userId"]:
            method = "staff"
        else:
            if not str(code or "").strip():
                raise CodeRequired("Enter the code shown on the room's display")
            left = _count_code_attempt(booking)
            if not presence.matches(space, code):
                raise WrongCode("That is not the code on the room's display", attemptsLeft=left)
            method = "code"
    sets = {"checkedIn": True, "checkedInAt": clock.iso(now), "checkInMethod": method}
    return _change(booking, "checked_in", sets=sets)


def confirm_offer(booking_id: str, by=None) -> dict:
    booking = require(booking_id)
    _owned(booking, by, admin_too=False)
    if booking["status"] != "offered":
        raise WrongState("There is no open offer on this booking", booking=booking)
    now = clock.now()
    now_iso = clock.iso(now)
    if booking["offerExpiresAt"] <= now_iso:
        raise Expired("The offer has expired")
    sets = {
        "confirmedAt": now_iso,
        "checkInDeadline": first_checkin_deadline(slots.parse(booking["startTime"]), now),
    }
    # An offer does not count against the user's limits until it is accepted. If it does not
    # fit, it stays open: the user can cancel something else and confirm again.
    limited = by is None or not by.is_admin
    keys = slots.keys_for(booking)
    limit_ops = []
    if limited:
        if limits.too_many_slots(len(keys)):
            raise _limit_refusal(booking["userId"], keys, day_failed=True)
        sets["countedInLimits"] = True
        limit_ops = limits.charge(booking["userId"], booking_id, keys, waitlist_id=booking.get("waitlistId", ""))
    try:
        return _change(booking, "confirmed", sets=sets, condition="offerExpiresAt > :now",
                       values={":now": now_iso}, waitlist_to="fulfilled", limit_ops=limit_ops,
                       limit_ops_close_waitlist=bool(limit_ops and booking.get("waitlistId")))
    except _LimitsFailed as failure:
        raise _limit_refusal(booking["userId"], keys, day_failed=failure.day_failed) from None


# ───────────────────────── deadlines ─────────────────────────
# Called when a booking's timer fires. Each one re-checks the booking and does nothing if the
# moment has passed it by (the user checked in, cancelled, ...), so a late or repeated timer is harmless.

def release_no_show(booking_id: str):
    booking = get(booking_id)
    if not booking or booking["status"] != "confirmed" or clock.now() < checkin_deadline(booking):
        return None
    try:
        return _change(booking, "released", reason="no_show", free_slots=True,
                       limit_ops=_leaving_limits(booking, refund=False))
    except WrongState:
        return None


def complete(booking_id: str):
    booking = get(booking_id)
    if not booking or booking["status"] != "checked_in" or clock.now() < slots.parse(booking["endTime"]):
        return None
    try:
        return _change(booking, "completed", reason="expired", limit_ops=_leaving_limits(booking, refund=False))
    except WrongState:
        return None


def overdue(now, slack_seconds: int = 60) -> list:
    """
    Ids of bookings whose deadline passed more than `slack_seconds` ago and that are still
    waiting for it. Normally empty: the timers get there first.
    """
    cutoff = clock.iso(now - timedelta(seconds=slack_seconds))
    found = []
    for day in {cutoff[:10], clock.iso(now - timedelta(days=1))[:10]}:
        found += db.query_all(
            TableName=config.bookings_table(),
            IndexName="DeadlineIndex",
            KeyConditionExpression="deadlineDay = :d AND deadlineAt < :t",
            ExpressionAttributeValues={":d": day, ":t": cutoff},
        )
    return [item["bookingId"] for item in found]


def expire_offer(booking_id: str):
    booking = get(booking_id)
    if not booking or booking["status"] != "offered" or clock.iso(clock.now()) < booking["offerExpiresAt"]:
        return None
    try:
        return _change(booking, "offer_expired", free_slots=True, waitlist_to="expired")
    except WrongState:
        return None
