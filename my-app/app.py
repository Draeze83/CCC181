import os
import re

from datetime import timedelta, timezone
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_migrate import Migrate
from sqlalchemy import func
from sqlalchemy.exc import DataError, IntegrityError
from werkzeug.exceptions import BadRequest

from models import Counter, Document, Service, ServiceDocument, Ticket, User, db, is_school_email
from ownership import owns_ticket, remember_ticket
from queries import call_next as call_next_ticket
from queries import (daily_summary, join_conflict, queue_position, required_documents,
                     service_outcomes, services_today, waiting_list)

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ["DATABASE_URL"]
app.config["SQLALCHEMY_ECHO"] = os.environ.get("SQLALCHEMY_ECHO") == "1"
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"  # blocks cross-site POSTs carrying the student's session

db.init_app(app)
migrate = Migrate(app, db)

from api import api

app.register_blueprint(api)

@app.errorhandler(DataError)
def value_out_of_range(e):
    # Input Postgres cannot store or compare, such as an id too big for integer
    # or a NUL byte in text: the request is bad (400), the app is not broken (500)
    db.session.rollback()
    return BadRequest()

PH_TIME = timezone(timedelta(hours=8))  # Philippine time has no daylight saving

@app.template_filter("local")
def local_time(value):
    """Show a database time in Philippine time, e.g. Oct 26, 08:01 AM."""
    return value.astimezone(PH_TIME).strftime("%b %d, %I:%M %p") if value else ""

def wait_estimate(ahead, avg_minutes):
    """Only an estimate: real transactions vary in length."""
    if ahead == 0:
        return f"under {avg_minutes} minutes"
    return f"about {ahead * avg_minutes} minutes"

@app.route("/")
def index():
    # render_template looks inside the templates/ folder and passes
    # keyword arguments to the template as variables.
    return render_template("index.html")

@app.get("/queue/<int:ticket_id>")
def ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    position, in_line = queue_position(t.id)
    wait_text = wait_estimate(position - 1, t.service.avg_minutes) if position else None
    return render_template("ticket.html", ticket=t, service=t.service,
                           position=position, in_line=in_line, wait_text=wait_text)

@app.post("/queue/<int:ticket_id>/leave")
def leave(ticket_id):
    if not owns_ticket(ticket_id):
        abort(403)
    # Lock the row so a staff Call in progress finishes before we check the status
    t = db.get_or_404(Ticket, ticket_id, with_for_update=True)
    if t.status != "waiting":
        flash("You can only leave the queue while you are still waiting.", "warning")
        return redirect(url_for("ticket", ticket_id=t.id))
    t.finish("left")  # soft delete: the row stays for reports
    db.session.commit()
    flash(f"You left the queue. Ticket #{t.id} has been cancelled.", "info")
    return redirect(url_for("index"))

def all_services():
    return db.session.scalars(db.select(Service).order_by(Service.name)).all()

def active_services():
    # FR-11: a switched-off service no longer appears on the Join form
    stmt = db.select(Service).filter_by(is_active=True).order_by(Service.name)
    return db.session.scalars(stmt).all()

def documents_by_service():
    # FR-12: what to bring, grouped so the Join page can show the chosen service's list
    grouped = {}
    for row in required_documents():
        grouped.setdefault(row.service_id, []).append(row)
    return grouped

@app.get("/join")
def join_form():
    return render_template("join.html", services=active_services(),
                           documents=documents_by_service(), form={})


@app.post("/join")
def join():
    form = request.form
    name = form.get("name", "").strip()
    email = form.get("email", "").strip().lower()
    service_id = form.get("service_id", type=int)
    student_id = form.get("student_id", "").strip()
    has_documents = form.get("has_documents") == "on"
    service = db.session.get(Service, service_id) if service_id else None

    errors = {}
    if not name:
        errors["name"] = "Enter your name."
    elif len(name) > 100:
        errors["name"] = f"Your name must be 100 characters or fewer (you entered {len(name)})."
    elif re.search(r"\d", name):
        errors["name"] = "Your name cannot contain numbers."
    # Stricter than ck_users_email_format, so the database never rejects it
    if not email:
        errors["email"] = "Enter your school email."
    elif not is_school_email(email):
        errors["email"] = "Use your school email ending in @g.msuiit.edu.ph, for example ana@g.msuiit.edu.ph."
    elif len(email) > 120:
        errors["email"] = "Your email must be 120 characters or fewer."
    if service is None or not service.is_active:
        errors["service_id"] = "Choose a service."
    # [0-9], not \d: Python's \d also matches non-ASCII digits that the database CHECK rejects
    match = re.fullmatch(r"([0-9]{4})-([0-9]{4})", student_id)
    if not student_id:
        errors["student_id"] = "Enter your student ID, for example 2024-0013."
    elif len(student_id) > 9:
        errors["student_id"] = (f"Your student ID must be 9 characters or fewer, "
                                f"including the dash (you entered {len(student_id)}).")
    elif match is None:
        errors["student_id"] = "Enter your 8-digit student ID, for example 2024-0013."
    elif not student_id.startswith("20"):
        errors["student_id"] = "Your student ID must start with 20, for example 2024-0013."
    else:
        # Store as 2024-0013 to match ck_users_student_id_format
        student_id = f"{match[1]}-{match[2]}"
    if not has_documents:
        errors["has_documents"] = "Confirm you have the required documents before joining."

    if not errors:
        # FR-14: one active queue per student ID and email
        active, errors = join_conflict(student_id, email, service_id)
        if active is not None:
            remember_ticket(active.id)
            flash(f"You are already in this queue. Your ticket is #{active.id}.", "info")
            return redirect(url_for("ticket", ticket_id=active.id))

    if errors:
        flash("Please fix the highlighted fields.", "danger")
        return render_template("join.html", services=active_services(),
                               documents=documents_by_service(), form=form, errors=errors), 400

    user = User(name=name, email=email, student_id=student_id)
    ticket = Ticket(user=user, service=service)
    db.session.add(ticket)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Something went wrong saving your ticket. Please try again.", "danger")
        return render_template("join.html", services=active_services(),
                               documents=documents_by_service(), form=form, errors={}), 409

    remember_ticket(ticket.id)
    flash(f"You joined the queue. Your ticket is #{ticket.id}.", "success")
    return redirect(url_for("ticket", ticket_id=ticket.id))

@app.get("/staff")
def staff_dashboard():
    service_id = request.args.get("service_id", type=int)
    queue = waiting_list(service_id)
    return render_template("staff.html", queue=queue, services=all_services(),
                           selected=service_id)

@app.get("/staff/reports")
def staff_reports():
    return render_template("reports.html", days=daily_summary(), services=services_today(),
                           outcomes=service_outcomes())

STAFF_ACTIONS = {"call": "called", "serve": "served", "no-show": "no-show"}
# FR-13: the status a ticket must have before each change
STATUS_BEFORE = {"called": "waiting", "served": "called", "no-show": "called"}

@app.post("/staff/tickets/<int:ticket_id>/<action>")
def staff_action(ticket_id, action):
    new_status = STAFF_ACTIONS.get(action)
    if new_status is None:
        abort(404)
    # Return staff to the service they filtered by
    back = url_for("staff_dashboard", service_id=request.form.get("service_id", type=int))
    # Lock the row so a student leaving at the same moment finishes before we check the status
    t = db.get_or_404(Ticket, ticket_id, with_for_update=True)
    if t.status != STATUS_BEFORE[new_status]:
        flash(f"Ticket #{ticket_id} is {t.status}, so it cannot be marked {new_status}.", "warning")
        return redirect(back)
    if new_status == "called":
        t.status = new_status
        t.called_at = func.now()  # the database fills in the time
    else:
        t.finish(new_status)
    db.session.commit()
    flash(f"Ticket #{ticket_id} marked {new_status}.", "info")
    return redirect(back)

@app.post("/staff/call-next")
def call_next():
    service_id = request.form.get("service_id", type=int)
    t = call_next_ticket(service_id) if service_id else None
    if t is None:
        flash("No one is waiting for that service.", "info")
    else:
        flash(f"Ticket #{t.id} called.", "info")
    return redirect(url_for("staff_dashboard", service_id=service_id))

@app.post("/staff/tickets/<int:ticket_id>/delete")
def delete_ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    t.user.student_id = None
    t.user.email = None
    db.session.delete(t)  # hard delete: the row is gone for good
    db.session.commit()
    flash(f"Ticket #{ticket_id} was deleted.", "warning")
    return redirect(url_for("staff_dashboard"))

@app.get("/staff/services")
def services_list():
    return render_template("services.html", services=all_services())

@app.post("/staff/services")
def service_create():
    name = request.form.get("name", "").strip()
    prefix = request.form.get("prefix", "").strip().upper()
    minutes = request.form.get("avg_minutes", type=int)
    # Upper bound keeps the value inside the integer column (4 hours per transaction)
    if not name or len(name) > 80 or not minutes or not 1 <= minutes <= 240:
        flash("Enter a name (up to 80 characters) and minutes between 1 and 240.", "danger")
        return redirect(url_for("services_list"))
    # Same pattern as ck_services_prefix
    if not re.fullmatch(r"[A-Z]{1,3}", prefix):
        flash("Enter a prefix of 1 to 3 letters, for example E.", "danger")
        return redirect(url_for("services_list"))
    db.session.add(Service(name=name, prefix=prefix, avg_minutes=minutes))
    try:
        db.session.commit()
        flash(f"Service “{name}” added.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A service named “{name}” or with prefix {prefix} already exists.", "danger")
    return redirect(url_for("services_list"))

@app.post("/staff/services/<int:service_id>/edit")
def service_edit(service_id):
    s = db.get_or_404(Service, service_id)
    name = request.form.get("name", "").strip()
    minutes = request.form.get("avg_minutes", type=int)
    # Upper bound keeps the value inside the integer column (4 hours per transaction)
    if not name or len(name) > 80 or not minutes or not 1 <= minutes <= 240:
        flash("Enter a name (up to 80 characters) and minutes between 1 and 240.", "danger")
        return redirect(url_for("services_list"))
    s.name = name
    s.avg_minutes = minutes
    s.is_active = request.form.get("active") == "on"
    try:
        db.session.commit()
        flash(f"Service “{name}” updated.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A service named “{name}” already exists.", "danger")
    return redirect(url_for("services_list"))

@app.post("/staff/services/<int:service_id>/delete")
def service_delete(service_id):
    s = db.get_or_404(Service, service_id)
    name = s.name
    if s.tickets:
        flash(f"“{name}” has tickets, so it cannot be deleted. Turn it off instead.", "danger")
        return redirect(url_for("services_list"))
    db.session.delete(s)
    db.session.commit()
    flash(f"Service “{name}” deleted.", "warning")
    return redirect(url_for("services_list"))

@app.get("/staff/counters")
def counters_list():
    counters = db.session.execute(
        db.select(Counter, func.count(Ticket.id))
        .outerjoin(Ticket, Ticket.counter_id == Counter.id)
        .group_by(Counter.id)
        .order_by(Counter.name)
    ).all()
    return render_template("counters.html", counters=counters)

@app.post("/staff/counters")
def counter_create():
    name = request.form.get("name", "").strip()
    if not name or len(name) > 60:
        flash("Enter a counter name (up to 60 characters).", "danger")
        return redirect(url_for("counters_list"))
    db.session.add(Counter(name=name))
    try:
        db.session.commit()
        flash(f"Counter “{name}” added.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A counter named “{name}” already exists.", "danger")
    return redirect(url_for("counters_list"))

@app.post("/staff/counters/<int:counter_id>/edit")
def counter_edit(counter_id):
    c = db.get_or_404(Counter, counter_id)
    name = request.form.get("name", "").strip()
    if not name or len(name) > 60:
        flash("Enter a counter name (up to 60 characters).", "danger")
        return redirect(url_for("counters_list"))
    c.name = name
    try:
        db.session.commit()
        flash(f"Counter renamed to “{name}”.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A counter named “{name}” already exists.", "danger")
    return redirect(url_for("counters_list"))

@app.post("/staff/counters/<int:counter_id>/delete")
def counter_delete(counter_id):
    c = db.get_or_404(Counter, counter_id)
    name = c.name
    if c.tickets:  # tickets.counter_id is ON DELETE RESTRICT
        flash(f"“{name}” has served tickets, so it cannot be deleted.", "danger")
        return redirect(url_for("counters_list"))
    db.session.delete(c)
    db.session.commit()
    flash(f"Counter “{name}” deleted.", "warning")
    return redirect(url_for("counters_list"))

@app.get("/queue/<int:ticket_id>/status.json")
def ticket_status(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    position, in_line = queue_position(t.id)
    wait_text = wait_estimate(position - 1, t.service.avg_minutes) if position else None
    return {"status": t.status, "position": position, "in_line": in_line,
            "wait_text": wait_text}

@app.route("/hello")
def hello():
    # The plain-string version from the Routes slide.
    return "Hello, CCC181!"

@app.cli.command("seed")
def seed():
    """Add the starting services if they are not there yet."""
    starting = [
        ("Enrollment", "E", 5),
        ("Document Requests", "D", 5),
        ("Payments and Fees", "P", 5),
        ("Student Records", "S", 5),
        ("Registration", "R", 5),
        ("Clearance Verification", "C", 5),
    ]
    for name, prefix, minutes in starting:
        exists = db.session.scalar(db.select(Service).filter_by(name=name))
        if exists is None:
            db.session.add(Service(name=name, prefix=prefix, avg_minutes=minutes))
    db.session.commit()
    seed_requirements()
    print("Services are ready.")

# FR-12: sample instructions and documents. Check them against the offices' own lists.
REQUIREMENTS = {
    "Enrollment": (
        "Bring your pre-enlistment form signed by your adviser. "
        "Settle any unpaid balance at the Cashier first.",
        [("Student ID", 1), ("Pre-enlistment form signed by adviser", 1)]),
    "Document Requests": (
        "Fill in the request form and pay the fee at the Cashier before you queue. "
        "Bring the official receipt.",
        [("Student ID", 1), ("Document request form", 1), ("Official receipt", 1)]),
    "Payments and Fees": (
        "Bring your statement of account. Pay the exact amount if you can.",
        [("Student ID", 1), ("Statement of account", 1)]),
    "Student Records": (
        "Say which record you need to see or correct. For a name correction, "
        "bring your PSA birth certificate and a photocopy.",
        [("Student ID", 1), ("PSA birth certificate (original and photocopy)", 2)]),
    "Registration": (
        "Bring your assessment form from enrollment.",
        [("Student ID", 1), ("Assessment form", 1)]),
    "Clearance Verification": (
        "Get every signature on your clearance form before you queue.",
        [("Student ID", 1), ("Clearance form with all signatures", 1)]),
}

def seed_requirements():
    """Fill in empty instructions and add missing document links. Safe to run again."""
    for service_name, (instructions, documents) in REQUIREMENTS.items():
        service = db.session.scalar(db.select(Service).filter_by(name=service_name))
        if service is None:
            continue
        if not service.instructions:
            service.instructions = instructions
        for doc_name, copies in documents:
            doc = db.session.scalar(db.select(Document).filter_by(name=doc_name))
            if doc is None:
                doc = Document(name=doc_name)
                db.session.add(doc)
                db.session.flush()
            link = db.session.get(ServiceDocument, (service.id, doc.id))
            if link is None:
                db.session.add(ServiceDocument(service_id=service.id, document_id=doc.id,
                                               copies=copies))
    db.session.commit()

if __name__ == "__main__":
    # Lets you also start the app with: python app.py
    app.run(debug=True)
