"""GET /limits?date=YYYY-MM-DD — what the caller holds, next to what one person may hold."""
import re

from common import auth, clock, limits, slots
from common.errors import ApiError
from common.http import api, query_parameter, respond


@api
def handler(event, context):
    who = auth.principal(event)
    date = query_parameter(event, "date") or slots.local_date(clock.now())
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ApiError("date must be YYYY-MM-DD")
    return respond(200, dict(limits.usage(who.user_id, date), limited=not who.is_admin))
