"""
What a container does while it starts (common/aws.py, common/keys.py): the keys a function needs
are read then, so its first request does not wait for them, and a failure to read them is left
for the request that needs the key.
"""
import pytest

from common import aws, keys

KEY = "k" * 43


class Secrets:
    def __init__(self, fail=False):
        self.calls, self.fail = 0, fail

    def get_secret_value(self, SecretId):
        self.calls += 1
        if self.fail:
            raise RuntimeError("no permission")
        return {"SecretString": KEY}


@pytest.fixture
def on_aws(monkeypatch):
    """A function that gets its signing key from Secrets Manager, as on AWS."""
    monkeypatch.delenv(keys.AUTH, raising=False)
    monkeypatch.delenv(keys.CHECKIN, raising=False)
    monkeypatch.setenv(f"{keys.AUTH}_ARN", "arn:aws:secretsmanager:us-west-2:123456789012:secret:token-key")
    keys.reset()
    yield
    keys.reset()
    aws.reset()


def test_the_key_is_read_once_at_start_and_not_again_by_requests(on_aws):
    secrets = Secrets()
    aws.override("secrets", secrets)
    keys.preload()
    assert secrets.calls == 1, "only the key this function is configured with"
    assert keys.get(keys.AUTH) == KEY.encode()
    assert keys.get(keys.AUTH) == KEY.encode()
    assert secrets.calls == 1


def test_a_failure_at_start_is_reported_by_the_request_that_needs_the_key(on_aws):
    aws.override("secrets", Secrets(fail=True))
    keys.preload()                                   # must not stop the container from starting
    with pytest.raises(RuntimeError, match="no permission"):
        keys.get(keys.AUTH)
    aws.override("secrets", Secrets())
    assert keys.get(keys.AUTH) == KEY.encode(), "and a later request can succeed"


def test_a_function_without_keys_reads_nothing(on_aws, monkeypatch):
    monkeypatch.delenv(f"{keys.AUTH}_ARN")
    secrets = Secrets()
    aws.override("secrets", secrets)
    keys.preload()
    assert secrets.calls == 0
