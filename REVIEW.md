# Review rules

Report problems the pull request introduces. Name the input or sequence of events that triggers each one, and the wrong result. If you cannot, leave it out.

## Serious: fix before merging

- **Queue correctness:** two staff can call the same ticket, a student can hold two active tickets, a ticket can skip a status, or the order of the line is wrong.
- **Access:** a student can change or leave a ticket they did not create, or a change removes a check that exists today.
- **Private data:** a student's name, email or student ID appears on a page, in an API response or in a log where it did not before.
- **Injection:** user input reaches SQL without a parameter, or HTML without escaping (`|safe`, `Markup`).
- **Data loss:** a migration or a delete removes rows or columns that are still needed, or a migration fails on a database that already has data.
- **Secrets:** a password, token or `.env` file is committed.
- **Crashes:** ordinary bad input gives a 500 instead of a 400, 404, 409 or 422.
- **Workflows:** a change under `.github/` gives a job more permissions or exposes a secret.

## Worth a comment

- A broken rule from `CLAUDE.md`.
- New behavior with no test, or a test that would still pass if the behavior broke.

## Skip

- Style, naming, formatting and personal preference.
- Wording in `docs/week*/` and `activities/`, which are coursework records.
- Screenshots and Postman files, unless they contain a secret.
- Known gaps in code the pull request does not touch: staff pages and the staff API have no sign-in yet (issue #6), and staff can hard delete a ticket although `docs/api.md` says tickets are never deleted.
