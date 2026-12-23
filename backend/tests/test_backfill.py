"""The migration that gives pre-existing bookings their slot items."""
import importlib.util
from pathlib import Path

from common import aws, config
from tests.support import instant

spec = importlib.util.spec_from_file_location(
    "backfill_slots", Path(__file__).resolve().parent.parent / "tools" / "backfill_slots.py")
backfill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backfill)


def old_booking(booking_id, start, end, status="confirmed", created="2026-04-01T10:00:00"):
    aws.ddb().put_item(TableName=config.bookings_table(), Item={
        "bookingId": booking_id, "userId": "u", "spaceId": "room-a", "status": status,
        "startTime": f"2026-04-20T{start}:00", "endTime": f"2026-04-20T{end}:00", "createdAt": created,
    })


def test_old_bookings_get_slots_and_old_double_bookings_are_reported(quiet, capsys):
    api = quiet
    old_booking("first", "09:00", "10:00", created="2026-04-01T10:00:00")
    old_booking("double", "09:30", "10:00", created="2026-04-01T10:00:05")   # overlaps `first`
    old_booking("over", "11:00", "11:30", status="cancelled")

    assert backfill.main(write=False) == 1 and api.all_slots() == [], "a dry run writes nothing"
    assert backfill.main(write=True) == 1
    assert sorted((s["slotStart"][11:], s["bookingId"]) for s in api.all_slots()) == [("09:00", "first"), ("09:30", "first")]
    assert "CONFLICT double" in capsys.readouterr().out

    assert backfill.main(write=True) == 1, "running it again changes nothing"
    assert len(api.all_slots()) == 2
    assert api.book("someone", "09:00", "09:30")[0] == 409, "the old booking now blocks new ones"
    assert api.cancel("first")[0] == 200


def test_old_waiting_bookings_become_visible_to_the_reconciler(quiet, time):
    """What happened on AWS: bookings written before a timer could be armed, by code without the index."""
    from lifecycle import sweep
    api = quiet
    old_booking("stuck", "09:00", "09:30")
    time.set("2026-04-20T10:00:00")
    assert sweep.handler({}, None) == {"overdue": 0, "applied": 0}, "invisible before the migration"

    backfill.main(write=True)
    assert api.booking("stuck")["deadlineAt"] == instant("09:05")
    assert sweep.handler({}, None) == {"overdue": 1, "applied": 1}
    assert api.booking("stuck")["status"] == "released"
    assert api.all_slots() == [] or all(s["state"] == "pending" for s in api.all_slots())
