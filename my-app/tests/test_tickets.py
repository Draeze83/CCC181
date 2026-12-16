import threading

import pytest
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app import app
from models import Service, Ticket, db

def join(client, service_id, student_id="2024-0013", email="ana@g.msuiit.edu.ph", name="Ana"):
    return client.post("/join", data={
        "name": name,
        "email": email,
        "student_id": student_id,
        "service_id": service_id,
        "has_documents": "on",
    })

def ticket_status(ticket_id):
    with app.app_context():
        return db.session.get(Ticket, ticket_id).status

def only_ticket_id():
    with app.app_context():
        return db.session.scalar(db.select(Ticket.id))

def test_leave_other_students_ticket_forbidden(client, other_client, service_id):
    # Ticket ids are sequential, so only the browser that joined may cancel the ticket
    join(client, service_id)
    ticket_id = only_ticket_id()
    response = other_client.post(f"/queue/{ticket_id}/leave")
    assert response.status_code == 403
    assert ticket_status(ticket_id) == "waiting"

def test_owner_can_leave(client, service_id):
    join(client, service_id)
    ticket_id = only_ticket_id()
    response = client.post(f"/queue/{ticket_id}/leave")
    assert response.status_code == 302
    assert ticket_status(ticket_id) == "left"

def test_rejoin_redirect_grants_ownership(client, make_ticket):
    # A student who joined on another device gets their existing ticket back (FR-14)
    ticket_id = make_ticket(student_id="2024-0013", email="ana@g.msuiit.edu.ph")
    with app.app_context():
        service_id = db.session.get(Ticket, ticket_id).service_id
    response = join(client, service_id)
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/queue/{ticket_id}")
    assert client.post(f"/queue/{ticket_id}/leave").status_code == 302
    assert ticket_status(ticket_id) == "left"

def test_call_next_skips_locked_ticket(client, make_ticket, service_id):
    # Two staff clicking Call next at once must not both get the same ticket (FR-08)
    first = make_ticket()
    second = make_ticket()
    with app.app_context():
        other_staff = db.engine.connect()
    try:
        tx = other_staff.begin()
        other_staff.execute(db.select(Ticket).filter_by(id=first).with_for_update())
        response = client.post("/staff/call-next", data={"service_id": service_id})
        assert response.status_code == 302
    finally:
        tx.rollback()
        other_staff.close()
    assert ticket_status(second) == "called"
    assert ticket_status(first) == "waiting"

def change_status_after_delay(ticket_id, values):
    """Another request updates the ticket now but commits only 0.5 s later."""
    with app.app_context():
        other = db.engine.connect()
    tx = other.begin()
    other.execute(db.update(Ticket).where(Ticket.id == ticket_id).values(**values))

    def commit():
        tx.commit()
        other.close()

    timer = threading.Timer(0.5, commit)
    timer.start()
    return timer

def test_call_after_student_left_is_rejected(client, make_ticket):
    # FR-13: a student leaving while staff click Call must not crash the dashboard
    ticket_id = make_ticket()
    timer = change_status_after_delay(ticket_id, {"status": "left", "finished_at": func.now()})
    try:
        response = client.post(f"/staff/tickets/{ticket_id}/call")
    finally:
        timer.join()
    assert response.status_code == 302
    assert ticket_status(ticket_id) == "left"

def test_leave_after_staff_called_is_rejected(client, service_id):
    # A ticket that staff just called must not be silently marked left
    join(client, service_id)
    ticket_id = only_ticket_id()
    timer = change_status_after_delay(ticket_id, {"status": "called", "called_at": func.now()})
    try:
        response = client.post(f"/queue/{ticket_id}/leave")
    finally:
        timer.join()
    assert response.status_code == 302
    assert ticket_status(ticket_id) == "called"

def test_staff_can_delete_ticket(client, make_ticket):
    ticket_id = make_ticket()
    assert f"/staff/tickets/{ticket_id}/delete" in client.get("/staff").get_data(as_text=True)
    response = client.post(f"/staff/tickets/{ticket_id}/delete")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Ticket, ticket_id) is None
    assert client.post(f"/staff/tickets/{ticket_id}/delete").status_code == 404

def test_student_can_rejoin_after_staff_deletes_ticket(client, service_id):
    # A hard delete must free the student ID and email, like finish() does
    join(client, service_id)
    client.post(f"/staff/tickets/{only_ticket_id()}/delete")
    join(client, service_id)
    with app.app_context():
        assert db.session.scalar(db.select(func.count(Ticket.id))) == 1

def test_staff_action_keeps_filter(client, make_ticket, service_id):
    # Call/Serve/No-show must return staff to the service they filtered by
    ticket_id = make_ticket()
    response = client.post(f"/staff/tickets/{ticket_id}/call", data={"service_id": service_id})
    assert response.status_code == 302
    assert f"service_id={service_id}" in response.headers["Location"]
    # The warning path (ticket already called) keeps the filter too
    response = client.post(f"/staff/tickets/{ticket_id}/call", data={"service_id": service_id})
    assert f"service_id={service_id}" in response.headers["Location"]
    response = client.post(f"/staff/tickets/{ticket_id}/serve")
    assert response.status_code == 302
    assert "service_id" not in response.headers["Location"]

def test_join_requires_school_email(client, service_id):
    # Only school accounts may join; a lookalike domain must not slip through
    message = "Use your school email ending in @g.msuiit.edu.ph, for example ana@g.msuiit.edu.ph."
    for email in ("ana@gmail.com", "ana@g.msuiit.edu.ph.evil.com"):
        response = join(client, service_id, email=email)
        assert response.status_code == 400
        assert message in response.get_data(as_text=True)
    response = join(client, service_id, email="Ana@G.MSUIIT.edu.ph")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Ticket, only_ticket_id()).user.email == "ana@g.msuiit.edu.ph"

def test_staff_page_forms_carry_filter(client, make_ticket, service_id):
    # The template half of the filter fix: each ticket form posts the filter back
    make_ticket()
    html = client.get(f"/staff?service_id={service_id}").get_data(as_text=True)
    # Call next + the ticket's Call form
    assert html.count(f'name="service_id" value="{service_id}"') == 2

def test_rejoin_does_not_grow_session(client, service_id):
    # Re-submitting Join must not add the same ticket id again (cookie size is capped)
    join(client, service_id)
    join(client, service_id)
    with client.session_transaction() as session:
        assert session["tickets"] == [only_ticket_id()]

def test_leave_button_only_for_owner(client, other_client, service_id):
    join(client, service_id)
    ticket_id = only_ticket_id()
    assert "Leave the queue" in client.get(f"/queue/{ticket_id}").get_data(as_text=True)
    assert "Leave the queue" not in other_client.get(f"/queue/{ticket_id}").get_data(as_text=True)

def add_service(name="Payments and Fees", prefix="P"):
    with app.app_context():
        service = Service(name=name, prefix=prefix, avg_minutes=5)
        db.session.add(service)
        db.session.commit()
        return service.id

def ticket_user(ticket_id):
    with app.app_context():
        user = db.session.get(Ticket, ticket_id).user
        return user.student_id, user.email

def test_join_student_id_must_start_with_2(client, service_id):
    response = join(client, service_id, student_id="1024-0013")
    assert response.status_code == 400
    assert "must start with 2" in response.get_data(as_text=True)

def test_join_name_cannot_contain_numbers(client, service_id):
    for name in ("Ana 2", "R2D2", "Ana ٣"):  # ٣ is an Arabic-Indic digit
        response = join(client, service_id, name=name)
        assert response.status_code == 400
        assert "Your name cannot contain numbers." in response.get_data(as_text=True)
    assert join(client, service_id, name="Juan dela Cruz-Ñiño Jr.").status_code == 302

def test_database_rejects_name_with_numbers(make_ticket):
    # ck_users_name_no_digits backs up the Join form and API checks
    with pytest.raises(IntegrityError, match="ck_users_name_no_digits"):
        make_ticket(name="Ana 2")

def test_cannot_join_second_service_while_active(client, service_id):
    other_service = add_service()
    join(client, service_id)
    ticket_id = only_ticket_id()
    response = join(client, other_service)
    assert response.status_code == 400
    assert f"You already have ticket #{ticket_id} in the Enrollment queue" in response.get_data(as_text=True)
    # Joining the same queue again still returns the existing ticket
    response = join(client, service_id)
    assert response.headers["Location"].endswith(f"/queue/{ticket_id}")

def test_active_id_and_email_cannot_be_paired_differently(client, service_id):
    join(client, service_id)
    response = join(client, service_id, email="ben@g.msuiit.edu.ph")
    assert response.status_code == 400
    assert "This student ID is already in a queue with a different email." in response.get_data(as_text=True)
    response = join(client, service_id, student_id="2024-9999")
    assert response.status_code == 400
    assert "This email is already in a queue with a different student ID." in response.get_data(as_text=True)

def test_leaving_frees_student_id_and_email(client, service_id):
    join(client, service_id)
    ticket_id = only_ticket_id()
    client.post(f"/queue/{ticket_id}/leave")
    assert ticket_user(ticket_id) == (None, None)
    assert join(client, service_id, email="ben@g.msuiit.edu.ph").status_code == 302
    assert join(client, add_service(), student_id="2024-9999").status_code == 302

def test_served_and_no_show_free_student_id_and_email(client, make_ticket):
    other_service = add_service()
    for action in ("serve", "no-show"):
        ticket_id = make_ticket(student_id="2024-0013", email="ana@g.msuiit.edu.ph")
        client.post(f"/staff/tickets/{ticket_id}/call")
        assert join(client, other_service).status_code == 400
        client.post(f"/staff/tickets/{ticket_id}/{action}")
        assert ticket_user(ticket_id) == (None, None)
        response = join(client, other_service)
        assert response.status_code == 302
        client.post(response.headers["Location"] + "/leave")

def test_staff_flags_ticket_waiting_longer_than_service_estimate(client, make_ticket, service_id):
    ticket_id = make_ticket()
    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        ticket.created_at = func.now() - func.make_interval(0, 0, 0, 0, 0, 6)
        db.session.commit()
    assert "Waiting more than 5 minutes" in client.get("/staff").get_data(as_text=True)
    with app.app_context():
        db.session.get(Service, service_id).avg_minutes = 10
        db.session.commit()
    assert "Waiting more than" not in client.get("/staff").get_data(as_text=True)
