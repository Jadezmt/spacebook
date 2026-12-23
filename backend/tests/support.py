"""Calls the Lambda handlers the way API Gateway does, and reads the tables for assertions."""
import json

from common import aws, clock, config, db, slots

DAY = "2026-04-20"


def at(hhmm: str, day: str = DAY) -> str:
    """An appointment time: the venue's wall clock."""
    return f"{day}T{hhmm}:00"


def instant(hhmm: str, day: str = DAY) -> str:
    """The instant at which the venue's clock shows that time, as instants are stored (UTC)."""
    return clock.iso(slots.parse(at(hhmm, day)))


ADMINS = {"admin"}          # user ids that act with the admin role in these tests


def _call(handler, body=None, path=None, query=None, headers=None, user=None, role=None):
    """Invoke a function the way API Gateway does once the authorizer has accepted `user`'s token."""
    event = {
        "body": json.dumps(body) if body is not None else None,
        "pathParameters": path,
        "queryStringParameters": query,
        "headers": headers or {},
    }
    if user:
        role = role or ("admin" if user in ADMINS else "user")
        event["requestContext"] = {"authorizer": {"userId": user, "role": role}}
    reply = handler(event, None)
    return reply["statusCode"], json.loads(reply["body"])


class Api:
    def __init__(self, stack, time=None):
        self.stack = stack
        self.time = time
        self.add_space("room-a", "Study Room A")

    def add_space(self, space_id: str, name: str, kind: str = "Study Room", owner: str = "admin") -> None:
        aws.ddb().put_item(
            TableName=config.spaces_table(),
            Item={"spaceId": space_id, "name": name, "type": kind, "createdBy": owner},
        )

    def owner_of(self, booking_id) -> str:
        return self.booking(booking_id)["userId"]

    def book(self, user, start, end, space="room-a", key=None, day=DAY):
        from booking import create_booking
        headers = {"Idempotency-Key": key} if key else {}
        body = {"userId": "someone-else", "spaceId": space, "startTime": at(start, day), "endTime": at(end, day),
                "spaceName": "ignored", "notes": ""}
        return _call(create_booking.handler, body, headers=headers, user=user)

    def booked(self, user, start, end, space="room-a", day=DAY) -> dict:
        status, body = self.book(user, start, end, space, day=day)
        assert status == 201, body
        return body

    # The three calls below act as the booking's owner unless `user` says who is calling.

    def cancel(self, booking_id, user=None):
        from booking import cancel_booking
        return _call(cancel_booking.handler, path={"bookingId": booking_id}, user=user or self.owner_of(booking_id))

    def check_in(self, booking_id, user=None, code=None):
        from booking import check_in
        body = {"code": code} if code is not None else None
        return _call(check_in.handler, body, path={"bookingId": booking_id}, user=user or self.owner_of(booking_id))

    def confirm(self, booking_id, user=None):
        from booking import confirm_offer
        return _call(confirm_offer.handler, path={"bookingId": booking_id}, user=user or self.owner_of(booking_id))

    def require_presence(self, space="room-a", user="admin", required=True, rotate=False):
        from space import presence
        return _call(presence.handler, {"required": required, "rotate": rotate}, path={"spaceId": space}, user=user)

    def display_code(self, space="room-a", steps=0) -> str:
        """What the space's display shows now (or `steps` periods from now)."""
        from common import presence, spaces
        found = spaces.require(space)
        key = presence.space_key(space, presence.settings(found)["keyVersion"])
        return presence.code_for(key, presence.current_step() + steps)

    def limits(self, user, day=DAY) -> dict:
        from booking import my_limits
        status, body = _call(my_limits.handler, query={"date": day}, user=user)
        assert status == 200, body
        return body

    def availability(self, space="room-a", date=DAY) -> dict:
        from booking import availability
        status, body = _call(availability.handler, path={"spaceId": space}, query={"date": date})
        assert status == 200, body
        return body

    def join(self, user, start, end, space="room-a", day=DAY):
        from waitlist import join
        if self.time:
            self.time.advance(milliseconds=1)  # the queue is ordered by arrival time; keep arrivals distinct
        body = {"spaceId": space, "startTime": at(start, day), "endTime": at(end, day)}
        return _call(join.handler, body, user=user)

    def waiting(self, user) -> list:
        from waitlist import list_entries
        status, body = _call(list_entries.handler, user=user)
        assert status == 200, body
        return body["entries"]

    def leave(self, user, waitlist_id):
        from waitlist import leave
        return _call(leave.handler, path={"waitlistId": waitlist_id}, user=user)

    # ── reading the tables ──

    def booking(self, booking_id) -> dict:
        return aws.ddb().get_item(
            TableName=config.bookings_table(), Key={"bookingId": booking_id}, ConsistentRead=True
        ).get("Item")

    def bookings_of(self, user) -> list:
        return db.query_all(
            TableName=config.bookings_table(), IndexName="UserIndex",
            KeyConditionExpression="userId = :u", ExpressionAttributeValues={":u": user},
        )

    def all_bookings(self) -> list:
        return _scan(config.bookings_table())

    def all_slots(self) -> list:
        return _scan(config.slots_table())

    def all_waitlist(self) -> list:
        return _scan(config.waitlist_table())

    def all_limits(self) -> list:
        return _scan(config.limits_table())

    def metric(self, metric_type, metric_key) -> dict:
        return aws.ddb().get_item(
            TableName=config.analytics_table(),
            Key={"metricType": metric_type, "metricKey": metric_key}, ConsistentRead=True,
        ).get("Item") or {}

    def summary(self) -> dict:
        return {k: int(v) for k, v in self.metric("SUMMARY", "ALL").items() if k.startswith("total")}


def _scan(table: str) -> list:
    items, kwargs = [], {"TableName": table, "ConsistentRead": True}
    while True:
        page = aws.ddb().scan(**kwargs)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
