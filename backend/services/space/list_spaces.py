import json
import os
import boto3
from boto3.dynamodb.conditions import Key, Attr
from decimal import Decimal

from common.http import with_cors

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(os.environ['TABLE_NAME'])
s3_client = boto3.client('s3')
BUCKET_NAME = os.environ['BUCKET_NAME']

CORS_HEADERS = {
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Content-Type': 'application/json',
}


def decimal_default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError


def resolve_photo_url(item):
    """If photoUrl is an S3 key (starts with spaces/), generate a pre-signed GET URL."""
    photo = item.get('photoUrl', '')
    if photo and photo.startswith('spaces/'):
        item['photoUrl'] = s3_client.generate_presigned_url(
            'get_object',
            Params={'Bucket': BUCKET_NAME, 'Key': photo},
            ExpiresIn=3600,
        )
    return item


@with_cors
def handler(event, context):
    try:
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

        items = [resolve_photo_url(item) for item in resp.get('Items', [])]

        return {
            'statusCode': 200,
            'headers': CORS_HEADERS,
            'body': json.dumps({'spaces': items}, default=decimal_default),
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
