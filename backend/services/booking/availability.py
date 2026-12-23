"""GET /spaces/{spaceId}/availability?date=YYYY-MM-DD — the slots of a day that can not be booked."""
import re

from common import waitlist
from common.errors import ApiError
from common.http import api, path_parameter, query_parameter, respond


@api
def handler(event, context):
    space_id = path_parameter(event, "spaceId")
    date = query_parameter(event, "date")
    if not space_id or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ApiError("spaceId and date (YYYY-MM-DD) are required")
    return respond(200, waitlist.availability(space_id, date))
