# Booking lifecycle: correctness under concurrency

This document describes a rework of how SpaceBook books a room, releases it, hands it to the next
person, and counts what happened. The features are the ones the product already promised
(no double bookings, automatic release of no-shows, a waitlist, an analytics dashboard). The work
is making them hold when many things happen at once and when parts of the system fail.

Who may call the API, proof of presence at check-in and per-user limits came afterwards and are
described in [ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md).

* [What was wrong, and what changed](#what-was-wrong-and-what-changed)
* [Design](#design)
* [Testing](#testing)
* [Results](#results)
* [What only showed up on AWS](#what-only-showed-up-on-aws)
* [Limits](#limits)
* [Running it](#running-it)

## What was wrong, and what changed

| Area | Before | Now |
|---|---|---|
| Booking a slot | Read the room's bookings, then write. Two requests at the same moment both pass the check. | The booking and one item per 30-minute slot are written in a single transaction that requires each slot to be free. |
| Retried requests | A client retry after a timeout made a second booking. | With an `Idempotency-Key` the booking id is derived from the key; a retry returns the first booking. |
| Conflict check | Read every booking the room ever had, on every request. | Reads only the slots being asked for. |
| Checked-in slots | Only `confirmed` bookings blocked a slot, so a slot someone had checked into could be booked again. | Slot items are held until the booking is cancelled or released. |
| No-show release | A function scanned the whole table every two minutes and released with an unconditional write, so it could release a booking the user had just checked into. | One timer per booking; the release is conditional on the booking still being un-checked-in. A reconciler catches deadlines whose timer went missing. |
| Freed slots | Nobody was told. | A waitlist: the first person waiting gets a 10-minute offer, then the next. |
| Analytics events | Published after the write, errors ignored: a failed publish lost the event. | Derived from the table's change stream: a committed change always produces its event. |
| Analytics counters | "Already processed" marker written first, counters updated one by one: a failure in between lost counts for good. | Marker and all counters in one transaction. |

## Design

### Data

```
Bookings   bookingId                      status, startTime, endTime, checkInDeadline, statusHistory, ...   (stream)
           DeadlineIndex (sparse)         deadlineDay + deadlineAt, present only while a deadline is pending
Slots      spaceId + slotStart            state = taken | pending, bookingId, pendingUntil                  (stream)
Waitlist   "<spaceId>#<date>" + sk        Q#<joinedAt>#<id> = a queue entry, U#<user>#<start>#<end> = uniqueness marker
Analytics  metricType + metricKey         counters per dimension, PROCESSED#<eventId> markers
```

A booking covers one or more 30-minute slots. **Holding the slot item is what makes a booking
exclusive**; everything else follows from that.

### Booking

`POST /bookings` writes, in one `TransactWriteItems`:

* the booking, on condition that its id does not exist yet;
* each slot item, on condition that nobody holds it.

DynamoDB applies all of it or none of it. Of any number of simultaneous requests for the same slot
exactly one succeeds; a request for three slots of which one is taken leaves nothing behind.

Before the transaction the function reads the requested slots once and refuses the request if
they are visibly taken. This is an optimisation, not the guarantee: most refusals are for slots
taken long ago, and a read is cheaper and faster than a transaction that is bound to fail
(see [Results](#simultaneous-requests-for-one-slot)).

With an `Idempotency-Key` header the booking id is `uuid5(user, key)`. A retry runs into the
"id does not exist" condition, and the function returns the booking the first attempt made.

### State machine

```
confirmed ──check in──▶ checked_in ──end time──▶ completed
    │ ├──cancel──▶ cancelled
    │ └──no check-in by the deadline──▶ released
offered ──confirm──▶ confirmed
    ├──decline──▶ cancelled
    └──not confirmed in time──▶ offer_expired
```

Every arrow is a write conditional on the status it starts from. When a check-in and the no-show
release arrive at the same instant, both are allowed by the clock, and the condition decides:
exactly one takes effect. Transitions that free the room change the booking and its slot items in
the same transaction.

### Timers instead of a scan

Each deadline (no-show release, end of session, offer expiry) is a one-time EventBridge Scheduler
schedule named after the booking, created when the booking enters the status that needs it and
deleting itself after it fires. The function it invokes re-reads the booking and applies the
conditional transition, so a timer that fires late, twice, or for a booking that has moved on
does nothing.

### Reconciliation

Timers are the normal path, but a timer can go missing: the stream consumer was not reading when
the booking was written, creating the schedule failed, or the scheduler gave up after its
retries. Such a booking would stay `confirmed` for ever and its room would never be released.
This is not hypothetical; it happened on the first AWS deployment
([below](#what-only-showed-up-on-aws)).

So every booking that is waiting for a deadline carries two attributes, `deadlineDay` and
`deadlineAt`, which form a sparse index: they are written when the booking enters `confirmed`,
`checked_in` or `offered` and removed when it leaves. A function runs every five minutes, queries
that index for deadlines more than a minute overdue, and applies them through the same
conditional transitions the timers use. It reads only what is overdue, normally nothing, so
unlike the old scan its cost does not grow with the table.

### Waitlist hand-off

The problem is the gap between a slot being freed and the queue being served: anyone refreshing
the page could take the slot first.

1. Freeing a booking does not delete its slot items. It marks them `pending` with a 30-second
   lease. An ordinary booking may not take a pending slot while the lease lasts.
2. That change arrives on the Slots stream and runs the promoter.
3. The promoter walks the queue in arrival order. For each person, one transaction marks the
   entry `offered`, creates a booking in status `offered`, and takes every slot they asked for.
   If any slot is unavailable the transaction fails as a whole and the next person is tried.
4. Pending slots nobody wanted are deleted and become bookable.

If the promoter never runs, the lease lapses and the slot becomes bookable by itself. Two
promoters running at once cannot both make an offer: the entry must still be `waiting` and each
slot still free, and both checks are inside the transaction. Joining the waitlist runs the
promoter once more, which covers a slot freed while the person was joining.

### Events and counters

A function reads the Bookings change stream. For every committed status change it publishes the
corresponding event to SNS and arms or removes the booking's timers. Both steps can be repeated
safely, so when the function fails part-way the stream delivers the record again.

Events carry an id (`<bookingId>#<eventType>`; a booking enters each status at most once). The
analytics function writes a marker for that id **in the same transaction** as the event's
counter increments:

* marker already present: the transaction is rejected, the event was counted before;
* anything else fails: nothing was written, including the marker, and the event is delivered again.

Failures are reported per message, so one bad event does not make the rest of its batch run again.

### What happens when things fail

| Failure | Outcome |
|---|---|
| Two requests for one slot at the same moment | One booking; the other gets `409 SLOT_TAKEN`. |
| Client times out and retries with the same key | One booking; the retry gets `200` and the same booking. |
| Check-in and no-show release at the same instant | Exactly one takes effect; the slot is held exactly when the booking is. |
| Stream consumer crashes after publishing, before arming the timer | Record redelivered; the duplicate event is dropped downstream; the timer is armed. |
| SNS unavailable | The stream retries until it is; no event is lost. |
| Analytics function dies after writing, before acknowledging | Redelivered; the marker rejects it; counted once. |
| Timer fires late, twice, or after the booking changed | No effect. |
| Timer never created, or never fires | The reconciler applies the deadline within about six minutes. |
| Booking written while the stream consumer is not reading (for example during a deployment) | The consumer starts from the oldest record, so it is processed late instead of never; the reconciler covers what remains. |
| Promoter never runs for a freed slot | The 30-second lease lapses; the slot is bookable again. |
| Record still failing after 10 attempts | Goes to a dead-letter queue instead of blocking the stream. |

## Testing

```
cd backend
npx cdk synth -q
docker run -d --name spacebook-ddb -p 8000:8000 amazon/dynamodb-local -jar DynamoDBLocal.jar -inMemory -sharedDb
python -m pytest tests
```

63 tests for what this document covers, of 239 in the suite (the rest belong to
[ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md), [OPERATIONS.md](OPERATIONS.md) and the load test). They run the real handlers against DynamoDB Local, which is the real engine for
conditional writes, transactions and streams. The rest of AWS is replaced by small in-process
stand-ins (`backend/local/runtime.py`) that keep the delivery guarantees the code has to cope
with: at-least-once stream delivery with retries, a queue that redelivers, and named one-time
timers. The tables are created from the synthesized CloudFormation template, so keys, indexes
and streams are the ones the stack deploys. Time is injected, so a day passes in seconds.

| File | What it shows |
|---|---|
| `test_booking.py` | 50 simultaneous requests for one slot: exactly one wins. Overlapping multi-slot requests never share a slot. 20 simultaneous retries: one booking. |
| `test_lifecycle.py` | Timers armed from the stream; release at the deadline and not before; check-in vs release, cancel vs check-in, 10 cancels at once. |
| `test_waitlist.py` | First come first served; offers expire and pass on; 12 promoters at once make one offer; 20 requests racing a cancellation cannot jump the queue. |
| `test_analytics.py` | Counters exact under redelivery, a consumer that dies after writing, a consumer that fails before writing, and SNS being down. |
| `test_db.py` | How a cancelled transaction is interpreted, using reasons recorded from the real service. |
| `test_reconciler.py` | With nothing reading the streams and no timers at all: no-shows are released, sessions completed and offers expired; bookings not yet due are left alone. |
| `test_invariants.py` | A random concurrent day: 12 users, 3 rooms, 44 time steps of booking, cancelling, checking in, queueing and answering offers, with duplicate deliveries. After every step the tables must satisfy `tests/invariants.py`. |
| `test_backfill.py` | The migration for bookings written by earlier versions of the code. |

`tests/invariants.py` states what must hold whenever the system is at rest: every slot item
belongs to a booking that covers it; every booking that holds the room has all its slots (so no
two overlap); every status history is a path through the state machine; a booking is in the
deadline index exactly while it is waiting for a deadline; waitlist entries agree
with the offers made from them; the dashboard counters equal what the bookings say happened;
nothing was dead-lettered.

To check that the tests can fail, seven deliberate faults were introduced one at a time (dropping
the waitlist lease, the status condition, the slot condition, the marker condition, the deadline
check, the failure report of the stream consumer, and weakening the waitlist entry condition).
Six were caught immediately; the seventh needed a new test, which is now in `test_waitlist.py`.

## Results

"Before" is the code at the commit this work started from, loaded from git and run against the
same database. Local numbers come from one laptop with DynamoDB Local; they compare designs and
are not predictions for AWS. Everything is reproducible with `python -m bench.<name>` and
`python -m bench.analyze`; the data is in `backend/bench/results/`.

### Simultaneous requests for one slot

100 free slots, each requested by 50 clients released at the same instant.

![double booking](backend/bench/results/graphs/double_booking.png)

| | Bookings accepted for 100 slots |
|---|---|
| before | 2,570 (every one of the 100 slots was booked more than once) |
| after | 100 |

The old check and write are separate steps, so how many requests slip through depends on timing;
an earlier run on a slower database accepted 4,999 of 5,000.

Correctness has a price. Under this contention the median response went from 30 ms to 77 ms with
the transaction alone. Reading the slots first brings it to 46 ms, because 70% of the requests
are refused by the read (1,507 transactions attempted instead of 5,000). When the slot is already
taken, which is the common case for a popular slot, the read removes nearly all of the cost:
31 ms against 75 ms, close to the 26 ms of the old code.

![latency](backend/bench/results/graphs/contention_latency.png)

### Booking as a room's history grows

The old conflict check read every booking the room ever had.

![history](backend/bench/results/graphs/history.png)

| Past bookings of the room | Before: median, read units | After: median, read units |
|---|---|---|
| 0 | 7.1 ms, 1.4 | 6.6 ms, 0.5 |
| 2,000 | 22.3 ms, 78.5 | 3.7 ms, 0.5 |
| 8,000 | 78.2 ms, 310.2 | 3.5 ms, 0.5 |

A fully booked room adds about 20 bookings a day, so 8,000 is roughly a year. The new cost does
not depend on history. (DynamoDB Local reports 0 units for a query that returns nothing; on AWS
the minimum is 0.5, so the real figure for the new code is about 1 unit per request.)

### Dashboard counters under faults

3,000 events through an at-least-once queue: 10% of messages redelivered, each DynamoDB write
call failing with probability 1%, and messages dead-lettered after three failed receives, as in
the stack. The fault rate is far above anything normal; the point is what a fault does.

![analytics faults](backend/bench/results/graphs/analytics_faults.png)

| | Counters wrong | Worst error | Dead-lettered |
|---|---|---|---|
| before | 8 of 8 | 267 of 3,000 missing (8.9%) | 270 |
| after | 0 of 8 | 0 | 3 |

The three dead-lettered messages of the new version had already been counted; because of the
marker, replaying a dead-letter queue is always safe.

The cost: one event is now a transaction of about nine items, which DynamoDB bills at twice the
write units of nine separate writes, and all events update one summary item, which limits how many
consumers can usefully run at once. The stack caps the consumer at five concurrent invocations.

### Read capacity

![read cost](backend/bench/results/graphs/read_cost.png)

| Bookings | Scan the Bookings table | Read the aggregates | Saving |
|---|---|---|---|
| 1,000 | 35.5 | 16.5 | 53.5% |
| 4,000 | 142.0 | 23.5 | 83.5% |
| 16,000 | 567.5 | 24.0 | 95.8% |

The aggregates' cost follows the number of rooms, users and days (here 20, 300 and 60), not the
number of bookings, so the saving depends on scale: about half at 1,000 bookings and above 95%
from about 16,000.

The old no-show job performed the same scan every two minutes: 408,600 read units a day at
16,000 bookings, whether or not anything was due. Timers cost one conditional write per booking
when it is due and nothing otherwise.

### On AWS

Deployed to us-west-2 with `cdk deploy` (API Gateway, 30 Lambda functions, DynamoDB on demand,
SNS, SQS, EventBridge Scheduler) and measured over HTTP from a laptop with
`python -m bench.live_check`. Two accounts were used: an AWS Academy lab account for the first
version, and a new personal account for the final one. These runs were made before
authentication, check-in codes and per-user limits were added; the run with those is in
[ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md#on-aws).

| Check | Result |
|---|---|
| 50 simultaneous requests for a free slot, 20 slots | 20 of 20 slots had exactly one winner, and the server showed exactly one booking holding each slot afterwards. Median 137 ms, p95 228 ms, p99 282 ms. (Same result on the lab account in two earlier runs: 40 of 40.) |
| One request sent 10 times at once with one key, 10 trials | 10 of 10 trials returned the same booking to all ten: nine `200` and one `201`. |
| Cancel a booking someone is waiting for, 10 times | Offer visible to the next person after a median of 340 ms; slowest 635 ms. |
| Book the current slot and never check in, 15 bookings in 3 runs | All released; 1 to 48 s after the deadline, medians 14 to 18 s. |
| Five bookings whose timers were never armed | Released by the reconciler on its next run (log line: `reconciler: 5 overdue, 5 applied`). |

Two caveats about these numbers:

* **The new account allows 10 concurrent Lambda executions.** With 50 clients, 1,027 of the
  2,027 requests in the contention check were refused by the platform (HTTP 500 from API Gateway)
  before any function ran. The clients sent them again with the same `Idempotency-Key`, which is
  what the key is for. The latencies above are those of the attempts that got through.
* **EventBridge Scheduler does not fire to the second.** The old job released between 0 and 120
  seconds late by design (60 on average, plus the scan); the timers measured 1 to 48.

## What only showed up on AWS

Two defects passed every local test and appeared within minutes on AWS. Both are fixed, both
fixes were verified on AWS, and both now have tests.

### A failed condition that was not one

Ten simultaneous copies of one request with the same idempotency key made one booking, as
intended, but 2 to 4 of the copies were told `409 SLOT_TAKEN` instead of being given the booking.

DynamoDB reports one cancellation reason per item of a transaction, and against the real service
they came back mixed:

```
287  (TransactionConflict,    TransactionConflict)
180  (ConditionalCheckFailed, ConditionalCheckFailed)
 60  (ConditionalCheckFailed, TransactionConflict)
 48  (TransactionConflict,    ConditionalCheckFailed)
```

The code treated any failed condition as final. In the last case the booking item reported a
collision and the slot item reported a failed condition, which the code read as "someone else
holds the slot", when the someone else was the request's own twin. DynamoDB Local never reports a
conflict between transactions, so no local test could have found it.

The fix: a cancellation that contains a collision decides nothing and is retried; only a
cancellation without one says which conditions really fail. If the retries run out, the function
looks at the slot instead of failing. `tests/test_db.py` replays the recorded reasons. Against
real DynamoDB, 20 of 20 trials then gave nine `200` and one `201`, and 20 users competing for one
slot gave one `201` and nineteen `409` in 20 of 20 trials.

### Bookings that never got a timer

On a fresh deployment, five bookings made within two minutes of the deploy finishing were
never released. They had no timers. The stream consumer was configured to start reading at the
newest record (`LATEST`), and a new event source mapping takes a minute or two to start reading;
whatever is written in that window is never delivered.

Two changes:

* The consumers now start at the oldest record (`TRIM_HORIZON`). Reprocessing is harmless
  because the handlers are idempotent. On a fresh deployment with this setting, five bookings
  made 24 seconds after the deploy finished were all released by their timers.
* The [reconciler](#reconciliation), because a start position only covers this one cause. Run
  against the five stuck bookings, it released all of them.

Neither defect is about the algorithm. One is the difference between an emulator and the
service; the other is what happens in the first two minutes of a deployment.

## Limits

* **Authentication, proof of presence at check-in and per-user limits** were missing when this
  document was first written. They have since been added, with limits of their own:
  see [ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md).
* **One venue, one time zone.** A booking's start and end are the venue's wall-clock time
  (`-c venueTimezone=...` at deploy); every other time (creation, deadlines, expiries, leases)
  is stored in UTC, so none is ambiguous when the clocks change. A booking may not start or end
  in the hour the clock skips in spring or repeats in autumn, nor run across the repeated one.
  The web app shows appointment times as written and compares against the UTC instants, but its
  date picker and "is this slot in the past" check still use the browser's own zone.
* **One 30-minute grid, bookings within one day, at most four hours.**
* **The summary counter is a hot item.** Every event updates it in a transaction, and the
  consumer's concurrency is capped as a precaution. In the first load test on AWS (up to about 14
  bookings and cancellations a second) no event failed and nothing was dead-lettered; it was not
  checked at the higher rates.
* **Throughput on AWS was measured only up to the account's limit** of 10 concurrent executions:
  every request answered up to 60 a second, the platform refusing the excess beyond that
  ([backend/bench/LOAD_TEST.md](backend/bench/LOAD_TEST.md#on-aws)). What the application could
  carry above that is not known.
* **Local performance numbers are relative.** One machine, an emulated database, Python threads
  as clients. Only the "On AWS" table was measured on AWS, with small samples (10 to 20 per check).
* **Reminders exist only in the web app**, which shows one for a booking that starts within ten
  minutes. The function that scanned the whole table every minute to look for such bookings did
  nothing with what it found and was removed; nothing is pushed to a user who is not looking.

## Running it

### Locally, without AWS

```
cd backend
npm install && npx cdk synth -q
docker run -d --name spacebook-ddb -p 8000:8000 amazon/dynamodb-local -jar DynamoDBLocal.jar -inMemory -sharedDb
pip install boto3 pytest matplotlib
python -m local.server --fresh        # API on http://localhost:3000, with demo users and rooms

cd ../frontend && npm install && npm run dev   # the frontend's default API URL is localhost:3000
```

Routes, handlers and environment are read from the synthesized template. Log in as
`demo-user@example.com` or `demo-admin@example.com`, password `password`. If `frontend/.env`
points at a deployed API, start the frontend with `VITE_API_URL=http://localhost:3000 npm run dev`.

### On AWS

```
cd backend
npx cdk bootstrap        # first time only
npx cdk deploy
```

In an account that cannot create IAM roles (AWS Academy Learner Lab), deploy with the existing
role and a bucket for the function code:

```
aws s3 mb s3://<bucket>
npx cdk deploy --output cdk.out.aws \
    -c labRoleArn=arn:aws:iam::<account>:role/LabRole -c assetsBucket=<bucket>
```

Then, with the API URL from the output (the script registers its own accounts and creates the
rooms it books):

```
python -m bench.live_check <api url>
```

If the Bookings table already has data, run `python tools/backfill_slots.py` (report) and then
`--write` to create slot items for existing bookings and enter them in the deadline index.

A stack that was first deployed with the stream consumers at `LATEST` can not switch in place
(CloudFormation refuses to replace a mapping between the same stream and function). Keep
deploying it with `-c streamStart=LATEST`, or remove the two event sources in one deployment and
add them back in the next; the reconciler covers the gap.
