# Week 6 queries

## Staff dashboard: one JOIN instead of one query per ticket

`GET /staff` now gets the queue from `waiting_list()` in [queries.py](../../queries.py). It is one query that joins `tickets`, `users` and `services`, written with `text()` and the named parameter `:service_id` (no f-strings).

### Number of `SELECT` statements

I counted the `SELECT` statements that one load of `/staff` sends to PostgreSQL, before the change (commit `04c7f71`) and after. Both runs used the same data: 2 tickets waiting or called, from 2 different students.

| Page | Before | After |
| --- | --- | --- |
| `/staff` | 4 | 2 |
| `/staff?service_id=6` (Clearance Verification) | 4 | 2 |

**Before (4):**

1. `SELECT ... FROM tickets` for the queue
2. `SELECT ... FROM services` for the service filter
3. `SELECT ... FROM users` for the first ticket's `{{ t.user.name }}`
4. `SELECT ... FROM users` for the second ticket's `{{ t.user.name }}`

This is the N+1 problem. The template loaded each ticket's student with its own query, so the count grows by one for every student in the queue: 20 waiting students would mean 22 queries. `{{ t.service.name }}` added no queries only because the service filter had already loaded every service.

**After (2):**

1. `SELECT t.id, u.name AS person, s.name AS service, ... FROM tickets t JOIN users u ... JOIN services s ...` for the queue
2. `SELECT ... FROM services` for the service filter

This stays at 2 no matter how many tickets are in the queue.

### Row-count check

The JOIN did not lose or repeat any rows. The count in psql matches the number of rows on the dashboard:

| Check | psql `count(*)` | Rows on dashboard |
| --- | --- | --- |
| `SELECT count(*) FROM tickets WHERE status IN ('waiting', 'called');` | 2 | 2 (`/staff`) |
| `SELECT count(*) FROM tickets WHERE status IN ('waiting', 'called') AND service_id = 6;` | 2 | 2 (`/staff?service_id=6`) |

## Reports page (`GET /staff/reports`)

All three report queries live in [queries.py](../../queries.py) and are shown on [reports.html](../../templates/reports.html). Every day is a Philippine date (`AT TIME ZONE 'Asia/Manila'`), because times are stored in UTC.

### Daily summary: GROUP BY, FILTER and a CTE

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

### Today by service: LEFT JOIN and an interval average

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

The date condition is in `ON`, not `WHERE`, so services with no tickets today still appear with 0.

### Waiting long: a scalar subquery

Added to `WAITING_LIST`, right after `t.created_at`. The staff dashboard shows a **Waiting long** badge when it is true.

```sql
t.created_at < now() - (
    SELECT AVG(called_at - created_at)
    FROM tickets
    WHERE called_at IS NOT NULL
) AS waiting_long
```

### Ramon's report (FR-17): finished tickets per service per day

Ramon wants to know which service needs another counter open, so this counts served, no-show and left tickets for each service and day over the last 7 days. `HAVING` drops service-days where nothing has finished yet (only waiting or called tickets), since a row of zeros tells him nothing.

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

### Checking the numbers by hand

On Dec 01, 2026 (Manila time) there were no tickets before the test. Through the Join form I created five tickets: four for Enrollment (#10–#13) and one for Document Requests (#14). I called and served #10 and #11, and #12 left the queue. #13 and #14 stayed waiting.

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | joined 5, served 2, no-show 0, left 1, 40.0% | joined 5, served 2, no-show 0, left 1, 40.0% | Yes |
| Today by service | Enrollment 4, Document Requests 1, Clearance Verification 0, Payments and Fees 0, Registration 0, Student Records 0 | Enrollment 4, Document Requests 1, Clearance Verification 0, Payments and Fees 0, Registration 0, Student Records 0 | Yes |
| Average wait today | Enrollment: two called tickets, each called within a minute, so 0 min; Document Requests: none called, so – | Enrollment 0 min, Document Requests – | Yes |
| Ramon's report, today | Enrollment: served 2, no-show 0, left 1; no row for Document Requests (nothing finished) | Enrollment: served 2, no-show 0, left 1; no other row for today | Yes |
| Waiting long | Average wait is about 38 seconds, so #1 (called, joined Nov 09) and #3 (waiting, joined Nov 16) are flagged; #13 and #14, joined seconds before, are not | Badge on #1 and #3 only | Yes |
