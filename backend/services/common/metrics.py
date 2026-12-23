"""
The few numbers CloudWatch can not work out by itself.

Lambda, API Gateway, SQS and DynamoDB already count invocations, errors, latency and queue depth.
What they can not see is what the system decided: that a request was refused because the slot was
taken, that a booking was released as a no-show, that the reconciler had to step in. Each name
below is one such number, written as part of a log line (see log.py); the alarms and the
dashboard in lib/spacebook-stack.ts read them by these names.

Every metric costs money per name and per combination of dimension values, so the list is short
and the only dimension is the refusal code, which has three values. Nothing here is ever split by
user, space or booking; that is what the log lines are for.

The counts are written by functions that can run twice for the same change (a stream batch that
is retried), so they are a signal for operators, not the books. The exact counts are the ones
the analytics function keeps.
"""

NAMESPACE = "SpaceBook"

# Written by the Bookings stream consumer, once per committed status change.
BOOKINGS_CREATED = "BookingsCreated"
NO_SHOW_RELEASES = "NoShowReleases"
OFFERS_MADE = "OffersMade"
OFFERS_EXPIRED = "OffersExpired"
OF_EVENT = {
    "booking_created": BOOKINGS_CREATED,
    "booking_released": NO_SHOW_RELEASES,
    "waitlist_offer_created": OFFERS_MADE,
    "waitlist_offer_expired": OFFERS_EXPIRED,
}

# Written on the request line, with the refusal's code as the dimension `code`. SLOT_TAKEN and
# LIMIT_REACHED say how often people do not get what they asked for; BUSY is the one refusal
# that is the system's fault (a transaction ran out of retries).
REQUESTS_REFUSED = "RequestsRefused"
REFUSALS_COUNTED = {"SLOT_TAKEN", "LIMIT_REACHED", "BUSY"}

# Written by every run of the reconciler, zeros included: the deadlines it found overdue, and
# the ones it applied itself. Both are normally zero, and no value at all means it is not running.
RECONCILER_OVERDUE = "ReconcilerOverdue"
RECONCILER_APPLIED = "ReconcilerApplied"

# The two consumers that report failures per record catch the exception to do so, which leaves
# Lambda's own Errors metric at zero while records are failing.
STREAM_RECORDS_FAILED = "StreamRecordsFailed"
ANALYTICS_EVENTS_FAILED = "AnalyticsEventsFailed"

# The authorizer refuses a token by raising, which is how API Gateway is told to answer 401 and
# which Lambda counts as an error. This counts only the failures that are not a refusal.
AUTHORIZER_FAILURES = "AuthorizerFailures"

NAMES = {
    BOOKINGS_CREATED, NO_SHOW_RELEASES, OFFERS_MADE, OFFERS_EXPIRED, REQUESTS_REFUSED,
    RECONCILER_OVERDUE, RECONCILER_APPLIED, STREAM_RECORDS_FAILED, ANALYTICS_EVENTS_FAILED,
    AUTHORIZER_FAILURES,
}
