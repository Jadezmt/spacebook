# SpaceBook

[![CI](https://github.com/Jadezmt/spacebook/actions/workflows/ci.yml/badge.svg)](https://github.com/Jadezmt/spacebook/actions/workflows/ci.yml)

Book a study room, a meeting room or a gym slot by the half hour, check in at the door, and
hand the room to the next person in line if you do not show up. A React web app on a serverless
AWS backend (Lambda, DynamoDB, API Gateway, CloudFront), built so that its claims can be checked:
every number below comes from a test or a measurement in this repository.

| | |
|---|---|
| ![What is free right now](docs/screenshots/board.jpg) | ![Every room with its day](docs/screenshots/rooms.jpg) |
| The home page: what is free right now, updating by itself | Every room with its day in miniature; search, filters, "Surprise me" |
| ![A room's day](docs/screenshots/room.jpg) | ![Bookings as tickets](docs/screenshots/bookings.jpg) |
| A room's day: click or use the arrow keys, several half hours at once | Bookings as tickets, counting down to check-in |

## What it does, and how that was checked

* **No slot is ever held by two bookings.** Checking and then writing let 2,570 bookings into
  100 slots under contention; one transaction with an item per slot lets in exactly 100.
  [BOOKING_LIFECYCLE.md](BOOKING_LIFECYCLE.md)
* **No-shows are released and the waitlist is offered the room**, by a timer per booking with
  a reconciler behind it, and counted exactly once although messages arrive more than once.
* **1,200 requests a second on AWS**: 190,500 requests, none refused, none failed, p99 under
  200 ms. A 1.9 s p99 was traced to cold starts and brought to about 0.3 s.
  [backend/bench/LOAD_TEST.md](backend/bench/LOAD_TEST.md)
* **Sign-in without a token in the page.** An authorizer that refuses by default, a session
  cookie scripts can not read, a content security policy, check-in codes on a door display,
  per-person limits enforced inside the booking's transaction.
  [ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md)
* **Someone is told when it breaks.** Structured logs, 10 metrics, 15 alarms, tracing, and a
  staged incident in which three alarms fired, the cause was repaired and the lost work was
  put back. [OPERATIONS.md](OPERATIONS.md)
* **441 automated tests** (263 backend against DynamoDB Local, 178 frontend) run with the
  linters and a synthesis of the stack on every push
  ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

Each document ends with what was not verified and what is still missing.

## Two questions worth asking

**Is this over-engineered for booking a room?** The problem is small; three guarantees are not,
and each piece of machinery is there for one of them, with a measurement of what happens without
it ([BOOKING_LIFECYCLE.md](BOOKING_LIFECYCLE.md)):

* *No slot is ever held by two bookings.* Checking and then writing let 2,570 bookings through
  where 100 fit. One item per slot, written in the same transaction as the booking, lets through
  exactly 100.
* *Every deadline is applied, once, without scanning.* A job that scans the table costs more
  with every booking ever made; a timer per booking, with a reconciler behind it, costs in
  proportion to the bookings that are actually due.
* *Counters are right although messages arrive twice.* A marker written with the increments
  makes a redelivered event change nothing.

A relational database would give the first with a unique constraint and the second with one
indexed query, on a single server, with far less to build. What is here is how to get the same
guarantees from DynamoDB and Lambda, which have neither. Where it is more than the problem needs:
one function per route is a packaging choice (a single function behind a router would behave the
same and start cold less often), and eight tables could be fewer.

**Why not Cognito?** For a product with real users, use it, or another managed service: storing
passwords is a liability better not held, and a managed service brings what this does not have and
should not grow on its own (multi-factor sign-in, federation, breached-password checks). The
sign-in here was written to learn what the managed service does: salted hashing with stored
parameters, signed tokens that expire and can be revoked, an authorizer that refuses by default,
attempt limits that hold when guesses arrive together, reset links that work once
([ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md)). Moving to Cognito would replace the sign-in
functions and the authorizer; the functions behind it read the caller from the authorizer's
context and would not change, nor would the rules about who may touch what.

## Tech Stack

| Layer        | Technology                          |
|--------------|-------------------------------------|
| Frontend     | React (Vite), served from a private S3 bucket through CloudFront |
| Front door   | Amazon CloudFront: the web app at `/`, the API at `/api`, one address |
| API Layer    | AWS API Gateway (Lambda Proxy)      |
| Compute      | AWS Lambda (Python 3.12)            |
| Database     | AWS DynamoDB (with GSI for search, streams, transactions) |
| Messaging    | AWS SNS + SQS, DynamoDB Streams     |
| Timers       | Amazon EventBridge Scheduler        |
| File Storage | AWS S3 (pre-signed URLs)            |
| IaC          | AWS CDK (TypeScript)                |

## Project Structure

```
├── frontend/                # React frontend (Vite); see frontend/README.md
│   ├── src/
│   │   ├── pages/           # One file per screen: the board, rooms, a room's day, bookings, ...
│   │   ├── components/      # Timeline, date strip, ticket, code boxes, dialog, icons
│   │   ├── styles/          # Plain CSS; colours, type and spacing as custom properties in tokens.css
│   │   ├── assets/rooms/    # Stock pictures for rooms without a photo of their own
│   │   ├── *.js             # Logic kept out of the components and unit-tested (slots, availability,
│   │   │                    #   filters, countdowns, the venue's clock, the API client)
│   │   └── __tests__/
│   └── package.json
│
├── backend/                 # AWS CDK + Lambda microservices
│   ├── bin/app.ts           # CDK app entry point
│   ├── lib/spacebook-stack.ts  # Infrastructure stack
│   ├── services/
│   │   ├── common/          # Shared library: slots, booking state machine, waitlist, timers, events
│   │   ├── user/            # User microservice (register, login, profile, update)
│   │   ├── space/           # Space microservice (CRUD, search, photo upload)
│   │   ├── booking/         # Book, cancel, check in, confirm an offer, availability
│   │   ├── waitlist/        # Join, list, leave; promoter fed by the Slots stream
│   │   ├── lifecycle/       # Bookings stream consumer and the per-booking deadline function
│   │   ├── analytics/       # Event consumer and dashboard API
│   │   └── review/          # Reviews
│   ├── edge/                # The two functions CloudFront runs on each request
│   ├── local/               # The whole backend on one machine (DynamoDB Local + stand-ins), dev server
│   ├── tests/               # pytest suite (needs DynamoDB Local)
│   ├── bench/               # Experiments, their results and graphs
│   ├── tools/               # Publishing the web app; one-off migration scripts
│   ├── cdk.json
│   └── package.json
```

## Getting Started

### Prerequisites

- Node.js >= 20
- AWS CLI configured with valid credentials
- AWS CDK CLI (`npm install -g aws-cdk`)
- Python 3.12 with `pip install -r backend/requirements-dev.txt` (tests, tools, the local server)

### Deploying

```bash
cd backend
npm install
npx cdk bootstrap                  # first time only
npx cdk deploy                     # the API, the tables, and an empty site
(cd ../frontend && npm install)
python tools/publish_site.py       # build the frontend and put it in the site's bucket
```

The deployment prints `SiteUrl`: the web app, with the API under `/api` of the same address.
`ApiUrl` is the API's own address, for programs that send a token.

Optional settings, given at deployment (details in
[ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md#running-it) and [OPERATIONS.md](OPERATIONS.md#deploying-it)):

| Setting | Meaning | Without it |
|---|---|---|
| `-c mailFrom=no-reply@example.com` | The sender of password-reset and confirmation mails, verified in Amazon SES beforehand. | No mail is sent |
| `-c requireVerifiedEmail=true\|false` | Whether an account must confirm its email address before it may book. | `true` with `mailFrom`, `false` without |
| `-c alarmEmail=you@example.com` | Who is mailed when an alarm starts or ends. | Alarms go to a topic nobody is subscribed to |
| `-c webOrigin=https://app.example.com` | Pages served somewhere else that may also call the API from a browser (several: comma-separated). | Only the stack's own site |

### Running everything locally

The backend also runs on one machine without AWS (DynamoDB Local plus in-process stand-ins for
streams, timers and the queue); see [BOOKING_LIFECYCLE.md](BOOKING_LIFECYCLE.md#running-it).

```bash
cd backend && npx cdk synth -q && python -m local.server --fresh    # the API on port 3000
cd frontend && npm install && npm run dev                           # the web app on port 5173
```

Open http://localhost:5173. The dev server passes `/api` on to the local API, so the pages
talk to their own address there as they do when deployed.

### The web app

The home page is a board of what is free right now; every room card shows its day in miniature;
a room's page is a 15-day date strip over a row of half-hour cells that can be clicked or walked
with the arrow keys; bookings are tickets with a running countdown to check-in. It uses React
and react-router and nothing else at run time: no UI kit, no icon or animation package. The six
stock pictures of rooms are photographs from [Unsplash](https://unsplash.com/license), kept in
the repository so that the pages load nothing from a third party but their fonts.

## API Endpoints

Every endpoint needs a signed-in caller except the ones marked *public*. A program sends
`Authorization: Bearer <token>` (the token from `/users/login`) to the API's own address. The
web app calls the same routes under `/api` of its own address and is recognised by a session
cookie its scripts can not read. Either way the caller is whoever the token names; requests do
not say who they are for.

### User Service

| Method | Endpoint              | Description         |
|--------|-----------------------|---------------------|
| POST   | `/users/register`     | Register new user (*public*)   |
| POST   | `/users/login`        | Sign in; returns a token valid for 8 hours, or with `"session": "cookie"` sets it as a cookie and returns none (*public*) |
| POST   | `/users/logout`       | Expire the session cookie (*public*) |
| GET    | `/users/{userId}`     | Get a profile (your own; admins: anyone's) |
| PUT    | `/users/{userId}`     | Update your profile. A new email or password needs `currentPassword`; a new password signs every device out; a new email must be confirmed again |
| POST   | `/users/password-reset` | `{email}`: mail a reset link. Always `202`, whether or not the address has an account (*public*) |
| POST   | `/users/password-reset/confirm` | `{token, newPassword}`: set a new password with the token from the link. Signs every device out (*public*) |
| POST   | `/users/verify-email` | `{token}`: confirm an email address with the token from the link (*public*) |
| POST   | `/users/verify-email/resend` | Mail yourself a new confirmation link (three mails an hour) |
| GET    | `/limits?date=`       | What you hold that day, next to what one person may hold |

### Space Service

| Method | Endpoint                        | Description              |
|--------|---------------------------------|--------------------------|
| GET    | `/spaces`                       | List all spaces (*public*)          |
| POST   | `/spaces`                       | Create a space; it belongs to you   |
| GET    | `/spaces/{spaceId}`             | Get space details (*public*)        |
| PUT    | `/spaces/{spaceId}`             | Update a space (its creator or an admin) |
| DELETE | `/spaces/{spaceId}`             | Delete a space (its creator or an admin) |
| GET    | `/spaces/{spaceId}/upload-url`  | Get S3 pre-signed URL (its creator or an admin) |
| PUT    | `/spaces/{spaceId}/presence`    | Require the display's code at check-in, or stop requiring it; returns the display's key |

Query parameters for `GET /spaces`:
- `type` — filter by space type (e.g., `Study Room`, `Meeting Room`, `Gym Slot`)
- `search` — search by name

### Booking Service

| Method | Endpoint                                   | Description                                         |
|--------|--------------------------------------------|-----------------------------------------------------|
| GET    | `/spaces/{spaceId}/availability?date=`     | Slots of the day that are booked or held (*public*) |
| POST   | `/bookings`                                | Book a time range (`Idempotency-Key` header makes retries safe). Where the deployment requires it, only with a confirmed email address |
| GET    | `/bookings`                                | Your bookings. Admins: `?userId=` or `?spaceId=&date=` |
| GET    | `/bookings/{bookingId}`                    | Get a booking                                       |
| PUT    | `/bookings/{bookingId}/cancel`             | Cancel a booking, or decline a waitlist offer       |
| PUT    | `/bookings/{bookingId}/checkin`            | Check in (10 minutes before to 5 minutes after the start), with `{"code": "…"}` where the space requires it |
| PUT    | `/bookings/{bookingId}/confirm`            | Accept a waitlist offer before it expires           |
| PUT    | `/bookings/{bookingId}/dismiss`            | Mark a notification as read                         |

Errors carry a `code`: `SLOT_TAKEN`, `WRONG_STATE`, `EXPIRED`, `CONFLICT`, `NOT_FOUND`, `BUSY`,
`UNAUTHENTICATED`, `FORBIDDEN`, `LIMIT_REACHED` (with a `reason`), `CODE_REQUIRED`, `WRONG_CODE`,
`TOO_MANY_ATTEMPTS`, `EMAIL_NOT_VERIFIED`, `INVALID_LINK` (a link from a mail that is wrong, used
or out of date), `MAIL_UNAVAILABLE`.

### Waitlist Service

| Method | Endpoint                          | Description                                   |
|--------|-----------------------------------|-----------------------------------------------|
| POST   | `/waitlist`                       | Queue for a time range that is taken (same email requirement as booking) |
| GET    | `/waitlist`                       | Your open waitlist entries                    |
| DELETE | `/waitlist/{waitlistId}`          | Stop waiting                                  |

### Reviews and Analytics

| Method | Endpoint               | Description                    |
|--------|------------------------|--------------------------------|
| GET    | `/reviews`             | List reviews (*public*)        |
| POST   | `/reviews`             | Review one of your bookings    |
| GET    | `/analytics`           | Dashboard data (admin only)    |

## AWS Resources

- **DynamoDB Tables**: `SpaceBook-Users`, `SpaceBook-Spaces`, `SpaceBook-Bookings` (stream),
  `SpaceBook-Slots` (stream), `SpaceBook-Waitlist`, `SpaceBook-UserLimits`, `SpaceBook-Reviews`,
  `SpaceBook-Analytics`
- **Secrets Manager**: two generated keys, one that signs sign-in tokens and one that the
  check-in codes are derived from
- **S3 Buckets**: `spacebook-photos-{accountId}`, and a private one for the built web app
- **CloudFront**: one distribution serving the web app and, under `/api`, the API; two small
  functions at the edge (every page address loads the single page; the session cookie becomes
  the `Authorization` header); a content security policy on every page
- **Lambda Functions**: one per API endpoint, plus the API's authorizer, the stream consumers,
  the deadline function, the reconciler and the analytics consumer (37 in total)
- **API Gateway**: Single REST API with CORS for the web app's origin and a token authorizer on
  every route that is not public
- **Amazon SES** (only with `mailFrom`): sends the reset and confirmation mails. The stack does
  not create the sender identity; verify it in SES first
- **SNS + SQS**: analytics events, with dead-letter queues
- **EventBridge Scheduler**: one-time schedules in the `spacebook` group, one per booking deadline
- **CloudWatch**: a log group per function (30 days), 15 alarms that notify the SNS topic
  `SpaceBook-Alarms`, the dashboard `SpaceBook`, and X-Ray tracing

## User Roles

All users are assigned the `user` role by default on registration. The `role` field is backend-controlled and cannot be set by the client.

### Promoting a user to admin

**Option 1: AWS Console**

1. Go to the DynamoDB console and open the `SpaceBook-Users` table
2. Find the user by their `userId` or search by email via the `EmailIndex` GSI
3. Edit the item and change the `role` field from `"user"` to `"admin"`

**Option 2: AWS CLI**

```bash
aws dynamodb update-item \
  --table-name SpaceBook-Users \
  --key '{"userId": {"S": "YOUR_USER_ID"}}' \
  --update-expression "SET #r = :r" \
  --expression-attribute-names '{"#r": "role"}' \
  --expression-attribute-values '{":r": {"S": "admin"}}'
```

Replace `YOUR_USER_ID` with the target user's ID.

The API applies the new role within five minutes without a new sign-in (the authorizer reads
the role from the table and its answer is cached for that long). The user must still **log out
and log back in** for the admin pages to appear, because the browser keeps the role from the
login response.

