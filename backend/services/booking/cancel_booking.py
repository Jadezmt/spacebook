import json
import os
from datetime import datetime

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

        if item["status"] == "cancelled":
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "Booking is already cancelled"}),
            }

        now_iso = datetime.now().isoformat()

        table.update_item(
            Key={"bookingId": booking_id},
            UpdateExpression="SET #s = :s, statusHistory = list_append(if_not_exists(statusHistory, :empty), :h)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":s": "cancelled",
                ":h": [{"status": "cancelled", "at": now_iso}],
                ":empty": [],
            },
        )
        item["status"] = "cancelled"

        if SNS_TOPIC_ARN:
            try:
                sns_client.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Message=json.dumps({
                        "eventType": "booking_cancelled",
                        "spaceId": item.get("spaceId", ""),
                        "spaceName": item.get("spaceName", ""),
                        "startTime": item.get("startTime", ""),
                        "userId": item.get("userId", ""),
                        "bookingId": booking_id,
                        "timestamp": now_iso,
                    }),
                    Subject="BookingCancelled",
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
