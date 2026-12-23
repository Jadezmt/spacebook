"""
How a cancelled transaction is interpreted.

DynamoDB Local never reports a conflict between transactions, so these cases use a scripted
client. The mixed reasons below were recorded from the real service: ten simultaneous copies of
one booking request produced (TransactionConflict, ConditionalCheckFailed) and its mirror image.
"""
import pytest
from botocore.exceptions import ClientError

from common import aws, db


class Scripted:
    """A DynamoDB client whose transactions end the way the script says, one entry per attempt."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.attempts = 0

    def transact_write_items(self, TransactItems):
        self.attempts += 1
        outcome = self.outcomes.pop(0)
        if outcome == "ok":
            return {}
        raise ClientError({
            "Error": {"Code": "TransactionCanceledException", "Message": "cancelled"},
            "CancellationReasons": [{"Code": code} for code in outcome],
        }, "TransactWriteItems")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(db.time, "sleep", lambda seconds: None)

    def use(*outcomes):
        scripted = Scripted(*outcomes)
        aws.override("ddb", scripted)
        return scripted

    yield use
    aws.reset()


def test_a_failed_condition_is_reported_per_item(client):
    client(("None", "ConditionalCheckFailed"))
    with pytest.raises(db.TransactionFailed) as failure:
        db.transact([{}, {}])
    assert not failure.value.failed(0) and failure.value.failed(1)


def test_a_conflict_with_another_transaction_is_retried(client):
    scripted = client(("TransactionConflict", "None"), ("None", "TransactionConflict"), "ok")
    db.transact([{}, {}])
    assert scripted.attempts == 3


@pytest.mark.parametrize("mixed", [
    ("TransactionConflict", "ConditionalCheckFailed"),
    ("ConditionalCheckFailed", "TransactionConflict"),
])
def test_a_condition_that_failed_alongside_a_conflict_is_not_trusted(client, mixed):
    """
    Taking this at face value turned a retried request into "slot taken": the booking item
    reported the conflict, the slot item reported a failed condition, and the failed condition
    was caused by the request's own twin.
    """
    scripted = client(mixed, ("ConditionalCheckFailed", "ConditionalCheckFailed"))
    with pytest.raises(db.TransactionFailed) as failure:
        db.transact([{}, {}])
    assert scripted.attempts == 2
    assert failure.value.failed(0), "the clear answer names the booking item, so the caller replays it"


def test_giving_up_is_reported_as_busy_not_as_a_failed_condition(client):
    scripted = client(*[("TransactionConflict", "ConditionalCheckFailed")] * 4)
    with pytest.raises(db.TransactionBusy):
        db.transact([{}, {}], attempts=4)
    assert scripted.attempts == 4


def test_other_errors_are_not_swallowed(client):
    client(("ValidationError", "None"))
    with pytest.raises(ClientError):
        db.transact([{}, {}])
