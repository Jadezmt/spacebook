import json
import os
import boto3
from decimal import Decimal

from common import photos
from common.http import api

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(os.environ['TABLE_NAME'])

CORS_HEADERS = {
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Content-Type': 'application/json',
}


def decimal_default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError


@api
def handler(event, context):
    space_id = event['pathParameters']['spaceId']

    resp = table.get_item(Key={'spaceId': space_id})
    item = resp.get('Item')

    if not item:
        return {
            'statusCode': 404,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': 'Space not found'}),
        }

    item = photos.resolve(item)

    return {
        'statusCode': 200,
        'headers': CORS_HEADERS,
        'body': json.dumps(item, default=decimal_default),
    }
