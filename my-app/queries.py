"""SQL queries for the queue, written with text() and named parameters."""
from sqlalchemy import text

from models import Ticket, User, db

WAITING_LIST = text("""
    SELECT t.id,
           t.service_id,
           u.name  AS person,
           s.name  AS service,
           t.status,
           t.created_at,
           s.avg_minutes,
           t.created_at < now() - make_interval(mins => s.avg_minutes) AS waiting_long
    FROM tickets t
    JOIN users u    ON u.id = t.user_id
    JOIN services s ON s.id = t.service_id
    WHERE t.status IN ('waiting', 'called')
      AND (CAST(:service_id AS integer) IS NULL OR t.service_id = :service_id)
    ORDER BY t.created_at, t.id
""")


def join_conflict(student_id, email, service_id):
    """One active queue per student ID and email. A ticket ending frees both
    (Ticket.finish), so a user still holding either one has an active ticket.
    Returns (their ticket in this same queue, errors keyed by field name)."""
    by_id = db.session.scalar(db.select(User).filter_by(student_id=student_id))
    by_email = db.session.scalar(db.select(User).filter_by(email=email))
    if by_id is not None and by_id is by_email:
        active = db.session.scalar(
            db.select(Ticket).filter(Ticket.user_id == by_id.id,
                                     Ticket.status.in_(("waiting", "called"))))
        if active.service_id == service_id:
            return active, {}
        return None, {"service_id": f"You already have ticket #{active.id} in the "
                                    f"{active.service.name} queue. You can join another "
                                    f"queue once it ends."}
    errors = {}
    if by_id is not None:
        errors["student_id"] = "This student ID is already in a queue with a different email."
    if by_email is not None:
        errors["email"] = "This email is already in a queue with a different student ID."
    return None, errors


def waiting_list(service_id=None):
    return db.session.execute(WAITING_LIST, {"service_id": service_id}).mappings().all()


def call_next(service_id):
    """Call the oldest waiting ticket for a service. Two staff can never get the same one."""
    stmt = (db.select(Ticket)
            .filter_by(service_id=service_id, status="waiting")
            .order_by(Ticket.created_at, Ticket.id)
            .limit(1)
            .with_for_update(skip_locked=True))
    t = db.session.scalars(stmt).first()
    if t is None:
        return None
    t.status = "called"
    t.called_at = db.func.now()
    db.session.commit()
    return t

POSITION = text("""
    WITH line AS (
        SELECT id,
               ROW_NUMBER() OVER (PARTITION BY service_id ORDER BY created_at, id) AS position,
               COUNT(*)     OVER (PARTITION BY service_id)                         AS in_line
        FROM tickets
        WHERE status = 'waiting'
    )
    SELECT position, in_line FROM line WHERE id = :ticket_id
""")

POSITIONS = text("""
    WITH line AS (
        SELECT id,
               ROW_NUMBER() OVER (PARTITION BY service_id ORDER BY created_at, id) AS position,
               COUNT(*)     OVER (PARTITION BY service_id)                         AS in_line
        FROM tickets
        WHERE status = 'waiting'
    )
    SELECT id, position, in_line FROM line WHERE id = ANY(:ids)
""")

def queue_position(ticket_id):
    """Return (position, in_line) for a waiting ticket, or (None, None) if it is not waiting."""
    row = db.session.execute(POSITION, {"ticket_id": ticket_id}).first()
    return (row.position, row.in_line) if row else (None, None)

def queue_positions(ticket_ids):
    """Return {ticket_id: (position, in_line)} for the waiting tickets among ticket_ids."""
    rows = db.session.execute(POSITIONS, {"ids": list(ticket_ids)})
    return {r.id: (r.position, r.in_line) for r in rows}

DAILY_SUMMARY = text("""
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
""")


def daily_summary():
    return db.session.execute(DAILY_SUMMARY).mappings().all()


SERVICES_TODAY = text("""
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
""")


def services_today():
    return db.session.execute(SERVICES_TODAY).mappings().all()


# FR-17, Ramon's report: finished tickets per service per day, for the last 7 days.
# HAVING drops service-days where nothing was finished yet (only waiting or called tickets).
SERVICE_OUTCOMES = text("""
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
""")


def service_outcomes():
    return db.session.execute(SERVICE_OUTCOMES).mappings().all()


# FR-12: what to bring, and how many copies, for each active service.
# One query for every service on the Join page, or one service for the API.
REQUIRED_DOCUMENTS = text("""
    SELECT s.id AS service_id,
           d.name,
           sd.copies
    FROM services s
    JOIN service_documents sd ON sd.service_id = s.id
    JOIN documents d          ON d.id = sd.document_id
    WHERE s.is_active
      AND (CAST(:service_id AS integer) IS NULL OR s.id = :service_id)
    ORDER BY s.id, d.name
""")


def required_documents(service_id=None):
    return db.session.execute(REQUIRED_DOCUMENTS, {"service_id": service_id}).mappings().all()
