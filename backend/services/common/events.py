"""
Business events, derived from what actually changed in the Bookings table.

The API functions used to publish an event after writing, and swallowed the error if publishing
failed, so a count could silently go missing. Now the events are read off the table's change
stream: a change that was committed always produces its event, and one that was not, never does.
"""
from boto3.dynamodb.types import TypeDeserializer

_deserializer = TypeDeserializer()

# (status before, status after) -> events. None means the booking did not exist before.
TRANSITIONS = {
    (None, "confirmed"): ["booking_created"],
    (None, "offered"): ["waitlist_offer_created"],
    ("offered", "confirmed"): ["waitlist_offer_accepted", "booking_created"],
    ("offered", "cancelled"): ["waitlist_offer_declined"],
    ("offered", "offer_expired"): ["waitlist_offer_expired"],
    ("confirmed", "cancelled"): ["booking_cancelled"],
    ("confirmed", "checked_in"): ["booking_checked_in"],
    ("confirmed", "released"): ["booking_released"],
    ("checked_in", "completed"): ["booking_completed"],
}


def image(raw):
    """A stream record's item image as a plain dict (None if absent)."""
    if not raw:
        return None
    return {name: _deserializer.deserialize(value) for name, value in raw.items()}


def from_change(old, new) -> list:
    if not new:
        return []
    before = old.get("status") if old else None
    after = new.get("status")
    if before == after:
        return []
    return TRANSITIONS.get((before, after), [])


def message(event_type: str, booking: dict, timestamp: str) -> dict:
    """
    The payload consumers receive. `eventId` is the same however many times the change is
    delivered, because a booking enters each status at most once; consumers de-duplicate on it.
    """
    return {
        "eventId": f"{booking['bookingId']}#{event_type}",
        "eventType": event_type,
        "bookingId": booking["bookingId"],
        "spaceId": booking.get("spaceId", ""),
        "spaceName": booking.get("spaceName", ""),
        "spaceType": booking.get("spaceType", ""),
        "startTime": booking.get("startTime", ""),
        "endTime": booking.get("endTime", ""),
        "userId": booking.get("userId", ""),
        "timestamp": timestamp,
    }
