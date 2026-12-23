import json
import os
import uuid
from datetime import datetime

import boto3
from boto3.dynamodb.conditions import Attr, Key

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
        body = json.loads(event.get("body", "{}"))
        user_id = body.get("userId", "").strip()
        space_id = body.get("spaceId", "").strip()
        space_name = body.get("spaceName", "")
        start_time = body.get("startTime")
        end_time = body.get("endTime")
        notes = body.get("notes", "")

        if not user_id or not space_id or not start_time or not end_time:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps(
                    {"error": "userId, spaceId, startTime and endTime are required"}
                ),
            }

        # Check conflict: query confirmed bookings for this space
        response = table.query(
            IndexName="SpaceIndex",
            KeyConditionExpression=Key("spaceId").eq(space_id),
            FilterExpression=Attr("status").is_in(["confirmed"]),
        )

        existing_bookings = response.get("Items", [])
        for booking in existing_bookings:
            if booking["startTime"] < end_time and booking["endTime"] > start_time:
                return {
                    "statusCode": 409,
                    "headers": CORS_HEADERS,
                    "body": json.dumps(
                        {"error": "Conflict: the time slot has been booked."}
                    ),
                }

        booking_id = str(uuid.uuid4())
        now = datetime.now().isoformat()

        item = {
            "bookingId": booking_id,
            "userId": user_id,
            "spaceId": space_id,
            "spaceName": space_name,
            "startTime": start_time,
            "endTime": end_time,
            "status": "confirmed",
            "notes": notes,
            "createdAt": now,
            "statusHistory": [
                {"status": "confirmed", "at": now},
            ],
        }

        table.put_item(Item=item)

        if SNS_TOPIC_ARN:
            try:
                sns_client.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Message=json.dumps({
                        "eventType": "booking_created",
                        "spaceId": space_id,
                        "spaceName": space_name,
                        "spaceType": body.get("spaceType", ""),
                        "startTime": start_time,
                        "userId": user_id,
                        "bookingId": booking_id,
                        "timestamp": now,
                    }),
                    Subject="BookingCreated",
                )
            except Exception as sns_err:
                print(f"Failed to publish analytics event: {sns_err}")

        return {
            "statusCode": 201,
            "headers": CORS_HEADERS,
            "body": json.dumps(item),
        }

    except Exception as e:
        return {
            "statusCode": 500,
            "headers": CORS_HEADERS,
            "body": json.dumps({"error": str(e)}),
        }
