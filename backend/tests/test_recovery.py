"""A forgotten password, a confirmed email address, and what an unconfirmed account may do."""
import hashlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from urllib.parse import unquote

from common import auth, aws, config, mail, users
from tests.support import DAY, _scan, at

ALICE, BOB = "alice@example.com", "bob@example.com"
RESET_PAGE, VERIFY_PAGE = "reset-password", "verify-email"
INVALID = (400, {"error": "This link is not valid or has expired. Ask for a new one.", "code": "INVALID_LINK"})


def token_in(message: dict, page: str) -> str:
    """The token carried by the link in a mail, which must point at that page of the web app."""
    prefix = f"{config.web_origins()[0]}/{page}#token="
    assert prefix in message["text"], message["text"]
    return unquote(message["text"].split(prefix, 1)[1].split()[0])


def mails(http, address: str, page: str) -> list:
    return [message for message in http.mailbox.to(address) if f"/{page}#token=" in message["text"]]


def ask_for_reset(http, email: str):
    return http.call("POST", "/users/password-reset", {"email": email})


def reset_token(http, email: str) -> str:
    """Ask for a reset link and read it from the mail."""
    already = len(mails(http, email, RESET_PAGE))
    assert ask_for_reset(http, email)[0] == 202
    sent = mails(http, email, RESET_PAGE)
    assert len(sent) == already + 1, "no reset mail was sent"
    return token_in(sent[-1], RESET_PAGE)


def confirmation_token(http, email: str) -> str:
    return token_in(mails(http, email, VERIFY_PAGE)[-1], VERIFY_PAGE)


def set_password(http, token, password="a brand new password"):
    return http.call("POST", "/users/password-reset/confirm", {"token": token, "newPassword": password})


def confirm(http, token):
    return http.call("POST", "/users/verify-email", {"token": token})


def sign_in(http, email: str, password: str):
    return http.call("POST", "/users/login", {"email": email, "password": password})


# ───────────────────────── a forgotten password ─────────────────────────

def test_a_forgotten_password_is_reset_from_the_mailed_link_and_everything_old_stops_working(http):
    user_id, old_token = http.sign_up("alice")
    for n in range(config.MAX_LOGIN_ATTEMPTS):
        assert sign_in(http, ALICE, f"guess number {n}")[0] == 401
    assert sign_in(http, ALICE, "correct horse")[0] == 429, "locked out by the guesses"
    assert users.get(user_id)["emailVerified"] is False

    token = reset_token(http, ALICE)
    assert token.startswith(f"{user_id}.")
    status, answer = set_password(http, token, "a brand new password")
    assert status == 200, answer

    assert http.call("GET", "/bookings", token=old_token)[0] == 401, "the sign-in from before the reset has ended"
    assert sign_in(http, ALICE, "correct horse")[0] == 401, "the old password, and the lock-out is gone"
    status, session = sign_in(http, ALICE, "a brand new password")
    assert status == 200 and session["emailVerified"] is True, "the link arrived by mail, which proves the address"
    assert http.call("GET", "/bookings", token=session["token"])[0] == 200
    stored = users.get(user_id)
    assert stored["emailVerified"] is True and int(stored["tokenVersion"]) == 1
    assert not {"resetTokenHash", "resetTokenExpires", "verifyTokenHash", "verifyTokenExpires"} & set(stored)


def test_a_reset_link_works_once_and_a_rejected_password_does_not_use_it_up(http):
    http.sign_up("alice")
    token = reset_token(http, ALICE)
    status, answer = set_password(http, token, "short")
    assert (status, answer["code"]) == (400, "INVALID_REQUEST"), "the same rules as at registration"
    assert set_password(http, token, "the first new password")[0] == 200
    assert set_password(http, token, "the second new password") == INVALID
    assert sign_in(http, ALICE, "the first new password")[0] == 200
    assert sign_in(http, ALICE, "the second new password")[0] == 401


def test_a_reset_link_used_several_times_at_the_same_moment_sets_one_password(http):
    user_id, _ = http.sign_up("alice")
    token = reset_token(http, ALICE)
    barrier = threading.Barrier(8)

    def use(n):
        barrier.wait()
        return set_password(http, token, f"new password {n}")[0]

    with ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(use, range(8)))
    assert sorted(statuses) == [200] + [400] * 7
    stored = users.get(user_id)
    fits = [n for n in range(8) if auth.check_password(f"new password {n}", stored["passwordHash"])[0]]
    assert fits == [statuses.index(200)], "the password is the one from the request that was told it succeeded"
    assert int(stored["tokenVersion"]) == 1


def test_a_reset_link_stops_working_after_half_an_hour(http, time):
    http.sign_up("alice")
    first = reset_token(http, ALICE)
    time.advance(minutes=config.RESET_TOKEN_MINUTES, seconds=1)
    assert set_password(http, first) == INVALID
    assert sign_in(http, ALICE, "correct horse")[0] == 200, "nothing changed"
    second = reset_token(http, ALICE)
    time.advance(minutes=config.RESET_TOKEN_MINUTES, seconds=-5)
    assert set_password(http, second)[0] == 200


def test_a_wrong_used_or_expired_link_is_refused_with_one_answer_that_does_not_say_why(http, time):
    alice, _ = http.sign_up("alice")
    bob, _ = http.sign_up("bob")
    token, bobs = reset_token(http, ALICE), reset_token(http, BOB)
    secret = token.rpartition(".")[2]
    edited = token[:-1] + ("A" if token[-1] != "A" else "B")
    wrong = [
        "", ".", "no-dot-at-all", f"{alice}.", f".{secret}", edited, token + "x", f"{alice}.{'x' * 43}",
        f"no-such-user.{secret}", f"{bob}.{secret}", f"email#{ALICE}.{secret}", "x" * 600 + "." + secret,
        confirmation_token(http, ALICE),      # a real link of the other kind
        12345, None, [token], {"token": token},
    ]
    answers = [set_password(http, value) for value in wrong]
    answers.append(http.call("POST", "/users/password-reset/confirm", {"newPassword": "a brand new password"}))

    assert set_password(http, token)[0] == 200, "none of that used the real link up"
    answers.append(set_password(http, token))           # used
    time.advance(minutes=config.RESET_TOKEN_MINUTES, seconds=1)
    answers.append(set_password(http, bobs))            # too old
    assert answers == [INVALID] * len(answers)
    assert sign_in(http, BOB, "correct horse")[0] == 200


def test_asking_for_a_reset_answers_the_same_whether_or_not_the_address_has_an_account(http, monkeypatch):
    http.sign_up("alice")
    monkeypatch.setattr(config, "RESET_REQUEST_FLOOR_SECONDS", 0.3)
    answers, seconds = {}, {}
    for email in (ALICE, "nobody@example.com"):
        began = perf_counter()
        answers[email] = http.raw("POST", "/users/password-reset", {"email": email})
        seconds[email] = perf_counter() - began
    assert answers[ALICE] == answers["nobody@example.com"], "status, headers and body"
    assert answers[ALICE][0] == 202
    # Neither is answered before the fixed time is up, so how long it took says nothing either.
    assert min(seconds.values()) >= 0.3, seconds
    assert len(mails(http, ALICE, RESET_PAGE)) == 1
    assert http.mailbox.to("nobody@example.com") == []
    assert [item["userId"] for item in _scan(config.users_table()) if "nobody" in json.dumps(item, default=str)] == []

    # The same again once the account's allowance of mails is used up, and when the mail is refused.
    monkeypatch.setattr(config, "RESET_REQUEST_FLOOR_SECONDS", 0.0)
    for _ in range(config.MAX_RESET_MAILS + 2):
        assert http.raw("POST", "/users/password-reset", {"email": ALICE}) == answers[ALICE]
    assert len(mails(http, ALICE, RESET_PAGE)) == config.MAX_RESET_MAILS
    http.sign_up("bob")
    http.mailbox.fail_send = 1
    assert http.raw("POST", "/users/password-reset", {"email": BOB}) == answers[ALICE]
    assert mails(http, BOB, RESET_PAGE) == []
    assert http.call("POST", "/users/password-reset", {"email": "not an address"})[0] == 400, "decided without looking anything up"


def test_many_reset_requests_at_the_same_moment_send_no_more_mails_than_the_limit(http, time):
    http.sign_up("alice")

    def ask(_):
        return ask_for_reset(http, ALICE)[0]

    with ThreadPoolExecutor(20) as pool:
        statuses = list(pool.map(ask, range(40)))
    assert statuses == [202] * 40
    assert len(mails(http, ALICE, RESET_PAGE)) == config.MAX_RESET_MAILS
    time.advance(minutes=config.MAIL_WINDOW_MINUTES, seconds=1)
    assert set_password(http, reset_token(http, ALICE))[0] == 200, "the next window allows it again"


def test_a_newer_reset_link_replaces_the_older_one(http):
    http.sign_up("alice")
    older, newer = reset_token(http, ALICE), reset_token(http, ALICE)
    assert older != newer
    assert set_password(http, older) == INVALID
    assert set_password(http, newer)[0] == 200


def test_the_table_holds_hashes_of_the_tokens_and_never_the_tokens(http):
    user_id, token = http.sign_up("alice")
    confirmation, reset = confirmation_token(http, ALICE), reset_token(http, ALICE)
    everything = json.dumps(_scan(config.users_table()), default=str)
    for mailed in (confirmation, reset):
        secret = mailed.rpartition(".")[2]
        assert len(secret) >= 43, "32 random bytes"
        assert secret not in everything
    stored = users.get(user_id)
    assert stored["resetTokenHash"] == hashlib.sha256(reset.rpartition(".")[2].encode()).hexdigest()
    assert stored["verifyTokenHash"] == hashlib.sha256(confirmation.rpartition(".")[2].encode()).hexdigest()
    assert int(stored["resetTokenExpires"]) == int(stored["verifyTokenExpires"]) - (
        config.VERIFY_TOKEN_HOURS * 3600 - config.RESET_TOKEN_MINUTES * 60), "epoch seconds"
    # Not even the hashes, or how many mails were asked for, are shown to the account's owner.
    profile = http.call("GET", f"/users/{user_id}", token=token)[1]
    session = sign_in(http, ALICE, "correct horse")[1]
    renamed = http.call("PUT", f"/users/{user_id}", {"name": "Alice A."}, token=token)[1]
    for shown in (profile, session, renamed):
        assert [name for name in shown if re.search("Hash|Expires|Requests|Window|Attempts", name)] == [], shown
    assert profile["emailVerified"] is False


def test_without_a_sender_nothing_is_sent_and_the_log_does_not_show_the_link(http, monkeypatch, capsys):
    http.sign_up("alice")
    handed_over = []
    real_send = mail.send

    def watched(to, subject, text):
        handed_over.append(text)
        return real_send(to, subject, text)

    monkeypatch.setattr(mail, "send", watched)
    monkeypatch.delenv("MAIL_FROM")
    already = len(http.mailbox.sent)
    capsys.readouterr()

    assert ask_for_reset(http, ALICE) == ask_for_reset(http, "nobody@example.com")
    status, registered = http.call("POST", "/users/register", {"name": "Bob", "email": BOB, "password": "correct horse"})
    assert status == 201 and registered["verificationMailSent"] is False, "an account can still be made"
    assert sign_in(http, BOB, "correct horse")[1]["emailVerification"] == "off"
    assert len(http.mailbox.sent) == already

    monkeypatch.setenv("MAIL_FROM", "no-reply@spacebook.local")
    http.mailbox.fail_send = 1
    assert ask_for_reset(http, ALICE)[0] == 202, "the mail service refusing the message does not show either"
    assert len(http.mailbox.sent) == already

    logged = capsys.readouterr()
    logged = logged.out + logged.err
    assert logged.count("no sender address is configured") == 2 and "MessageRejected" in logged
    assert len(handed_over) == 3
    for text in handed_over:
        page = RESET_PAGE if f"/{RESET_PAGE}#" in text else VERIFY_PAGE
        token = token_in({"text": text}, page)
        assert token not in logged and token.rpartition(".")[2] not in logged
    assert "#token=" not in logged and ALICE not in logged


def test_a_link_is_not_issued_for_an_address_the_account_has_left(http):
    user_id, token = http.sign_up("alice")
    as_read_earlier = users.get(user_id)
    moved = http.call("PUT", f"/users/{user_id}", {"email": "alice@new.example", "currentPassword": "correct horse"}, token=token)
    assert moved[0] == 200
    assert users._issue(as_read_earlier, users.RESET) is None
    assert "resetTokenHash" not in users.get(user_id)


# ───────────────────────── a confirmed address ─────────────────────────

def test_registering_mails_a_link_that_confirms_the_address_once(http):
    user_id, token = http.sign_up("alice")
    assert len(http.mailbox.to(ALICE)) == 1
    message = http.mailbox.to(ALICE)[0]
    assert message["from"] == config.mail_from() and "alice" not in message["text"], "nothing the user typed is in the mail"
    assert http.call("GET", f"/users/{user_id}", token=token)[1]["emailVerified"] is False

    link = confirmation_token(http, ALICE)
    assert confirm(http, link) == (200, {"emailVerified": True})
    assert http.call("GET", f"/users/{user_id}", token=token)[1]["emailVerified"] is True
    assert sign_in(http, ALICE, "correct horse")[1]["emailVerified"] is True
    assert confirm(http, link) == INVALID, "a link works once"
    assert not {"verifyTokenHash", "verifyTokenExpires"} & set(users.get(user_id))
    assert http.call("GET", "/bookings", token=token)[0] == 200, "confirming does not end the sign-in"


def test_a_confirmation_link_expires_and_a_wrong_one_is_refused_the_same_way(http, time):
    alice, _ = http.sign_up("alice")
    bob, _ = http.sign_up("bob")
    link, bobs = confirmation_token(http, ALICE), confirmation_token(http, BOB)
    secret = link.rpartition(".")[2]
    wrong = ["", "no-dot", f"{alice}.{'x' * 43}", f"{bob}.{secret}", f"no-such-user.{secret}", link + "x",
             reset_token(http, ALICE), None, 7]
    assert [confirm(http, value) for value in wrong] == [INVALID] * len(wrong)
    assert users.get(alice)["emailVerified"] is False

    time.advance(hours=config.VERIFY_TOKEN_HOURS, seconds=-5)
    assert confirm(http, link)[0] == 200
    time.advance(seconds=10)
    assert confirm(http, bobs) == INVALID
    assert users.get(bob)["emailVerified"] is False


def test_a_confirmation_link_opened_several_times_at_once_is_accepted_once(http):
    user_id, _ = http.sign_up("alice")
    link = confirmation_token(http, ALICE)
    barrier = threading.Barrier(8)

    def use(_):
        barrier.wait()
        return confirm(http, link)[0]

    with ThreadPoolExecutor(8) as pool:
        statuses = sorted(pool.map(use, range(8)))
    assert statuses == [200] + [400] * 7
    assert users.get(user_id)["emailVerified"] is True


def test_the_link_can_be_sent_again_a_limited_number_of_times_and_each_replaces_the_last(http, time):
    user_id, token = http.sign_up("alice")
    assert http.call("POST", "/users/verify-email/resend")[0] == 401, "only for whoever is signed in"
    first = confirmation_token(http, ALICE)
    assert http.call("POST", "/users/verify-email/resend", token=token) == (200, {"emailVerified": False, "sent": True})
    second = confirmation_token(http, ALICE)
    assert first != second and confirm(http, first) == INVALID

    def again(_):
        return http.call("POST", "/users/verify-email/resend", token=token)

    with ThreadPoolExecutor(12) as pool:
        answers = list(pool.map(again, range(12)))
    # The mail sent at registration counts, so this window had room for one more.
    assert sorted(status for status, _ in answers) == [200] + [429] * 11
    assert {body["code"] for status, body in answers if status == 429} == {"TOO_MANY_ATTEMPTS"}
    assert len(mails(http, ALICE, VERIFY_PAGE)) == config.MAX_VERIFY_MAILS

    time.advance(minutes=config.MAIL_WINDOW_MINUTES, seconds=1)
    http.mailbox.fail_send = 1
    status, answer = http.call("POST", "/users/verify-email/resend", token=token)
    assert (status, answer["code"]) == (503, "MAIL_UNAVAILABLE"), "the user is waiting for it, so they are told"
    assert http.call("POST", "/users/verify-email/resend", token=token)[0] == 200
    assert confirm(http, confirmation_token(http, ALICE))[0] == 200
    sent = len(http.mailbox.sent)
    assert http.call("POST", "/users/verify-email/resend", token=token) == (200, {"emailVerified": True, "sent": False})
    assert len(http.mailbox.sent) == sent
    assert users.get(user_id)["emailVerified"] is True


def test_a_new_email_address_needs_the_password_and_must_be_confirmed_again(http):
    user_id, token = http.sign_up("alice")
    assert confirm(http, confirmation_token(http, ALICE))[0] == 200
    old_reset = reset_token(http, ALICE)

    path, new = f"/users/{user_id}", "alice@new.example"
    assert http.call("PUT", path, {"email": new}, token=token)[0] == 403
    assert http.call("PUT", path, {"email": new, "currentPassword": "not this one"}, token=token)[0] == 403
    assert users.get(user_id)["email"] == ALICE and users.get(user_id)["emailVerified"] is True
    assert http.call("PUT", path, {"name": "Alice A."}, token=token)[0] == 200, "a name needs no password"

    status, changed = http.call("PUT", path, {"email": new, "currentPassword": "correct horse"}, token=token)
    assert status == 200 and changed["email"] == new and changed["emailVerified"] is False
    assert http.call("GET", path, token=token)[1]["emailVerified"] is False
    assert set_password(http, old_reset) == INVALID, "a reset link mailed to the old address died with the change"
    assert len(mails(http, ALICE, VERIFY_PAGE)) == 1, "nothing more went to the old address"
    assert confirm(http, confirmation_token(http, new))[0] == 200
    assert users.get(user_id)["emailVerified"] is True


def test_a_confirmation_link_for_the_old_address_does_not_confirm_the_new_one(http):
    user_id, token = http.sign_up("alice")
    for_old = confirmation_token(http, ALICE)
    body = {"email": "alice@new.example", "currentPassword": "correct horse"}
    assert http.call("PUT", f"/users/{user_id}", body, token=token)[0] == 200
    assert confirm(http, for_old) == INVALID
    assert users.get(user_id)["emailVerified"] is False


def test_changing_the_address_draws_on_the_allowance_of_confirmation_mails(http):
    user_id, token = http.sign_up("alice")
    statuses = []
    for n in range(config.MAX_VERIFY_MAILS + 1):
        body = {"email": f"alice{n}@new.example", "currentPassword": "correct horse"}
        statuses.append(http.call("PUT", f"/users/{user_id}", body, token=token)[0])
    assert statuses == [200] * (config.MAX_VERIFY_MAILS - 1) + [429] * 2
    assert len(http.mailbox.sent) == config.MAX_VERIFY_MAILS
    assert users.get(user_id)["email"] == f"alice{config.MAX_VERIFY_MAILS - 2}@new.example"


def test_an_account_from_before_this_signs_in_as_unconfirmed_and_can_confirm(http):
    aws.ddb().put_item(TableName=config.users_table(), Item={
        "userId": "old-1", "email": "old@example.com", "name": "Old Timer", "role": "user",
        "passwordHash": hashlib.sha256(b"hunter2hunter2").hexdigest(), "createdAt": "2026-01-01T00:00:00",
    })
    status, session = sign_in(http, "old@example.com", "hunter2hunter2")
    assert status == 200 and session["emailVerified"] is False
    assert http.call("GET", "/users/old-1", token=session["token"])[1]["emailVerified"] is False
    slot = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    assert http.call("POST", "/bookings", slot, token=session["token"])[0] == 201, "confirming is not required here"

    assert http.call("POST", "/users/verify-email/resend", token=session["token"])[0] == 200
    assert confirm(http, confirmation_token(http, "old@example.com"))[0] == 200
    assert users.get("old-1")["emailVerified"] is True
    assert set_password(http, reset_token(http, "old@example.com"), "something else entirely")[0] == 200
    assert sign_in(http, "old@example.com", "something else entirely")[0] == 200


# ───────────────────────── what an unconfirmed account may do ─────────────────────────

def test_where_a_confirmed_address_is_required_only_a_confirmed_account_books(http, monkeypatch):
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "true")
    alice, alice_token = http.sign_up("alice")
    bob, bob_token = http.sign_up("bob")
    assert confirm(http, confirmation_token(http, BOB))[0] == 200
    slot = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    later = {"spaceId": "room-a", "startTime": at("10:00"), "endTime": at("10:30")}

    status, refusal = http.call("POST", "/bookings", slot, token=alice_token)
    assert (status, refusal["code"]) == (403, "EMAIL_NOT_VERIFIED")
    assert http.call("POST", "/bookings", slot, token=bob_token)[0] == 201
    status, refusal = http.call("POST", "/waitlist", slot, token=alice_token)
    assert (status, refusal["code"]) == (403, "EMAIL_NOT_VERIFIED")
    assert [booking["userId"] for booking in _scan(config.bookings_table())] == [bob]
    assert _scan(config.waitlist_table()) == []

    # Reading still works.
    assert http.call("GET", "/bookings", token=alice_token) == (200, {"bookings": []})
    assert http.call("GET", "/waitlist", token=alice_token) == (200, {"entries": []})
    assert http.call("GET", "/limits", query={"date": DAY}, token=alice_token)[0] == 200
    assert http.call("GET", "/spaces/room-a/availability", query={"date": DAY})[1]["booked"] == ["09:00"]
    profile = http.call("GET", f"/users/{alice}", token=alice_token)[1]
    assert (profile["emailVerified"], profile["emailVerification"]) == (False, "required")

    # Opening the link is enough: the same sign-in may book at once.
    assert confirm(http, confirmation_token(http, ALICE))[0] == 200
    assert http.call("POST", "/waitlist", slot, token=alice_token)[0] == 201
    assert http.call("POST", "/bookings", later, token=alice_token)[0] == 201

    # A new address is unconfirmed, and so is the account until that one is confirmed too.
    body = {"email": "alice@new.example", "currentPassword": "correct horse"}
    assert http.call("PUT", f"/users/{alice}", body, token=alice_token)[0] == 200
    even_later = {"spaceId": "room-a", "startTime": at("11:00"), "endTime": at("11:30")}
    assert http.call("POST", "/bookings", even_later, token=alice_token)[1]["code"] == "EMAIL_NOT_VERIFIED"


def test_where_it_is_not_required_an_unconfirmed_account_books(http):
    alice, token = http.sign_up("alice")
    assert users.get(alice)["emailVerified"] is False
    slot = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    assert http.call("POST", "/bookings", slot, token=token)[0] == 201
    assert sign_in(http, ALICE, "correct horse")[1]["emailVerification"] == "optional"


def test_the_requirement_is_on_by_default_only_where_mail_can_be_sent(monkeypatch):
    monkeypatch.delenv("REQUIRE_VERIFIED_EMAIL", raising=False)
    monkeypatch.setenv("MAIL_FROM", "no-reply@example.com")
    assert config.require_verified_email() is True
    monkeypatch.delenv("MAIL_FROM")
    assert config.require_verified_email() is False, "without a sender nobody could confirm"
    monkeypatch.setenv("MAIL_FROM", "no-reply@example.com")
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "false")
    assert config.require_verified_email() is False, "and it can be turned off where mail works"
