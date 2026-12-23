import boto3
import uuid
from datetime import datetime, timedelta
from boto3.dynamodb.conditions import Attr

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("SpaceBook-Bookings")

response = table.scan(FilterExpression=Attr("status").eq("confirmed"))
items = response.get("Items", [])
users = set([i.get("userId") for i in items if i.get("userId")])
user_id = list(users)[0] if users else "test-user-id"

if items:
    # use the first confirmed booking
    b = items[0]
    b_id = b["bookingId"]
    user_id = b["userId"]
    
    # move it to 5 mins from now
    new_start = datetime.now() + timedelta(minutes=5)
    new_end = new_start + timedelta(minutes=60)
    
    table.update_item(
        Key={'bookingId': b_id},
        UpdateExpression="SET startTime = :s, endTime = :e",
        ExpressionAttributeValues={
            ':s': new_start.isoformat(),
            ':e': new_end.isoformat(),
        }
    )
    print(f"Shifted existing booking {b_id} for user {user_id} to {new_start.isoformat()}")
else:
    print("No confirmed bookings found. Can't automatically mock for a logged-in user.")

