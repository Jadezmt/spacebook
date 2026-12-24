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

A later change closed three gaps that the first version of this work listed under its limits:

| Area | Before | Now |
|---|---|---|
| A forgotten password | No way back into the account. | A link by mail that works once, for 30 minutes, and ends every existing sign-in. |
| Whose address it is | Anyone could register any email address. | An address is confirmed with a mailed link. A deployment can refuse to let an unconfirmed account book. |
| Which pages may call the API | Any: every answer said `Access-Control-Allow-Origin: *`. | The origins the deployment names. |

And a third closed the one that was left as "a change of hosting":

| Area | Before | Now |
|---|---|---|
| Where the browser keeps its session | The token in `localStorage`, where any script running in the page can read it and send it anywhere. | A cookie the page's scripts can not read. The stack serves the web app and the API from one address, which is what makes that cookie possible. |
| Where the web app is served | Not by the stack: built by hand and put wherever its operator hosted it. | A private bucket behind a CloudFront distribution; the API is under `/api` of the same address. |
| What the pages may load | Anything. | Scripts from the site itself only, none inline (a content security policy). |

## Design

### Signing in

`POST /users/login` returns a JSON Web Token signed with HMAC-SHA256. It names the user, carries
the account's token version, and expires after eight hours. The signing key is a Secrets Manager
secret that CloudFormation generates; it is not in the code, the template or any function's
configuration, and only two functions may read it: the one that signs and the one that verifies.

Verification compares the token's header with the exact header the system writes, so a token
that names another algorithm (or `none`) is rejected before its signature is looked at.

A program gets the token in the answer and sends it in the `Authorization` header. The web app
asks for the session as a cookie instead and never sees the token; see
[The browser's session](#the-browsers-session).

### The authorizer

API Gateway calls `user/authorizer.py` before the function behind any protected route. It:

1. verifies the signature and expiry;
2. reads the account, and refuses if it is gone or if its token version differs from the
   token's (changing the password raises the version, which signs every device out);
3. passes on the user id and the role **as they are in the table now**, not as they were when
   the token was issued.

Decisions that follow from how API Gateway works:

* **Protected by default.** The authorizer is the API's default; ten routes opt out (register,
  sign in, sign out, the three that work with a link from a mail, and reading spaces,
  availability and reviews). A test reads the synthesized template and fails if any other route is open.
* **The answer is cached for five minutes per token**, so the authorizer and its read of the
  account run once per user per period, not once per request. The price: a revoked token or a
  changed role takes up to five minutes to take effect.
* **The policy allows the whole API**, not the route that was called. The cached answer is
  reused for the user's next request, whatever route that is; a policy for one route would turn
  the second request into a 403.
* **API Gateway's own answers get a CORS header** naming the web app's origin (see
  [Which pages may call the API](#which-pages-may-call-the-api)). A rejected token never reaches
  a function, so without this the browser hides the 401 from the page and the app can not tell
  that the session ended.

Functions read `auth.principal(event)`. If a function is ever reached without the authorizer,
that call refuses the request rather than falling back to anything the caller sent.

### The browser's session

A token in `localStorage` is readable by every script that runs in the page. One injected
script (a dependency gone bad, a field that is displayed without escaping) can send it to
another machine, where it works until it expires. So the web app does not hold the token:

```
POST /api/users/login  {"email": ..., "password": ..., "session": "cookie"}

200  {"userId": ..., "name": ..., "role": ..., "expiresAt": ...}          (no token)
Set-Cookie: __Host-session=<token>; Path=/; Max-Age=28800; HttpOnly; SameSite=Strict; Secure
```

| Part of the cookie | What it prevents |
|---|---|
| `HttpOnly` | Scripts can not read it, so an injected script has nothing to carry off. |
| `Secure` | It is never sent over plain http. |
| `SameSite=Strict` | The browser does not send it with a request that another site started. |
| `__Host-` in the name | Browsers accept such a cookie only over https, for exactly this host and `Path=/`: no other host or page can plant one or replace it. |
| `Max-Age` | It runs out with the token inside it. |

**One address.** A browser sends such a cookie reliably only to the site the page itself came
from. With the pages on one host and the API on another it would be a third-party cookie, which
Safari and Firefox block or isolate. So the stack now serves both: a CloudFront distribution
with the built frontend (from a private bucket) at `/` and the API at `/api/*`.

**The API did not change.** API Gateway's authorizer still reads the `Authorization` header and
knows nothing about cookies. A small function at the distribution (`backend/edge/api_request.js`,
a CloudFront Function) is the one place where the cookie becomes that header:

1. `/api/bookings` becomes `/bookings`.
2. A request that sends its own `Authorization` header is passed on as it is: that is a
   program, and nothing a browser attaches by itself is involved.
3. Any other request that changes something (not `GET`, `HEAD` or `OPTIONS`) must name the site
   as its `Origin`, or it is answered `403 CROSS_SITE` there and then.
4. The session cookie, if there is one, is written into the `Authorization` header.
5. No cookie is passed on to the API.

Alternatives that were not taken: a request authorizer that reads the cookie itself would have
needed a second way in for programs, and API Gateway caches such an authorizer's answer by
headers that must all be present. Keeping the token authorizer and translating in front of it
left the authorizer, its cache, every function and every existing test as they were.

**Requests from other sites.** A header has to be added by code; a cookie is attached by the
browser on its own, also to a request that a page on another site makes the browser send. Two
independent things stand in the way: `SameSite=Strict`, enforced by the browser, and rule 3,
enforced at the distribution. Rule 3 also covers a browser that is not signed in: without it
another site could submit a sign-in form here and leave its visitor signed in to an account of
that site's choosing.

**The API's own address still exists** (`<id>.execute-api.<region>.amazonaws.com`), for programs.
It ignores cookies: a request there is authenticated by the header or not at all.

**Signing out** (`POST /users/logout`) answers with the same cookie, emptied and expired. The
token itself is not cancelled, because the server keeps no list of tokens; it was never anywhere
but in that cookie. A new password, or a password reset, ends every session of the account and
takes the cookie back in the same answer.

**What the page still remembers** is who signed in (name, email, role), in `localStorage`, to
draw the navigation bar. It grants nothing: the first request the server refuses clears it.

**What the pages may load.** The cookie keeps an injected script from taking the token; it does
not keep one from acting while the page is open. The distribution therefore sends a content
security policy with every page: scripts only from the site itself and none inline, connections
only to the site and the photo bucket, no plugins, no framing, plus `Strict-Transport-Security`.

**On a development machine** there is no https, and a browser refuses both `Secure` and the
`__Host-` prefix over plain http. There the cookie is called `session` and is not marked
`Secure`; the dev server passes `/api` on to the local API, which applies the same five rules
to a path under `/api` (`local/server.py`, `front_door`) and ignores cookies on any other path,
as API Gateway's own address does.

### Passwords and guessing

Passwords are hashed with scrypt (N=2¹⁴, r=8, p=5, one of the settings OWASP lists) and a
16-byte salt. The parameters are stored in each hash, so they can be raised later; a hash with
old parameters, or one of the original SHA-256 hashes, is replaced when its owner next signs in.
The four functions that hash (register, sign in, change a password, set one from a reset link)
run with 1 GB of memory, because a function's CPU share follows its memory setting.

A sign-in attempt is counted against the account **before** the password is checked, with a
conditional write. Forty guesses sent at the same instant get five answers between them; the
rest are refused without being evaluated. A wrong password and an unknown email get the same
answer after the same hashing work.

### Recovering an account and confirming an address

Two things are done with a link sent by mail: choosing a new password, and confirming that an
email address belongs to whoever registered it. Both use the same mechanism.

**The link.** `https://<web app>/reset-password#token=<userId>.<secret>` (or `/verify-email`).
The secret is 32 random bytes. The token sits after the `#`: a browser keeps that part of an
address to itself, so it is not sent to whatever serves the web app and does not appear in that
server's access log. The page reads it, takes it out of the address bar, and posts it to the API.
Because nothing happens until the page's script runs, a mail scanner that only fetches the
links it finds does not use the link up.

**What is stored.** The account item keeps the SHA-256 of the secret and the epoch second it
stops working (30 minutes for a reset, 24 hours for a confirmation), never the secret. Reading
the table gives nobody a usable link. A fast hash is enough here, unlike for passwords: the
secret has 256 random bits, so there is nothing to guess. An account holds at most one link of
each kind; asking again replaces it.

**Using it once.** The token is used up by a single conditional write: "the stored hash is this
token's and it has not run out", and the same write removes it. Of two uses at the same moment
one finds it gone. A link that is wrong, edited, of the other kind, for another account, used or
out of date gets one answer, `400 INVALID_LINK`, that does not say which.

**Asking for a reset** (`POST /users/password-reset`) must not tell who has an account:

* there is one answer, `202`, whether the address is unknown, has an account, has used up its
  mails, or the mail service refused the message;
* the answer is given no sooner than one second after the request arrived, whatever the function
  had to do, so its duration does not tell either. (Sign-in hides the same difference by hashing
  for an account that does not exist; here the difference is a call to the mail service, which
  can not be imitated, so the function waits instead.)

**How many mails.** Three reset mails and three confirmation mails per account per hour. The
count is taken first, with a conditional write, and the mail is sent only by a request that got
a place in the count: forty requests at the same moment send three mails. The mail sent at
registration and each change of address count as confirmation mails.

**What a reset does**, in the one write that uses the token up: stores the new password (same
rules and hashing as at registration), raises the token version so every existing sign-in ends,
clears the wrong-password count, and marks the address confirmed, since the link arrived there.

**A new address.** Changing the email address in the profile needs the current password, makes
the account unconfirmed, and mails a link to the new address. The same transaction replaces the
confirmation link and removes any reset link, so nothing mailed to the old address works any
more. The password is required because a reset link goes to whatever address the account has:
without it, a borrowed session could be turned into the account for good by changing the address
and asking for a reset. Accounts made before this change have no confirmation mark and count as
unconfirmed; they sign in as before and can ask for the mail.

**Whether an unconfirmed account may book** is a deployment setting (`REQUIRE_VERIFIED_EMAIL`):
on by default where a sender address is configured, off where it is not, because without mail
nobody could ever confirm. When on, booking and joining a waitlist answer
`403 EMAIL_NOT_VERIFIED`; reading, cancelling and everything else work.

The booking function reads the mark from the account at the moment of the request. The
authorizer already loads the account for every token and could pass the mark along for free, but
its answer is cached for five minutes: someone who has just opened the link in their mail would
be told for up to five minutes that they had not, which is the one moment this matters. One
strongly consistent read per booking, and only where the setting is on, buys an answer that is
true now.

**Sending.** `common/mail.py` hands a plain-text message to Amazon SES, from the address given
at deployment (`-c mailFrom=...`); no address is in the repository. The four functions that send
may use `ses:SendEmail` from that address only. Without a sender nothing is sent: the log says
so with the subject and a shortened recipient, never the text, because the text is the link. The
mails contain nothing the user typed (no name), so registering with someone else's address can
not make the system deliver a message of the registrant's choosing.

### Which pages may call the API

The stack's own web app does not need this permission for the API: its pages call `/api` of the
address they came from, which is not a cross-origin request. Its address is nevertheless the
first allowed origin, because the pages upload photos straight to the photo bucket, and it is
where the links in mails point. Pages served somewhere else can be allowed in addition
(`-c webOrigin=https://app.example.com`, several separated by commas); they call the API at its
own address with a token, since the session cookie belongs to the stack's site. The list is
applied in four places that used to say "any origin":

| Where | With one origin | With several |
|---|---|---|
| Answers from the functions (`common/http.py`) | that origin | the request's `Origin` if it is on the list, otherwise the first; `Vary: Origin` |
| Preflight (`OPTIONS`), answered by API Gateway | that origin | the same rule, from the template CDK generates |
| API Gateway's own 4XX/5XX answers | that origin | always the first: a gateway response can only carry a fixed value |
| The photo bucket's CORS rule | that origin | all of them |

An origin that is not on the list is never named and there is no `*`; a browser on any other
page reads the answer as a refusal. The functions compare the whole origin, not a prefix.

**Without the setting, the stack's own site is the only allowed origin.** No other website can
call the API from a browser. (The local server allows `http://localhost:5173`, the frontend's dev
server.) No answer carries `Access-Control-Allow-Credentials`, so even an allowed origin can not
make a browser send the session cookie across sites.

CORS decides which pages a browser lets read an answer. It is not what protects the API: a
request without a valid token is refused whatever its origin.

### Who may do what

| | Owner | Admin | Anyone signed in | Not signed in |
|---|---|---|---|---|
| Book, join a waitlist | as themselves¹ | as themselves¹ | as themselves¹ | no |
| Read, cancel, dismiss a booking | yes | yes | no | no |
| Check in | yes (with the code, if required) | yes, without the code | no | no |
| Accept a waitlist offer | yes | no | no | no |
| List bookings | their own | anyone's, or by room | no | no |
| Read an account | their own | yes | no | no |
| Change an account | their own; a new email or password needs the current password | no | no | no |
| Ask for the confirmation mail again | yes | no | no | no |
| Ask for a reset link; use a link from a mail | | | yes | yes |
| Create a space | | | yes | no |
| Change or delete a space, its photo, its check-in setting | its creator | yes | no | no |
| Dashboard | | yes | no | no |
| Read spaces, availability, reviews | | | yes | yes |

¹ Where the deployment requires a confirmed email address, only with one. Admins are not exempt.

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
| A reset is asked for an address without an account | The same `202` as for one with an account, after the same second. No mail. |
| Forty reset requests for one account arrive together | Three mails. All forty get the same answer. |
| A reset link is used | New password; every existing sign-in ends (within the authorizer's cache period); the wrong-password count is cleared; the address counts as confirmed. |
| The same link is used eight times at the same moment | One request succeeds and its password is the one stored; seven get `INVALID_LINK`. |
| A link is used again, after its time, edited, or for another account | `400 INVALID_LINK`, one answer for all of them. |
| A second link is asked for | The first one stops working. |
| The email address is changed | Needs the current password. The account is unconfirmed again, a link goes to the new address, and links mailed to the old one stop working. |
| An unconfirmed account books where confirmation is required | `403 EMAIL_NOT_VERIFIED`; nothing is written. It can still read. |
| The link in the confirmation mail is opened | The account may book at once, with the sign-in it already has. |
| The stack has no sender address | Accounts are created unconfirmed and may book; reset and confirmation requests are answered as usual and send nothing. |
| The mail service refuses a message | Registration and reset requests answer as if it had been sent; "send it again" answers `503 MAIL_UNAVAILABLE`. |
| A page from an origin that is not configured calls the API | The answer names a configured origin, so the browser does not let that page read it. |
| One user asks for twelve rooms at twelve times, all at once | Three bookings. |
| One user asks for twelve rooms at the same time, all at once | One booking. |
| A request that broke a limit also asked for a free slot | Nothing is written: the slot stays free. |
| A booking is retried with the same `Idempotency-Key` | Counted once. |
| Sixty code guesses for one booking arrive together | Five are evaluated; after that even the right code is refused, and staff must check the user in. |
| Nobody enters the code | The booking is released at the deadline like any no-show. |
| A display's key leaks | The owner replaces it; codes from the old key stop working at once. |

## Testing

43 tests were added for sign-in, check-in codes and limits (`python -m pytest tests` in `backend/`
runs all 239). As before they run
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

### Recovery, confirmation and origins

29 more tests (135 in total) cover the later change, again through the synthesized route table
and the authorizer. Mail goes to an in-process mailbox that stands in for SES, and the tests
read the links from it.

| File | What it shows |
|---|---|
| `test_recovery.py` | A reset from the mailed link works, and the old token, the old password and a lock-out stop applying. A link works once, also when used eight times at the same moment; it expires; a wrong, edited, foreign, used or old link gets one answer. Asking for a reset answers identically (status, headers, body, and not before the fixed time) for a known and an unknown address, when the allowance is used up and when the mail is refused, and sends nothing for the unknown one. Forty simultaneous requests send three mails. The table holds hashes and never a token, and no answer shows them. Without a sender nothing is sent and the log shows neither link nor address. Registration mails a link that confirms the address; it can be sent again a limited number of times; a new address needs the password, is unconfirmed, and kills the links mailed to the old one. An account from before signs in unconfirmed. Where confirmation is required an unconfirmed account can not book or join a waitlist but can read, and can book the moment the link is opened. |
| `test_cors.py` | With one origin every answer names it and nothing else: a normal answer, a refusal by a function, a 401 before any function ran. With several, a function names the asking origin only if it is on the list, and a gateway refusal names only the first. Every route of the stack is called with and without a token from a foreign origin, `*` and `null`: none is ever allowed. The synthesized template has no `*` left in the preflight methods, the gateway responses or the bucket. |
| `test_auth.py` | The public list now has ten routes, each added with its reason. |

The frontend has 20 more tests (35): reading the token from a link, when the reminder is shown,
and the four pages rendered the way the app renders them, including that a confirmation link is
posted once although React runs effects twice in development, and that the token is taken out of
the address bar.

40 deliberate faults were tried against these tests, one at a time (38 in the backend, two in
the frontend). 37 failed a test as they should. One passed because the assertion compared the
answer with the list it was meant to check, and was rewritten until the fault failed it. Two
passed for a good reason: a wrong reset link is refused twice, by a cheap comparison before the
password is hashed and by the conditional write, so a fault in only one of the two does not
show. A fault in both does, and so does a write without its condition as soon as one link is
used twice at the same moment.

### The browser's session

19 more backend tests (`test_session.py`, 258 in total) and 16 more in the frontend (54).

| File | What it shows |
|---|---|
| `test_session.py` | Signing in as the web app does gives a cookie with every attribute in the table above and an answer without a token; a program still gets the token and no cookie; a wrong password sets nothing. On AWS the cookie is `Secure` and `__Host-`, and a cookie never outlives its token. The cookie signs requests under `/api` and means nothing at the API's own address. Only the session cookie counts, and only with a token this server signed. The function behind a route never sees a cookie. A change is refused from no origin, another origin, and origins that merely contain the site's name, with or without a session, so another site can not sign its visitor in here either. A caller with its own token is not asked for an origin. Signing out, a new password and a password reset each take the cookie back, and the old cookie is refused afterwards. The local server treats `/api/...` as the site and any other path as the API, over real HTTP. The synthesized stack: one distribution, the pages from a bucket that only it can read, `/api/*` to the API's stage with nothing cached and the edge function in front, and a content security policy without `unsafe` or `*`. |
| `frontend/src/__tests__/edge.test.js` | The two CloudFront functions, loaded from the files the stack deploys: the prefix comes off only as a whole path part; the cookie becomes the header; no cookie is ever passed on; only the `__Host-` name counts; a caller's own header is left alone; changes need the site's origin and are refused for six kinds of other origin; reads are not asked for one; every page address loads the single page and files are left alone. |
| `frontend/src/__tests__/api.test.js` | The web app sends no token and no header of its own, asks for the session as a cookie, stores nothing but who signed in, and on a refused session or a sign-out forgets that and has the server expire the cookie, also when the server can not be reached. |

30 deliberate faults were tried (15 in the backend, 4 in the stack, 11 in the edge functions and
the frontend): each cookie attribute dropped or weakened, the token left in the answer, the
cookie accepted under a plain name or at the API's own address, the origin check removed or
loosened to "contains", cookies passed on, the cache turned on for `/api`, the bucket made
public, inline scripts allowed, and so on. 29 failed a test. The one that did not (`/api`
matched as a prefix instead of a path part, in the local server only) changes no answer: the
path it lets through matches no route.

The edge functions run in CloudFront's own JavaScript runtime, which the tests do not have;
they are run there by the checks in [On AWS](#on-aws).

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
* **The slowest bookings got slower, and why.** The median of the contention check is close to
  the run before authentication (137 ms then), but p99 went from 282 ms to 1,888 ms. A new
  container's first request took 1.3 to 1.5 s, and with the authorizer in front twice as many
  requests met one. Building the clients while a container starts, and 512 MB functions, brought
  the same check to a p99 of 293 ms; the measurements are in
  [backend/bench/LOAD_TEST.md](backend/bench/LOAD_TEST.md#cold-starts).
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

### The site and the session cookie

A second deployment on 2026-12-23, after the account's limit had been raised to 1,000 concurrent
executions: the stack with the distribution in front, the built frontend published to it, and
`python -m bench.live_check <api url> --site <site url>`. Raw results:
`backend/bench/results/aws/checks-site-and-cookie.json`.

| Check | Result on AWS |
|---|---|
| `/`, `/bookings`, `/spaces/<id>`, `/reset-password` at the site's address | each answered with the page (200, `text/html`) |
| An API route that does not exist, under `/api` | the API's own refusal in JSON, not a page |
| Headers on the page | the content security policy, `Strict-Transport-Security`, `X-Frame-Options: DENY` |
| Sign in through the site with `"session": "cookie"` | 200, no token in the answer, `Set-Cookie: __Host-session=...; HttpOnly; Secure; SameSite=Strict; Path=/` |
| Read with the cookie / without it | 200 / 401 |
| The same cookie sent to the API's own address | 401: API Gateway does not look at cookies |
| A program's token sent through the site | 200 |
| Change the profile with the cookie: no `Origin`, another site's `Origin`, the site's own | `403 CROSS_SITE`, `403 CROSS_SITE`, 200 |
| Book and cancel with the cookie | 201, the booking belongs to the signed-in user; 200 |
| Sign out | 200 and the cookie comes back empty with `Max-Age=0` |
| The list of spaces, median of 15 | 90 ms at the API's address, 130 ms through the site |

The page was also opened in Chrome at the deployed address. It rendered with its fonts and
pictures; a script element inserted into it did not run and a `fetch` to another site was
blocked, both by the policy; `document.cookie` was empty after signing in on the local build of
the same code, and `localStorage` held the user's name and nothing else. The first look found
one thing the policy broke: the stock picture for rooms without a photo was a link to another
site. The stock pictures are now files of the frontend, and the policy names no third party
for images.

The other checks ran again in the same deployment and gave the outcomes in the table above
(401s and 403s as before, 20 of 20 slots with one winner, 10 of 10 idempotent, the limits held,
five of five no-shows released 2 to 48 s after the deadline, median 40 s, the old token refused
303 s after a password change). Two numbers moved, for reasons that have to do with the
account, not the change:

* **No request was refused by the platform.** With ten executions half of the contention
  check's requests were turned away and sent again; with 1,000 all 1,000 were answered the
  first time.
* **The slow end of that check is slower: p50 161 ms, p95 679 ms, p99 1,050 ms.** Fifty clients
  arriving together now get fifty containers started for them instead of ten, and each start
  costs its 0.6 to 0.9 s once (see the cold-start table in
  [backend/bench/LOAD_TEST.md](backend/bench/LOAD_TEST.md#with-the-limit-raised-to-1000)). The
  run was the first traffic the deployment saw after an update had replaced its containers.

What the extra hop costs is the 40 ms in the last row of the table, from one laptop: the request
goes to CloudFront and from there to API Gateway instead of to API Gateway directly.

### Real mail, and a person in a browser

The same day the stack was deployed again with a sender (`-c mailFrom=...`, which also turns on
the requirement of a confirmed address). The account's mail service was in its sandbox, so one
address verified there served as the sender and as the only possible recipient, and its owner
did the parts that need a person.

| Step | What happened |
|---|---|
| Register that address through the site | 201, `verificationMailSent: true`; the mail service accepted the message |
| The mail | arrived; its owner found it about a quarter of an hour after it was sent (where in the mailbox was not recorded) |
| Open the link in it | the deployed page loaded at `/verify-email`, the API answered 200, the account was confirmed and the stored hash was gone |
| Open the same link again, five seconds later | `400 INVALID_LINK` |
| Ask for a reset link | 202 |
| Open that link, choose a new password | 200; the account's token version went from 0 to 1 |
| Sign in on the site with the new password, in Chrome | signed in; `document.cookie` empty, `localStorage` holding the name and nothing else |
| As that person: create a room, book a slot, see it under My Bookings, cancel it | each worked on the deployed site |
| The rebuilt web app, published to the same site, as that person: pick a day and a half hour on the timeline, confirm in the dialog, find the ticket with its countdown, cancel in the dialog | each worked; every picture came from the site itself, and a picture from another host was blocked by the policy |
| Register an address the sandbox will not deliver to | 201, `verificationMailSent: false`; the log line says `MessageRejected` and names no recipient |
| That account: sign in, read, book, ask for the mail again | 200, 200, `403 EMAIL_NOT_VERIFIED`, `503 MAIL_UNAVAILABLE` |
| Reset requests on warm functions: six for unknown addresses, one for the known one with a real mail sent | 1.08 to 1.17 s, and 1.12 s |

Two things the table should not be read as. The rooms, the booking and the cancellation were
done with the pages' own controls, but pressed by a script in the page, not by a hand on a
mouse. And the first reset request, which met a function that had not run yet, took 2.7 s: the
one-second floor hides the difference between a known and an unknown address only once the
functions are warm.

### Room photos, the next day

One thing had been left untried on the deployed site: uploading a room's photo. Tried on
2026-12-24, it turned up a defect that no local run could show.

Storing the photo worked: the upload address was at the bucket's regional host, the bucket
answered the site's preflight and refused another site's, and the file arrived. Showing it did
not. The two functions that list rooms signed the address for reading a photo with the client's
defaults, which name the bucket's global host; for a bucket that is new, S3 answers that host
with a redirect to a third one. The command-line check followed the redirect and got the
picture. Chrome, holding the page to its content security policy, refused the redirect's
target, and the page fell back to its stock picture without a word: nothing looked broken.

All three functions now make their addresses in one place (`common/photos.py`), for the
bucket's regional host and with Signature Version 4, and the policy names that one host. After
redeploying, the room's card in Chrome showed the uploaded file from the bucket, a `PUT` from
the page to the bucket was let through by the policy and answered by S3, and a `PUT` to another
host was blocked. Four tests hold this in place, one of them comparing the host of every
address the API hands out with the host in the synthesized policy.

Not done: the upload through the web app's own form on the deployed site. The steps it takes
were made one by one, the signed upload from a program that sent the site's origin.

## Limits

* **A code can be relayed.** Someone at the door can read it to someone who is not.
* **The display key sits in a browser's storage.** Whoever can open the display's developer tools
  can copy it. Replacing the key is the remedy.
* **Locking an account after five wrong passwords lets a stranger lock someone out** for 15
  minutes by guessing on purpose. The alternative was unlimited guessing.
* **One shared signing key.** The authorizer could sign tokens as well as verify them. A key
  pair would remove that, at the price of a KMS key or a packaged cryptography library; Python's
  standard library has no asymmetric signatures.
* **A script that gets to run in the page can still act as the user while the page is open.**
  The cookie keeps it from taking the session away with it, and the content security policy
  keeps scripts from other places and inline scripts from running at all, but a flaw in the
  app's own code that let one run would leave it free to call the API from inside the page.
* **Signing out does not cancel the token.** It empties the cookie, which is the only place the
  token was. A copy taken some other way (from a program that signed in at the API's address)
  works until it expires or the password changes.
* **The API keeps its own address**, open to anyone with a token. Nothing forces traffic
  through the distribution, so rules added there (a firewall, say) would not cover it.
* **The session cookie has only been used in Chrome.** On a development machine it relies on
  the browser accepting a cookie over plain http for `localhost`; Safari was not tried.
* **The fonts are still fetched from a third party** (Google Fonts), which therefore sees each
  visitor's address; it is the one other host the policy lets the pages load from.
* **Tokens last eight hours and are not refreshed**, and revocation takes up to the authorizer's
  cache period. That includes a password reset: a stolen session survives it by up to five
  minutes.
* **Throttling is global, not per client.** Sign-in, registration, setting a password from a
  link and confirming an address are each limited to 20 requests a second in total, asking for a
  reset link to 5; there is no per-address limit, so one client can use up everyone's allowance.

On recovery, confirmation and origins:

* **Mail was sent to one address, from that same address.** That is all a sandboxed mail
  account allows. The sender was a free-mail address, which the mail service may send from but
  can not sign for, so receiving servers have reason to distrust the message; a deployment for
  other people needs a domain of its own.
* **A new SES account is in the sandbox**: it delivers only to addresses that were verified in
  SES by hand, 200 a day. Until production access is granted, the confirmation mail of an
  ordinary user is refused (the account is created, unconfirmed, and the log says so), and
  where confirmation is required that user can not book.
* **Deliverability is not handled.** The stack sets up no SPF, DKIM or DMARC for the sender's
  domain and does not listen for bounces or complaints. A mistyped address never confirms, and
  nobody is told why.
* **Mail is sent while the request waits**, without a queue and without a retry. A slow mail
  service slows registration; a refused message is lost and the user has to ask again.
* **The one-second floor hides the timing only while the work stays under it.** A mail service
  that takes longer than that for one request shows through. The difference was not measured on
  AWS. `bench/live_check.py` (`recovery`) reports both durations.
* **Registration still tells whether an address has an account** (`409 EMAIL_TAKEN`). The reset
  request does not add a second way to find out; it does not remove the first.
* **The system can be made to mail a stranger**: one confirmation mail per registration, three
  reset mails an hour per account. The text is fixed, and the count is bounded by the throttles
  above, not by a CAPTCHA.
* **Someone can still register another person's address.** The account stays unconfirmed, and
  its real owner can take it over with a reset, but can not simply register.
* **The links open pages of the web app** (`/reset-password`, `/verify-email`). Whatever hosts
  the app must serve it for those paths, as it already must for `/display/<id>`; a plain S3
  website answers them with 404 unless `index.html` is also its error document.
* **Only the newest link works.** Of three mails requested in a row, two carry dead links.
* **The old address is not told** when an account moves to a new one.
* **With several origins, API Gateway's own refusals name only the first.** A page served from
  the second origin can not read a 401 or a throttling answer; it sees a failed request and does
  not know that its session ended.
* **The confirmation requirement is checked when booking and joining a waitlist, nowhere else.**
  An account that changes its address keeps its bookings and may still accept a waitlist offer.
  Admins are not exempt, and accounts that existed before have to confirm once.
* **In an account that can not create IAM roles** (`sharedRoleArn`) the stack can not grant the
  permission to send mail; the shared role must already have it.
* **`bench/live_check.py` registers about seventy accounts with addresses that do not exist.**
  Against a deployment with a sender each would be sent a mail that bounces, and where
  confirmation is required most of its checks would be refused. Run it without `mailFrom`.
* **Admins are made by editing the Users table**, as before.
* **The limits are constants** (environment variables), the same for every space and every
  non-admin user.
* **Bookings made before this change are not counted** against their owners' limits.

## Running it

Locally, as described in the first document. The demo accounts are `demo-user@example.com` and
`demo-admin@example.com`, password `password`. To try the check-in code: sign in as the admin,
open a room, choose *Require code*, and open the display link in another window.

The frontend calls the API under `/api` of its own address. `npm run dev` serves it on
`http://localhost:5173` and passes `/api` on to the local server on port 3000 (another target:
`API_TARGET=http://localhost:3001 npm run dev`). Use Chrome or Firefox: the local session cookie
relies on nothing a browser refuses over plain http, but Safari has not been tried.

The local server prints every mail it would send, so a reset or confirmation link can be copied
from its terminal. The links point at `http://localhost:5173`; start the server with
`WEB_ORIGINS=http://localhost:5174` if the frontend runs elsewhere, and with
`REQUIRE_VERIFIED_EMAIL=true` to try the booking requirement (the demo accounts are confirmed).

On AWS the stack creates the site next to the API; the built frontend is put there with one
more command. An existing deployment's accounts keep working: their passwords are re-hashed as
they sign in, and they count as unconfirmed until they open a confirmation link.

```
# mailFrom              the sender, an address verified in Amazon SES (or one of a verified domain)
# requireVerifiedEmail  optional; default: true with mailFrom, false without
# webOrigin             optional; pages served elsewhere that may also call the API, comma-separated
npx cdk deploy -c mailFrom=no-reply@example.com
python tools/publish_site.py
```

The deployment prints `SiteUrl`, the address of the web app; links in mails point there, and
only its pages may call the API from a browser. Without `mailFrom` no mail is sent and nothing
depends on a confirmed address. The stack refuses to synthesize `requireVerifiedEmail=true`
without `mailFrom`.

With `mailFrom`, booking requires a confirmed address unless told otherwise, and confirming
depends on mail arriving. For a first deployment add `-c requireVerifiedEmail=false`, register,
and see the confirmation mail arrive before leaving the requirement on: with SES still in its
sandbox, or a role that may not send, nobody new could book.
