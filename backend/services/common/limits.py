"""
What one person may hold at a time.

    per day       at most MAX_SLOTS_PER_DAY slots, and never two rooms at the same time
    over all      at most MAX_ACTIVE_BOOKINGS bookings that have not finished
    per day       at most MAX_WAITLIST_PER_DAY open waitlist entries

Counting a user's bookings and then writing a new one would let ten simultaneous requests all
see "two so far" and all go through. Instead each rule is a condition on one small item per
user, and that item is written in the same transaction as the booking:

    (userId, "DAY#<date>")   held      the slot times the user holds that day      (string set)
                             charged   the slot times counted against the allowance (string set)
                             waiting   the user's open waitlist entries that day    (string set)
    (userId, "ACTIVE")       bookings  ids of the user's unfinished bookings        (string set)

A booking adds its slots with the conditions "none of them is already in `held`" and "`charged`
has room", and its id with "`bookings` has room". If any condition fails the whole transaction
fails, so the booking, the room's slots and the user's limits always agree.

They are sets rather than counters so that giving something back can not be done twice: deleting
an element that is not there changes nothing.

`charged` is given back when a booking is cancelled before it starts. A no-show, or a
cancellation after the start, gives back the time (`held`) but not the allowance.
"""
from datetime import datetime, timedelta

from common import aws, config

ACTIVE = "ACTIVE"


def day_scope(date: str) -> str:
    return f"DAY#{date}"


def _times(keys) -> set:
    return {key[11:] for key in keys}          # "2026-04-20T09:30" -> "09:30"


def _day_key(user_id: str, date: str) -> dict:
    return {"userId": user_id, "scope": day_scope(date)}


def _expiry(date: str) -> int:
    return int((datetime.fromisoformat(date) + timedelta(days=3)).timestamp())


def too_many_slots(count: int) -> bool:
    return count > config.MAX_SLOTS_PER_DAY


def charge(user_id: str, booking_id: str, slot_keys: list, waitlist_id: str = "") -> list:
    """
    The two writes that reserve a booking's place in its owner's limits (or fail the transaction).
    `waitlist_id` is the waitlist entry the booking came from, if any: it stops counting as an
    open entry in the same write (a transaction may touch an item only once).
    """
    date, times = slot_keys[0][:10], sorted(_times(slot_keys))
    names = {"#ttl": "ttl"}
    values = {":times": set(times), ":room": config.MAX_SLOTS_PER_DAY - len(times), ":ttl": _expiry(date)}
    update = "ADD held :times, charged :times SET #ttl = :ttl"
    if waitlist_id:
        update += " DELETE waiting :entry"
        values[":entry"] = {waitlist_id}
    free = []
    for index, time in enumerate(times):
        values[f":t{index}"] = time
        free.append(f"NOT contains(held, :t{index})")
    return [
        {"Update": {
            "TableName": config.limits_table(),
            "Key": _day_key(user_id, date),
            "UpdateExpression": update,
            "ConditionExpression":
                f"(attribute_not_exists(charged) OR size(charged) <= :room) AND {' AND '.join(free)}",
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": values,
        }},
        {"Update": {
            "TableName": config.limits_table(),
            "Key": {"userId": user_id, "scope": ACTIVE},
            "UpdateExpression": "ADD bookings :id",
            "ConditionExpression":
                "attribute_not_exists(bookings) OR size(bookings) < :max OR contains(bookings, :one)",
            "ExpressionAttributeValues": {
                ":id": {booking_id}, ":one": booking_id, ":max": config.MAX_ACTIVE_BOOKINGS},
        }},
    ]


def give_back(user_id: str, booking_id: str, slot_keys: list, refund: bool) -> list:
    """The writes that take a booking out of its owner's limits. Safe to apply more than once."""
    date, times = slot_keys[0][:10], _times(slot_keys)
    return [
        {"Update": {
            "TableName": config.limits_table(),
            "Key": _day_key(user_id, date),
            "UpdateExpression": "DELETE held :times" + (", charged :times" if refund else ""),
            "ExpressionAttributeValues": {":times": times},
        }},
        {"Update": {
            "TableName": config.limits_table(),
            "Key": {"userId": user_id, "scope": ACTIVE},
            "UpdateExpression": "DELETE bookings :id",
            "ExpressionAttributeValues": {":id": {booking_id}},
        }},
    ]


def start_waiting(user_id: str, date: str, waitlist_id: str) -> dict:
    return {"Update": {
        "TableName": config.limits_table(),
        "Key": _day_key(user_id, date),
        "UpdateExpression": "ADD waiting :id SET #ttl = :ttl",
        "ConditionExpression": "attribute_not_exists(waiting) OR size(waiting) < :max",
        "ExpressionAttributeNames": {"#ttl": "ttl"},
        "ExpressionAttributeValues": {
            ":id": {waitlist_id}, ":max": config.MAX_WAITLIST_PER_DAY, ":ttl": _expiry(date)},
    }}


def stop_waiting(user_id: str, date: str, waitlist_id: str) -> dict:
    return {"Update": {
        "TableName": config.limits_table(),
        "Key": _day_key(user_id, date),
        "UpdateExpression": "DELETE waiting :id",
        "ExpressionAttributeValues": {":id": {waitlist_id}},
    }}


def usage(user_id: str, date: str) -> dict:
    """What the user holds, for explaining a refusal and for the limits shown in the UI."""
    table = config.limits_table()
    day = aws.ddb().get_item(TableName=table, Key=_day_key(user_id, date), ConsistentRead=True).get("Item") or {}
    active = aws.ddb().get_item(
        TableName=table, Key={"userId": user_id, "scope": ACTIVE}, ConsistentRead=True).get("Item") or {}
    return {
        "date": date,
        "held": sorted(day.get("held", ())),
        "slotsUsed": len(day.get("charged", ())),
        "slotsPerDay": config.MAX_SLOTS_PER_DAY,
        "waiting": len(day.get("waiting", ())),
        "waitlistPerDay": config.MAX_WAITLIST_PER_DAY,
        "activeBookings": len(active.get("bookings", ())),
        "maxActiveBookings": config.MAX_ACTIVE_BOOKINGS,
    }
