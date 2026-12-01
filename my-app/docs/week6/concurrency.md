# Week 6 concurrency

## The race: two staff press Call next at the same moment

The Week 4 `POST /staff/call-next` read the oldest waiting ticket, then updated it to `called`. If two staff members' requests both read before either one wrote, both got the same ticket: one student was called to two counters, and the next student was skipped.

## Two-terminal test in psql

I opened psql in two terminals (`docker exec -it qonnect-db psql -U qonnect -d qonnect`). Enrollment (`service_id = 1`) had three waiting tickets: #13, then #15 and #16. Terminal 1 ran its `SELECT` first and held the transaction open for 5 seconds before `COMMIT;`. Terminal 2 ran the same `SELECT` about 1 second later. `\timing on` shows how long each statement took.

### With `FOR UPDATE`

**Terminal 1:**

```
BEGIN;
SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting'
ORDER BY created_at, id LIMIT 1 FOR UPDATE;
 id
----
 13
(1 row)

Time: 1.245 ms
-- (5 seconds later)
COMMIT;
COMMIT
```

**Terminal 2:**

```
BEGIN;
SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting'
ORDER BY created_at, id LIMIT 1 FOR UPDATE;
 id
----
 13
(1 row)

Time: 3923.381 ms (00:03.923)
COMMIT;
COMMIT
```

Terminal 2 **waited** almost 4 seconds, because terminal 1 had locked row #13. It only continued when terminal 1 typed `COMMIT;`. It then returned **#13 again**, because terminal 1 never changed its status. The lock stops the two updates from overlapping, but the second staff member still waits, and only gets a different ticket if the first one has already marked #13 as `called`.

### With `FOR UPDATE SKIP LOCKED`

**Terminal 1:**

```
BEGIN;
SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting'
ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;
 id
----
 13
(1 row)

Time: 1.265 ms
-- (5 seconds later)
COMMIT;
COMMIT
```

**Terminal 2:**

```
BEGIN;
SELECT id FROM tickets WHERE service_id = 1 AND status = 'waiting'
ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;
 id
----
 15
(1 row)

Time: 1.460 ms
COMMIT;
COMMIT
```

Terminal 2 **did not wait** (1.5 ms instead of 3.9 s). It skipped #13, which terminal 1 had locked, and returned the **next** ticket, #15. This is what Call next needs: each staff member gets a different student, straight away.

`ORDER BY created_at, id` matters too: #15 and #16 were inserted in the same statement, so they have exactly the same `created_at`. Without `id` as a tie-breaker, their order is not fixed.

## In Flask

`call_next(service_id)` in [queries.py](../../queries.py) selects with `.with_for_update(skip_locked=True)`, sets the ticket to `called`, and commits, which releases the lock. `POST /staff/call-next` in [app.py](../../app.py) now always calls the next person for **one service**. On the dashboard, a selected service shows one Call next button that sends `service_id` in a hidden input. With "All services" selected, there is one Call next button per service that has someone waiting.

I checked it against the same data, from Python:

| Check | Result |
| --- | --- |
| Another connection holds a lock on #13, then `call_next(1)` runs | Returned #15 in 75 ms, without waiting |
| Two threads, each with its own session, call `call_next(1)` at the same moment | Got #13 and #16: two different tickets |
| `POST /staff/call-next` with no one left in Enrollment | "No one is waiting for that service." |
| `POST /staff/call-next` with no `service_id` | "No one is waiting for that service." Nothing is called |

The transaction is short: it locks, updates and commits in one request, and never waits for user input in between.

## The same race in Qonnect: joining the queue twice

FR-14 says a student can have only one active ticket per service. `POST /join` checks for an active ticket, then inserts a new one. If a student double-taps **Join** on a slow phone connection, two requests can both run the check, both find nothing, and both insert, giving the student two tickets in the same line.

A row lock cannot protect this, because there is no row to lock yet: the ticket does not exist when the check runs. A **UNIQUE constraint** protects it. The partial unique index `uq_tickets_one_active` on `(user_id, service_id) WHERE status IN ('waiting', 'called')` lets PostgreSQL reject the second insert, whichever request comes second:

```
INSERT INTO tickets (user_id, service_id) VALUES (12, 1);
ERROR:  duplicate key value violates unique constraint "uq_tickets_one_active"
DETAIL:  Key (user_id, service_id)=(12, 1) already exists.
```

`/join` catches the `IntegrityError`, rolls back, and returns 409, so the student keeps exactly one ticket. The check in Python only gives a friendlier message in the normal case; the index is what actually guarantees the rule. The same goes for a new student's first join: `users.email` and `users.student_id` are UNIQUE, so two requests cannot create the same user twice.

| Race | Protected by |
| --- | --- |
| Two staff press Call next at the same moment | Row lock (`FOR UPDATE SKIP LOCKED`) |
| A student taps Join twice | UNIQUE constraint (`uq_tickets_one_active`) |
| Two requests create the same new student | UNIQUE constraints on `users.email` and `users.student_id` |
