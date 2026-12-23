"""Checking in where the space asks for proof of presence: the code on the room's display."""
from concurrent.futures import ThreadPoolExecutor

from common import config, presence
from tests.support import DAY


def booking_about_to_start(api, time, user="alice", space="room-a"):
    booking = api.booked(user, "09:00", "10:00", space=space)
    time.set(f"{DAY}T09:00:00")
    return booking["bookingId"]


def test_the_codes_are_the_standard_time_based_ones():
    """RFC 6238, appendix B, SHA-256 rows (the last six of the eight digits listed there)."""
    key = b"12345678901234567890123456789012"
    assert presence.code_for(key, 59 // 30) == "119246"
    assert presence.code_for(key, 1111111109 // 30) == "084774"
    assert presence.code_for(key, 1234567890 // 30) == "819424"
    assert presence.code_for(key, 20000000000 // 30) == "737706"


def test_a_space_without_the_setting_checks_in_as_before(quiet, time):
    booking_id = booking_about_to_start(quiet, time)
    status, body = quiet.check_in(booking_id)
    assert (status, body["booking"]["status"], body["booking"]["checkInMethod"]) == (200, "checked_in", "self")


def test_check_in_needs_the_code_on_the_display(quiet, time):
    api = quiet
    status, setting = api.require_presence()
    assert status == 200 and setting["required"] and setting["displayKey"]
    booking_id = booking_about_to_start(api, time)

    status, body = api.check_in(booking_id)
    assert (status, body["code"]) == (400, "CODE_REQUIRED")
    assert "checkinAttempts" not in api.booking(booking_id), "asking without a code uses no attempt"

    wrong = "000000" if api.display_code() != "000000" else "111111"
    status, body = api.check_in(booking_id, code=wrong)
    assert (status, body["code"], body["attemptsLeft"]) == (403, "WRONG_CODE", config.MAX_CHECKIN_ATTEMPTS - 1)
    assert api.booking(booking_id)["status"] == "confirmed"

    status, body = api.check_in(booking_id, code=api.display_code())
    assert (status, body["booking"]["status"], body["booking"]["checkInMethod"]) == (200, "checked_in", "code")


def test_the_display_key_is_what_the_server_checks_against(quiet, time):
    """The display computes its codes from `displayKey` alone; they must be the ones accepted."""
    import base64
    api = quiet
    key = api.require_presence()[1]["displayKey"]
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    booking_id = booking_about_to_start(api, time)
    shown = presence.code_for(raw, int(time.now().timestamp()) // config.CHECKIN_CODE_SECONDS)
    assert api.check_in(booking_id, code=f" {shown[:3]} {shown[3:]} ")[0] == 200, "spaces typed between the digits are fine"


def test_a_code_is_good_for_about_a_minute(quiet, time):
    api = quiet
    api.require_presence()
    api.add_space("room-b", "Room B")
    api.require_presence("room-b")
    first = booking_about_to_start(api, time)
    second = api.booked("bob", "09:00", "10:00", space="room-b")["bookingId"]

    assert api.check_in(first, code=api.display_code(steps=-2))[0] == 403, "a minute old: no longer accepted"
    assert api.check_in(first, code=api.display_code(space="room-b"))[0] == 403, "another room's code"
    assert api.check_in(first, code=api.display_code(steps=-1))[0] == 200, "the previous code still is"
    assert api.check_in(second, code=api.display_code(space="room-b", steps=1))[0] == 200, "a display running fast"


def test_guessing_the_code_is_cut_off_after_five_attempts_even_all_at_once(quiet, time):
    api = quiet
    api.require_presence()
    booking_id = booking_about_to_start(api, time)
    valid = {api.display_code(steps=step) for step in (-1, 0, 1)}
    guesses = [f"{n:06d}" for n in range(200) if f"{n:06d}" not in valid][:60]

    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(lambda code: api.check_in(booking_id, user="alice", code=code), guesses))
    codes = sorted(body["code"] for _, body in answers)
    assert codes == ["TOO_MANY_ATTEMPTS"] * (60 - config.MAX_CHECKIN_ATTEMPTS) + ["WRONG_CODE"] * config.MAX_CHECKIN_ATTEMPTS

    status, body = api.check_in(booking_id, code=api.display_code())
    assert (status, body["code"]) == (429, "TOO_MANY_ATTEMPTS"), "the right code no longer helps"
    assert api.booking(booking_id)["status"] == "confirmed"
    # ... but a staff member can still let the person in.
    status, body = api.check_in(booking_id, user="admin")
    assert (status, body["booking"]["checkInMethod"]) == (200, "staff")


def test_a_booking_nobody_proved_presence_for_is_released(api, stack, time):
    api.require_presence()
    booking_id = booking_about_to_start(api, time)
    assert api.check_in(booking_id)[0] == 400
    time.set(f"{DAY}T09:06:00")
    stack.settle()
    assert api.booking(booking_id)["status"] == "released"
    assert api.check_in(booking_id, code=api.display_code())[0] == 409


def test_replacing_the_key_stops_the_old_display(quiet, time):
    api = quiet
    first = api.require_presence()[1]
    again = api.require_presence()[1]
    assert (again["keyVersion"], again["displayKey"]) == (first["keyVersion"], first["displayKey"]), "asking again changes nothing"
    booking_id = booking_about_to_start(api, time)
    old_code = api.display_code()

    rotated = api.require_presence(rotate=True)[1]
    assert rotated["keyVersion"] == first["keyVersion"] + 1 and rotated["displayKey"] != first["displayKey"]
    assert api.check_in(booking_id, code=old_code)[0] == 403
    assert api.check_in(booking_id, code=api.display_code())[0] == 200


def test_turning_the_setting_off_goes_back_to_plain_check_in(quiet, time):
    api = quiet
    api.require_presence()
    status, setting = api.require_presence(required=False)
    assert status == 200 and "displayKey" not in setting
    assert api.check_in(booking_about_to_start(api, time))[0] == 200


def test_only_whoever_manages_the_space_may_change_the_setting(quiet):
    api = quiet
    api.add_space("nook", "Nook", owner="carol")
    assert api.require_presence("nook", user="mallory")[0] == 403
    assert api.require_presence("nook", user="carol")[0] == 200
    assert api.require_presence("nook", user="admin", required=False)[0] == 200
    assert api.require_presence("no-such-space", user="admin")[0] == 404
