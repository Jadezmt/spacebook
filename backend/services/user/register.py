import json
import uuid
import hashlib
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
        email = body.get('email', '').strip().lower()
        password = body.get('password', '')

        if not name or not email or not password:
            return {
                'statusCode': 400,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'name, email, and password are required'}),
            }

        user_id = str(uuid.uuid4())
        password_hash = hashlib.sha256(password.encode()).hexdigest()
        now = datetime.utcnow().isoformat()

        # Conditional write to prevent duplicate email
        table.put_item(
            Item={
                'userId': user_id,
                'email': email,
                'name': name,
                'passwordHash': password_hash,
                'role': 'user',
                'createdAt': now,
            },
            ConditionExpression='attribute_not_exists(userId)',
        )

        return {
            'statusCode': 201,
            'headers': CORS_HEADERS,
            'body': json.dumps({
                'userId': user_id,
                'name': name,
                'email': email,
                'createdAt': now,
            }),
        }

    except dynamodb.meta.client.exceptions.ConditionalCheckFailedException:
        return {
            'statusCode': 409,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': 'User already exists'}),
        }
    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
