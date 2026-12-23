import json
import os
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

from common.http import with_cors

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])


CORS_HEADERS = {
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Content-Type": "application/json",
}


def decimal_default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError


@with_cors
def handler(event, context):
    try:
        params = event.get("queryStringParameters") or {}
        space_id = params.get("spaceId", "")
        user_id = params.get("userId", "")

        if space_id:
            response = table.query(
                IndexName="SpaceIndex",
                KeyConditionExpression=Key("spaceId").eq(space_id),
            )
        elif user_id:
            response = table.query(
                IndexName="UserIndex",
                KeyConditionExpression=Key("userId").eq(user_id),
            )
        else:
            return {
                "statusCode": 400,
                "headers": CORS_HEADERS,
                "body": json.dumps({"error": "spaceId or userId is required"}),
            }

        items = response.get("Items", [])

        return {
            "statusCode": 200,
            "headers": CORS_HEADERS,
            "body": json.dumps({"reviews": items}, default=decimal_default),
        }

    except Exception as e:
        return {
            "statusCode": 500,
            "headers": CORS_HEADERS,
            "body": json.dumps({"error": str(e)}),
        }
