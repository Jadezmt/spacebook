# SpaceBook

[![CI](https://github.com/Jadezmt/spacebook/actions/workflows/ci.yml/badge.svg)](https://github.com/Jadezmt/spacebook/actions/workflows/ci.yml)

A web app for booking shared rooms: study rooms, meeting rooms and gym slots, in half-hour
blocks. You check in when you arrive; if you don't, the room is released and offered to the next
person on the waitlist. React frontend, serverless backend on AWS.

| | |
|---|---|
| ![Home](docs/screenshots/board.jpg) | ![Rooms](docs/screenshots/rooms.jpg) |
| ![Picking a time](docs/screenshots/room.jpg) | ![My bookings](docs/screenshots/bookings.jpg) |

## Features

- Book, cancel and check in. No-shows are released five minutes after the start.
- Waitlist: when a room frees up, the next person gets ten minutes to take it.
- A live board of rooms that are free right now, and a day timeline for each room.
- Accounts with email confirmation and password reset. Rooms can require a check-in code shown
  on a screen by the door.
- Limits per person (four hours a day, three bookings at a time).
- Admins manage rooms and see a usage dashboard.

## Stack

React and Vite on the frontend. Python 3.12 on AWS Lambda behind API Gateway, DynamoDB for
storage, SNS/SQS and DynamoDB Streams for events, EventBridge Scheduler for timers, S3 and
CloudFront for the site. Everything is defined with AWS CDK (TypeScript).

## Results

- Under contention the original check-then-write booking let 2,570 bookings into 100 slots.
  With one DynamoDB transaction per booking it lets in exactly 100.
- Load test on AWS: 1,200 requests per second, 190,500 requests, no errors, p99 under 200 ms.
- 441 automated tests (263 backend, 178 frontend) run in CI on every push.

## Run it locally

Needs Node 20+, Python 3.12 and Docker. No AWS account required.

```bash
docker run -d --name spacebook-ddb -p 8000:8000 amazon/dynamodb-local -jar DynamoDBLocal.jar -inMemory -sharedDb

cd backend
npm install && npx cdk synth -q
pip install -r requirements-dev.txt
python -m local.server --fresh        # API on :3000 with demo data

cd ../frontend
npm install && npm run dev            # http://localhost:5173
```

Sign in as `demo-user@example.com` or `demo-admin@example.com`, password `password`.

Tests: `python -m pytest tests` in `backend/`, `npm test` in `frontend/`.

## Deploy to AWS

```bash
cd backend
npx cdk bootstrap                  # first time only
npx cdk deploy
python tools/publish_site.py       # builds the frontend and uploads it
```

The deploy prints the site URL. Optional settings (`-c mailFrom=...` to send mail,
`-c alarmEmail=...` to receive alarms) are described in the docs below.

## Docs

- [BOOKING_LIFECYCLE.md](BOOKING_LIFECYCLE.md): how booking, release, waitlist and counters work, and how they were tested
- [ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md): sign-in, sessions, check-in codes, per-person limits
- [OPERATIONS.md](OPERATIONS.md): logs, metrics, alarms and what to do when one fires
- [backend/bench/LOAD_TEST.md](backend/bench/LOAD_TEST.md): the load test and its results
- [docs/API.md](docs/API.md): endpoints and AWS resources
- [docs/DESIGN_NOTES.md](docs/DESIGN_NOTES.md): why it is built this way

Room photos are from [Unsplash](https://unsplash.com/license).
