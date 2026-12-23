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


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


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
