"""Who may call what: accounts, tokens, the authorizer, and ownership of bookings and spaces."""
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from common import auth, aws, config, keys, users
from local import runtime
from tests.support import DAY, at
from user import authorizer

METHOD_ARN = "arn:aws:execute-api:us-west-2:123456789012:abc123/prod/GET/bookings"

# Everything else needs a signed-in user. Adding a route to this list is a decision; a route
# that is merely new is protected without anyone doing anything.
PUBLIC = {
    ("POST", "/users/register"), ("POST", "/users/login"), ("GET", "/spaces"), ("GET", "/spaces/{spaceId}"),
    ("GET", "/spaces/{spaceId}/availability"), ("GET", "/reviews"),
    # Whoever forgot a password can not sign in, and a link from a mail may be opened on a device
    # that is not signed in: the token in the link is what these three check.
    ("POST", "/users/password-reset"), ("POST", "/users/password-reset/confirm"), ("POST", "/users/verify-email"),
    # Answers with a cookie that has run out and does nothing else; it has to work for a session
    # that has already expired.
    ("POST", "/users/logout"),
}


def authorize(token):
    return authorizer.handler({"type": "TOKEN", "authorizationToken": f"Bearer {token}", "methodArn": METHOD_ARN}, None)


def refused(token) -> bool:
    with pytest.raises(Exception, match="^Unauthorized$"):
        authorize(token)
    return True


# ───────────────────────── the route table ─────────────────────────

def test_every_route_is_protected_unless_it_is_on_the_public_list():
    resources = json.loads(runtime.TEMPLATE.read_text())["Resources"]

    def path_of(logical_id):
        resource = resources[logical_id]["Properties"]
        parent = resource["ParentId"]
        return (path_of(parent["Ref"]) if "Ref" in parent else "") + "/" + resource["PathPart"]

    unprotected, methods = set(), 0
    for resource in resources.values():
        properties = resource.get("Properties", {})
        if resource["Type"] != "AWS::ApiGateway::Method" or properties["HttpMethod"] == "OPTIONS":
            continue
        methods += 1
        if properties.get("AuthorizationType") != "CUSTOM" or "AuthorizerId" not in properties:
            unprotected.add((properties["HttpMethod"], path_of(properties["ResourceId"]["Ref"])))
    assert unprotected == PUBLIC
    assert methods > 20


def test_a_function_reached_without_the_authorizer_refuses_instead_of_trusting_the_request(quiet):
    from booking import cancel_booking, create_booking, list_bookings
    from tests.support import _call
    body = {"userId": "alice", "spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    assert _call(create_booking.handler, body)[0] == 401
    assert _call(list_bookings.handler, query={"userId": "alice"})[0] == 401
    assert _call(cancel_booking.handler, path={"bookingId": "x"})[0] == 401
    assert quiet.all_bookings() == []


# ───────────────────────── accounts ─────────────────────────

def test_register_then_sign_in_then_call_a_protected_route(http):
    assert http.call("GET", "/bookings")[0] == 401
    user_id, token = http.sign_up("alice")
    status, body = http.call("GET", "/bookings", token=token)
    assert (status, body) == (200, {"bookings": []})
    status, profile = http.call("GET", f"/users/{user_id}", token=token)
    assert status == 200 and profile["email"] == "alice@example.com"
    assert not {"passwordHash", "tokenVersion", "loginAttempts"} & set(profile)


def test_a_wrong_password_and_an_unknown_email_get_the_same_answer(http):
    http.sign_up("alice")
    wrong = http.call("POST", "/users/login", {"email": "alice@example.com", "password": "not this one"})
    unknown = http.call("POST", "/users/login", {"email": "nobody@example.com", "password": "not this one"})
    assert wrong == unknown == (401, {"error": "Invalid email or password", "code": "UNAUTHENTICATED"})


def test_passwords_are_stored_salted_and_slow(quiet):
    first = users.register("Alice", "alice@example.com", "correct horse")
    second = users.register("Bob", "bob@example.com", "correct horse")
    stored = [users.get(user["userId"])["passwordHash"] for user in (first, second)]
    assert all(value.startswith("scrypt$") for value in stored)
    assert stored[0] != stored[1], "the same password must not give the same hash"
    assert hashlib.sha256(b"correct horse").hexdigest() not in "".join(stored)
    assert auth.check_password("correct horse", stored[0]) == (True, False)
    assert auth.check_password("correct horsf", stored[0]) == (False, False)


def test_short_passwords_and_bad_emails_are_rejected(http):
    assert http.call("POST", "/users/register", {"name": "A", "email": "a@example.com", "password": "short"})[0] == 400
    assert http.call("POST", "/users/register", {"name": "A", "email": "not-an-email", "password": "long enough"})[0] == 400


def test_an_email_can_be_registered_once_however_many_requests_arrive_together(http):
    def register(n):
        return http.call("POST", "/users/register",
                         {"name": f"Alice {n}", "email": "Alice@Example.com", "password": "correct horse"})[0]

    with ThreadPoolExecutor(12) as pool:
        statuses = sorted(pool.map(register, range(12)))
    assert statuses == [201] + [409] * 11
    accounts = aws.ddb().query(
        TableName=config.users_table(), IndexName="EmailIndex",
        KeyConditionExpression="email = :e", ExpressionAttributeValues={":e": "alice@example.com"})["Items"]
    assert len(accounts) == 1


def test_an_account_from_the_first_version_signs_in_and_gets_a_proper_hash(http):
    aws.ddb().put_item(TableName=config.users_table(), Item={
        "userId": "old-1", "email": "old@example.com", "name": "Old Timer", "role": "user",
        "passwordHash": hashlib.sha256(b"hunter2hunter2").hexdigest(), "createdAt": "2026-01-01T00:00:00",
    })
    status, session = http.call("POST", "/users/login", {"email": "old@example.com", "password": "hunter2hunter2"})
    assert status == 200 and session["userId"] == "old-1"
    assert users.get("old-1")["passwordHash"].startswith("scrypt$")
    assert http.call("GET", "/bookings", token=session["token"])[0] == 200
    assert http.call("POST", "/users/login", {"email": "old@example.com", "password": "hunter2hunter2"})[0] == 200
    again = http.call("POST", "/users/register", {"name": "X", "email": "old@example.com", "password": "another one"})
    assert again[0] == 409


def test_guessing_a_password_is_cut_off_and_the_owner_gets_back_in_later(http, time):
    http.sign_up("alice")

    def guess(n):
        return http.call("POST", "/users/login", {"email": "alice@example.com", "password": f"guess number {n}"})[0]

    with ThreadPoolExecutor(20) as pool:      # all at once: still only the allowed number are looked at
        statuses = sorted(pool.map(guess, range(40)))
    assert statuses == [401] * config.MAX_LOGIN_ATTEMPTS + [429] * (40 - config.MAX_LOGIN_ATTEMPTS)

    correct = {"email": "alice@example.com", "password": "correct horse"}
    assert http.call("POST", "/users/login", correct)[0] == 429, "locked even for the right password"
    time.advance(minutes=config.LOGIN_WINDOW_MINUTES + 1)
    assert http.call("POST", "/users/login", correct)[0] == 200
    assert "loginAttempts" not in users.by_email("alice@example.com")


def test_changing_the_email_moves_the_account_and_frees_the_old_address(http):
    user_id, token = http.sign_up("alice")
    http.sign_up("bob")
    password = {"currentPassword": "correct horse"}
    assert http.call("PUT", f"/users/{user_id}", {"email": "bob@example.com", **password}, token=token)[0] == 409
    assert http.call("PUT", f"/users/{user_id}", {"email": "alice@new.example", **password}, token=token)[0] == 200
    assert http.call("POST", "/users/login", {"email": "alice@example.com", "password": "correct horse"})[0] == 401
    assert http.call("POST", "/users/login", {"email": "alice@new.example", "password": "correct horse"})[0] == 200
    http.sign_up("alice")       # the old address can be registered again


# ───────────────────────── tokens and the authorizer ─────────────────────────

def forged(claims: dict, header: dict, key: bytes = b"") -> str:
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=").decode()
    import hmac
    body = f"{encode(header)}.{encode(claims)}"
    signature = hmac.new(key, body.encode(), hashlib.sha256).digest() if key else b""
    return f"{body}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def test_the_authorizer_accepts_our_token_and_allows_the_whole_api(http):
    user_id, token = http.sign_up("alice")
    answer = authorize(token)
    assert answer["context"] == {"userId": user_id, "role": "user"}
    statement = answer["policyDocument"]["Statement"][0]
    # The answer is cached and reused for the user's next request, whatever route that is.
    assert statement == {
        "Action": "execute-api:Invoke", "Effect": "Allow",
        "Resource": "arn:aws:execute-api:us-west-2:123456789012:abc123/prod/*/*",
    }


def test_tokens_that_are_not_ours_are_refused(http, time):
    user_id, token = http.sign_up("alice")
    now = int(time.now().timestamp())
    claims = {"sub": user_id, "ver": 0, "iat": now, "exp": now + 3600}
    ours = {"alg": "HS256", "typ": "JWT"}

    assert refused("")
    assert refused("not.a.token")
    assert refused(forged(claims, {"alg": "none", "typ": "JWT"})), "an unsigned token"
    assert refused(forged(claims, ours, key=b"some other key, 32 bytes or longer!")), "signed with another key"
    head, payload, signature = token.split(".")
    other = forged(dict(claims, sub="someone-else"), ours).split(".")[1]
    assert refused(f"{head}.{other}.{signature}"), "claims changed after signing"
    assert refused(forged(dict(claims, exp=now - 1), ours, key=keys.get(keys.AUTH))), "expired"
    assert refused(forged(claims, {"alg": "HS512", "typ": "JWT"}, key=keys.get(keys.AUTH))), "a header we never write"
    assert refused(forged({"sub": "no-such-user", "ver": 0, "iat": now, "exp": now + 60}, ours, key=keys.get(keys.AUTH)))
    assert authorize(forged(claims, ours, key=keys.get(keys.AUTH)))["principalId"] == user_id


def test_a_token_stops_working_when_it_expires(http, time):
    _, token = http.sign_up("alice")
    time.advance(hours=config.TOKEN_HOURS, seconds=-5)
    assert http.call("GET", "/bookings", token=token)[0] == 200
    time.advance(seconds=10)
    assert http.call("GET", "/bookings", token=token)[0] == 401


def test_changing_the_password_signs_every_device_out(http):
    user_id, token = http.sign_up("alice")
    wrong = http.call("PUT", f"/users/{user_id}", {"currentPassword": "nope", "newPassword": "a new password"}, token=token)
    assert wrong[0] == 403
    status, body = http.call(
        "PUT", f"/users/{user_id}", {"currentPassword": "correct horse", "newPassword": "a new password"}, token=token)
    assert status == 200 and body["signedOut"] is True
    assert http.call("GET", "/bookings", token=token)[0] == 401, "the old token is no longer accepted"
    assert http.call("POST", "/users/login", {"email": "alice@example.com", "password": "correct horse"})[0] == 401
    status, session = http.call("POST", "/users/login", {"email": "alice@example.com", "password": "a new password"})
    assert http.call("GET", "/bookings", token=session["token"])[0] == 200


def test_the_role_is_read_from_the_table_not_from_the_token(http):
    user_id, token = http.sign_up("alice")
    assert http.call("GET", "/analytics", token=token)[0] == 403
    aws.ddb().update_item(
        TableName=config.users_table(), Key={"userId": user_id}, UpdateExpression="SET #r = :r",
        ExpressionAttributeNames={"#r": "role"}, ExpressionAttributeValues={":r": "admin"})
    assert http.call("GET", "/analytics", token=token)[0] == 200
    aws.ddb().delete_item(TableName=config.users_table(), Key={"userId": user_id})
    assert http.call("GET", "/analytics", token=token)[0] == 401, "a deleted account's token is refused"


# ───────────────────────── whose booking is it ─────────────────────────

def test_a_booking_is_made_for_whoever_is_signed_in_whatever_the_body_says(http):
    alice, alice_token = http.sign_up("alice")
    bob, _ = http.sign_up("bob")
    body = {"userId": bob, "spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    status, booking = http.call("POST", "/bookings", body, token=alice_token)
    assert status == 201 and booking["userId"] == alice


def test_nobody_can_read_or_change_another_users_bookings(http, time):
    alice, alice_token = http.sign_up("alice")
    bob, bob_token = http.sign_up("bob")
    _, admin_token = http.sign_up("root", admin=True)
    body = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    booking_id = http.call("POST", "/bookings", body, token=alice_token)[1]["bookingId"]

    time.set(f"{DAY}T08:55:00")
    for method, path in (
        ("GET", f"/bookings/{booking_id}"), ("PUT", f"/bookings/{booking_id}/cancel"),
        ("PUT", f"/bookings/{booking_id}/checkin"), ("PUT", f"/bookings/{booking_id}/dismiss"),
        ("PUT", f"/bookings/{booking_id}/confirm"),
    ):
        status, answer = http.call(method, path, token=bob_token)
        assert (status, answer["code"]) == (403, "FORBIDDEN"), (method, path, answer)
    assert http.call("GET", "/bookings", query={"userId": alice}, token=bob_token)[0] == 403
    assert http.call("GET", "/bookings", query={"spaceId": "room-a", "date": DAY}, token=bob_token)[0] == 403
    assert http.call("GET", f"/users/{alice}", token=bob_token)[0] == 403
    assert http.call("PUT", f"/users/{alice}", {"name": "Mallory"}, token=bob_token)[0] == 403
    assert http.call("GET", f"/bookings/{booking_id}", token=alice_token)[1]["booking"]["status"] == "confirmed"

    # Bob's own list is empty; an admin sees Alice's and may cancel it for her.
    assert http.call("GET", "/bookings", token=bob_token)[1] == {"bookings": []}
    assert len(http.call("GET", "/bookings", query={"userId": alice}, token=admin_token)[1]["bookings"]) == 1
    assert len(http.call("GET", "/bookings", query={"spaceId": "room-a", "date": DAY}, token=admin_token)[1]["bookings"]) == 1
    assert http.call("PUT", f"/users/{alice}", {"name": "Renamed"}, token=admin_token)[0] == 403
    assert http.call("PUT", f"/bookings/{booking_id}/confirm", token=admin_token)[0] == 403, "an offer is its owner's to accept"
    assert http.call("PUT", f"/bookings/{booking_id}/cancel", token=admin_token)[0] == 200


def test_what_anyone_can_see_of_a_room_names_nobody(http):
    _, token = http.sign_up("alice")
    http.call("POST", "/bookings", {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("10:00")}, token=token)
    status, body = http.call("GET", "/spaces/room-a/availability", query={"date": DAY})
    assert status == 200 and body["booked"] == ["09:00", "09:30"]
    assert "userId" not in json.dumps(body) and "bookingId" not in json.dumps(body)


def test_a_waitlist_entry_can_only_be_left_by_its_owner(http):
    _, alice_token = http.sign_up("alice")
    _, bob_token = http.sign_up("bob")
    _, carol_token = http.sign_up("carol")
    slot = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    http.call("POST", "/bookings", slot, token=alice_token)
    entry = http.call("POST", "/waitlist", slot, token=bob_token)[1]["entry"]
    assert http.call("DELETE", f"/waitlist/{entry['waitlistId']}", token=carol_token)[0] == 404
    assert [e["waitlistId"] for e in http.call("GET", "/waitlist", token=bob_token)[1]["entries"]] == [entry["waitlistId"]]
    assert http.call("GET", "/waitlist", token=carol_token)[1] == {"entries": []}
    assert http.call("DELETE", f"/waitlist/{entry['waitlistId']}", token=bob_token)[0] == 200


def test_a_space_is_changed_only_by_whoever_created_it_or_an_admin(http):
    alice, alice_token = http.sign_up("alice")
    _, bob_token = http.sign_up("bob")
    _, admin_token = http.sign_up("root", admin=True)
    assert http.call("POST", "/spaces", {"name": "Nook", "type": "Study Room"})[0] == 401
    status, space = http.call(
        "POST", "/spaces", {"name": "Nook", "type": "Study Room", "createdBy": "someone-else"}, token=alice_token)
    assert status == 201 and space["createdBy"] == alice
    path = f"/spaces/{space['spaceId']}"
    assert http.call("PUT", path, {"name": "Mine now"}, token=bob_token)[0] == 403
    assert http.call("DELETE", path, token=bob_token)[0] == 403
    assert http.call("PUT", f"{path}/presence", {"required": True}, token=bob_token)[0] == 403
    assert http.call("PUT", path, {"name": "Quiet Nook"}, token=alice_token)[1]["name"] == "Quiet Nook"
    assert http.call("PUT", path, {"capacity": 6}, token=admin_token)[0] == 200
    assert http.call("GET", path)[1]["name"] == "Quiet Nook", "reading a space needs no sign-in"
    assert http.call("DELETE", path, token=alice_token)[0] == 200
    assert http.call("GET", path)[0] == 404


def test_a_review_is_written_as_the_signed_in_user(http, time):
    alice, alice_token = http.sign_up("alice")
    bob, bob_token = http.sign_up("bob")
    slot = {"spaceId": "room-a", "startTime": at("09:00"), "endTime": at("09:30")}
    booking_id = http.call("POST", "/bookings", slot, token=alice_token)[1]["bookingId"]
    time.set(f"{DAY}T09:00:00")
    assert http.call("PUT", f"/bookings/{booking_id}/checkin", token=alice_token)[0] == 200
    review = {"userId": alice, "spaceId": "room-a", "bookingId": booking_id, "rating": 5, "comment": "great"}
    assert http.call("POST", "/reviews", review)[0] == 401
    assert http.call("POST", "/reviews", review, token=bob_token)[0] == 403, "naming Alice in the body does not help"
    status, written = http.call("POST", "/reviews", review, token=alice_token)
    assert status == 201 and written["userId"] == alice


def test_guessing_the_current_password_in_the_profile_is_limited_like_sign_in(http):
    """A borrowed session must not be a way to try passwords without limit."""
    user_id, token = http.sign_up("alice")
    change = lambda current: http.call(     # noqa: E731
        "PUT", f"/users/{user_id}", {"currentPassword": current, "newPassword": "a new password"}, token=token)[0]
    with ThreadPoolExecutor(20) as pool:
        statuses = sorted(pool.map(lambda n: change(f"guess {n}"), range(20)))
    assert statuses == [403] * config.MAX_LOGIN_ATTEMPTS + [429] * (20 - config.MAX_LOGIN_ATTEMPTS)
    assert change("correct horse") == 429, "the right password is not looked at either until the window ends"
    assert http.call("POST", "/users/login", {"email": "alice@example.com", "password": "correct horse"})[0] == 429


def test_a_correct_current_password_clears_the_count(http, time):
    user_id, token = http.sign_up("alice")
    body = {"currentPassword": "nope", "email": "alice@new.example"}
    assert [http.call("PUT", f"/users/{user_id}", body, token=token)[0] for _ in range(2)] == [403, 403]
    assert http.call("PUT", f"/users/{user_id}", {**body, "currentPassword": "correct horse"}, token=token)[0] == 200
    assert "loginAttempts" not in users.get(user_id)
