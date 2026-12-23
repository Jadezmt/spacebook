"""
Outgoing mail.

A message is handed to Amazon SES and sent from the address the stack was deployed with
(`-c mailFrom=...`, which arrives here as MAIL_FROM). No address is written down in the code. A
deployment without one sends nothing, and says so in the log.

The text of a message is never logged: it carries a link, and whoever reads the link can reset a
password or confirm an address. The log gets the subject, the recipient with its name part cut
short, and the reason.

`send` reports whether the message was handed over instead of raising when it was not. A caller
that must not let the outcome show (the password-reset request) ignores the result; one whose
user is waiting for the mail (send the confirmation again) reports it.
"""
from botocore.exceptions import BotoCoreError, ClientError

from common import aws, config


def _short(address: str) -> str:
    name, _, domain = address.partition("@")
    return f"{name[:1]}***@{domain}"


def send(to: str, subject: str, text: str) -> bool:
    """Hand one plain-text message to the mail service. True if it was accepted."""
    sender = config.mail_from()
    if not sender:
        print(f"mail: not sent to {_short(to)} ({subject}): no sender address is configured")
        return False
    try:
        aws.ses().send_email(
            Source=sender,
            Destination={"ToAddresses": [to]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": text, "Charset": "UTF-8"}},
            },
        )
    except ClientError as error:
        print(f"mail: not sent to {_short(to)} ({subject}): {error.response['Error']['Code']}")
        return False
    except BotoCoreError as error:
        print(f"mail: not sent to {_short(to)} ({subject}): {type(error).__name__}")
        return False
    return True
