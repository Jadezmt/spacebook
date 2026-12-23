# Access, presence and limits

[BOOKING_LIFECYCLE.md](BOOKING_LIFECYCLE.md) made bookings correct under concurrency and listed
three things it left open: anyone could act as anyone, check-in was a button that worked from
anywhere, and one person could book everything. This document covers those three.

* [What was wrong, and what changed](#what-was-wrong-and-what-changed)
* [Design](#design)
* [Testing](#testing)
* [Results](#results)
* [On AWS](#on-aws)
* [Limits](#limits)
* [Running it](#running-it)

## What was wrong, and what changed

| Area | Before | Now |
|---|---|---|
| Who is calling | The request said who it was from (`userId` in the body or query). The login token was unsigned base64 JSON, and no function looked at it. | A signed token, checked by an API Gateway authorizer before any function runs. Functions take the caller from the authorizer and from nowhere else. |
| Which routes are protected | None. | All of them, unless a route is explicitly marked public. A route added later is protected without anyone remembering to protect it. |
| Other people's data | Anyone could list, cancel or check in anyone's booking, edit or delete any space, and read the admin dashboard by sending an admin's id. | A booking, waitlist entry or account is its owner's (or an admin's); a space is its creator's (or an admin's). |
| Passwords | Unsalted SHA-256. | Salted scrypt. Old hashes still verify and are replaced at the owner's next sign-in. |
| Duplicate accounts | Registration checked that a freshly generated id was unused, which is always true: one email could register any number of times. | An email marker is written in the same transaction as the account. |
| Password guessing | Unlimited. | Five attempts per account per 15 minutes, counted before the password is looked at. |
| Check-in | A button, from anywhere. A no-show could keep a room by tapping it. | Where a space turns it on: the six-digit code on the room's display, which changes every 30 seconds. |
| How much one person can hold | Everything. | Four hours a day, three unfinished bookings, one room at a time, three waitlists a day, 14 days ahead. Enforced inside the booking's transaction. |

## Design

### Signing in

`POST /users/login` returns a JSON Web Token signed with HMAC-SHA256. It names the user, carries
the account's token version, and expires after eight hours. The signing key is a Secrets Manager
secret that CloudFormation generates; it is not in the code, the template or any function's
configuration, and only two functions may read it: the one that signs and the one that verifies.

Verification compares the token's header with the exact header the system writes, so a token
that names another algorithm (or `none`) is rejected before its signature is looked at.

### The authorizer

API Gateway calls `user/authorizer.py` before the function behind any protected route. It:

1. verifies the signature and expiry;
2. reads the account, and refuses if it is gone or if its token version differs from the
   token's (changing the password raises the version, which signs every device out);
3. passes on the user id and the role **as they are in the table now**, not as they were when
   the token was issued.

Decisions that follow from how API Gateway works:

* **Protected by default.** The authorizer is the API's default; six routes opt out (register,
  sign in, and reading spaces, availability and reviews). A test reads the synthesized template
  and fails if any other route is open.
* **The answer is cached for five minutes per token**, so the authorizer and its read of the
  account run once per user per period, not once per request. The price: a revoked token or a
  changed role takes up to five minutes to take effect.
* **The policy allows the whole API**, not the route that was called. The cached answer is
  reused for the user's next request, whatever route that is; a policy for one route would turn
  the second request into a 403.
* **API Gateway's own answers get a CORS header.** A rejected token never reaches a function, so
  without this the browser hides the 401 from the page and the app can not tell that the session
  ended.

Functions read `auth.principal(event)`. If a function is ever reached without the authorizer,
that call refuses the request rather than falling back to anything the caller sent.

### Passwords and guessing

Passwords are hashed with scrypt (N=2¹⁴, r=8, p=5, one of the settings OWASP lists) and a
16-byte salt. The parameters are stored in each hash, so they can be raised later; a hash with
old parameters, or one of the original SHA-256 hashes, is replaced when its owner next signs in.
The three functions that hash run with 1 GB of memory, because a function's CPU share follows
its memory setting.

A sign-in attempt is counted against the account **before** the password is checked, with a
conditional write. Forty guesses sent at the same instant get five answers between them; the
rest are refused without being evaluated. A wrong password and an unknown email get the same
answer after the same hashing work.

### Who may do what

| | Owner | Admin | Anyone signed in | Not signed in |
|---|---|---|---|---|
| Book, join a waitlist | as themselves | as themselves | as themselves | no |
| Read, cancel, dismiss a booking | yes | yes | no | no |
| Check in | yes (with the code, if required) | yes, without the code | no | no |
| Accept a waitlist offer | yes | no | no | no |
| List bookings | their own | anyone's, or by room | no | no |
| Read or change an account | their own | read only | no | no |
| Create a space | | | yes | no |
| Change or delete a space, its photo, its check-in setting | its creator | yes | no | no |
| Dashboard | | yes | no | no |
| Read spaces, availability, reviews | | | yes | yes |

What anyone can see of a room (`/spaces/{id}/availability`) lists taken slots and names nobody.

### Proof of presence

A space's owner can require the code on the room's display at check-in. The display shows a
six-digit code that changes every 30 seconds, computed the way authenticator apps compute theirs
(RFC 6238, with HMAC-SHA256) from a key and the time.

* **The display needs no connection.** It is a page (`/display/<spaceId>`) opened once with a
  link that carries the key; it keeps the key in the browser and computes codes from the clock.
  It keeps working when the API is down and never polls.
* **Nothing secret is stored with the space.** Each space's key is derived from one master key
  (a second Secrets Manager secret) and a version number: `HMAC(master, "checkin:<space>:<version>")`.
  The space stores only the version. Raising it replaces a key that may have been copied.
* **Three codes are valid at any moment** (the current one and its neighbours), so a display
  whose clock is up to 30 seconds off still works.
* **Five wrong codes per booking**, counted before the code is checked. Sixty guesses sent at
  once get five answers. With three valid codes that is 15 chances in a million per booking.
* **Staff can check someone in without the code** (the display is broken, the user has no
  phone). The booking records how it was checked in: `self`, `code` or `staff`.

The setting is per space and off by default: a space without a display behaves as before.

A code proves that someone could read the display within the last minute. It does not prove it
was the person who booked; someone in the room can read the code out to a friend.

### Per-user limits

| Rule | Default |
|---|---|
| Slots per day | 8 (four hours) |
| Rooms at one time | 1 |
| Unfinished bookings, over all days | 3 |
| Open waitlist entries per day | 3 |
| How far ahead a booking may start | 14 days |

Admins are exempt.

Counting a user's bookings and then writing a new one has the same flaw the original
double-booking check had: ten simultaneous requests all see "two so far" and all go through. So
each rule is a condition on one small item per user, written **in the same transaction as the
booking**:

```
UserLimits   userId + "DAY#<date>"    held     slot times the user holds that day
                                      charged  slot times counted against the day's allowance
                                      waiting  the user's open waitlist entries that day
             userId + "ACTIVE"        bookings ids of the user's unfinished bookings
```

A booking adds its slots on the conditions "none of them is already in `held`" and "`charged`
has room", and its id on the condition "`bookings` has room". The transaction that creates the
booking and takes the room's slots also makes these two writes; if any condition fails, nothing
is written. The booking, the room and the user's limits can not disagree.

They are sets rather than counters so that giving something back twice is harmless: deleting an
element that is not there changes nothing. Every way a booking ends (cancel, no-show release,
completion) removes it in the same transaction as the status change.

Two product rules live in which set is updated:

* **A no-show still uses the day's allowance.** Release removes the slots from `held` (the time
  is free again) but not from `charged`.
* **So does a late cancellation.** Cancelling before the start gives the allowance back;
  cancelling after it does not, or cancelling at minute four would be a free no-show.

A waitlist offer costs nothing until it is accepted. If accepting it would break a limit, the
offer stays open: the user can cancel something else and accept again within its ten minutes.
The cap on waitlist entries exists because every offer holds a room for those ten minutes;
without it, one person could queue for everything and sit on each freed slot in turn.

### What happens when

| Situation | Outcome |
|---|---|
| A request names another user in its body | Ignored. The booking is made for whoever is signed in. |
| A token is forged, unsigned, edited after signing, or expired | 401 from the authorizer; no function runs. |
| A password is changed | Every existing token for the account is refused, within the authorizer's cache period. |
| A user is made admin, or stops being one | Takes effect within the cache period, without signing in again. |
| Forty wrong passwords for one account arrive together | Five are evaluated. The account takes no more attempts for 15 minutes. |
| The same email is registered twelve times at once | One account. |
| One user asks for twelve rooms at twelve times, all at once | Three bookings. |
| One user asks for twelve rooms at the same time, all at once | One booking. |
| A request that broke a limit also asked for a free slot | Nothing is written: the slot stays free. |
| A booking is retried with the same `Idempotency-Key` | Counted once. |
| Sixty code guesses for one booking arrive together | Five are evaluated; after that even the right code is refused, and staff must check the user in. |
| Nobody enters the code | The booking is released at the deadline like any no-show. |
| A display's key leaks | The owner replaces it; codes from the old key stop working at once. |

## Testing

43 tests were added (106 in total, `python -m pytest tests` in `backend/`). As before they run
the real handlers against DynamoDB Local with the tables from the synthesized template. Requests
in `test_auth.py` go through the template's route table and the authorizer function, the way
they would through API Gateway.

| File | What it shows |
|---|---|
| `test_auth.py` | Every route is protected unless it is on the public list. Register, sign in, call. Forged, unsigned, edited, expired and foreign-key tokens are refused. A password change revokes tokens. The role comes from the table. Twelve simultaneous registrations of one email make one account. Forty simultaneous wrong passwords get five answers. An account from the first version signs in and gets a proper hash. Nobody can read or change another user's bookings, waitlist entries, account or space. |
| `test_presence.py` | The codes match the RFC's published values. Check-in needs the display's code; a code is good for about a minute; another room's code does not work; sixty simultaneous guesses get five answers; staff can override; a replaced key stops the old display; the setting can be turned off. |
| `test_limits.py` | Each limit, what gives the allowance back and what does not, admins exempt, an offer that does not fit stays open, a retried request is counted once, and twelve simultaneous requests from one user can not exceed any limit. |
| `test_invariants.py` | The random concurrent day now also requires, after every step, that each user's limit items equal what their bookings and waitlist entries say they hold, that no user holds two rooms at once, and that no limit is exceeded. The run must hit all three booking limits. |

The display's code generator is JavaScript and the server's is Python; both were checked against
the RFC's values and against each other.

To check that the tests can fail, 25 deliberate faults were introduced one at a time (each
condition of each limit removed, late cancellations and no-shows refunded, ownership not
checked, the signature, header, expiry and token version not checked, the policy narrowed to one
route, attempts not limited, the email marker's condition dropped, the key not depending on the
space or the version, and so on). 23 were caught by the first version of the tests; two needed
an added assertion.

## Results

All of this section was measured on one laptop against DynamoDB Local. The numbers compare
designs; they are not predictions for AWS. The run on AWS is in [the next section](#on-aws).

### What the limits cost

The booking transaction writes two more items. Every request below is from a different user, so
no limit is reached; this is the cost of checking.

| | Without limits (admin) | With limits | 
|---|---|---|
| One request at a time, median | 3.9 ms | 5.6 ms |
| 50 simultaneous requests for one free slot, median / p99 | 42 / 62 ms | 45 / 79 ms |
| 50 simultaneous requests for a taken slot, median / p99 | 31 / 41 ms | 31 / 42 ms |

A request for a taken slot is refused by the read that precedes the transaction, before the
limits are involved, so it costs the same. In write capacity a one-slot booking goes from two
transactional writes to four.

### Over HTTP, against the local server

`python -m bench.live_check http://localhost:3000` registers its own accounts, signs in, creates
its own rooms and behaves like any other client.

| Check | Result |
|---|---|
| No token, forged token, unsigned token | 401, 401, 401 |
| Read, cancel or list someone else's booking; change their room; open the dashboard | 403 each |
| Seven wrong passwords in a row | five `401`, then `429` |
| 50 users, one free slot, 20 slots | 20 of 20 slots had exactly one winner, and the server showed one booking holding each |
| One request sent 10 times at once with one key, 10 trials | 10 of 10: nine `200` and one `201` |
| One user, twelve rooms at twelve times, at once | three `201`, nine `409 ACTIVE_LIMIT`; the server holds three bookings |
| One user, twelve rooms at the same time, at once | one `201`, eleven `409 OVERLAP` |
| Check in without a code, with a wrong code, with a 90-second-old code, with the display's code | `400`, `403` (4 left), `403`, `200` checked in by code |

Hashing a password with the settings above takes 116 ms on the laptop.

## On AWS

The first document ends with two defects that passed every local test and appeared within
minutes on AWS, so this work was deployed too: one stack in a personal account (us-west-2),
`python -m bench.live_check <api url>` against it, then destroyed. The account allows 10
concurrent Lambda executions. Raw results: `backend/bench/results/aws/access-and-limits.json`.

No defect appeared this time. Every check gave the same outcome as against the local server:

| Check | Result on AWS |
|---|---|
| No token, forged token, unsigned token | 401, 401, 401; the 401 carries the CORS header, and the preflight for a protected route is answered 204 without a token |
| Read, cancel or list someone else's booking; change their room; open the dashboard | 403 each |
| Seven wrong passwords in a row | five `401`, then `429` |
| Change a password, keep using the old token | refused after 304 s |
| 50 users, one free slot, 20 slots | 20 of 20 slots had exactly one winner, and the server showed one booking holding each. Median 146 ms, p95 249 ms, p99 1,888 ms |
| One request sent 10 times at once with one key, 10 trials | 10 of 10: nine `200` and one `201` |
| One user, twelve rooms at twelve times, at once | three `201`, nine `409 ACTIVE_LIMIT`; the server holds three bookings and counts three |
| One user, twelve rooms at the same time, at once | one `201`, eleven `409 OVERLAP` |
| Cancel a booking someone is waiting for, 10 times | offer visible after a median of 129 ms; slowest 1,644 ms |
| Check in without a code, with a wrong code, with a 90-second-old code, with the display's code | `400`, `403` (4 left), `403`, `200` checked in by code |
| Book the running slot and never check in, 5 bookings | all released, 4 to 47 s after the deadline, median 21 s |

What the deployment showed that the laptop could not:

* **A password change takes five minutes to end an old token**, as designed: 304 s measured.
  That is the authorizer's cache period, and the price of the next point.
* **The authorizer is cheap once warm and slow when cold.** Its median run is 13 ms; a cold
  start, which also reads the signing key from Secrets Manager, took up to 1.8 s. Because its
  answer is cached per token, it ran 180 times for several thousand requests.
* **A sign-in takes about half a second**: 523 ms median at the client; the function's
  own median is 406 ms (scrypt at 1 GB), against 116 ms for the same hash on the laptop.
* **DynamoDB evaluates the set conditions as DynamoDB Local does.** The limits held exactly under
  simultaneous requests, with the server's counts matching its bookings.
* **The slowest bookings got slower.** The median of the contention check is close to the run
  before authentication (137 ms then), but p99 went from 282 ms to 1,888 ms. Each of the 50
  clients now has a token of its own to be authorized, on an account limited to 10 concurrent
  executions; cold authorizer starts are the likely cause, which was not isolated.
* **The concurrency limit refuses as many requests as before.** 1,159 of 2,159 requests in the
  contention check were turned away by the platform before any function ran (1,027 of 2,027
  before) and were sent again with the same `Idempotency-Key`.

What this run does not show:

* The frontend was not run against the deployment. Its calls were checked at the HTTP level
  (preflight, CORS headers on refusals); the click-through was done against the local server.
* No limit transaction ran out of retries, so the `503 BUSY` answer for colliding requests of one
  user was not observed. It can refuse a request that would have fit, never accept one that
  does not.
* The test suite and the deliberate faults are local. On AWS there is one run of each check.

Two notes on the run itself. The first attempt at the release check reported four of five
bookings released: the computer running it had gone to sleep at the deadline and stopped asking.
The table showed all five released 2 to 43 s after their deadlines, and the check was repeated
with sleep prevented (the row above). And the script now sends a request again when the
connection itself fails, after one run ended on a failed TLS handshake.

## Limits

* **A code can be relayed.** Someone at the door can read it to someone who is not.
* **The display key sits in a browser's storage.** Whoever can open the display's developer tools
  can copy it. Replacing the key is the remedy.
* **Locking an account after five wrong passwords lets a stranger lock someone out** for 15
  minutes by guessing on purpose. The alternative was unlimited guessing.
* **No email verification and no password reset.** Anyone can register any address.
* **One shared signing key.** The authorizer could sign tokens as well as verify them. A key
  pair would remove that, at the price of a KMS key or a packaged cryptography library; Python's
  standard library has no asymmetric signatures.
* **The token is kept in the browser's local storage**, where a script injected into the page
  could read it.
* **Tokens last eight hours and are not refreshed**, and revocation takes up to the authorizer's
  cache period.
* **Throttling is global, not per client.** Sign-in and registration are limited to 20 requests
  a second in total; there is no per-address limit.
* **Admins are made by editing the Users table**, as before.
* **The limits are constants** (environment variables), the same for every space and every
  non-admin user.
* **Bookings made before this change are not counted** against their owners' limits.

## Running it

Locally, as described in the first document. The demo accounts are `demo-user@example.com` and
`demo-admin@example.com`, password `password`. To try the check-in code: sign in as the admin,
open a room, choose *Require code*, and open the display link in another window.

The frontend's API address comes from `VITE_API_URL`; for the local server:

```
VITE_API_URL=http://localhost:3000 npm run dev
```

On AWS nothing changes in how the stack is deployed. It creates two secrets and one more table.
An existing deployment's accounts keep working: their passwords are re-hashed as they sign in.
