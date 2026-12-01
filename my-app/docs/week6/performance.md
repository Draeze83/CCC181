# Week 6: Indexes and performance

## 6a. Test data

Run in the development database only. Two changes from the handout SQL, both forced by our schema:

- `users` needs a `student_id` (`ck_users_student_has_id`), so each test user gets `9999-0001` to `9999-0050`.
- `tickets` needs `called_at` and `finished_at` to match the status (`ck_tickets_called_first`, `ck_tickets_finished_matches_status`), and `uq_tickets_one_active` allows only one waiting ticket per student per service. `ON CONFLICT DO NOTHING` drops the extra waiting tickets.

```sql
INSERT INTO users (name, email, student_id)
SELECT 'Test ' || n, 'test' || n || '@example.com', '9999-' || lpad(n::text, 4, '0')
FROM generate_series(1, 50) AS n
ON CONFLICT DO NOTHING;

INSERT INTO tickets (user_id, service_id, status, created_at, called_at, finished_at)
SELECT user_id, service_id, status, created_at,
       CASE WHEN status IN ('served', 'no-show') THEN created_at + wait END,
       CASE WHEN status IN ('served', 'no-show') THEN created_at + wait + INTERVAL '5 minutes'
            WHEN status = 'left' THEN created_at + wait END
FROM (
    SELECT u.ids[1 + floor(random() * array_length(u.ids, 1))::int] AS user_id,
           s.ids[1 + floor(random() * array_length(s.ids, 1))::int] AS service_id,
           (ARRAY['waiting', 'served', 'served', 'served', 'served', 'served',
                  'served', 'no-show', 'left', 'left'])[1 + floor(random() * 10)::int] AS status,
           now() - random() * INTERVAL '90 days' AS created_at,
           random() * INTERVAL '30 minutes' AS wait
    FROM generate_series(1, 200000),
         (SELECT array_agg(id) AS ids FROM users) AS u,
         (SELECT array_agg(id) AS ids FROM services) AS s
) g
ON CONFLICT DO NOTHING;

ANALYZE tickets;
```

Result: 180,384 tickets were inserted (the rest were duplicate waiting tickets). The status counts were 120,205 served, 39,962 left, 19,877 no-show, 347 waiting and 1 called. Service 2 had 58 waiting tickets.

## 6b. Before

```sql
EXPLAIN ANALYZE
SELECT id FROM tickets
WHERE service_id = 2 AND status = 'waiting'
ORDER BY created_at, id;
```

### As the schema stood (with `uq_tickets_one_active`)

```
                                                              QUERY PLAN
---------------------------------------------------------------------------------------------------------------------------------------
 Sort  (cost=247.04..247.21 rows=69 width=12) (actual time=0.144..0.147 rows=58 loops=1)
   Sort Key: created_at, id
   Sort Method: quicksort  Memory: 26kB
   ->  Bitmap Heap Scan on tickets  (cost=11.28..244.93 rows=69 width=12) (actual time=0.028..0.110 rows=58 loops=1)
         Recheck Cond: ((service_id = 2) AND ((status)::text = ANY ('{waiting,called}'::text[])))
         Filter: ((status)::text = 'waiting'::text)
         Heap Blocks: exact=34
         ->  Bitmap Index Scan on uq_tickets_one_active  (cost=0.00..11.26 rows=69 width=0) (actual time=0.015..0.015 rows=59 loops=1)
               Index Cond: (service_id = 2)
 Planning Time: 0.419 ms
 Execution Time: 0.185 ms
(11 rows)
```

There was no Seq Scan. Our Week 4 partial unique index `uq_tickets_one_active (user_id, service_id) WHERE status IN ('waiting', 'called')` already holds only the active rows, so PostgreSQL scans that whole small index for `service_id = 2`. It then filters out the `called` rows.

### Without any partial index (baseline)

To see what the query costs with no index to help, we dropped `uq_tickets_one_active` inside a transaction and rolled it back:

```sql
BEGIN;
DROP INDEX uq_tickets_one_active;
EXPLAIN ANALYZE SELECT id FROM tickets WHERE service_id = 2 AND status = 'waiting' ORDER BY created_at, id;
ROLLBACK;
```

```
                                                         QUERY PLAN
----------------------------------------------------------------------------------------------------------------------------
 Gather Merge  (cost=4417.80..4422.52 rows=41 width=12) (actual time=9.657..11.863 rows=58 loops=1)
   Workers Planned: 1
   Workers Launched: 1
   ->  Sort  (cost=3417.79..3417.89 rows=41 width=12) (actual time=7.661..7.664 rows=29 loops=2)
         Sort Key: created_at, id
         Sort Method: quicksort  Memory: 26kB
         Worker 0:  Sort Method: quicksort  Memory: 25kB
         ->  Parallel Seq Scan on tickets  (cost=0.00..3416.69 rows=41 width=12) (actual time=3.054..7.604 rows=29 loops=2)
               Filter: ((service_id = 2) AND ((status)::text = 'waiting'::text))
               Rows Removed by Filter: 90167
 Planning Time: 0.306 ms
 Execution Time: 11.927 ms
(12 rows)
```

## 6c. Migration

`models.py`: `Ticket.user_id` now has `index=True`, and two entries were added to `Ticket.__table_args__`:

```python
Index("ix_tickets_waiting", "service_id", "created_at",
      postgresql_where=text("status = 'waiting'")),
Index("ix_tickets_created_at", "created_at"),
```

The migration is `migrations/versions/469dac79e596_add_ticket_indexes.py`. It creates `ix_tickets_created_at`, `ix_tickets_user_id` and `ix_tickets_waiting`, and `ix_tickets_waiting` has `postgresql_where=sa.text("status = 'waiting'")`.

## 6d. After

```
                                                            QUERY PLAN
-----------------------------------------------------------------------------------------------------------------------------------
 Sort  (cost=191.90..192.03 rows=53 width=12) (actual time=0.209..0.213 rows=58 loops=1)
   Sort Key: created_at, id
   Sort Method: quicksort  Memory: 26kB
   ->  Bitmap Heap Scan on tickets  (cost=4.68..190.38 rows=53 width=12) (actual time=0.036..0.174 rows=58 loops=1)
         Recheck Cond: ((service_id = 2) AND ((status)::text = 'waiting'::text))
         Heap Blocks: exact=34
         ->  Bitmap Index Scan on ix_tickets_waiting  (cost=0.00..4.67 rows=53 width=0) (actual time=0.023..0.024 rows=58 loops=1)
               Index Cond: (service_id = 2)
 Planning Time: 0.730 ms
 Execution Time: 0.243 ms
(10 rows)
```

### Timing over 5 runs

| Setup | Plan | Execution time (5 runs) |
| --- | --- | --- |
| No partial index | Parallel Seq Scan on tickets | 9.0 to 11.4 ms |
| `uq_tickets_one_active` only (before) | Bitmap Index Scan on `uq_tickets_one_active` | 0.08 to 0.20 ms |
| `ix_tickets_waiting` added (after) | Bitmap Index Scan on `ix_tickets_waiting` | 0.08 to 0.20 ms |

### Comparison

Without a partial index, PostgreSQL reads all 180,000 tickets in a Parallel Seq Scan and throws away 99.97% of them. That takes about 10 ms. With `ix_tickets_waiting`, it goes straight to the 58 waiting tickets for service 2 in about 0.1 ms, roughly 100 times faster. Compared with our real "before" plan, the gain is small: `uq_tickets_one_active` already indexed the active rows. Still, `ix_tickets_waiting` matches the query exactly (no extra `Filter` step for `called` rows, estimated cost 4.67 against 11.26), and it keeps the line in `created_at` order within each service. The index is also tiny: 32 kB, compared with about 4 MB for `ix_tickets_created_at`, because it only holds waiting rows.

`ix_tickets_waiting` serves `call_next()` and `queue_position()`, which both filter on `status = 'waiting'`. The staff waiting list (`WAITING_LIST`) filters on `status IN ('waiting', 'called')`, so that query keeps using `uq_tickets_one_active`.
