import json
import os
import boto3
from decimal import Decimal

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(os.environ['TABLE_NAME'])

CORS_HEADERS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Content-Type': 'application/json',
}

ALLOWED_FIELDS = ['name', 'type', 'capacity', 'amenities', 'description', 'photoUrl', 'active']


def decimal_default(obj):
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    raise TypeError


def handler(event, context):
    try:
        space_id = event['pathParameters']['spaceId']
        body = json.loads(event.get('body', '{}'))

        # Build update expression dynamically
        update_parts = []
        expr_names = {}
        expr_values = {}

        for field in ALLOWED_FIELDS:
            if field in body:
                placeholder = f'#{field}'
                value_key = f':{field}'
                update_parts.append(f'{placeholder} = {value_key}')
                expr_names[placeholder] = field
                expr_values[value_key] = body[field]

        if not update_parts:
            return {
                'statusCode': 400,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'No valid fields to update'}),
            }

        resp = table.update_item(
            Key={'spaceId': space_id},
            UpdateExpression='SET ' + ', '.join(update_parts),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ReturnValues='ALL_NEW',
            ConditionExpression='attribute_exists(spaceId)',
        )

        return {
            'statusCode': 200,
            'headers': CORS_HEADERS,
            'body': json.dumps(resp['Attributes'], default=decimal_default),
        }

    except dynamodb.meta.client.exceptions.ConditionalCheckFailedException:
        return {
            'statusCode': 404,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': 'Space not found'}),
        }
    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
