import json
import os
import boto3
from boto3.dynamodb.conditions import Key, Attr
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
    params = event.get('queryStringParameters') or {}
    space_type = params.get('type', '')
    search = params.get('search', '').lower()

    if space_type:
        query_params = {
            'IndexName': 'TypeIndex',
            'KeyConditionExpression': Key('type').eq(space_type),
        }
        if search:
            query_params['FilterExpression'] = Attr('name').contains(search)
        resp = table.query(**query_params)
    elif search:
        resp = table.scan(
            FilterExpression=Attr('name').contains(search),
        )
    else:
        resp = table.scan()

    items = [photos.resolve(item) for item in resp.get('Items', [])]

    return {
        'statusCode': 200,
        'headers': CORS_HEADERS,
        'body': json.dumps({'spaces': items}, default=decimal_default),
    }
