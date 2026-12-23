"""
Reconciler: finds deadlines whose timer never fired and applies them.

Timers are the normal path. They can still go missing: the stream consumer may not have been
reading when a booking was written (this happened in the first minutes after a deployment), a
schedule may fail to be created, or the scheduler may give up after its retries. Without this
function such a booking would stay `confirmed` for ever and its room would never be released.

It runs every few minutes and reads only the overdue entries of a sparse index, so its cost
follows the number of missed deadlines (normally none), not the size of the table.
"""
from common import bookings, clock, log, metrics, schedules
from lifecycle import deadline

KIND_OF = {"confirmed": schedules.NO_SHOW, "checked_in": schedules.COMPLETE, "offered": schedules.OFFER}


@log.invocation
def handler(event, context):
    applied = 0
    overdue = bookings.overdue(clock.now())
    for booking_id in overdue:
        booking = bookings.get(booking_id)
        kind = KIND_OF.get((booking or {}).get("status"))
        if kind and deadline.run(kind, booking_id) is not None:
            applied += 1
            log.warning("deadline_reconciled", bookingId=booking_id, kind=kind)   # this booking's timer was missed
    # Written on every run, zeros included: an alarm watches `applied`, and another one notices
    # when the numbers stop arriving.
    log.write(
        "warning" if overdue else "info", "reconciler_run",
        metrics={metrics.RECONCILER_OVERDUE: len(overdue), metrics.RECONCILER_APPLIED: applied},
    )
    return {"overdue": len(overdue), "applied": applied}
