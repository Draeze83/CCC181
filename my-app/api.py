import re

from flask import Blueprint, current_app, request, url_for
from sqlalchemy import func
from sqlalchemy.exc import DataError, IntegrityError
from werkzeug.exceptions import HTTPException

from models import Counter, Service, Ticket, User, db, is_school_email
from ownership import owns_ticket, remember_ticket
from queries import call_next, queue_position, required_documents

api = Blueprint("api", __name__, url_prefix="/api/v1")


def problem(status, title, errors=None):
    """Every API error has the same shape: {"title": ..., "status": ..., "errors": {...}}."""
    body = {"title": title, "status": status}
    if errors:
        body["errors"] = errors
    return body, status


@api.errorhandler(HTTPException)
def http_error(e):
    return problem(e.code, e.name)


@api.app_errorhandler(404)
@api.app_errorhandler(405)
def routing_error(e):
    # A wrong URL or method never reaches the blueprint, so catch it app-wide
    # and answer in JSON only for API paths. Other pages keep Flask's HTML page.
    if request.path.startswith(api.url_prefix):
        return problem(e.code, e.name)
    return e


@api.errorhandler(Exception)
def server_error(e):
    db.session.rollback()
    if isinstance(e, DataError):  # see value_out_of_range() in app.py
        return problem(400, "Bad Request")
    current_app.logger.exception(e)
    return problem(500, "Something went wrong.")


def service_json(s):
    return {"id": s.id, "name": s.name, "avg_minutes": s.avg_minutes}


def ticket_json(t):
    position, in_line = queue_position(t.id)
    return {
        "id": t.id,
        "status": t.status,
        "service_id": t.service_id,
        "service": t.service.name,
        "position": position,
        "in_line": in_line,
        "created_at": t.created_at.isoformat(),
        "called_at": t.called_at.isoformat() if t.called_at else None,
    }


@api.get("/services")
def list_services():
    stmt = db.select(Service).filter_by(is_active=True).order_by(Service.name)
    return [service_json(s) for s in db.session.scalars(stmt)]


@api.get("/services/<int:service_id>")
def get_service(service_id):
    # FR-12: what a student reads before joining. A switched-off service is
    # treated as missing, the same as in the list above and validate_ticket().
    s = db.get_or_404(Service, service_id)
    if not s.is_active:
        return problem(404, "Not Found")
    documents = [{"name": d.name, "copies": d.copies} for d in required_documents(s.id)]
    return {**service_json(s), "instructions": s.instructions, "documents": documents}


STATUSES = {"waiting", "called", "served", "no-show", "left"}


@api.get("/tickets")
def list_tickets():
    status = request.args.get("status", "waiting")
    if status not in STATUSES:
        return problem(400, f"Unknown status '{status}'.")
    limit = min(max(request.args.get("limit", 20, type=int), 1), 100)
    offset = max(request.args.get("offset", 0, type=int), 0)
    base = db.select(Ticket).filter_by(status=status)
    service_id = request.args.get("service_id", type=int)
    if service_id:
        base = base.filter_by(service_id=service_id)
    total = db.session.scalar(db.select(func.count()).select_from(base.subquery()))
    items = db.session.scalars(
        base.order_by(Ticket.created_at, Ticket.id).limit(limit).offset(offset)).all()
    return {"items": [ticket_json(t) for t in items],
            "total": total, "limit": limit, "offset": offset}


@api.get("/tickets/<int:ticket_id>")
def get_ticket(ticket_id):
    return ticket_json(db.get_or_404(Ticket, ticket_id))


STUDENT_ID = re.compile(r"([0-9]{4})-?([0-9]{4})")  # [0-9], not \d, to match the CHECK


def validate_ticket(data):
    """The Join form's rules. Returns (clean values, errors keyed by field name)."""
    errors = {}
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        errors["name"] = "Required, up to 100 characters."
    email = data.get("email")
    if (not isinstance(email, str) or not is_school_email(email.strip().lower())
            or len(email.strip()) > 120):
        errors["email"] = "Use your school email ending in @g.msuiit.edu.ph, up to 120 characters."
    student_id = data.get("student_id")
    match = STUDENT_ID.fullmatch(student_id.strip()) if isinstance(student_id, str) else None
    if match is None:
        errors["student_id"] = "Enter an 8-digit student ID, for example 2024-0013."
    sid = data.get("service_id")
    if not isinstance(sid, int) or isinstance(sid, bool):
        errors["service_id"] = "Required integer."
    else:
        s = db.session.get(Service, sid)
        if s is None or not s.is_active:
            errors["service_id"] = "No such service."
    if data.get("has_documents") is not True:  # FR-02
        errors["has_documents"] = "Confirm you have the required documents."
    if errors:
        return None, errors
    return {"name": name.strip(), "email": email.strip().lower(),
            "student_id": f"{match[1]}-{match[2]}", "service_id": sid}, {}


@api.post("/tickets")
def create_ticket():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")
    clean, errors = validate_ticket(data)
    if errors:
        return problem(422, "Invalid ticket.", errors)
    user = db.session.scalar(db.select(User).filter_by(student_id=clean["student_id"]))
    if user is None:
        if db.session.scalar(db.select(User).filter_by(email=clean["email"])) is not None:
            return problem(422, "Invalid ticket.",
                           {"email": "This email is already used with a different student ID."})
        user = User(name=clean["name"], email=clean["email"], student_id=clean["student_id"])
    elif user.email != clean["email"]:
        return problem(422, "Invalid ticket.",
                       {"student_id": "This student ID is registered with a different email."})
    else:
        # FR-14: one active ticket per student per service
        active = db.session.scalar(
            db.select(Ticket).filter(Ticket.user_id == user.id,
                                     Ticket.service_id == clean["service_id"],
                                     Ticket.status.in_(("waiting", "called"))))
        if active is not None:
            remember_ticket(active.id)  # same as the Join form: rejoining regains the ticket
            return problem(409, f"Already in this queue as ticket #{active.id}.")
    t = Ticket(user=user, service_id=clean["service_id"])
    db.session.add(t)
    try:
        db.session.commit()
    except IntegrityError:  # two requests raced past the check above
        db.session.rollback()
        return problem(409, "Already in this queue.")
    remember_ticket(t.id)
    return ticket_json(t), 201, {"Location": url_for("api.get_ticket", ticket_id=t.id)}


# FR-13: the same changes the web pages allow. Staff call, serve or mark no-show;
# a student can leave only while still waiting.
NEXT = {"waiting": {"called", "left"},
        "called": {"served", "no-show"}}


@api.patch("/tickets/<int:ticket_id>")
def update_ticket(ticket_id):
    # Lock the row so a change in progress (a student leaving, a staff call)
    # finishes before we check the status
    t = db.get_or_404(Ticket, ticket_id, with_for_update=True)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")
    if "status" not in data:
        return problem(422, "Invalid change.", {"status": "Required."})
    new = data["status"]
    if new not in STATUSES:
        return problem(422, "Invalid change.", {"status": f"Must be one of {sorted(STATUSES)}."})
    if new == "left" and not owns_ticket(ticket_id):
        return problem(403, "Only the student who created this ticket can leave the queue.")
    if new not in NEXT.get(t.status, set()):
        return problem(409, f"Cannot go from {t.status} to {new}.")
    t.status = new
    if new == "called":
        t.called_at = func.now()
    else:
        t.finished_at = func.now()  # ck_tickets_finished_matches_status needs this
    db.session.commit()
    return ticket_json(t)


@api.post("/services/<int:service_id>/call-next")
def api_call_next(service_id):
    db.get_or_404(Service, service_id)
    t = call_next(service_id)
    if t is None:
        return problem(409, "No one is waiting for this service.")
    return ticket_json(t)


def counter_json(c):
    return {"id": c.id, "name": c.name}


@api.get("/counters")
def list_counters():
    stmt = db.select(Counter).order_by(Counter.name)
    return [counter_json(c) for c in db.session.scalars(stmt)]


@api.post("/counters")
def create_counter():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return problem(400, "Body must be a JSON object.")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        return problem(422, "Invalid counter.", {"name": "Required, up to 60 characters."})
    c = Counter(name=name.strip())
    db.session.add(c)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return problem(409, f"A counter named “{name.strip()}” already exists.")
    return counter_json(c), 201
