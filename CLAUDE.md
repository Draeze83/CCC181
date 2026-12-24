# Qonnect

Queueing web app for the MSU-IIT Registrar and Cashier, built for CCC181 with Flask, SQLAlchemy and PostgreSQL. All app code is in `my-app/`. Run every command below from there.

## Run it

Follow "How to run it" in `my-app/README.md`. `compose.yaml` publishes PostgreSQL on port **5435**, so `DATABASE_URL` in `.env` must use 5435 (`.env.example` says 5432).

## Test it

The tests need PostgreSQL, not SQLite. They read `DATABASE_URL` from `my-app/.env` but always use the `qonnect_test` database, which they drop and recreate.

```bash
docker exec qonnect-db createdb -U qonnect qonnect_test   # once
python -m pytest -q
flask --app app db upgrade && flask --app app db check    # after changing models.py
```

`.github/workflows/tests.yml` runs the same checks on every pull request.

## Where things are

- `app.py`: web pages and the `seed` command
- `api.py`: JSON API under `/api/v1`, documented in `docs/api.md`
- `models.py`: tables and database constraints
- `queries.py`: queue and report queries
- `ownership.py`: which tickets the current browser created
- `docs/requirements.md`: the FR numbers used in code comments

## Rules

- A change to `models.py` that changes the schema includes a migration in `migrations/versions/`. Do not edit a migration that is already on `main`.
- Code that changes a ticket's status locks the row first (`with_for_update`), then checks the current status.
- End a ticket with `Ticket.finish()`, which also frees the student ID and email.
- The Join form (`app.py`) and `POST /api/v1/tickets` (`api.py`) apply the same validation rules. Change both together.
- API errors go through `problem()`. An endpoint change also updates `docs/api.md`.
- SQL uses named parameters. Never build it from user input.
- New behavior and bug fixes come with a test in `tests/`.
- Never commit `.env`, passwords or tokens.

When reviewing code, also follow `REVIEW.md`.
