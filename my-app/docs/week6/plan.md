## 1a. The questions Qonnect asks

| Question | Who asks | Requirement | Kind of query |
| --- | --- | --- | --- |
| Who is waiting for this service, with their name and student ID? | Staff (persona: Ramon) | FR-07, FR-08 | JOIN of three tables (`tickets`, `users`, `services`) |
| What number am I in line, out of how many, and about how long is my wait? | Student (persona: Aira) | FR-03, FR-05 | Window function (`ROW_NUMBER()` and `COUNT(*) OVER (PARTITION BY service_id)`) |
| How many tickets were served, marked no-show or left, per service per day? | Staff (Ramon's report from Week 4) | FR-17 | Aggregate with `FILTER`, in a CTE, grouped by `created_at AT TIME ZONE 'Asia/Manila'` |
| Which services had tickets today, including ones with none? | Staff | FR-11, FR-17 | LEFT JOIN with GROUP BY |
| Who has waited longer than average? | Staff | FR-05, FR-08 | Scalar subquery (`now() - created_at > (SELECT AVG(...))`) |
| Which counter do I go to? | Student | FR-15 | JOIN of `tickets` and `counters` |
| What documents, and how many copies, does this service need? | Student | FR-12 | JOIN of `services`, `service_documents` and `documents` |

## 1b. API endpoints

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /api/v1/services` | List active services | 200 | | FR-11 |
| `GET /api/v1/services/{id}` | One service with its instructions and required documents | 200 | 404 | FR-12 |
| `POST /api/v1/services` | Add a service | 201 | 400, 409, 422 | FR-11 |
| `PATCH /api/v1/services/{id}` | Rename a service or switch it off | 200 | 400, 404, 409, 422 | FR-11 |
| `DELETE /api/v1/services/{id}` | Remove a service added by mistake (only if it has no tickets) | 204 | 404, 409 | FR-11 |
| `GET /api/v1/tickets?status=waiting&service_id=2` | List tickets, filtered by status and service, and paged | 200 | 400 | FR-07 |
| `POST /api/v1/tickets` | Join the queue (name, student ID, email, service, documents confirmed) | 201 | 400, 422 | FR-01, FR-02 |
| `GET /api/v1/tickets/{id}` | One ticket with its status, people ahead, estimated wait and counter | 200 | 404 | FR-03, FR-05, FR-15 |
| `PATCH /api/v1/tickets/{id}` | Change status (serve, no-show, leave) | 200 | 404, 409, 422 | FR-06, FR-09, FR-13 |
| `POST /api/v1/services/{id}/call-next` | Call the oldest waiting ticket for a service to the staff member's counter | 200 | 404, 409 | FR-08, FR-15 |
| `GET /api/v1/counters` | List counters | 200 | | FR-15 |
| `POST /api/v1/counters` | Add a counter (for example "Registrar Window 2") | 201 | 400, 409 | FR-15 |
| `PATCH /api/v1/users/{id}` | Set the counter a staff member is working at | 200 | 400, 404, 422 | FR-15 |

**Why there is no `DELETE /api/v1/tickets/{id}`:** tickets are never deleted in Qonnect. A student who leaves gets `status = 'left'` through `PATCH`, and staff mark a mistake as `no-show`. Ramon's daily report (FR-17) counts every ticket, so removing rows would make those counts wrong.

**Status codes used:**
- **400:** the body is not valid JSON, a required field is missing, or a query parameter is the wrong type (for example `?page=abc`).
- **404:** no service, ticket, counter or user with that `id`.
- **409:** the request clashes with the current state: serving a ticket that is still waiting (FR-13), calling next when no one is waiting, a duplicate service or counter name, or deleting a service that has tickets.
- **422:** the JSON is well formed but a value breaks a rule: an unknown status, a student ID not in `0000-0000` format, a switched-off service, or documents not confirmed (FR-02).