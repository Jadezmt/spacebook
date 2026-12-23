"""
The current time, and how moments are written down.

Two kinds of time are stored, and they are kept apart on purpose:

* An **instant** is when something happened or is due: `createdAt`, a check-in deadline, an
  offer's expiry, a lease. Instants are UTC and end in `Z` ("2026-04-20T16:05:00Z"). They
  compare correctly as strings, and none of them is ambiguous or missing when the clocks change.
* An **appointment** is what was booked: `startTime`, `endTime`, a slot. It is the wall-clock
  time at the venue, without an offset ("2026-04-20T09:00:00"), because "nine on Monday" is the
  agreement whatever the offset is that day. common/slots.py converts between the two with the
  venue's time zone.

Inside the code every datetime is aware and in UTC. Tests replace the clock to move time
forward without waiting.
"""
import time
from datetime import datetime, timezone

UTC = timezone.utc


def _utc_now() -> datetime:
    return datetime.now(UTC)


_source = _utc_now
_epoch = time.time


def now() -> datetime:
    return _source()


def epoch() -> int:
    """Seconds since 1970: token expiry, and the check-in codes a room's display computes on its own."""
    return int(_epoch())


def set_source(source) -> None:
    """Replace the clock with `source`, a function returning an aware datetime."""
    global _source, _epoch
    _source = source

    def _epoch() -> float:                     # tests move both clocks together
        return source().timestamp()


def reset() -> None:
    global _source, _epoch
    _source, _epoch = _utc_now, time.time


def iso(moment: datetime) -> str:
    """An instant as it is stored: UTC, second precision, so stored instants compare as strings."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(text: str) -> datetime:
    """
    Read a stored instant. A value without an offset was written before instants were stored in
    UTC and is taken as venue wall-clock time.
    """
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        from common import slots                # slots imports nothing from here at import time
        return slots.parse(text)
    return moment.astimezone(UTC)
