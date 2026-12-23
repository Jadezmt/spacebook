"""
The current time, as a naive local datetime.

The whole system stores wall-clock times without an offset (the Lambdas run with TZ set to the
venue's zone). Tests replace the clock to move time forward without waiting.
"""
import time
from datetime import datetime

_source = datetime.now
_epoch = time.time


def now() -> datetime:
    return _source()


def epoch() -> int:
    """
    Seconds since 1970, for what has to agree with clocks elsewhere: token expiry and the
    check-in codes a room's display computes on its own. Not derived from `now()`, because a
    wall-clock time without an offset is ambiguous for an hour every autumn.
    """
    return int(_epoch())


def set_source(source) -> None:
    global _source, _epoch
    _source = source

    def _epoch() -> float:                     # tests move both clocks together
        return source().timestamp()


def reset() -> None:
    global _source, _epoch
    _source, _epoch = datetime.now, time.time


def iso(moment: datetime) -> str:
    """Second precision, so stored times compare correctly as strings."""
    return moment.replace(microsecond=0).isoformat()
