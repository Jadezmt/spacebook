import os
os.environ["TABLE_NAME"] = "SpaceBook-Bookings"
from backend.services.auto_release.auto_release import handler
print(handler({}, {}))
