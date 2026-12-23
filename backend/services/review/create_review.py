import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

from common import log
from common.http import api

dynamodb = boto3.resource("dynamodb")
review_table = dynamodb.Table(os.environ["TABLE_NAME"])
sns_client = boto3.client("sns")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")
booking_table = dynamodb.Table(os.environ["BOOKING_TABLE_NAME"])
space_table = dynamodb.Table(os.environ["SPACE_TABLE_NAME"])

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Content-Type": "application/json",
}


@api
def handler(event, context):
    try:
        body = json.loads(event.get("body", "{}"))
        # The reviewer is whoever is signed in, as established by the API's authorizer.
        user_id = ((event.get("requestContext") or {}).get("authorizer") or {}).get("userId", "")
        if not user_id:
            return {
                "statusCode": 401,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "Sign in to continue", "code": "UNAUTHENTICATED"}),
            }
        space_id = body.get("spaceId", "").strip()
        space_name = body.get("spaceName", "")
        booking_id = body.get("bookingId", "")

        if not space_id or not booking_id:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps(
                    {"error": "spaceId and bookingId are required"}
                ),
            }

        existing = review_table.query(
            IndexName="BookingIndex",
            KeyConditionExpression=Key("bookingId").eq(booking_id),
        )
        if existing.get("Items"):
            return {
                "statusCode": 409,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "You have already reviewed this booking"}),
            }

        response = booking_table.get_item(Key={"bookingId": booking_id})
        booking = response.get("Item")
        if not booking:
            return {
                "statusCode": 404,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "can not find the booking"}),
            }

        if booking.get("userId") != user_id:
            return {
                "statusCode": 403,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "This booking does not belong to you"}),
            }

        checkedIn = booking.get("checkedIn")

        if not checkedIn:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps(
                    {"error": "reviews can only be written after being confirmed"}
                ),
            }

        # PRODUCTION: Uncomment the block below before going live.
        # Reviews can only be submitted after the booking end time.
        # now_check = datetime.now(timezone.utc)
        # end_time = datetime.fromisoformat(booking.get("endTime")).replace(tzinfo=timezone.utc)
        # if now_check < end_time:
        #     return {
        #         "statusCode": 400,
        #         "headers": CORS_HEADERS,
        #         "body": json.dumps({"error": "You can only review after the booking has ended"}),
        #     }

        review_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        rating = body.get("rating", 0)
        comment = body.get("comment", "")

        if not isinstance(rating, int) or rating < 1 or rating > 5:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps(
                    {"error": "rating must be an integer between 1 and 5"}
                ),
            }

        item = {
            "reviewId": review_id,
            "bookingId": booking_id,
            "userId": user_id,
            "spaceId": space_id,
            "spaceName": space_name,
            "rating": rating,
            "comment": comment,
            "createdAt": now,
        }

        review_table.put_item(Item=item)

        # Update space rating and reviewCount
        space_res = space_table.get_item(Key={"spaceId": space_id})
        space = space_res.get("Item", {})
        old_count = int(space.get("reviewCount", 0))
        old_rating = float(space.get("rating", 0))
        new_count = old_count + 1
        new_rating = round((old_rating * old_count + rating) / new_count, 1)
        space_table.update_item(
            Key={"spaceId": space_id},
            UpdateExpression="SET rating = :r, reviewCount = :c",
            ExpressionAttributeValues={":r": Decimal(str(new_rating)), ":c": new_count},
        )

        if SNS_TOPIC_ARN:
            try:
                sns_client.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Message=json.dumps({
                        "eventType": "review_created",
                        "spaceId": space_id,
                        "spaceName": space_name,
                        "userId": user_id,
                        "bookingId": booking_id,
                        "rating": rating,
                        "timestamp": now,
                    }),
                    Subject="ReviewCreated",
                )
            except Exception:
                log.error("analytics_publish_failed", eventType="review_created", bookingId=booking_id)

        return {
            "statusCode": 201,
            "headers": CORS_HEADERS,
            "body": json.dumps(item),
        }

    except Exception:
        raise       # logged with its traceback and answered by @api; the caller is not told the cause
