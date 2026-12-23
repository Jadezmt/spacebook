"""
Experiment 4: what the dashboard and the no-show release cost in read capacity.

For N bookings (spread over 20 rooms, 300 users and 60 days) this measures the read units of:

  * the dashboard from the pre-aggregated Analytics table (what the API does)
  * the same numbers computed by scanning Bookings (the obvious alternative)
  * one pass of the old no-show job, which scanned Bookings every two minutes

DynamoDB Local reports read units by the same size-based rule as the service. Its figures for
transactional writes are not reliable, so the write-side cost is not measured here.
"""
import importlib
import os
import random
import time

from bench import harness
from analytics import process_event
from common import aws, config

SIZES = [1000, 4000, 16000]
SPACES, USERS, DAYS = 20, 300, 60


def populate(count: int, seed: int = 3) -> None:
    """Write `count` bookings and feed their events through the analytics function."""
    rng = random.Random(seed)
    ddb = aws.ddb()
    ddb.put_item(TableName=os.environ["USERS_TABLE_NAME"], Item={"userId": "admin", "name": "Admin", "role": "admin"})
    if True:
        for n in range(count):
            space, user, day, index = rng.randrange(SPACES), rng.randrange(USERS), rng.randrange(DAYS), rng.randrange(20)
            month, dom = (4, day + 1) if day < 30 else (5, day - 29)
            start = f"2030-{month:02d}-{dom:02d}T{9 + index // 2:02d}:{'30' if index % 2 else '00'}:00"
            status = rng.choice(["completed", "completed", "completed", "released", "cancelled"])
            history = [{"status": "confirmed", "at": start}, {"status": status, "at": start}]
            booking = {
                "bookingId": f"b{n}", "userId": f"user-{user}", "spaceId": f"space-{space}",
                "spaceName": f"Space {space}", "spaceType": "Study Room", "startTime": start, "endTime": start,
                "status": status, "notes": "", "createdAt": start, "checkedIn": status == "completed",
                "statusHistory": history,
            }
            ddb.put_item(TableName=config.bookings_table(), Item=booking)
            followup = {"completed": "booking_checked_in", "released": "booking_released", "cancelled": "booking_cancelled"}[status]
            for event_type in ("booking_created", followup):
                process_event.process({
                    "eventId": f"b{n}#{event_type}", "eventType": event_type, "bookingId": f"b{n}",
                    "spaceId": booking["spaceId"], "spaceName": booking["spaceName"], "spaceType": "Study Room",
                    "startTime": start, "userId": booking["userId"],
                })


def scan_units(table: str) -> float:
    with harness.Meter() as meter:
        kwargs = {"TableName": table}
        while True:
            page = aws.ddb().scan(**kwargs)
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return meter.read


if __name__ == "__main__":
    results = {"sizes": SIZES, "rows": []}
    for size in SIZES:
        harness.fresh_tables()
        populate(size)
        get_analytics = importlib.reload(importlib.import_module("analytics.get_analytics"))  # rebind table names
        with harness.Meter() as meter:
            began = time.perf_counter()
            reply = get_analytics.handler(
                {"requestContext": {"authorizer": {"userId": "admin", "role": "admin"}}}, None)
            dashboard_ms = (time.perf_counter() - began) * 1000
        assert reply["statusCode"] == 200, reply
        dashboard = meter.read
        scan = scan_units(config.bookings_table())
        row = {
            "bookings": size,
            "dashboard_read_units": round(dashboard, 1),
            "dashboard_ms": round(dashboard_ms, 1),
            "scan_read_units": round(scan, 1),
            "saving_percent": round(100 * (1 - dashboard / scan), 1),
            "old_noshow_job_read_units_per_day": round(scan * 720),
        }
        results["rows"].append(row)
        print(row)
    harness.save("read_cost", results)
