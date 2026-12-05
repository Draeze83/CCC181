# Qonnect API

A JSON API for the Qonnect queue, under `/api/v1`. It does the same things as the web pages: list services, join the queue, check a ticket, call the next student, and serve or mark a ticket.

- **Base URL (local):** `http://127.0.0.1:5000/api/v1`
- **Requests and responses** are JSON. Send `Content-Type: application/json` with every body.
- **Times** are ISO 8601 in UTC, for example `2026-12-01T16:18:14.956205+00:00`.
- **Tests:** the Postman collection [`week6/qonnect.postman_collection.json`](week6/qonnect.postman_collection.json) has a success and a failure request for every endpoint below.

The examples on this page are real responses copied from a Postman run.

## Endpoints

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| [`GET /api/v1/services`](#get-apiv1services) | List active services | 200 | 405 | FR-11 |
| [`GET /api/v1/services/{id}`](#get-apiv1servicesid) | One service with its instructions and required documents | 200 | 404 | FR-12 |
| [`GET /api/v1/tickets`](#get-apiv1tickets) | List tickets, filtered by status and service, and paged | 200 | 400 | FR-07 |
| [`POST /api/v1/tickets`](#post-apiv1tickets) | Join the queue | 201 | 400, 409, 422 | FR-01, FR-02, FR-14 |
| [`GET /api/v1/tickets/{id}`](#get-apiv1ticketsid) | One ticket with its status and place in line | 200 | 404 | FR-03, FR-05 |
| [`PATCH /api/v1/tickets/{id}`](#patch-apiv1ticketsid) | Change a ticket's status (call, serve, no-show, leave) | 200 | 400, 403, 404, 409, 422 | FR-06, FR-09, FR-13 |
| [`POST /api/v1/services/{id}/call-next`](#post-apiv1servicesidcall-next) | Call the oldest waiting ticket for a service | 200 | 404, 409 | FR-08 |
| [`GET /api/v1/counters`](#get-apiv1counters) | List counters | 200 | 405 | FR-15 |
| [`POST /api/v1/counters`](#post-apiv1counters) | Add a counter | 201 | 400, 409, 422 | FR-15 |

The Week 6 plan ([`week6/plan.md`](week6/plan.md)) also lists `POST`, `PATCH` and `DELETE` for single services and `PATCH /api/v1/users/{id}`. They are not built yet; this page will add them when they are.

There is no `DELETE /api/v1/tickets/{id}`. Tickets are never deleted, because the daily report (FR-17) counts every one. A student who leaves gets `status: "left"` and staff mark a mistake as `no-show`, both through `PATCH`.

## Errors

Every error has the same shape. `errors` appears only when specific fields are wrong, and maps each field name to a message.

```json
{ "title": "Invalid ticket.", "status": 422, "errors": { "service_id": "No such service." } }
```

| Status | Meaning |
| --- | --- |
| **400 Bad Request** | The body is not a JSON object, a query parameter has a value the API does not know, or a value the database cannot hold (an `id` larger than 2,147,483,647, or a NUL character in text). |
| **403 Forbidden** | Leaving a ticket that this client did not create (see `PATCH /api/v1/tickets/{id}`). |
| **404 Not Found** | No ticket or service with that `id`, or no such URL under `/api/v1`. |
| **405 Method Not Allowed** | The URL exists but not with that method, for example `DELETE /api/v1/services`. |
| **409 Conflict** | The request clashes with the current state: a second active ticket in the same queue, a status change the queue does not allow, calling next when no one is waiting, or a duplicate counter name. |
| **422 Unprocessable Entity** | The JSON is well formed but a value breaks a rule. `errors` names each bad field. |
| **500 Internal Server Error** | Something failed on the server. The body is `{"title": "Something went wrong.", "status": 500}`. |

## The ticket object

Ticket endpoints return this object.

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | integer | Ticket number |
| `status` | string | `waiting`, `called`, `served`, `no-show` or `left` |
| `service_id` | integer | The service the ticket is for |
| `service` | string | The service's name |
| `position` | integer or `null` | Place in line, starting at 1. `null` once the ticket is no longer waiting. |
| `in_line` | integer or `null` | How many tickets are waiting for this service. `null` once the ticket is no longer waiting. |
| `created_at` | string | When the student joined |
| `called_at` | string or `null` | When staff called the ticket |

---

### GET /api/v1/services

List the services students can join, sorted by name. Switched-off services are left out.

**Parameters:** none.

**200 OK**

```json
[
  { "avg_minutes": 5, "id": 6, "name": "Clearance Verification" },
  { "avg_minutes": 5, "id": 2, "name": "Document Requests" },
  { "avg_minutes": 5, "id": 1, "name": "Enrollment" },
  { "avg_minutes": 5, "id": 3, "name": "Payments and Fees" },
  { "avg_minutes": 5, "id": 5, "name": "Registration" },
  { "avg_minutes": 5, "id": 4, "name": "Student Records" }
]
```

`avg_minutes` is the average time to serve one student, used to estimate the wait.

**405 Method Not Allowed** · `DELETE /api/v1/services`

```json
{ "status": 405, "title": "Method Not Allowed" }
```

---

### GET /api/v1/services/{id}

One service with what a student must read before joining (FR-12): its instructions, and each required document with how many copies to bring. A switched-off service returns 404, the same as one that does not exist.

**200 OK** · `GET /api/v1/services/4`

```json
{ "avg_minutes": 5, "id": 4, "name": "Student Records",
  "instructions": "Say which record you need to see or correct. For a name correction, bring your PSA birth certificate and a photocopy.",
  "documents": [
    { "copies": 2, "name": "PSA birth certificate (original and photocopy)" },
    { "copies": 1, "name": "Student ID" }
  ] }
```

**404 Not Found** · `GET /api/v1/services/999999`

```json
{ "status": 404, "title": "Not Found" }
```

---

### GET /api/v1/tickets

List tickets with one status, oldest first, one page at a time.

**Query parameters**

| Name | Default | Meaning |
| --- | --- | --- |
| `status` | `waiting` | `waiting`, `called`, `served`, `no-show` or `left` |
| `service_id` | all services | Only tickets for this service |
| `limit` | `20` | Tickets per page, from 1 to 100 |
| `offset` | `0` | How many tickets to skip |

**200 OK** · `GET /api/v1/tickets?status=waiting&service_id=6&limit=20&offset=0`

```json
{
  "items": [
    { "called_at": null, "created_at": "2026-12-01T16:18:14.956205+00:00", "id": 18,
      "in_line": 1, "position": 1, "service": "Clearance Verification",
      "service_id": 6, "status": "waiting" }
  ],
  "limit": 20,
  "offset": 0,
  "total": 1
}
```

`total` counts every matching ticket, not just this page.

**400 Bad Request** · `GET /api/v1/tickets?status=lost`

```json
{ "status": 400, "title": "Unknown status 'lost'." }
```

---

### POST /api/v1/tickets

Join the queue. The rules are the same as the Join form.

**Body**

| Field | Type | Rule |
| --- | --- | --- |
| `name` | string | Required, up to 100 characters |
| `email` | string | A school email ending in `@g.msuiit.edu.ph`, up to 120 characters (any capitals are stored in lowercase) |
| `student_id` | string | 8 digits, with or without the dash: `2024-0013` or `20240013` |
| `service_id` | integer | An active service |
| `has_documents` | boolean | Must be `true`: the student confirms they have the required documents (FR-02) |

```json
{
  "name": "Ana Santos",
  "email": "s41894921@g.msuiit.edu.ph",
  "student_id": "4189-4921",
  "service_id": 6,
  "has_documents": true
}
```

**201 Created** · `Location: /api/v1/tickets/18`

```json
{ "called_at": null, "created_at": "2026-12-01T16:18:14.956205+00:00", "id": 18,
  "in_line": 1, "position": 1, "service": "Clearance Verification",
  "service_id": 6, "status": "waiting" }
```

**422 Unprocessable Entity**

```json
{ "name": "Ana Santos", "email": "not-an-email", "student_id": "123",
  "service_id": 999999, "has_documents": false }
```

```json
{
  "errors": {
    "email": "Use your school email ending in @g.msuiit.edu.ph, up to 120 characters.",
    "has_documents": "Confirm you have the required documents.",
    "service_id": "No such service.",
    "student_id": "Enter an 8-digit student ID, for example 2024-0013."
  },
  "status": 422,
  "title": "Invalid ticket."
}
```

A 422 also comes back when the student ID is already registered with a different email, or the email with a different student ID.

**409 Conflict** · the same student already has a waiting or called ticket for this service (FR-14)

```json
{ "status": 409, "title": "Already in this queue as ticket #18." }
```

**400 Bad Request** · the body is not a JSON object

```json
{ "status": 400, "title": "Body must be a JSON object." }
```

---

### GET /api/v1/tickets/{id}

One ticket, with its place in line. A student's phone polls this to see how many people are ahead.

**Path parameters:** `id`, the ticket number.

**200 OK** · `GET /api/v1/tickets/18`

```json
{ "called_at": null, "created_at": "2026-12-01T16:18:14.956205+00:00", "id": 18,
  "in_line": 1, "position": 1, "service": "Clearance Verification",
  "service_id": 6, "status": "waiting" }
```

**404 Not Found** · `GET /api/v1/tickets/999999`

```json
{ "status": 404, "title": "Not Found" }
```

---

### PATCH /api/v1/tickets/{id}

Change a ticket's status. Only these changes are allowed (FR-13):

| From | To |
| --- | --- |
| `waiting` | `called` (staff call it) or `left` (the student leaves) |
| `called` | `served` or `no-show` |

`served`, `no-show` and `left` are final.

Only the client that created the ticket can change it to `left`. `POST /api/v1/tickets` remembers the ticket in the session cookie (Postman keeps it automatically), and a 409 "Already in this queue" gives the ticket back to that client too. Anyone else gets **403 Forbidden** `{ "status": 403, "title": "Only the student who created this ticket can leave the queue." }`. Staff changes (`called`, `served`, `no-show`) are open until staff sign-in (FR-10) is built.

**Path parameters:** `id`, the ticket number.

**Body**

```json
{ "status": "served" }
```

**200 OK** · `PATCH /api/v1/tickets/18` on a called ticket

```json
{ "called_at": "2026-12-01T16:18:15.878605+00:00", "created_at": "2026-12-01T16:18:14.956205+00:00",
  "id": 18, "in_line": null, "position": null, "service": "Clearance Verification",
  "service_id": 6, "status": "served" }
```

**409 Conflict** · serving a ticket that is still waiting

```json
{ "status": 409, "title": "Cannot go from waiting to served." }
```

**422 Unprocessable Entity** · `{ "status": "flying" }`

```json
{
  "errors": { "status": "Must be one of ['called', 'left', 'no-show', 'served', 'waiting']." },
  "status": 422,
  "title": "Invalid change."
}
```

A missing `status` gives the same 422 with `"status": "Required."`.

**404 Not Found** · `PATCH /api/v1/tickets/999999`

```json
{ "status": 404, "title": "Not Found" }
```

**400 Bad Request** · the body is not a JSON object

```json
{ "status": 400, "title": "Body must be a JSON object." }
```

---

### POST /api/v1/services/{id}/call-next

Call the oldest waiting ticket for a service and set it to `called`. Two staff calling at the same moment never get the same ticket (see [`week6/concurrency.md`](week6/concurrency.md)).

**Path parameters:** `id`, the service.

**Body:** none.

**200 OK** · `POST /api/v1/services/6/call-next`

```json
{ "called_at": "2026-12-01T16:18:15.878605+00:00", "created_at": "2026-12-01T16:18:14.956205+00:00",
  "id": 18, "in_line": null, "position": null, "service": "Clearance Verification",
  "service_id": 6, "status": "called" }
```

**404 Not Found** · `POST /api/v1/services/999999/call-next`

```json
{ "status": 404, "title": "Not Found" }
```

**409 Conflict** · no one is waiting for this service

```json
{ "status": 409, "title": "No one is waiting for this service." }
```

---

### GET /api/v1/counters

List the service counters, sorted by name.

**Parameters:** none.

**200 OK**

```json
[ { "id": 7, "name": "Registrar Window 878701" } ]
```

**405 Method Not Allowed** · `DELETE /api/v1/counters`

```json
{ "status": 405, "title": "Method Not Allowed" }
```

---

### POST /api/v1/counters

Add a counter, for example "Registrar Window 2".

**Body**

| Field | Type | Rule |
| --- | --- | --- |
| `name` | string | Required, up to 60 characters, not already used |

```json
{ "name": "Registrar Window 896417" }
```

**201 Created**

```json
{ "id": 9, "name": "Registrar Window 896417" }
```

**409 Conflict** · the name is taken

```json
{ "status": 409, "title": "A counter named “Registrar Window 896417” already exists." }
```

**422 Unprocessable Entity** · `{ "name": "   " }`

```json
{ "errors": { "name": "Required, up to 60 characters." }, "status": 422, "title": "Invalid counter." }
```

**400 Bad Request** · the body is not a JSON object

```json
{ "status": 400, "title": "Body must be a JSON object." }
```

## Running the tests

1. Start the app (see the [README](../README.md)).
2. In Postman, **Import** `docs/week6/qonnect.postman_collection.json`. Its `base_url` variable is `http://127.0.0.1:5000`.
3. Open the collection, choose **Run collection**, and run it. The requests run in order as a story: list services, create a ticket, read it, try invalid changes, call next, serve it, then the counters.

Or from the command line, with Node.js installed:

```bash
npx newman run docs/week6/qonnect.postman_collection.json
```

Each run creates a new student and a new counter with a number in its name, so the collection can run again without clashing with the last run. Call next calls the oldest waiting ticket for the first service, so if other students are already waiting there, the run calls and serves one of theirs.
