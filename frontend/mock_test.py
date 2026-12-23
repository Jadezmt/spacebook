import boto3
from datetime import datetime, timedelta
from boto3.dynamodb.conditions import Attr

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("SpaceBook-Bookings")

response = table.scan()
items = response.get("Items", [])
confirmed_items = [i for i in items if i.get("status") == "confirmed"]

if not confirmed_items:
    print("No confirmed bookings found. Creating a generic mock booking...")
    import uuid
    uid = "0eb82012-e565-4f6d-8951-8a9d18dfb52f" # some arbitrary ID
    # better to find a user id if possible
    # let's just make one up, the user can use it
    
    new_start = datetime.now() + timedelta(minutes=5)
    new_end = new_start + timedelta(minutes=60)
    b_id = str(uuid.uuid4())
    table.put_item(Item={
        "bookingId": b_id,
        "userId": "test-user-id",
        "spaceId": "test-space-id",
        "spaceName": "Mock Space",
        "startTime": new_start.isoformat(),
        "endTime": new_end.isoformat(),
        "status": "confirmed",
        "reminderDismissed": False
    })
    print(f"Created a brand new mock booking!")
else:
    booking = confirmed_items[0]
    new_start = datetime.now() + timedelta(minutes=5)
    new_end = new_start + timedelta(minutes=60)
    
    table.update_item(
        Key={'bookingId': booking['bookingId']},
        UpdateExpression="SET startTime = :s, endTime = :e, reminderDismissed = :f",
        ExpressionAttributeValues={
            ':s': new_start.isoformat(),
            ':e': new_end.isoformat(),
            ':f': False
        }
    )
    print(f"Successfully shifted existing booking {booking['bookingId']} to start at {new_start.isoformat()}")

