import json
import os
from datetime import datetime, timedelta

if "TABLE_NAME" not in os.environ:
    os.environ["TABLE_NAME"] = "SpaceBook-Bookings"

import boto3
from boto3.dynamodb.conditions import Attr

from common import log

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])


def parse_time(time_str):
    try:
        clean = time_str.replace("Z", "").split("+")[0]
        return datetime.fromisoformat(clean)
    except (ValueError, AttributeError):
        return None


@log.invocation
def handler(event, context):
    try:
        now = datetime.now()
        check_window_end = now + timedelta(minutes=10)

        response = table.scan(
            FilterExpression=Attr("status").eq("confirmed")
        )

        bookings = response.get("Items", [])

        upcoming_bookings = []

        for b in bookings:
            start_time = parse_time(b.get("startTime"))
            if not start_time:
                continue

            if now <= start_time <= check_window_end:
                upcoming_bookings.append(b)

        log.info("reminder_scan", confirmed=len(bookings), upcoming=len(upcoming_bookings),
                 bookingIds=[b.get("bookingId") for b in upcoming_bookings][:50])

        return {
            "statusCode": 200,
            "body": json.dumps({"processed_count": len(upcoming_bookings)})
        }

    except Exception as e:
        log.error("reminder_scan_failed")
        return {
            "statusCode": 500,
            "body": json.dumps({"error": str(e)}),
        }


if __name__ == "__main__":
    handler({}, None)
