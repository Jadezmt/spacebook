import json
import hashlib
import os
import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table(os.environ['TABLE_NAME'])

CORS_HEADERS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type,Authorization',
    'Content-Type': 'application/json',
}


def handler(event, context):
    try:
        user_id = event['pathParameters']['userId']
        body = json.loads(event.get('body', '{}'))

        # Verify user exists
        resp = table.get_item(Key={'userId': user_id})
        user = resp.get('Item')
        if not user:
            return {
                'statusCode': 404,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'User not found'}),
            }

        update_parts = []
        expr_names = {}
        expr_values = {}

        # Update name
        name = body.get('name', '').strip()
        if name:
            update_parts.append('#n = :n')
            expr_names['#n'] = 'name'
            expr_values[':n'] = name

        # Update email
        email = body.get('email', '').strip().lower()
        if email and email != user['email']:
            # Check if new email is already taken
            existing = table.query(
                IndexName='EmailIndex',
                KeyConditionExpression=Key('email').eq(email),
            )
            if existing.get('Items'):
                return {
                    'statusCode': 409,
                    'headers': CORS_HEADERS,
                    'body': json.dumps({'error': 'Email already in use'}),
                }
            update_parts.append('#e = :e')
            expr_names['#e'] = 'email'
            expr_values[':e'] = email

        # Update password
        new_password = body.get('newPassword', '')
        if new_password:
            current_password = body.get('currentPassword', '')
            current_hash = hashlib.sha256(current_password.encode()).hexdigest()
            if current_hash != user['passwordHash']:
                return {
                    'statusCode': 401,
                    'headers': CORS_HEADERS,
                    'body': json.dumps({'error': 'Current password is incorrect'}),
                }
            update_parts.append('#p = :p')
            expr_names['#p'] = 'passwordHash'
            expr_values[':p'] = hashlib.sha256(new_password.encode()).hexdigest()

        if not update_parts:
            return {
                'statusCode': 400,
                'headers': CORS_HEADERS,
                'body': json.dumps({'error': 'No fields to update'}),
            }

        table.update_item(
            Key={'userId': user_id},
            UpdateExpression='SET ' + ', '.join(update_parts),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )

        # Fetch updated user
        updated = table.get_item(Key={'userId': user_id})['Item']

        return {
            'statusCode': 200,
            'headers': CORS_HEADERS,
            'body': json.dumps({
                'userId': updated['userId'],
                'name': updated['name'],
                'email': updated['email'],
                'role': updated.get('role', 'user'),
            }),
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': CORS_HEADERS,
            'body': json.dumps({'error': str(e)}),
        }
