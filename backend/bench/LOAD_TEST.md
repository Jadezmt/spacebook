# Load test (draft)

`bench/live_check.py` checks that the API answers correctly when 50 clients collide on one slot.
It does not say how the API behaves under sustained traffic. `bench/load_test.py` does that, and
has a separate experiment for what the authorizer adds to a request. Standard library only; it
registers its own accounts, creates its own rooms and deletes them at the end, like `live_check`.

Nothing here has been run on AWS yet. The numbers at the end are from a laptop and are about
the tool, not about the system.

## Running it

```
cd backend
python -m bench.load_test run <api url> --rate 20 --duration 120                        # steady
python -m bench.load_test run <api url> --steps 5,10,20,40,80 --step-duration 60        # staircase
python -m bench.load_test run <api url> --rate 10 --duration 120 --spike 60 --spike-duration 20
python -m bench.load_test cold-auth <api url> --tokens 8
```

The URL has no default. A run prints what it is about to do (requests, accounts, rooms) before
it starts, waits five seconds if the address is not local, and refuses more than 100 requests a
second or 900 seconds unless `--max-rate` or `--max-seconds` is raised. `--out FILE` writes the
full result as JSON; the file says `"<api url>"` instead of the address. Results from a
deployment go in `bench/results/aws/`.

Against a deployment, in this order:

1. **`cold-auth` first, on a deployment that has been idle for a quarter of an hour** (or was
   just deployed). It needs the authorizer to have at most one instance when it starts; a load
   test leaves it with many.
2. **A staircase** to find where latency or refusals take off.
3. **A steady run of five minutes or more** below that rate, for numbers to quote. The
   authorizer's cache lasts five minutes, so a shorter run does not include tokens being
   authorized again.

| | Account limited to 10 concurrent executions | Account with the default 1,000 |
|---|---|---|
| cold-auth | `--tokens 8 --setup-parallel 4` | `--tokens 50` (the 50 clients of the contention check) |
| staircase | `--steps 5,10,20,30,40,60 --step-duration 60 --setup-parallel 4` (9,900 requests) | `--steps 25,50,100,200,400 --step-duration 60 --max-rate 400` (46,500 requests) |
| steady | `--rate <about 70% of the highest step that held> --duration 300` | the same |

On the small account the stream consumers behind every booking and cancellation (timers,
waitlist, analytics) use the same ten executions as the API, so writes cost more of the limit
than their own function time suggests. Signing in costs a password hash on a 1 GB function for
half a second; `--setup-parallel 4` keeps the setup from using the whole limit itself.

## How the load is generated

* **Open loop.** Each request has a time at which it is due, fixed before the run. It is sent
  then, whether or not earlier requests have been answered, and **latency is counted from the
  time it was due**. A client that waits for each answer before sending the next request sends
  less when the server is slow and so under-reports exactly the moments that matter
  (coordinated omission).
* **The mix** (`--mix`, by weight): availability 30, list of spaces 20, my bookings 14, my
  limits 10, book 12, cancel 12, and 2 bookings of a slot that is already taken. Half of the
  requests go through the authorizer; the two most common reads are public.
* **Bookings do not collide unless they are meant to.** Every booking gets a room, day and slot
  that no other request of the run holds; a user holds two bookings at most and cancels each
  one, at least `--hold` seconds later; a cancelled slot rests for 45 s. So `409 SLOT_TAKEN`
  appears only for the requests that ask for a taken slot, and any limit refusal is an error
  in the report.
* **A request is sent once**, as the web client sends it, so what reaches the server is the
  schedule and nothing more. A request that was turned away before any function ran (a
  throttle, or a 5xx without one of the application's codes) is counted as a platform refusal.
  With `--resend N` such a request is sent again up to N times, a booking with the same
  `Idempotency-Key`, as `live_check` does. It stays one request in every count; the extra
  sends are reported on their own line. Above the knee, re-sends add load of their own.
* **Virtual users** (`--users`, default twice the peak rate) each have their own token. The
  authorizer runs once per token every five minutes, so the number of users, not the request
  rate, decides how often it runs.

## Reading the report

| | |
|---|---|
| `sent` | Requests, each counted once however often it was sent. |
| `due/s`, `done/s` | Requests that were due, and answers that arrived, per second of the window. `done/s` below `due/s` means the server did not keep up. |
| `ok` | The answer the operation is meant to get. |
| `expected` | A refusal the workload asked for (`409 SLOT_TAKEN` for a taken slot). |
| `platform` | Refused by the platform (with `--resend`: still refused after the last re-send). |
| `error` | Everything else: a refusal by the application that the workload was built to avoid, a 5xx with an application code, a timeout. |
| `p50` ... `max` | Milliseconds from the time the request was due to its final answer, including any re-sends and any wait in the client. |
| `late` | Requests that left more than 20 ms after they were due. |
| `held` (staircase) | The step's answers kept pace with its arrivals (95%), under 1% of its requests were refused by the platform, failed or left late, and its p95 is within three times the first step's. The knee is between the last step that held and the next. |
| Over time | 10-second buckets: a request counts in the bucket where it was due, an answer where it arrived. A stall shows as `done/s` dropping and then exceeding `due/s`. |
| The client | Whether this program kept to its schedule, and if not, why. If every connection was busy, requests waited inside the client: their latency is still counted from when they were due, but the server saw fewer at a time than the schedule says; raise `--connections`, or read the step as beyond what the server can do. If requests were late although connections were free, the machine running the test is the limit and the step says nothing about the server. |

Two things to keep in mind when reading results from a deployment:

* `GET /bookings` returns every booking the user ever made, cancelled ones included, so its
  answers grow during a run. A slope in its latency over time is the API's, not the tool's.
* The two oldest handlers (`GET /spaces`, `GET /spaces/{id}`) answer their own failures with a
  500 that has no code, which is counted as a platform refusal.

## The cold-start experiment

The contention check's p99 went from 282 ms to 1,888 ms when authentication was added. The
suspected cause is the authorizer starting new instances when 50 tokens it has never seen
arrive together. `cold-auth` times one protected read (`GET /limits`) under conditions that
differ in one thing at a time:

| Case | Authorizer | What it is for |
|---|---|---|
| cached, one at a time | not run | the route itself |
| never used, one at a time | runs, an instance is ready | what a warm authorizer adds |
| cached, K at once (first) | not run | the function behind the route starting K instances |
| cached, K at once (later) | not run | K concurrent requests with everything warm: the comparison for the next row |
| never used, K at once (first) | runs K times, has one instance | **the suspected cause** |
| never used, K at once (later) | runs K times, instances exist | concurrency without starts |
| public route, one at a time and K at once | not in the path | the cost of the pattern itself |

All requests use connections that are already open. If the explanation is right, the first
burst of never-used tokens is slow by about the authorizer's start-up time for all but one of
its requests, and the later bursts are not. If the first burst is no slower than the cached
one, the cause is elsewhere.

The output puts each difference between two cases next to how much the cached case varies
with nothing changed; a difference smaller than that is not a finding.

The experiment sees total time from the client. It can show that never-used tokens arriving
together are slow the first time and only then; that the time goes into starting instances is
an inference, to be confirmed with `Init Duration` in the authorizer's log. There is one cold
burst per run, so repeat it after an idle period rather than relying on one. K has to stay
below the account's free concurrent executions, or part of the burst is refused instead of
served; refused requests are listed and not timed.

## What a local run shows

`python -m local.server` runs every handler in one Python process against DynamoDB Local. There
is no API Gateway, no Lambda concurrency, no cold start and no authorizer cache (the authorizer
runs on every protected request), so:

* no platform refusal can occur, and `cold-auth` shows no difference between its cases;
* the latencies are those of the handlers and DynamoDB Local on one machine;
* the process saturates somewhere between a few tens and a few hundred requests a second,
  depending on what else the machine is doing, which is useful for one thing: checking that
  the tool reports saturation instead of hiding it.

The runs in `bench/results/local/load_*.json` were made on a laptop whose DynamoDB Local was
being used by other test runs at the same time, so their times say more about that than about
the code. What they show is how the tool reports a server that falls behind. The staircase
(`--steps 10,20,40,80,160,320 --step-duration 20 --max-rate 320`):

| Step | due/s | done/s | p50 | p95 | errors | sent late | held |
|---|---|---|---|---|---|---|---|
| 10 req/s | 10.0 | 9.9 | 196 ms | 789 ms | 0 | 0 | yes |
| 20 req/s | 20.0 | 19.8 | 197 ms | 812 ms | 0 | 0 | yes |
| 40 req/s | 40.0 | 39.0 | 213 ms | 871 ms | 0 | 0 | yes |
| 80 req/s | 80.0 | 76.0 | 280 ms | 6,896 ms | 0 | 0 | no |
| 160 req/s | 160.0 | 136.7 | 1,060 ms | 22,967 ms | 37 | 1,289 | no |
| 320 req/s | 320.0 | 286.6 | 1,812 ms | 6,377 ms | 31 | 6,400 | no |

* At 80 requests a second the server still answered 95% of its arrivals within the step and
  refused nothing, but p95 went from under a second to almost seven, which is why latency is
  part of `held`.
* From 160 on, answers fell behind arrivals, and the report says what that did to the test
  itself: all 512 connections were in use, 61% of the run's requests left late, and the last
  two steps offered the server less at a time than their label says.
* The 68 errors are 67 answers that did not come within 30 seconds and one cancellation
  refused as `409 WRONG_STATE`, most likely because an earlier attempt at it had timed out at
  the client after taking effect on the server. The bookings those timeouts left in doubt
  were looked up and cancelled in the clean-up.
* The time series continues for 30 s after the schedule ends, while the backlog drains.

The steady run (40 requests a second for a minute) sent its 2,400 requests on time and got the
intended answer to each: 2,352 successes and the 48 `409 SLOT_TAKEN` it asked for, no limit
refusal, p50 39 ms, p99 276 ms. The spike run (20, then 300 for ten seconds, then 20) shows
the 25 seconds after the spike slower than the 25 before it (p50 241 ms against 99 ms) while
the backlog is worked off. `cold-auth` found no difference between cached and never-used
tokens, which is correct for a server that has neither a cache nor instances to start.
