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
