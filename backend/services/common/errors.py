"""Errors the API reports to the caller. Each carries the HTTP status and a stable code."""


class ApiError(Exception):
    status = 400
    code = "INVALID_REQUEST"

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.message = message
        self.details = details


class NotFound(ApiError):
    status = 404
    code = "NOT_FOUND"


class SlotTaken(ApiError):
    status = 409
    code = "SLOT_TAKEN"


class WrongState(ApiError):
    """The booking is not in a state that allows this action (often: someone else acted first)."""
    status = 409
    code = "WRONG_STATE"


class Conflict(ApiError):
    status = 409
    code = "CONFLICT"


class Expired(ApiError):
    status = 410
    code = "EXPIRED"


class Busy(ApiError):
    """Too many writers on the same items; nothing was written and the request can be retried."""
    status = 503
    code = "BUSY"


class Unauthenticated(ApiError):
    status = 401
    code = "UNAUTHENTICATED"


class Forbidden(ApiError):
    status = 403
    code = "FORBIDDEN"


class LimitReached(ApiError):
    """The request is valid, but this user already holds as much as one person may."""
    status = 409
    code = "LIMIT_REACHED"


class TooManyAttempts(ApiError):
    status = 429
    code = "TOO_MANY_ATTEMPTS"


class CodeRequired(ApiError):
    """Checking in to this space needs the code on its display."""
    code = "CODE_REQUIRED"


class WrongCode(ApiError):
    status = 403
    code = "WRONG_CODE"


class EmailNotVerified(ApiError):
    """The deployment lets only accounts with a confirmed email address do this."""
    status = 403
    code = "EMAIL_NOT_VERIFIED"


class InvalidLink(ApiError):
    """A link from a mail that is wrong, used or out of date. The answer does not say which."""
    code = "INVALID_LINK"


class MailUnavailable(ApiError):
    """The mail the caller asked for could not be handed to the mail service."""
    status = 503
    code = "MAIL_UNAVAILABLE"
