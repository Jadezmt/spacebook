# Design notes

Two questions this project gets asked.

**Is this over-engineered for booking a room?** The problem is small; three guarantees are not,
and each piece of machinery is there for one of them, with a measurement of what happens without
it ([BOOKING_LIFECYCLE.md](../BOOKING_LIFECYCLE.md)):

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
([ACCESS_AND_LIMITS.md](../ACCESS_AND_LIMITS.md)). Moving to Cognito would replace the sign-in
functions and the authorizer; the functions behind it read the caller from the authorizer's
context and would not change, nor would the rules about who may touch what.
