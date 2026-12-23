"""
One timer per booking deadline, instead of scanning the table on a cron.

Each deadline is a one-time EventBridge Scheduler schedule that invokes the deadline function
with {"kind", "bookingId"} and deletes itself afterwards. The name is derived from the booking,
so creating the same timer twice is a no-op.
"""
import json
import os

from botocore.exceptions import ClientError

from common import aws, clock

NO_SHOW = "noshow"
COMPLETE = "complete"
OFFER = "offer"


def _group() -> str:
    return os.environ.get("SCHEDULE_GROUP", "spacebook")


def name_of(kind: str, booking_id: str) -> str:
    return f"{kind}-{booking_id}"


def at(kind: str, booking_id: str, when) -> bool:
    """
    Arrange for the deadline function to run at `when`. Returns False if `when` is not in the
    future, in which case the caller should run the deadline itself.
    """
    if when <= clock.now():
        return False
    try:
        aws.scheduler().create_schedule(
            Name=name_of(kind, booking_id),
            GroupName=_group(),
            ScheduleExpression=f"at({when.strftime('%Y-%m-%dT%H:%M:%S')})",
            ScheduleExpressionTimezone=os.environ.get("TZ", "UTC"),
            FlexibleTimeWindow={"Mode": "OFF"},
            ActionAfterCompletion="DELETE",
            Target={
                "Arn": os.environ.get("DEADLINE_FUNCTION_ARN", ""),
                "RoleArn": os.environ.get("SCHEDULER_ROLE_ARN", ""),
                "Input": json.dumps({"kind": kind, "bookingId": booking_id}),
                "RetryPolicy": {"MaximumRetryAttempts": 10, "MaximumEventAgeInSeconds": 3600},
            },
        )
    except ClientError as error:
        code = error.response["Error"]["Code"]
        if code == "ConflictException":      # already armed by an earlier delivery of the same change
            return True
        if code == "ValidationException" and when <= clock.now():
            return False                     # the moment passed while we were asking
        raise
    return True


def cancel(kind: str, booking_id: str) -> None:
    """Remove a timer that is no longer needed. It would do nothing if it fired, so this is only tidying."""
    try:
        aws.scheduler().delete_schedule(Name=name_of(kind, booking_id), GroupName=_group())
    except ClientError as error:
        if error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
