# Week 6 demo plan

Initial presentation on **December 2, 2026**: 7 minutes. On **December 16** I add 2 to 3 minutes for the Flutter app, plus any fixes from the December 2 feedback (see the end of this file).

| Time | Part | What I will show |
| --- | --- | --- |
| 1 min | Problem | **Setting:** MSU-IIT Registrar and Cashier offices. **Personas:** Aira (2nd-year student, joins from her phone between classes) and Ramon (staff at the counter, desktop). **Problem:** students stand in one long line with no idea when their turn comes, and staff have no record of who was served or skipped. **MVP:** a student joins a service, sees their place in line and leaves if needed; staff call next, serve or mark no-show from a dashboard. |
| 2 min | User flow | DevTools at phone width (390 px): `/join` → choose **Enrollment**, fill in name, student ID and email, confirm documents → **My place** at `/queue/<id>` shows the ticket number, people ahead and estimated wait. Switch to a wide window: `/staff` → filter Enrollment → **Call next** → the ticket shows *called* → **Served**. Go back to the phone tab: the status has changed. |
| 1 min | Data | `docs/week4/erd.png`: users, services, tickets, counters, documents. In psql: `SELECT id, user_id, service_id, status, created_at FROM tickets ORDER BY id DESC LIMIT 1;` to show the ticket I just served. Then `/staff/reports`: daily summary, today by service, and Ramon's report. |
| 2 min | API | Postman: **Run collection** on Qonnect (44 tests, all pass). Then send one request that must fail: `POST /api/v1/tickets` with the same student and service as a waiting ticket → **409** `Already in this queue as ticket #N.` (backup: the invalid-fields request → **422** with `errors` naming each field). |
| 1 min | Code | `call_next()` in `queries.py`: it picks the oldest waiting ticket for one service, ordered by `created_at, id`, with `FOR UPDATE SKIP LOCKED`, so two staff pressing Call next at the same moment get two different students. Then it sets `called` and commits, which releases the lock. |

## Failure plan

**Before my turn** (at least 10 minutes before):

1. Start Docker Desktop, then `docker compose up -d` and wait until `docker compose ps` shows `healthy`.
2. Activate `.venv`, run `flask --app app db upgrade` and `flask --app app seed`.
3. Start the app with `flask --app app run` and open these tabs: `/join` (DevTools phone width), `/staff`, `/staff/reports`, Postman with the Qonnect collection, and a terminal with `docker exec -it qonnect-db psql -U qonnect -d qonnect`.
4. Join two or three tickets in Enrollment so the queue, reports and Call next have data.
5. Do one dry run of the Postman collection, so I know it is green.

**If something fails during the demo:** I do not debug live. I switch to the screenshots:

- Postman Collection Runner results: [`screenshots/qonnect-test-screenshot-1.png`](screenshots/qonnect-test-screenshot-1.png) to [`-5.png`](screenshots/qonnect-test-screenshot-5.png)
- Join, My place and staff dashboard: [`../week3/screenshots/`](../week3/screenshots/)
- psql and dashboard: [`../week4/screenshots/`](../week4/screenshots/)
- Reports page, success and error responses: the screenshots in [`report.md`](report.md)

If the app is up but Postman fails, I show the same requests from [`../api.md`](../api.md), which has real responses copied from a run.

## Answers to practise aloud

**Data: Why these tables and keys? What happens on delete?**
A user has many tickets, a service has many tickets, and a counter has many tickets called to it, so `tickets` holds the foreign keys. Services and documents are many-to-many, so `service_documents` links them with a composite key. On delete, `tickets → users`, `tickets → services` and `tickets → counters` are **RESTRICT**, because Ramon's report counts every old ticket; services are switched off with `is_active` instead of deleted. `users.counter_id` is **SET NULL**: if a counter goes, the staff member still exists. `service_documents.service_id` is **CASCADE**, because a link means nothing without its service.

**Queries: Walk me through this join. Where is your index used?**
`WAITING_LIST` starts from `tickets`, joins `users` on `u.id = t.user_id` to get the student's name, and `services` on `s.id = t.service_id` to get the service name. It keeps only waiting and called tickets, optionally one service, ordered by `created_at, id`. One query replaced the N+1 (4 SELECTs became 2). The index: `call_next()` and `queue_position()` filter on `status = 'waiting'` and `service_id`, so they use the partial index `ix_tickets_waiting (service_id, created_at) WHERE status = 'waiting'`. `EXPLAIN ANALYZE` showed a Bitmap Index Scan on it, about 0.1 ms, against about 10 ms for a Seq Scan over 180,000 tickets.

**Concurrency: What if two users do this at the same moment?**
Two staff pressing Call next: `FOR UPDATE SKIP LOCKED` locks the first waiting row, and the second transaction skips it and takes the next one. I tested it in two psql terminals: with plain `FOR UPDATE` the second waited 3.9 s and got the same ticket; with `SKIP LOCKED` it got the next ticket in 1.5 ms. A student double-tapping Join: there is no row to lock yet, so the partial unique index `uq_tickets_one_active (user_id, service_id) WHERE status IN ('waiting', 'called')` rejects the second insert, and the app returns 409.

**API design: Why this status code? Why PATCH and not PUT?**
422 when the JSON is well formed but a value breaks a rule (bad student ID, unknown status). 409 when the request is valid but clashes with the current state (serving a ticket that is still waiting, a second ticket in the same queue, no one to call). 400 when the body is not JSON at all. PATCH because the client sends only the field that changes, `{"status": "served"}`; PUT would mean sending the whole ticket and replacing it, and the client should not set `created_at` or `called_at`.

**Validation: What stops bad data if someone skips your form?**
Three layers. The form has HTML rules for the user. The server validates again: `POST /join` in `app.py` checks every field, and the API's `validate_ticket()` in `api.py` checks the same rules, so Postman or curl cannot skip them. The database is the last layer: CHECK constraints (student ID format `^[0-9]{4}-[0-9]{4}$`, lowercase email, status values, `called_at` set when called), NOT NULL, UNIQUE and foreign keys. Even a raw `INSERT` in psql is rejected.

**Process: Show the issue, branch and pull request for this feature.**
Branch `feature/week6-api`. The plan was merged first as "Plan Week 6 queries and API (#6)". Issue and pull request: open them on GitHub (`Draeze83/CCC181`) and show the commits on the branch: queue position, reports, call next with locking, indexes, API blueprint.

## Rehearsal

| Date | Time taken | What to fix |
| --- | --- | --- |
| | | |

Rehearse at least once with a timer. If over 7 minutes, cut the psql row and show the ERD and Reports page only.

## December 16 additions

| Time | Part | What I will show |
| --- | --- | --- |
| 2–3 min | Flutter app | *To fill in:* the Flutter app joining the queue and reading `GET /api/v1/tickets/{id}` from this API |
| | Fixes | *To fill in:* the feedback from December 2 and what I changed |
