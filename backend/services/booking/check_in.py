import json
import os
from datetime import datetime, timezone, timedelta

import boto3

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])
sns_client = boto3.client("sns")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Content-Type": "application/json",
}


def handler(event, context):
    try:
        path_params = event.get("pathParameters") or {}
        booking_id = path_params.get("bookingId", "")

        if not booking_id:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "bookingId is required"}),
            }

        response = table.get_item(Key={"bookingId": booking_id})
        item = response.get("Item")

        if not item:
            return {
                "statusCode": 404,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "Can not find the booking"}),
            }

        if item["status"] != "confirmed":
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "Booking is not confirmed"}),
            }

        if item.get("checkedIn"):
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "Booking is already checked in"}),
            }

        # PRODUCTION: Uncomment the block below before going live.
        # Check-in is only allowed within 5 minutes after the booking start time.
        # now = datetime.now(timezone.utc)
        # start_time = datetime.fromisoformat(item.get("startTime")).replace(tzinfo=timezone.utc)
        # if now < start_time:
        #     return {
        #         "statusCode": 400,
        #         "headers": CORS_HEADERS,
        #         "body": json.dumps({"error": "Booking has not started yet"}),
        #     }
        # if now > start_time + timedelta(minutes=5):
        #     return {
        #         "statusCode": 400,
        #         "headers": CORS_HEADERS,
        #         "body": json.dumps({"error": "Check-in window has expired (must check in within 5 minutes of start time)"}),
        #     }

        now_iso = datetime.now().isoformat()

        table.update_item(
            Key={"bookingId": booking_id},
            UpdateExpression="SET checkedIn = :c, #s = :st, statusHistory = list_append(if_not_exists(statusHistory, :empty), :h)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":c": True,
                ":st": "checked_in",
                ":h": [{"status": "checked_in", "at": now_iso}],
                ":empty": [],
            },
        )
        item["checkedIn"] = True
        item["status"] = "checked_in"

        if SNS_TOPIC_ARN:
            try:
                sns_client.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Message=json.dumps({
                        "eventType": "booking_checked_in",
                        "spaceId": item.get("spaceId", ""),
                        "spaceName": item.get("spaceName", ""),
                        "startTime": item.get("startTime", ""),
                        "userId": item.get("userId", ""),
                        "bookingId": booking_id,
                        "timestamp": now_iso,
                    }),
                    Subject="BookingCheckedIn",
                )
            except Exception as sns_err:
                print(f"Failed to publish analytics event: {sns_err}")

        return {
            "statusCode": 200,
            "headers": CORS_HEADERS,
            "body": json.dumps({"booking": item}),
        }

    except Exception as e:
        return {
            "statusCode": 500,
            "headers": CORS_HEADERS,
            "body": json.dumps({"error": str(e)}),
        }
