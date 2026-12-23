import json
import os
import boto3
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
        space_id = event['pathParameters']['spaceId']

        resp = table.get_item(Key={'spaceId': space_id})
        item = resp.get('Item')

        if not item:
            return {
                'statusCode': 404,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'Space not found'}),
            }

        item = resolve_photo_url(item)

        return {
            'statusCode': 200,
            'headers': CORS_HEADERS,
            'body': json.dumps(item, default=decimal_default),
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
