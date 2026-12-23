import json
import hashlib
import os
import base64
import time
import boto3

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
        email = body.get('email', '').strip().lower()
        password = body.get('password', '')

        if not email or not password:
            return {
                'statusCode': 400,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'email and password are required'}),
            }

        # Query by email using GSI
        resp = table.query(
            IndexName='EmailIndex',
            KeyConditionExpression=boto3.dynamodb.conditions.Key('email').eq(email),
        )

        items = resp.get('Items', [])
        if not items:
            return {
                'statusCode': 401,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'Invalid email or password'}),
            }

        user = items[0]
        password_hash = hashlib.sha256(password.encode()).hexdigest()

        if user['passwordHash'] != password_hash:
            return {
                'statusCode': 401,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'Invalid email or password'}),
            }

        # Simple token: base64-encoded JSON with userId and expiry
        token_data = json.dumps({
            'userId': user['userId'],
            'exp': int(time.time()) + 86400,  # 24 hours
        })
        token = base64.b64encode(token_data.encode()).decode()

        return {
            'statusCode': 200,
            'headers': CORS_HEADERS,
            'body': json.dumps({
                'token': token,
                'userId': user['userId'],
                'name': user['name'],
                'email': user['email'],
                'role': user.get('role', 'user'),
            }),
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
