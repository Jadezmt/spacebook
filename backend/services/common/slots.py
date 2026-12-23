"""
Time-slot arithmetic, and the venue's wall clock.

A booking covers one or more 30-minute slots on one day. Each slot of each space is one item in
the Slots table, keyed (spaceId, slotStart), and that item is what makes a booking exclusive.

Appointments (startTime, endTime, slot keys, dates) are venue wall-clock time; see
common/clock.py for why, and for instants. This module is the only place that converts between
the two. Twice a year the venue's clock jumps: an hour that does not exist in spring and an
hour that happens twice in autumn. A booking may not start or end in either, and may not run
across the repeated one, so every slot key names exactly one half hour.
"""
from datetime import datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from common import config
from common.clock import UTC


class InvalidRange(ValueError):
    pass


@lru_cache(maxsize=4)
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def venue() -> ZoneInfo:
    return _zone(config.VENUE_TIMEZONE)


def _wall(value) -> datetime:
    """The wall-clock time written in `value`, as a naive datetime (a trailing Z or offset is ignored)."""
    if not isinstance(value, str) or not value:
        raise InvalidRange("time is required")
    clean = value.replace("Z", "").split("+")[0]
    try:
        return datetime.fromisoformat(clean)
    except ValueError:
        raise InvalidRange(f"not a valid time: {value}") from None


def _happens_once(wall: datetime) -> bool:
    """False for a wall-clock time the venue skips in spring or sees twice in autumn."""
    zone = venue()
    return wall.replace(tzinfo=zone, fold=0).utcoffset() == wall.replace(tzinfo=zone, fold=1).utcoffset()


def parse(value) -> datetime:
    """The instant at which the venue's clock shows the appointment time `value`."""
    return _wall(value).replace(tzinfo=venue()).astimezone(UTC)


def local(moment: datetime) -> datetime:
    """What the venue's clock shows at `moment`, as a naive datetime."""
    return moment.astimezone(venue()).replace(tzinfo=None)


def local_date(moment: datetime) -> str:
    return local(moment).strftime("%Y-%m-%d")


def slot_key(moment: datetime) -> str:
    return local(moment).strftime("%Y-%m-%dT%H:%M")


def stored(moment: datetime) -> str:
    """An appointment time as it is stored."""
    return local(moment).strftime("%Y-%m-%dT%H:%M:%S")


def validate_range(start_value, end_value):
    """Return (start, end) as instants, or raise InvalidRange."""
    start_wall, end_wall = _wall(start_value), _wall(end_value)
    step = config.SLOT_MINUTES
    for wall in (start_wall, end_wall):
        if wall.second or wall.microsecond or wall.minute % step:
            raise InvalidRange(f"times must fall on {step}-minute boundaries")
        if not _happens_once(wall):
            raise InvalidRange("the clocks change at that time; choose another slot")
    if end_wall <= start_wall:
        raise InvalidRange("endTime must be after startTime")
    if end_wall.date() != start_wall.date():
        raise InvalidRange("a booking must start and end on the same day")
    start, end = parse(start_value), parse(end_value)
    keys = keys_between(start, end)
    if len(set(keys)) != len(keys):
        raise InvalidRange("the clocks change during that time; choose another slot")
    if len(keys) > config.MAX_SLOTS_PER_BOOKING:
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
    return parse(key) + timedelta(minutes=config.SLOT_MINUTES)


def date_of(value: str) -> str:
    """The venue's date of an appointment time."""
    return value[:10]
