"""Settings shared by every function. Table names come from the stack; the rest are product rules."""
import os

# The zone whose wall clock appointment times are written in (see common/clock.py).
VENUE_TIMEZONE = os.environ.get("VENUE_TIMEZONE", "America/Los_Angeles")

SLOT_MINUTES = 30            # the grid every booking is cut into
MAX_SLOTS_PER_BOOKING = 8    # four hours
CHECKIN_EARLY_MINUTES = 10   # check-in opens this long before the start
# ... and a booking nobody checked into is released this long after it
CHECKIN_GRACE_MINUTES = int(os.environ.get("CHECKIN_GRACE_MINUTES", "5"))
OFFER_MINUTES = int(os.environ.get("OFFER_MINUTES", "10"))   # how long a waitlist offer is held
MIN_USABLE_MINUTES = 10      # do not offer a slot with less than this left
PENDING_LEASE_SECONDS = 30   # how long a freed slot is reserved for the waitlist before anyone may take it
# Refuse a booking for a slot that is visibly taken with one read, before trying the transaction.
PRECHECK_SLOTS = True
PROCESSED_MARKER_DAYS = 30   # how long the analytics pipeline remembers an event it has counted

# What one person may hold, so nobody can keep rooms from everyone else. Admins are exempt.
MAX_SLOTS_PER_DAY = int(os.environ.get("MAX_SLOTS_PER_DAY", "8"))          # four hours of any day
MAX_ACTIVE_BOOKINGS = int(os.environ.get("MAX_ACTIVE_BOOKINGS", "3"))      # not yet finished, over all days
MAX_WAITLIST_PER_DAY = int(os.environ.get("MAX_WAITLIST_PER_DAY", "3"))    # open waitlist entries for one day
BOOKING_HORIZON_DAYS = int(os.environ.get("BOOKING_HORIZON_DAYS", "14"))   # how far ahead a booking may start

# Check-in codes shown on the room's display: a new one every period, the neighbours accepted
# so that a display whose clock is a little off still works.
CHECKIN_CODE_SECONDS = 30
CHECKIN_CODE_DRIFT_STEPS = 1
MAX_CHECKIN_ATTEMPTS = 5     # wrong codes per booking before check-in is refused for good

TOKEN_HOURS = 8              # how long a sign-in lasts
MAX_LOGIN_ATTEMPTS = 5       # wrong passwords per account ...
LOGIN_WINDOW_MINUTES = 15    # ... within this long
MIN_PASSWORD_LENGTH = 8

# Links sent by mail (see common/users.py). Each works once.
RESET_TOKEN_MINUTES = 30     # a password-reset link
VERIFY_TOKEN_HOURS = 24      # a link that confirms an email address
MAX_RESET_MAILS = 3          # reset mails per account ...
MAX_VERIFY_MAILS = 3         # ... and confirmation mails per account ...
MAIL_WINDOW_MINUTES = 60     # ... within this long
# A reset request is answered no sooner than this after it arrived, whatever it had to do, so
# that the time it takes does not tell whether the address has an account.
RESET_REQUEST_FLOOR_SECONDS = float(os.environ.get("RESET_REQUEST_FLOOR_SECONDS", "1.0"))

# Where the web app is served when the deployment does not say: the frontend's dev server.
DEFAULT_WEB_ORIGIN = "http://localhost:5173"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def web_origins() -> list:
    """
    The origins whose pages may call the API (`-c webOrigin=...` at deployment, comma-separated).
    The first one is the address of the web app that links in mails point to.
    """
    listed = [origin.strip().rstrip("/") for origin in _env("WEB_ORIGINS", "").split(",")]
    return [origin for origin in listed if origin] or [DEFAULT_WEB_ORIGIN]


def mail_from() -> str:
    """The address mail is sent from (`-c mailFrom=...`), or "" when the deployment sends none."""
    return _env("MAIL_FROM", "").strip()


def require_verified_email() -> bool:
    """
    Whether an account must have confirmed its email address before it may book. On by default
    where mail can be sent, off where it can not: without a sender nobody could ever confirm.
    """
    setting = _env("REQUIRE_VERIFIED_EMAIL", "").strip().lower()
    if setting in ("true", "false"):
        return setting == "true"
    return bool(mail_from())


def bookings_table() -> str:
    return _env("BOOKINGS_TABLE", "SpaceBook-Bookings")


def slots_table() -> str:
    return _env("SLOTS_TABLE", "SpaceBook-Slots")


def waitlist_table() -> str:
    return _env("WAITLIST_TABLE", "SpaceBook-Waitlist")


def spaces_table() -> str:
    return _env("SPACES_TABLE", "SpaceBook-Spaces")


def analytics_table() -> str:
    return _env("ANALYTICS_TABLE_NAME", "SpaceBook-Analytics")


def users_table() -> str:
    return _env("USERS_TABLE", "SpaceBook-Users")


def limits_table() -> str:
    return _env("LIMITS_TABLE", "SpaceBook-UserLimits")


def enforce_checkin_window() -> bool:
    return _env("ENFORCE_CHECKIN_WINDOW", "true").lower() == "true"
