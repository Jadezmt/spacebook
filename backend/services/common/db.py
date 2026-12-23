"""Transactions with retry, and paging helpers."""
import random
import time

from botocore.exceptions import ClientError

from common import aws

CONDITION_FAILED = "ConditionalCheckFailed"
CONFLICT = "TransactionConflict"
RETRYABLE_CODES = {
    "TransactionInProgressException",
    "ProvisionedThroughputExceededException",
    "ThrottlingException",
    "RequestLimitExceeded",
    "InternalServerError",
}


# Running totals, for the experiments: how often transactions were tried, lost a condition,
# or collided with another writer and were retried.
stats = {"attempts": 0, "condition_failed": 0, "conflicts": 0}


class TransactionFailed(Exception):
    """A condition in the transaction did not hold. `reasons[i]` is the code for item i, or None."""

    def __init__(self, reasons):
        super().__init__(f"transaction cancelled: {reasons}")
        self.reasons = reasons

    def failed(self, index: int) -> bool:
        return self.reasons[index] == CONDITION_FAILED

    def any_failed(self, indexes) -> bool:
        return any(self.failed(i) for i in indexes)


class TransactionBusy(Exception):
    """Other writers kept touching the same items; nothing was written."""


def transact(items, attempts: int = 8) -> None:
    """
    All-or-nothing write.

    Raises TransactionFailed when a condition fails. A conflict with a concurrent writer is not a
    failed condition (nothing was decided), so it is retried with jittered backoff, and
    TransactionBusy is raised if it never gets a clear answer.
    """
    delay = 0.01
    for attempt in range(attempts):
        stats["attempts"] += 1
        try:
            aws.ddb().transact_write_items(TransactItems=items)
            return
        except ClientError as error:
            code = error.response["Error"]["Code"]
            if code == "TransactionCanceledException":
                reasons = [r.get("Code") for r in error.response.get("CancellationReasons", [])]
                reasons = [None if r in (None, "None") else r for r in reasons]
                undecided = any(r in (CONFLICT, "ThrottlingError", "ProvisionedThroughputExceeded") for r in reasons)
                # DynamoDB reports a reason per item, and they can be mixed: one item collided
                # with a concurrent transaction while another failed its condition *because of*
                # that same transaction. Only a cancellation without any collision tells us
                # which conditions really do not hold; anything else is retried.
                if CONDITION_FAILED in reasons and not undecided:
                    stats["condition_failed"] += 1
                    raise TransactionFailed(reasons) from None
                if not undecided:
                    raise
            elif code not in RETRYABLE_CODES:
                raise
        stats["conflicts"] += 1
        if attempt < attempts - 1:
            time.sleep(random.uniform(0, delay))
            delay = min(delay * 2, 0.5)
    raise TransactionBusy(f"gave up after {attempts} attempts")


def query_all(**kwargs) -> list:
    items = []
    while True:
        page = aws.ddb().query(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
