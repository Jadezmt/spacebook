# Operations: knowing when it is broken

[BOOKING_LIFECYCLE.md](BOOKING_LIFECYCLE.md) and [ACCESS_AND_LIMITS.md](ACCESS_AND_LIMITS.md)
describe a system that keeps working when parts of it fail: a record is retried, a missed timer
is caught by the reconciler, a message that can not be processed goes to a dead-letter queue.
Every one of those mechanisms fails quietly on purpose. This document is about what was missing:
a way for a person to find out that one of them is in use, and to see what happened.

**Run on AWS twice.** On 2026-12-22, in an account limited to 10 concurrent executions:
CloudWatch extracts the metrics from the log lines, the 15 alarms and the dashboard are created,
traces arrive, a query from this document runs in Logs Insights, and `cdk destroy` removes the
log groups. On 2026-12-23, with the limit at 1,000: an alarm fired on its own during a load
test, and [an incident was staged](#a-staged-incident) in which three alarms fired, a
subscriber was told, the cause was repaired, the dead letters were moved back and the alarms
ended. Still not seen: a replay from the stream's dead-letter queue, most of the fifteen alarms
changing state, and anything in an account that can not create IAM roles. The places that depend on those say so.

* [What was wrong, and what changed](#what-was-wrong-and-what-changed)
* [Logs](#logs)
* [Metrics](#metrics)
* [Alarms, and what to do about each](#alarms-and-what-to-do-about-each)
* [Dashboard, tracing and log groups](#dashboard-tracing-and-log-groups)
* [Testing](#testing)
* [A staged incident](#a-staged-incident)
* [What is still missing](#what-is-still-missing)
* [Deploying it](#deploying-it)

## What was wrong, and what changed

| Area | Before | Now |
|---|---|---|
| Logs | Nine `print` calls in free text, some of which wrote whole bookings. Most requests left no line of their own. | One JSON object per line. Every request that reaches a function leaves exactly one line; every background invocation leaves a summary. |
| Unexpected exceptions | Five of the older functions caught everything, answered `500` with the text of the exception, and logged nothing. | Every function behind the API answers `500 INTERNAL` with nothing about the cause, and the traceback is on the request line. |
| Dead-letter queues | Two, watched by nobody. | An alarm on each. |
| Failures of background functions | A failing stream consumer, timer target or reconciler showed up nowhere. | Alarms on the five functions nobody is waiting for and on the authorizer, on how far behind the stream consumers are, and on the API's 5XX answers. |
| The reconciler | Printed a line when it found something. Nobody was reading. | Reports what it found and applied on every run as a metric; alarms when it has to apply anything, when it does not catch up, and when it goes quiet. |
| Who is told | Nobody. | An SNS topic; an email address can be subscribed at deployment. |
| Tracing | None. | X-Ray on the API stage and the functions. |
| Log groups | Created by Lambda on first use: kept for ever, left behind by `cdk destroy`. | One per function, owned by the stack, 30 days. |

## Logs

`backend/services/common/log.py` writes one JSON object per line to stdout, which Lambda passes
to CloudWatch Logs unchanged. It uses only the standard library.

Every line has:

| Field | |
|---|---|
| `timestamp` | UTC, milliseconds, from the machine's clock (never the booking clock the tests replace) |
| `level` | `info`, `warning` or `error` |
| `event` | a short fixed name for what happened; the table below lists them |
| `function`, `requestId` | on Lambda: the function's name and the invocation's request id |
| `traceId` | the X-Ray trace, when the request was sampled |

and the fields of the event:

| `event` | Written by | Fields |
|---|---|---|
| `request` | every function behind the API, once per request | `method`, `route` (the template, e.g. `/bookings/{bookingId}/cancel`), `params` (the ids in the path), `status`, `durationMs`, `code` if the answer was an error, `userId` if the caller was signed in; for an unexpected exception also `exception` and `traceback`, and the level is `error` |
| `authorizer` | the authorizer, once per run | `outcome` (`allowed`, `refused`, `failed`), `reason` for a refusal, `userId` when it is known |
| `bookings_stream_batch` | Bookings stream consumer | `records`, and the [metrics](#metrics) |
| `stream_record_failed` | Bookings stream consumer | `bookingId`, `sequenceNumber`, `exception`, `traceback` |
| `slots_stream_batch` | Slots stream consumer | `records`, `groups`, `offers` |
| `deadline` | the timers' target | `kind`, `bookingId`, `applied` |
| `reconciler_run` | the reconciler, every run | the two reconciler metrics |
| `deadline_reconciled` | the reconciler | `bookingId`, `kind`: a deadline whose timer was missed |
| `analytics_batch` | analytics consumer | `messages`, `counted`, `duplicate`, `ignored` |
| `analytics_event_failed`, `analytics_event_ignored` | analytics consumer | `messageId`; `eventType` |
| `analytics_publish_failed` | the review function | `bookingId` |
| `invocation_failed` | any background function that raised | `handler`, `exception`, `traceback` |

The request line is written in one place, the `@api` wrapper in `common/http.py` that every
function behind the API goes through. The five older functions that did not use it now do. A
request has one line whether it succeeded, was refused, or hit a bug.

### What is never written

Tokens, passwords and their hashes, check-in codes, display keys and email addresses. Three
things keep them out:

* Callers pass named fields. No function logs a request body, a header or a table item.
* A person is a `userId`. A failed sign-in is logged with its status and code and nothing that
  says whose account it was.
* A field named `password`, `token`, `email`, `displayKey` and so on is written as `[redacted]`
  whatever it holds, in case a later change passes one by mistake.

The gap: an exception's message is written as it is, inside the traceback. Nothing in the code
puts a secret into an exception, but a library could.

### Asking questions

In CloudWatch Logs Insights, select the log groups whose names start with
`/aws/lambda/SpaceBook-` (one per function). The field names below are the ones the handlers
write. The per-route query was run on AWS; the others were not.

Requests that failed on our side, newest first:

```
fields @timestamp, method, route, status, code, userId, exception, requestId
| filter event = "request" and status >= 500
| sort @timestamp desc
| limit 50
```

Everything that went wrong anywhere, API or background, with the traceback:

```
fields @timestamp, function, event, bookingId, exception, traceback
| filter level = "error"
| sort @timestamp desc
| limit 50
```

How the API is doing per route (add `and status >= 400` to the filter and `status, code` to the
`by` to see what it refuses):

```
filter event = "request"
| stats count() as requests, avg(durationMs) as mean_ms, pct(durationMs, 99) as p99_ms by method, route
| sort requests desc
```

Everything that happened to one booking (replace the id; `params.bookingId` is where the
request line keeps it):

```
fields @timestamp, event, level, kind, applied, status, code, userId
| filter bookingId = "BOOKING_ID" or params.bookingId = "BOOKING_ID"
| sort @timestamp asc
```

`requestId` ties a line to Lambda's own `START`/`END`/`REPORT` lines for the same invocation,
and `traceId` opens the trace in X-Ray.

## Metrics

Lambda, API Gateway, SQS and DynamoDB already count invocations, errors, latency and queue
depth. The functions add only what those services can not see: what the system decided. The
numbers ride on log lines in CloudWatch's Embedded Metric Format, which is a member named `_aws`
on the line; CloudWatch extracts them from the log, so there is no API call to make, no
permission to grant and no library to ship.

Namespace `SpaceBook`. The names are declared once, in `backend/services/common/metrics.py`.

| Metric | Written by | Why it is worth a metric |
|---|---|---|
| `BookingsCreated`, `NoShowReleases`, `OffersMade`, `OffersExpired` | Bookings stream consumer, from the committed change | Whether the product is being used and how often a room is lost to a no-show or an offer nobody took. Counted where the events are derived, so a booking made through an offer is counted too. |
| `RequestsRefused`, by `code` | the request line | Only for `SLOT_TAKEN`, `LIMIT_REACHED` and `BUSY`. The first two say how often people do not get what they asked for; `BUSY` is the one refusal that is the system's fault. |
| `ReconcilerOverdue`, `ReconcilerApplied` | the reconciler, every run, zeros included | The most important pair. Timers are the normal path; whatever the reconciler applies is a timer that was missed. Normally zero. |
| `StreamRecordsFailed`, `AnalyticsEventsFailed` | the two consumers that report failures per record | They catch the exception in order to report it, so Lambda sees a successful invocation and its `Errors` metric stays at zero while records are failing. |
| `AuthorizerFailures` | the authorizer | The authorizer refuses a token by raising, which is how API Gateway is told to answer 401 and which Lambda counts as an error. Its `Errors` metric therefore counts expired sessions. This counts only the failures that are not a refusal. |

Ten names. The only dimension is `code` on `RequestsRefused`, with three values, so twelve
series in all. Nothing is split by user, space or booking: each combination of values is billed
as a metric of its own, and the log lines answer those questions.

These are signals, not the books. A batch that Lambda delivers again after it was handled
counts its changes again, and a consumer that is recreated reads up to a day of the stream
again. The exact counts are the ones the analytics function keeps.

## Alarms, and what to do about each

Fifteen alarms, all named `SpaceBook-…`, all sending to the SNS topic `SpaceBook-Alarms` when
they start and when they end. Unless noted, a period with no data counts as healthy: almost
every metric here is sparse (Lambda and API Gateway write nothing while nothing is invoked), and
CloudWatch's default would leave an alarm red until the next datapoint, which may be days away.

Thresholds were chosen by reasoning about the design, not from traffic. They will need adjusting
once there is some.

### `StreamDLQ-NotEmpty`, `AnalyticsDLQ-NotEmpty`

*One or more messages in the queue. Stays red until the queue is empty.*

A message here has used up its retries and nothing will try it again.

**`AnalyticsDLQ`** holds events the analytics function failed to count three times. The
dashboard counters are short by those events.

1. Look at one without taking it: `aws sqs receive-message --queue-url <url> --visibility-timeout 0`.
   The body is the SNS envelope; `Message` inside it is the event.
2. Find out why: `filter event = "analytics_event_failed"` in Logs Insights gives the traceback.
3. Fix the cause, then move the messages back to the queue they came from:
   `aws sqs start-message-move-task --source-arn <arn of SpaceBook-AnalyticsDLQ>`.
   This is always safe. An event that was in fact counted is rejected by its marker
   ([Events and counters](BOOKING_LIFECYCLE.md#events-and-counters)).
4. **Look again two minutes later and move once more if the queue is not empty.** A message that
   used up its deliveries while the function was broken is put here only when the queue next
   tries to hand it out, which can be after the repair and after the first move has finished.
   In the staged incident 18 of 108 messages arrived that way.

**`StreamDLQ`** is different: the message is not the change itself. Lambda sends a note that says
which function gave up (`requestContext.functionArn`), on which stream and shard, and between
which sequence numbers (`DDBStreamBatchInfo`). It can not be moved back anywhere.

1. `filter event = "stream_record_failed"` (Bookings stream, with the booking's id) or
   `filter event = "invocation_failed"` (Slots stream) gives the traceback.
2. What was lost depends on the function:
   * Bookings stream consumer: the booking's events were not published (the dashboard is short)
     and its timer was not armed. The reconciler applies the deadline within about six minutes
     of it passing, and `Reconciler-Applied` will say so.
   * Slots stream consumer: a freed slot was not offered to the waitlist. Its 30-second lease
     has lapsed and anyone can book it; the people waiting were passed over.
3. To process the change after fixing the cause, read it back from the stream while it is still
   there (24 hours) with `aws dynamodbstreams get-shard-iterator --shard-iterator-type
   AT_SEQUENCE_NUMBER` and `get-records`, and invoke the function with `{"Records": [...]}`.
   Both consumers can process a change twice without harm.
4. Delete the note from the queue; the alarm ends when it is empty.

The redrive of `AnalyticsDLQ` was run on AWS ([A staged incident](#a-staged-incident)). The
replay from the stream was not.

### `Api-5xx`

*Five or more requests answered with a 5XX in five minutes.*

One `503 BUSY` under contention is by design and the client retries it. Five is people not being
served. The threshold is a count and not a percentage because with a few requests a minute a
percentage fires on one failure.

1. The first query under [Asking questions](#asking-questions). `code = "INTERNAL"` is a bug and
   the line has the traceback. `code = "BUSY"` is contention on one slot or on one user's
   limits; it also shows on the dashboard under *Requests refused*.
2. If the logs show no failed request, the answer came from API Gateway itself and no function
   ran. The usual cause on a small account is Lambda's concurrency limit: the first AWS run had
   half its requests refused that way ([On AWS](BOOKING_LIFECYCLE.md#on-aws)). Other causes: a
   function that timed out (15 seconds; Lambda writes `Task timed out` in plain text, and there
   is no request line), or the authorizer failing (next but one).

### `OnBookingChange-Failing`, `PromoteWaitlist-Failing`, `Deadline-Failing`, `DeadlineSweep-Failing`, `ProcessAnalyticsEvent-Failing`

*At least one failure in two of the last three five-minute periods.*

These are the functions nobody is waiting for. When one fails, no request fails with it; the
stream, queue or scheduler retries and the effect is late. A failure that the retry fixed does
not page anyone; a function that keeps failing does within fifteen minutes.

For the two consumers that report failures per record, "failure" is Lambda's `Errors` plus the
failures the function counted itself, because those never reach `Errors`.

1. The second query under [Asking questions](#asking-questions), narrowed to the function.
2. What is late while it lasts: events and timers (`OnBookingChange`), offers to the waitlist
   (`PromoteWaitlist`), no-show releases and session ends until the reconciler gets to them
   (`Deadline`), the safety net itself (`DeadlineSweep`), the dashboard's counters
   (`ProcessAnalyticsEvent`).
3. Nothing needs replaying after a fix unless a dead-letter alarm also fired. Until then the
   sources are still retrying: the stream 10 times, the scheduler 10 times within an hour, the
   queue three times.

### `Authorizer-Failing`

*`AuthorizerFailures` at least 1 in two of the last three five-minute periods.*

The authorizer could not decide: it failed to read the signing key or the Users table. Every
protected route answers 500 for anyone whose previous answer is not still cached (five minutes),
so `Api-5xx` will usually fire as well.

`filter event = "authorizer" and outcome = "failed"` has the traceback. A refused token is
`outcome = "refused"` with a `reason`, and is not a failure.

### `Background-Throttles`

*One or more throttled invocations of the five background functions and the authorizer, summed,
in five minutes.*

Lambda refused to run a function because the account was out of concurrent executions. One
alarm over all six because the cause is shared. Check the account's limit
(`aws lambda get-account-settings`); the account used for the AWS runs allowed 10, which 50
simultaneous users exhaust. The remedy is a higher limit, not a code change. Throttled stream
and queue invocations are retried by their sources; a throttled authorizer is a 500 to the user.

### `BookingsStream-Behind`, `SlotsStream-Behind`

*The oldest unread change is more than a minute old, for three minutes in a row.*

Normally the consumers are well under a second behind. Minutes matter: an offer lasts ten and the
check-in grace is five.

1. Is the function failing (its `-Failing` alarm, or the dashboard)? A record that keeps failing
   holds up its shard until its ten attempts are used; then it goes to `StreamDLQ` and the age
   drops.
2. Is it throttled (`Background-Throttles`)?
3. Otherwise it is load: more changes than one consumer per shard gets through.

A consumer that has stopped reading altogether writes no age at all, so this alarm stays quiet.
`Reconciler-Applied` is what catches that case.

### `Reconciler-Applied`

*The reconciler applied at least one deadline in five minutes.*

A deadline passed more than a minute ago and no timer had applied it. The booking has been dealt
with, at most about six minutes late, so nothing needs repairing. The question is why the timer
did not do it:

* The Bookings stream consumer was not reading when the booking changed (a deployment, or it is
  behind or failing), so the timer was never armed. Check the two alarms above.
* Creating the schedule failed: `filter event = "stream_record_failed"`.
* The timer fired and the deadline function failed (`Deadline-Failing`), or the scheduler gave
  up after an hour.
* The timer was only late. EventBridge Scheduler is not exact (1 to 48 seconds late in the AWS
  runs), and the reconciler waits 60. A single 1 on a quiet day can be this.

`filter event = "deadline_reconciled"` lists the bookings. For one of them,
`filter event = "deadline" and bookingId = "…"` shows whether its timer ever ran (no line: it did
not), and `aws scheduler list-schedules --group-name spacebook --name-prefix noshow-<bookingId>`
whether a timer is still waiting to (a timer removes itself once it has fired).

One now and then is the safety net working. A steady count means the timers are not.

### `Reconciler-NotCatchingUp`

*Every run for fifteen minutes (about three) found overdue deadlines.*

Compare the two numbers on the dashboard:

* `ReconcilerApplied` keeps pace with `ReconcilerOverdue`: new missed deadlines keep arriving.
  The timer path is down as a whole; treat it as `OnBookingChange-Failing`.
* `ReconcilerOverdue` stays above `ReconcilerApplied`: there is a booking in the deadline index
  that the reconciler can not move. That breaks an invariant (a booking is in the index exactly
  while it waits for a deadline) and needs a person to read the booking. Its room may be held.

### `Reconciler-Silent`

*No report from the reconciler for fifteen minutes. The one alarm where no data is the breach.*

The reconciler reports on every run. Three runs without a report means the safety net is not
running (is the rule `DeadlineSweepSchedule` enabled? is `DeadlineSweep-Failing` red?) or that
its log line no longer carries the metric, in which case `Reconciler-Applied` could never fire
either. If `filter event = "reconciler_run"` still finds a line every five minutes, the line is
the problem: CloudWatch reports lines it could not turn into metrics in the `AWS/Logs`
namespace. Expect this alarm once, right after the first deployment, before the first run.

## Dashboard, tracing and log groups

**Dashboard** `SpaceBook`, one page: the state of every alarm; API requests, errors and latency;
bookings and waitlist activity; refusals by code; the reconciler's two numbers; how far behind
the stream consumers are and how many records failed; errors and throttles of the background
functions; the analytics queue and the two dead-letter queues. Not yet seen on AWS.

**Tracing.** X-Ray is active on the API stage and on every function. API Gateway samples requests
at X-Ray's default rate (one a second and 5% of the rest); for a sampled request the trace shows
the time spent in API Gateway, in Lambda before the function ran (including a cold start) and in
the function, and the function's log lines carry the `traceId`.

**Log groups.** Each function writes to `/aws/lambda/SpaceBook-<name>`, created by the stack with
30 days' retention and deleted with it.

**With `-c sharedRoleArn`** (an account that can not create IAM roles) the stack can not attach a
policy to the role it is given, and two things follow:

* Tracing is off. Active tracing needs two X-Ray permissions on the function's role. Without
  them the traces are lost at best and the deployment is refused at worst. If the role is known
  to have them, add `-c tracing=active`.
* The functions write to their log groups with whatever the role already allows. The groups are
  under `/aws/lambda/` because that is the prefix such a role is most likely to cover. Not yet
  run on AWS: if nothing appears in a group after a request, the role is the first thing to check.

Alarms, the topic and the dashboard need no policy and are the same in both modes.

## Testing

`backend/tests/test_operations.py`, 27 tests. Like the others they run the real handlers against
DynamoDB Local, here with stdout captured, and read the synthesized template.

| What | How |
|---|---|
| The line's shape | Every line on stdout parses as JSON. The request line has the method, route template, status, duration and caller. Its timestamp is the real time in UTC while the test's clock says another day. Function name, request id and trace id appear when Lambda provides them. |
| One line per request | A booking, a cancellation, seven kinds of refusal (including two from the older functions), a `503 BUSY` and an unexpected exception each leave exactly one request line. The exception's line has the traceback; the answer is `500 INTERNAL` and nothing else. All five older functions are driven into an exception. |
| Nothing secret | One test registers, signs in with right and wrong passwords, turns on proof of presence, checks in with a wrong and a right code, changes password and email, and uses a revoked and a garbage token. Neither password, token, signature, display key, password hash, check-in code nor any `@` may appear anywhere in what was written. A second test breaks the sign-in path and checks the traceback line the same way. |
| Metrics | Each line that carries metrics is checked against the Embedded Metric Format: namespace, declared names, integer values, dimensions present. The reconciler writes zeros. A change whose record is retried twice is counted once. |
| The authorizer | Allowed, refused and failed are told apart; only the last is counted. |
| The template | Every dead-letter queue found in the template has an alarm. Every alarm has an action that is a topic in the stack, and says what missing data means. Every function has a log group with retention and deletion, and active tracing. Every function fed by a stream or a queue, the deadline function and the reconciler have an error alarm and a throttle alarm. The alarms and the dashboard read exactly the metrics that `metrics.py` declares, no more and no fewer. No email address is in the template. The template has 356 resources (CloudFormation allows 500); the test fails above 400. |

To check that the tests can fail, 41 deliberate faults were introduced one at a time: 24 in the
functions and 17 in the stack, each of the latter followed by a new `cdk synth`.

* In the functions: the request line written twice, not written for an exception, or written
  without the traceback; the 500 carrying the exception's text; an older function taken out of
  the wrapper, or answering with the exception's text again; the request line carrying the
  email from the body, or the `Authorization` header; check-in logging the code it was given,
  the presence function the display key, sign-in the password; the forbidden field names not
  blanked; the timestamp taken from the booking clock; a refusal outside the three being
  counted, and `SLOT_TAKEN` not being counted; the stream consumer counting on every attempt,
  or not reporting the failed record; the reconciler silent when it finds nothing, reporting
  the wrong number, or writing a name `metrics.py` does not declare; the authorizer counting a
  refusal as a failure, or not counting a failure; a background failure not logged; the
  analytics consumer not reporting the messages it failed on.
* In the stack: a dead-letter alarm removed, or needing two messages; alarms without an
  action; missing data left to CloudWatch's default; functions without a log group, groups
  without retention, groups that outlive the stack; tracing off on the functions, or on the
  stage; a misspelt metric name in an alarm; a refusal code on the dashboard that nothing
  counts; no alarm on the deadline function, on a stream consumer falling behind, or on the
  reconciler going quiet; the stream consumer's alarm reading only Lambda's own errors; the
  authorizer's alarm reading Lambda's errors; an email address written into the stack.

All 41 were caught. The faults were chosen after the tests were written and by the same person,
so this shows that the assertions bite, not that nothing is missing.

## A staged incident

Tests show that an alarm is defined. They do not show that it fires, that anyone is told, or
that the instructions above work. `python -m bench.alarm_drill <api url>` breaks a deployment on
purpose and follows it through; it ran on 2026-12-23 (raw result:
`backend/bench/results/aws/alarm-drill.json`).

**The fault.** The analytics consumer and the dashboard function were pointed at a table that
does not exist, for 430 seconds. Meanwhile 67 bookings were made and cancelled through the API
(134 events for the consumer) and the dashboard was opened seven times.

| What happened | When |
|---|---|
| Every booking and cancellation was answered as usual | throughout: the fault is behind a queue |
| The dashboard answered `500 INTERNAL` | from the first request |
| `AnalyticsDLQ-NotEmpty` went to ALARM | 347 s after the fault |
| `ProcessAnalyticsEvent-Failing` went to ALARM | 379 s |
| `Api-5xx` went to ALARM | 389 s |
| The functions were repaired; 88 messages were in the dead-letter queue | 430 s |
| First move back to the source queue: 90 messages | right after the repair |
| 18 more messages arrived in the dead-letter queue | within three minutes of the repair |
| Second move; the queue stayed empty | about 3 minutes after the repair |
| The dashboard's counters for the room showed 67 bookings and 67 cancellations | 189 s after the repair |
| `Api-5xx` back to OK | 139 s after the repair |
| `AnalyticsDLQ-NotEmpty` back to OK | 577 s |
| `ProcessAnalyticsEvent-Failing` back to OK | 669 s |

* **Each alarm notified its topic on the way in and on the way out.** CloudWatch's history of
  each alarm records both actions as executed, and a queue subscribed to the topic for the
  drill received all six messages. An email address was subscribed as well; that its mails
  arrived was not checked from here.
* **Nothing was lost and nothing was counted twice.** 108 of the 134 events went through the
  dead-letter queue after three failed deliveries each; the other 26 were still being retried
  when the repair came. Each was counted once.
* **About six minutes from fault to alarm** is what five-minute periods give. A dead-letter
  queue needs its three deliveries first (a minute apart), then up to a period for the metric.
* **The instructions were wrong in one place, and the drill is how that was found.** One move
  after the repair left 18 messages behind: they had used up their deliveries, but the queue
  only puts such a message in the dead-letter queue when it next tries to hand it out, which
  was after the move had finished. The instructions now say to look again; the tool repeats
  the move until the queue stays empty.
* **`ProcessAnalyticsEvent-Failing` stays red for eleven minutes after the repair** because it
  needs two of its last three periods to be clean. That is the price of not firing on a single
  failure.

The day's load test had already made the same alarm fire for a real reason: the consumer ran
into its timeout while working off a backlog
([LOAD_TEST.md](backend/bench/LOAD_TEST.md#with-the-limit-raised-to-1000)).

What the drill does not cover: the other twelve alarms, the stream's dead-letter queue (whose
messages can not be moved back), and a fault in a function a user is waiting for other than
the dashboard.

## What is still missing

* **Twelve of the fifteen alarms have not been seen to fire**, among them everything about the
  streams, the reconciler and the authorizer. Also not seen: a replay from the stream's
  dead-letter queue, and whether the role of an account that can not create its own may write to the new log groups.
* **Nothing alarms on the analytics queue falling behind.** Under load it ran two and a half
  minutes behind for several minutes, and what said so was the consumer's timeout, by accident.
  An alarm on the age of the oldest message would say it directly.
* **Requests that API Gateway answers itself leave no request line.** A rejected token leaves
  the authorizer's line. A request without a token (401), a throttled one (429) and one whose
  function could not be invoked (5XX) are counted by API Gateway's metrics and nothing else.
  Access logging on the stage would record them; it needs an account-level role that the lab
  account can not create.
* **A function that times out or runs out of memory writes no request line.** Lambda kills it.
  Its own `Task timed out` line is plain text, as are `START`, `END` and `REPORT`.
* **Traces stop at the function.** Time spent in DynamoDB, SNS or the scheduler is not broken
  out; that needs the X-Ray SDK, and the functions ship nothing but the standard library and
  boto3.
* **Functions behind the API have no alarm of their own.** `Api-5xx` covers them as a whole.
* **No alarm on latency or on DynamoDB.** Latency is on the dashboard.
* **Nothing notices an outage while nobody is using the system.** `Api-5xx` needs requests to
  count. A scheduled check that books and cancels a room would close this.
* **One topic, email only.** No severities, no paging, no escalation, and an email subscription
  has to be confirmed by hand.
* **Where a request came from is not logged.** No address, no user agent; repeated sign-in
  failures can be counted but not attributed.
* **An existing deployment keeps its old log groups.** The functions switch to the new groups;
  the ones Lambda created (`/aws/lambda/SpacebookStack-…`) stay until deleted by hand. So does
  the group of the helper CDK adds to empty the photo bucket.
* **Thresholds are reasoned, not measured.**

## Deploying it

Nothing changes in how the stack is deployed. To be told when an alarm fires:

```
npx cdk deploy -c alarmEmail=you@example.com
```

The address is not kept in the repository. It receives a confirmation message first and nothing
else until the link in it is followed. Without the option the topic exists with no subscribers;
its ARN is the `AlarmTopicArn` output.

In an account that can not create IAM roles, as before, plus `-c tracing=active` if the role
allows X-Ray:

```
npx cdk deploy --output cdk.out.aws \
    -c sharedRoleArn=arn:aws:iam::<account>:role/<existing role> -c assetsBucket=<bucket> -c alarmEmail=you@example.com
```
