import json
import uuid
import os
import boto3
from datetime import datetime

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(os.environ['TABLE_NAME'])

CORS_HEADERS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Content-Type': 'application/json',
}


def handler(event, context):
    try:
        body = json.loads(event.get('body', '{}'))
        name = body.get('name', '').strip()
        space_type = body.get('type', '').strip()
        capacity = body.get('capacity', 0)

        if not name or not space_type:
            return {
                'statusCode': 400,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'name and type are required'}),
            }

        space_id = str(uuid.uuid4())
        now = datetime.utcnow().isoformat()

        item = {
            'spaceId': space_id,
            'name': name,
            'type': space_type,
            'capacity': capacity,
            'amenities': body.get('amenities', []),
            'description': body.get('description', ''),
            'photoUrl': body.get('photoUrl', ''),
            'rating': 0,
            'reviewCount': 0,
            'active': True,
            'createdBy': body.get('createdBy', ''),
            'createdAt': now,
        }

        table.put_item(Item=item)

        return {
            'statusCode': 201,
            'headers': CORS_HEADERS,
            'body': json.dumps(item),
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
