"""
Outgoing mail.

A message is handed to Amazon SES and sent from the address the stack was deployed with
(`-c mailFrom=...`, which arrives here as MAIL_FROM). No address is written down in the code. A
deployment without one sends nothing, and says so in the log.

Neither the text of a message nor its recipient is logged: the text carries a link, and whoever
reads the link can reset a password or confirm an address. The log gets the subject and the
reason a message was not sent.

`send` reports whether the message was handed over instead of raising when it was not. A caller
that must not let the outcome show (the password-reset request) ignores the result; one whose
user is waiting for the mail (send the confirmation again) reports it.
"""
from botocore.exceptions import BotoCoreError, ClientError

from common import aws, config, log


def send(to: str, subject: str, text: str) -> bool:
    """Hand one plain-text message to the mail service. True if it was accepted."""
    sender = config.mail_from()
    if not sender:
        log.info("mail_not_sent", subject=subject, reason="no sender address is configured")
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
        log.warning("mail_not_sent", subject=subject, reason=error.response["Error"]["Code"])
        return False
    except BotoCoreError as error:
        log.warning("mail_not_sent", subject=subject, reason=type(error).__name__)
        return False
    return True
