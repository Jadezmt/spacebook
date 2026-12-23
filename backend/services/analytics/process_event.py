import json
import os
from datetime import datetime

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
analytics_table = dynamodb.Table(os.environ["ANALYTICS_TABLE_NAME"])

COUNTER_MAP = {
    "booking_created": "totalBookings",
    "booking_cancelled": "totalCancellations",
    "booking_checked_in": "totalCheckIns",
    "booking_completed": "totalCompleted",
    "booking_released": "totalReleased",
    "review_created": "totalReviews",
}


def handler(event, context):
    for record in event["Records"]:
        sns_message = json.loads(record["body"])
        message = json.loads(sns_message["Message"])

        event_type = message["eventType"]
        space_id = message.get("spaceId", "")
        space_name = message.get("spaceName", "")
        space_type = message.get("spaceType", "")
        start_time = message.get("startTime", "")
        user_id = message.get("userId", "")
        booking_id = message.get("bookingId", "")
        now_iso = datetime.now().isoformat()

        counter_field = COUNTER_MAP.get(event_type)
        if not counter_field:
            print(f"Unknown event type: {event_type}")
            continue

        # Skip if already processed (SQS may redeliver the same message)
        if booking_id:
            try:
                analytics_table.put_item(
                    Item={
                        "metricType": "PROCESSED",
                        "metricKey": f"{booking_id}#{event_type}",
                        "at": now_iso,
                    },
                    ConditionExpression="attribute_not_exists(metricKey)",
                )
            except ClientError as e:
                if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    print(f"Already processed: {booking_id}#{event_type}")
                    continue
                raise

        add_clause = "ADD #counter :inc"
        expr_names = {"#counter": counter_field}
        expr_values = {":inc": 1, ":now": now_iso, ":sn": space_name, ":st": space_type}

        if event_type == "review_created":
            rating = message.get("rating", 0)
            add_clause += ", totalRatingSum :rating"
            expr_values[":rating"] = rating

        update_expr = f"{add_clause} SET updatedAt = :now, spaceName = if_not_exists(spaceName, :sn), spaceType = if_not_exists(spaceType, :st)"

        analytics_table.update_item(
            Key={"metricType": "SPACE", "metricKey": space_id},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )

        summary_add = "ADD #counter :inc"
        summary_names = {"#counter": counter_field}
        summary_values = {":inc": 1, ":now": now_iso}

        if event_type == "review_created":
            rating = message.get("rating", 0)
            summary_add += ", totalRatingSum :rating"
            summary_values[":rating"] = rating

        summary_expr = f"{summary_add} SET updatedAt = :now"

        analytics_table.update_item(
            Key={"metricType": "SUMMARY", "metricKey": "ALL"},
            UpdateExpression=summary_expr,
            ExpressionAttributeNames=summary_names,
            ExpressionAttributeValues=summary_values,
        )

        if event_type in ("booking_created", "booking_checked_in") and start_time:
            time_part = start_time.split("T")[1][:5]
            analytics_table.update_item(
                Key={"metricType": "TIMESLOT", "metricKey": time_part},
                UpdateExpression="ADD #counter :inc SET updatedAt = :now",
                ExpressionAttributeNames={"#counter": counter_field},
                ExpressionAttributeValues={":inc": 1, ":now": now_iso},
            )

        if event_type == "booking_created" and start_time:
            dt = datetime.fromisoformat(start_time.replace("Z", "").split("+")[0])
            day_of_week = dt.weekday()
            analytics_table.update_item(
                Key={"metricType": "DAYOFWEEK", "metricKey": str(day_of_week)},
                UpdateExpression="ADD totalBookings :inc SET updatedAt = :now",
                ExpressionAttributeValues={":inc": 1, ":now": now_iso},
            )

        if event_type == "booking_created" and start_time:
            dt_hm = datetime.fromisoformat(start_time.replace("Z", "").split("+")[0])
            analytics_table.update_item(
                Key={"metricType": "HEATMAP", "metricKey": f"{dt_hm.weekday()}#{dt_hm.hour}"},
                UpdateExpression="ADD totalBookings :inc SET updatedAt = :now",
                ExpressionAttributeValues={":inc": 1, ":now": now_iso},
            )

        if event_type in ("booking_created", "booking_cancelled", "booking_checked_in") and start_time:
            date_str = start_time.split("T")[0]
            analytics_table.update_item(
                Key={"metricType": "DATE", "metricKey": date_str},
                UpdateExpression="ADD #counter :inc SET updatedAt = :now",
                ExpressionAttributeNames={"#counter": counter_field},
                ExpressionAttributeValues={":inc": 1, ":now": now_iso},
            )

        if user_id:
            analytics_table.update_item(
                Key={"metricType": "USER", "metricKey": user_id},
                UpdateExpression="ADD #counter :inc SET updatedAt = :now",
                ExpressionAttributeNames={"#counter": counter_field},
                ExpressionAttributeValues={":inc": 1, ":now": now_iso},
            )

        if event_type == "booking_created" and start_time and space_id:
            date_str = start_time.split("T")[0]
            analytics_table.update_item(
                Key={"metricType": "SPACEDATE", "metricKey": f"{space_id}#{date_str}"},
                UpdateExpression="ADD totalBookings :inc SET updatedAt = :now",
                ExpressionAttributeValues={":inc": 1, ":now": now_iso},
            )

    return {"statusCode": 200, "body": json.dumps({"processed": len(event["Records"])})}
