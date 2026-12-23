"""
Time-slot arithmetic.

A booking covers one or more 30-minute slots on one day. Each slot of each space is one item in
the Slots table, keyed (spaceId, slotStart), and that item is what makes a booking exclusive.
"""
from datetime import datetime, timedelta

from common import config


class InvalidRange(ValueError):
    pass


def parse(value) -> datetime:
    """Read a stored or submitted time as a naive local datetime (a trailing Z or offset is ignored)."""
    if not isinstance(value, str) or not value:
        raise InvalidRange("time is required")
    clean = value.replace("Z", "").split("+")[0]
    try:
        return datetime.fromisoformat(clean)
    except ValueError:
        raise InvalidRange(f"not a valid time: {value}") from None


def slot_key(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M")


def stored(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def validate_range(start_value, end_value):
    """Return (start, end) or raise InvalidRange."""
    start, end = parse(start_value), parse(end_value)
    step = config.SLOT_MINUTES
    for moment in (start, end):
        if moment.second or moment.microsecond or moment.minute % step:
            raise InvalidRange(f"times must fall on {step}-minute boundaries")
    if end <= start:
        raise InvalidRange("endTime must be after startTime")
    if end.date() != start.date():
        raise InvalidRange("a booking must start and end on the same day")
    count = int((end - start).total_seconds() // (step * 60))
    if count > config.MAX_SLOTS_PER_BOOKING:
        raise InvalidRange(f"a booking can cover at most {config.MAX_SLOTS_PER_BOOKING} slots")
    return start, end


def keys_between(start: datetime, end: datetime) -> list:
    step = timedelta(minutes=config.SLOT_MINUTES)
    keys, moment = [], start
    while moment < end:
        keys.append(slot_key(moment))
        moment += step
    return keys


def keys_for(booking: dict) -> list:
    return keys_between(parse(booking["startTime"]), parse(booking["endTime"]))


def slot_end(key: str) -> datetime:
    return datetime.fromisoformat(key) + timedelta(minutes=config.SLOT_MINUTES)


def date_of(value: str) -> str:
    return value[:10]
