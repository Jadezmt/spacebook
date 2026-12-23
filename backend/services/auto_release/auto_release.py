import json
import os
from datetime import datetime, timedelta

import boto3
from boto3.dynamodb.conditions import Attr

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])
sns_client = boto3.client("sns")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")


def parse_time(time_str):
    try:
        # Strip trailing Z or timezone info, parse as naive local time
        clean = time_str.replace("Z", "").split("+")[0]
        return datetime.fromisoformat(clean)
    except (ValueError, AttributeError):
        return None


def handler(event, context):
    """
    Auto-release bookings in two cases:
    1. No-show: booking start_time + 5 min passed, user never checked in
    2. Expired: booking end_time passed, session is over
    """
    try:
        now = datetime.now()
        now_iso = now.isoformat()

        response = table.scan(
            FilterExpression=Attr("status").is_in(["confirmed", "checked_in"])
        )
        bookings = response.get("Items", [])

        released_noshow = []
        released_expired = []

        for b in bookings:
            booking_id = b.get("bookingId")
            start_time = parse_time(b.get("startTime"))
            end_time = parse_time(b.get("endTime"))
            checked_in = b.get("checkedIn", False)

            if not start_time or not end_time:
                continue

            # Case 1: No-show — 5 min after start, not checked in
            if not checked_in and now > start_time + timedelta(minutes=5):
                table.update_item(
                    Key={"bookingId": booking_id},
                    UpdateExpression="SET #s = :s, statusHistory = list_append(if_not_exists(statusHistory, :empty), :h)",
                    ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues={
                        ":s": "released",
                        ":h": [{"status": "released", "reason": "no_show", "at": now_iso}],
                        ":empty": [],
                    },
                )
                released_noshow.append(booking_id)

                if SNS_TOPIC_ARN:
                    try:
                        sns_client.publish(
                            TopicArn=SNS_TOPIC_ARN,
                            Message=json.dumps({
                                "eventType": "booking_released",
                                "spaceId": b.get("spaceId", ""),
                                "spaceName": b.get("spaceName", ""),
                                "startTime": b.get("startTime", ""),
                                "userId": b.get("userId", ""),
                                "bookingId": booking_id,
                                "timestamp": now_iso,
                            }),
                            Subject="BookingReleased",
                        )
                    except Exception as sns_err:
                        print(f"Failed to publish analytics event: {sns_err}")

            # Case 2: Expired — end time passed, checked in but session over
            elif checked_in and now > end_time:
                table.update_item(
                    Key={"bookingId": booking_id},
                    UpdateExpression="SET #s = :s, statusHistory = list_append(if_not_exists(statusHistory, :empty), :h)",
                    ExpressionAttributeNames={"#s": "status"},
                    ExpressionAttributeValues={
                        ":s": "completed",
                        ":h": [{"status": "completed", "reason": "expired", "at": now_iso}],
                        ":empty": [],
                    },
                )
                released_expired.append(booking_id)

                if SNS_TOPIC_ARN:
                    try:
                        sns_client.publish(
                            TopicArn=SNS_TOPIC_ARN,
                            Message=json.dumps({
                                "eventType": "booking_completed",
                                "spaceId": b.get("spaceId", ""),
                                "spaceName": b.get("spaceName", ""),
                                "startTime": b.get("startTime", ""),
                                "userId": b.get("userId", ""),
                                "bookingId": booking_id,
                                "timestamp": now_iso,
                            }),
                            Subject="BookingCompleted",
                        )
                    except Exception as sns_err:
                        print(f"Failed to publish analytics event: {sns_err}")

        print(f"Released {len(released_noshow)} no-show bookings: {released_noshow}")
        print(f"Completed {len(released_expired)} expired bookings: {released_expired}")

        return {
            "statusCode": 200,
            "body": json.dumps({
                "released_noshow": len(released_noshow),
                "completed_expired": len(released_expired),
            }),
        }

    except Exception as e:
        print(f"Error in auto_release: {e}")
        return {
            "statusCode": 500,
            "body": json.dumps({"error": str(e)}),
        }
