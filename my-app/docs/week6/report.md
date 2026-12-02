# Week 6 Report: Qonnect Queries, Concurrency, Performance and API

## Title details

| | |
| --- | --- |
| **App name** | Qonnect |
| **Setting** | MSU-IIT Registrar and Cashier offices: students get a queue ticket and track their place in line, and staff call and serve tickets from a dashboard |
| **Full name** | Kurt Renzo H. Azur |
| **Student ID** | 2024-0013 |
| **Section** | CS3 |
| **Date** | December 2, 2026 |
| **Pull request** | TODO: https://github.com/Draeze83/CCC181/pull/<number> |

## Plan

Before writing code I listed the questions Qonnect has to answer and the endpoints the API needs ([plan.md](plan.md)). Seven questions map to seven kinds of query: a three-table JOIN for Ramon's waiting list, a window function for Aira's place in line, a GROUP BY with `FILTER` in a CTE for the daily report, a LEFT JOIN for services with no tickets today, a scalar subquery for students waiting longer than average, and two smaller joins for counters and required documents. The plan also lists 13 endpoints under `/api/v1`, the status codes each one returns, and why there is no `DELETE` for tickets: Ramon's report (FR-17) counts every ticket.

Eight of those endpoints are built and documented in [docs/api.md](../api.md). The rest are listed there as not built yet.

## Queries

All queries are in [queries.py](../../queries.py), written with `text()` and named parameters. Full write-up: [queries.md](queries.md).

### JOIN: the staff waiting list

**Requirement:** FR-07, FR-08 (Ramon sees who is waiting, with name and service). **Where:** `/staff`.

```sql
SELECT t.id, t.service_id, u.name AS person, s.name AS service,
       t.status, t.created_at, ...
FROM tickets t
JOIN users u    ON u.id = t.user_id
JOIN services s ON s.id = t.service_id
WHERE t.status IN ('waiting', 'called')
  AND (CAST(:service_id AS integer) IS NULL OR t.service_id = :service_id)
ORDER BY t.created_at, t.id
```

This replaced an N+1: one load of `/staff` went from 4 `SELECT` statements to 2, and stays at 2 however long the queue is.

![Staff dashboard](screenshots/staff-dashboard.png)

### Window function: my place in line

**Requirement:** FR-03, FR-05 (Aira sees her position, how many are in line, and an estimated wait). **Where:** `/queue/<ticket_id>` and `GET /api/v1/tickets/{id}`.

```sql
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (PARTITION BY service_id ORDER BY created_at, id) AS position,
           COUNT(*)     OVER (PARTITION BY service_id)                         AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line FROM line WHERE id = :ticket_id
```

![My place](screenshots/my-place.png)

### Report 1: daily summary (GROUP BY, FILTER and a CTE)

**Requirement:** FR-17. **Where:** `/staff/reports`.

```sql
WITH daily AS (
    SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS day,
           COUNT(*)                                     AS joined,
           COUNT(*) FILTER (WHERE status = 'served')    AS served,
           COUNT(*) FILTER (WHERE status = 'no-show')   AS no_show,
           COUNT(*) FILTER (WHERE status = 'left')      AS left_queue
    FROM tickets
    GROUP BY 1
)
SELECT day, joined, served, no_show, left_queue,
       ROUND(100.0 * served / joined, 1) AS served_pct
FROM daily
ORDER BY day DESC
LIMIT 7
```

### Report 2: today by service (LEFT JOIN)

**Requirement:** FR-11, FR-17. **Where:** `/staff/reports`.

```sql
SELECT s.name,
       COUNT(t.id) AS tickets,
       AVG(t.called_at - t.created_at) AS avg_wait
FROM services s
LEFT JOIN tickets t
       ON t.service_id = s.id
      AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
          = (now() AT TIME ZONE 'Asia/Manila')::date
GROUP BY s.name
ORDER BY tickets DESC, s.name
```

The date condition is in `ON`, not `WHERE`, so services with no tickets today still show 0.

### Subquery: waiting longer than average

**Requirement:** FR-05, FR-08. **Where:** the **Waiting long** badge on `/staff`.

```sql
t.created_at < now() - (
    SELECT AVG(called_at - created_at)
    FROM tickets
    WHERE called_at IS NOT NULL
) AS waiting_long
```

### Ramon's report: finished tickets per service per day

**Requirement:** FR-17 (which service needs another counter open). **Where:** `/staff/reports`.

```sql
SELECT (t.created_at AT TIME ZONE 'Asia/Manila')::date AS day,
       s.name AS service,
       COUNT(*) FILTER (WHERE t.status = 'served')  AS served,
       COUNT(*) FILTER (WHERE t.status = 'no-show') AS no_show,
       COUNT(*) FILTER (WHERE t.status = 'left')    AS left_queue
FROM tickets t
JOIN services s ON s.id = t.service_id
WHERE (t.created_at AT TIME ZONE 'Asia/Manila')::date
      > (now() AT TIME ZONE 'Asia/Manila')::date - 7
GROUP BY 1, s.name
HAVING COUNT(*) FILTER (WHERE t.status IN ('served', 'no-show', 'left')) > 0
ORDER BY day DESC, s.name
```

![Reports page](screenshots/reports.png)

## Correctness

On Dec 01, 2026 (Manila time) there were no tickets before the test. Through the Join form I created five tickets: four for Enrollment (#10–#13) and one for Document Requests (#14). I called and served #10 and #11, and #12 left the queue. #13 and #14 stayed waiting.

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | joined 5, served 2, no-show 0, left 1, 40.0% | joined 5, served 2, no-show 0, left 1, 40.0% | Yes |
| Today by service | Enrollment 4, Document Requests 1, Clearance Verification 0, Payments and Fees 0, Registration 0, Student Records 0 | Enrollment 4, Document Requests 1, Clearance Verification 0, Payments and Fees 0, Registration 0, Student Records 0 | Yes |
| Average wait today | Enrollment: two called tickets, each called within a minute, so 0 min; Document Requests: none called, so – | Enrollment 0 min, Document Requests – | Yes |
| Ramon's report, today | Enrollment: served 2, no-show 0, left 1; no row for Document Requests (nothing finished) | Enrollment: served 2, no-show 0, left 1; no other row for today | Yes |
| Waiting long | Average wait is about 38 seconds, so #1 (called, joined Nov 09) and #3 (waiting, joined Nov 16) are flagged; #13 and #14, joined seconds before, are not | Badge on #1 and #3 only | Yes |

The JOIN also kept every row: `count(*)` of waiting and called tickets in psql (2) matched the rows on `/staff` (2), with and without the service filter.

## Concurrency

Full write-up: [concurrency.md](concurrency.md).

**Two-terminal test.** Enrollment had three waiting tickets: #13, #15 and #16. Terminal 1 selected the oldest waiting ticket and held its transaction open for 5 seconds; terminal 2 ran the same `SELECT` about a second later.

| Lock | Terminal 1 got | Terminal 2 got | Terminal 2 took |
| --- | --- | --- | --- |
| `FOR UPDATE` | #13 | #13, after terminal 1 committed | 3923 ms (it waited) |
| `FOR UPDATE SKIP LOCKED` | #13 | #15 | 1.5 ms |

Plain `FOR UPDATE` stops the two updates overlapping, but the second staff member waits and still gets #13. `SKIP LOCKED` gives each staff member a different student straight away, which is what Call next needs. `call_next()` now uses `.with_for_update(skip_locked=True)` and orders by `created_at, id`, because tickets inserted in one statement share the same `created_at`. From Python, two threads calling `call_next(1)` at the same moment got #13 and #16.

**The race in my own setting.** A student on slow campus Wi-Fi double-taps **Join**. Both requests check for an active ticket, both find none, and both insert. A row lock cannot help, because the row does not exist yet. The partial unique index `uq_tickets_one_active (user_id, service_id) WHERE status IN ('waiting', 'called')` makes PostgreSQL reject the second insert; the app catches the `IntegrityError` and returns 409, so the student keeps exactly one ticket (FR-14).

## Performance

Full write-up with the test data SQL: [performance.md](performance.md). Test data: 180,384 tickets over 90 days, 58 of them waiting for service 2.

```sql
EXPLAIN ANALYZE
SELECT id FROM tickets
WHERE service_id = 2 AND status = 'waiting'
ORDER BY created_at, id;
```

**Before** (no partial index):

```
Gather Merge  (actual time=9.657..11.863 rows=58 loops=1)
  ->  Sort  ...
        ->  Parallel Seq Scan on tickets  (actual time=3.054..7.604 rows=29 loops=2)
              Filter: ((service_id = 2) AND ((status)::text = 'waiting'::text))
              Rows Removed by Filter: 90167
Execution Time: 11.927 ms
```

**After** (`ix_tickets_waiting` on `(service_id, created_at) WHERE status = 'waiting'`, migration `469dac79e596_add_ticket_indexes.py`):

```
Sort  (actual time=0.209..0.213 rows=58 loops=1)
  ->  Bitmap Heap Scan on tickets  (actual time=0.036..0.174 rows=58 loops=1)
        Recheck Cond: ((service_id = 2) AND ((status)::text = 'waiting'::text))
        ->  Bitmap Index Scan on ix_tickets_waiting  (actual time=0.023..0.024 rows=58 loops=1)
              Index Cond: (service_id = 2)
Execution Time: 0.243 ms
```

| Setup | Plan | Execution time (5 runs) |
| --- | --- | --- |
| No partial index | Parallel Seq Scan on tickets | 9.0 to 11.4 ms |
| `uq_tickets_one_active` only | Bitmap Index Scan on `uq_tickets_one_active` | 0.08 to 0.20 ms |
| `ix_tickets_waiting` added | Bitmap Index Scan on `ix_tickets_waiting` | 0.08 to 0.20 ms |

**What changed:** without an index, PostgreSQL read all 180,000 tickets and threw away 99.97% of them (about 10 ms). With `ix_tickets_waiting` it goes straight to the 58 waiting tickets, about 100 times faster. Our Week 4 unique index `uq_tickets_one_active` already covered active rows, so against the schema as it stood the gain is small, but the new index matches the query exactly (no extra filter for `called` rows, estimated cost 4.67 against 11.26) and is only 32 kB. It serves `call_next()` and `queue_position()`. I also added `ix_tickets_created_at` for the reports and `ix_tickets_user_id` for the foreign key.

## API

Full documentation with example requests and responses: [docs/api.md](../api.md).

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /api/v1/services` | List active services | 200 | 405 | FR-11 |
| `GET /api/v1/services/{id}` | One service with its instructions and required documents | 200 | 404 | FR-12 |
| `GET /api/v1/tickets` | List tickets, filtered by status and service, and paged | 200 | 400 | FR-07 |
| `POST /api/v1/tickets` | Join the queue | 201 | 400, 409, 422 | FR-01, FR-02, FR-14 |
| `GET /api/v1/tickets/{id}` | One ticket with its status and place in line | 200 | 404 | FR-03, FR-05 |
| `PATCH /api/v1/tickets/{id}` | Change a ticket's status (call, serve, no-show, leave) | 200 | 400, 404, 409, 422 | FR-06, FR-09, FR-13 |
| `POST /api/v1/services/{id}/call-next` | Call the oldest waiting ticket for a service | 200 | 404, 409 | FR-08 |
| `GET /api/v1/counters` | List counters | 200 | 405 | FR-15 |
| `POST /api/v1/counters` | Add a counter | 201 | 400, 409, 422 | FR-15 |

**Success:** `POST /api/v1/tickets` → 201 Created with a `Location` header and the new waiting ticket.

![API success response](screenshots/api-success.png)

**Error:** `POST /api/v1/tickets` with a bad email, a 3-digit student ID, an unknown service and documents not confirmed → 422 with `errors` naming each field.

![API error response](screenshots/api-error.png)

## Tests

The Postman collection [qonnect.postman_collection.json](qonnect.postman_collection.json) has a success and a failure request for every endpoint and runs in order as a story: list services, create a ticket, read it, try invalid changes, call next, serve it, then the counters. Collection Runner: **44 tests, 44 passed, 0 failed**, in 2.19 s, average response 8 ms.

![Collection Runner results, part 1](screenshots/qonnect-test-screenshot-1.png)
![Collection Runner results, part 2](screenshots/qonnect-test-screenshot-2.png)
![Collection Runner results, part 3](screenshots/qonnect-test-screenshot-3.png)
![Collection Runner results, part 4](screenshots/qonnect-test-screenshot-4.png)
![Collection Runner results, part 5](screenshots/qonnect-test-screenshot-5.png)

## Reflection

**Hardest this week:** the Call next race. My first lock (`FOR UPDATE`) looked correct but only made the second staff member wait and then hand back the same ticket. I only saw it when I held a transaction open in one psql terminal and ran the same query in another. `SKIP LOCKED` fixed it, and the test also showed that `ORDER BY created_at` alone is not a fixed order, because tickets inserted together share a timestamp.

**One thing I would change before the Flutter app uses the API:** the ticket object has no counter and no estimated wait. The web My place page works them out in Flask, but a Flutter client calling `GET /api/v1/tickets/{id}` only gets `position` and `in_line`, so it would have to repeat the wait calculation and could not tell Aira which window to go to (FR-15). I would add `counter` and `estimated_wait_minutes` to `ticket_json()` so every client shows the same thing.

## Declaration

- **Claude Code (Anthropic):** used to review my queries and API against my plan, explain `EXPLAIN ANALYZE` output and locking behaviour, and draft this report, `demo-plan.md` and `api.md`. I checked and edited everything before submitting.
