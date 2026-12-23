import json
import os
import time
import boto3

from botocore.config import Config

BUCKET_NAME = os.environ['BUCKET_NAME']
REGION = os.environ.get('AWS_REGION', 'us-west-2')
s3_client = boto3.client(
    's3',
    region_name=REGION,
    config=Config(signature_version='s3v4', s3={'addressing_style': 'virtual'}),
)

CORS_HEADERS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Content-Type': 'application/json',
}


def handler(event, context):
    try:
        space_id = event['pathParameters']['spaceId']
        params = event.get('queryStringParameters') or {}
        content_type = params.get('contentType', 'image/jpeg')
        timestamp = int(time.time())

        # Determine file extension from content type
        ext_map = {
            'image/jpeg': 'jpg',
            'image/png': 'png',
            'image/gif': 'gif',
            'image/webp': 'webp',
        }
        ext = ext_map.get(content_type, 'jpg')
        photo_key = f'spaces/{space_id}/{timestamp}.{ext}'

        upload_url = s3_client.generate_presigned_url(
            'put_object',
            Params={
                'Bucket': BUCKET_NAME,
                'Key': photo_key,
                'ContentType': content_type,
            },
            ExpiresIn=300,
        )

        return {
            'statusCode': 200,
            'headers': CORS_HEADERS,
            'body': json.dumps({
                'uploadUrl': upload_url,
                'photoKey': photo_key,
            }),
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
