import boto3
import sys
from datetime import datetime, timedelta
from boto3.dynamodb.conditions import Attr

def mock_imminent_booking():
    dynamodb = boto3.resource("dynamodb")
    # Using the same table name the backend uses
    table = dynamodb.Table("SpaceBook-Bookings")

    try:
        # Find an existing confirmed booking to use as our test subject
        print("Scanning for existing confirmed bookings to mock...")
        response = table.scan(FilterExpression=Attr("status").eq("confirmed"))
        items = response.get("Items", [])
        
        if not items:
            print("No confirmed bookings found! Please create ANY valid booking first (even for tomorrow or next week).")
            print("Once a booking is created, run this script again to shift it to start in 5 minutes.")
            sys.exit(1)

        # Grab the first confirmed booking we find
        booking = items[0]
        booking_id = booking["bookingId"]
        
        print(f"Found booking {booking_id} for space '{booking.get('spaceName', 'Unknown Space')}'.")
        
        # Shift the start time to exactly 2 minutes from right now
        new_start = datetime.now() + timedelta(minutes=2)
        # Shift the end time to 1 hour after the new start
        new_end = new_start + timedelta(minutes=60)
        
        print(f"-> Shifting startTime to: {new_start.isoformat()}")
        print(f"-> Shifting endTime to:   {new_end.isoformat()}")
        print("-> Resetting checkedIn and reminderDismissed flags to False...")

        # Update the database item
        table.update_item(
            Key={'bookingId': booking_id},
            UpdateExpression="SET startTime = :s, endTime = :e, reminderDismissed = :false, checkedIn = :false",
            ExpressionAttributeValues={
                ':s': new_start.isoformat(),
                ':e': new_end.isoformat(),
                ':false': False
            }
        )
        
        print("\nSuccess! Your booking is now exactly 5 minutes away.")
        print("You can verify this in the frontend by checking the red notification counter and the 'My Bookings' page for the blue banner!")
        
    except Exception as e:
        print(f"Error mocking booking: {str(e)}")
        sys.exit(1)

if __name__ == "__main__":
    mock_imminent_booking()
