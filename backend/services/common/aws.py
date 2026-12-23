"""
AWS clients, created once per container.

The DynamoDB client is the resource-level one, so items go in and out as plain Python values.
`override` lets the local runtime and the tests plug in stand-ins for the scheduler, SNS and SES.
"""
import os

import boto3
from botocore.config import Config

_clients = {}


def _get(name, factory):
    if name not in _clients:
        _clients[name] = factory()
    return _clients[name]


def ddb():
    config = Config(max_pool_connections=64, retries={"max_attempts": 5, "mode": "standard"})
    return _get("ddb", lambda: boto3.resource("dynamodb", config=config).meta.client)


def scheduler():
    return _get("scheduler", lambda: boto3.client("scheduler"))


def sns():
    return _get("sns", lambda: boto3.client("sns"))


def secrets():
    return _get("secrets", lambda: boto3.client("secretsmanager"))


def ses():
    return _get("ses", lambda: boto3.client("ses"))


def override(name: str, client) -> None:
    _clients[name] = client


def reset() -> None:
    _clients.clear()


def on_lambda() -> bool:
    return bool(os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


# Building a client means loading and parsing the service's description, which is slow on a
# small function: it used to happen inside the first request a new container served. Done here
# it happens while the container starts, before any request is waiting on it. EAGER_CLIENTS=0
# restores the old behaviour for comparison.
if on_lambda() and os.environ.get("EAGER_CLIENTS", "1") != "0":
    ddb()
