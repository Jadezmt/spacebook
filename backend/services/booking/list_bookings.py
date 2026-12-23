import json
import os

import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])


CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Content-Type": "application/json",
}


def handler(event, context):
    try:
        params = event.get("queryStringParameters") or {}
        user_id = params.get("userId", "")
        space_id = params.get("spaceId", "")
        date = params.get("date", "")

        if user_id:
            response = table.query(
                IndexName="UserIndex", KeyConditionExpression=Key("userId").eq(user_id)
            )
            items = response.get("Items", [])
        elif space_id:
            response = table.query(
                IndexName="SpaceIndex", KeyConditionExpression=Key("spaceId").eq(space_id)
            )
            items = response.get("Items", [])
            if date:
                items = [b for b in items if b.get("startTime", "").startswith(date) and b.get("status") == "confirmed"]
            else:
                items = [b for b in items if b.get("status") == "confirmed"]
        else:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "userId or spaceId is required"}),
            }

        return {
            "statusCode": 200,
            "headers": CORS_HEADERS,
            "body": json.dumps({"bookings": items}),
        }

    except Exception as e:
        return {
            "statusCode": 500,
            "headers": CORS_HEADERS,
            "body": json.dumps({"error": str(e)}),
        }
