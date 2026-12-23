"""
Target of the per-booking timers: {"kind": "noshow" | "complete" | "offer", "bookingId": ...}.

Each action re-reads the booking and applies a conditional change, so a timer that fires late,
twice, or for a booking that has since moved on does nothing.
"""
from common import bookings, log, schedules

ACTIONS = {
    schedules.NO_SHOW: bookings.release_no_show,
    schedules.COMPLETE: bookings.complete,
    schedules.OFFER: bookings.expire_offer,
}


def run(kind: str, booking_id: str):
    return ACTIONS[kind](booking_id)


@log.invocation
def handler(event, context):
    changed = run(event["kind"], event["bookingId"])
    outcome = {"bookingId": event["bookingId"], "kind": event["kind"], "applied": changed is not None}
    log.info("deadline", **outcome)
    return outcome
