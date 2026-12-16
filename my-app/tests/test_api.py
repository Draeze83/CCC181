from models import db
from test_tickets import add_service, change_status_after_delay, ticket_status

def new_ticket(client, service_id, email="ana@g.msuiit.edu.ph", name="Ana Santos"):
    return client.post("/api/v1/tickets", json={
        "name": name,
        "email": email,
        "student_id": "2024-0013",
        "service_id": service_id,
        "has_documents": True,
    })

def test_api_requires_school_email(client, service_id):
    # Same rule as the Join form: the API must not be a way around it
    for email in ("ana@gmail.com", "ana@g.msuiit.edu.ph.evil.com"):
        response = new_ticket(client, service_id, email=email)
        assert response.status_code == 422
        assert "email" in response.get_json()["errors"]
    assert new_ticket(client, service_id, email="Ana@G.MSUIIT.edu.ph").status_code == 201

def test_api_leave_needs_owner(client, other_client, service_id):
    # Ticket ids are sequential, so only the client that created the ticket may leave it
    ticket_id = new_ticket(client, service_id).get_json()["id"]
    response = other_client.patch(f"/api/v1/tickets/{ticket_id}", json={"status": "left"})
    assert response.status_code == 403
    assert response.get_json()["status"] == 403
    assert ticket_status(ticket_id) == "waiting"
    response = client.patch(f"/api/v1/tickets/{ticket_id}", json={"status": "left"})
    assert response.status_code == 200
    assert ticket_status(ticket_id) == "left"

def test_api_call_after_student_left_is_rejected(client, make_ticket):
    # A student leaves while staff call the same ticket: staff must get 409, not a 500
    ticket_id = make_ticket()
    timer = change_status_after_delay(ticket_id, {"status": "left", "finished_at": db.func.now()})
    try:
        response = client.patch(f"/api/v1/tickets/{ticket_id}", json={"status": "called"})
    finally:
        timer.join()
    assert response.status_code == 409
    assert ticket_status(ticket_id) == "left"

def test_api_nul_byte_rejected(client, service_id):
    response = new_ticket(client, service_id, name="a\x00b")
    assert response.status_code == 400
    assert response.get_json()["status"] == 400

TOO_BIG = 99999999999  # does not fit the integer id columns

def test_out_of_range_ids_are_bad_requests(client, service_id):
    # Postgres rejects an id too big for integer; that is bad input (400), not a crash (500)
    assert client.get(f"/staff?service_id={TOO_BIG}").status_code == 400
    assert client.get(f"/queue/{TOO_BIG}").status_code == 400
    assert client.post(f"/staff/tickets/{TOO_BIG}/call").status_code == 400
    response = client.post("/join", data={
        "name": "Ana", "email": "ana@g.msuiit.edu.ph", "student_id": "2024-0013",
        "service_id": TOO_BIG, "has_documents": "on"})
    assert response.status_code == 400
    response = client.get(f"/api/v1/tickets/{TOO_BIG}")
    assert response.status_code == 400
    assert response.get_json()["status"] == 400
    # The session still works after the failed statement
    assert client.get("/staff").status_code == 200

def test_api_student_id_must_start_with_2(client, service_id):
    response = client.post("/api/v1/tickets", json={
        "name": "Ana", "email": "ana@g.msuiit.edu.ph", "student_id": "1024-0013",
        "service_id": service_id, "has_documents": True})
    assert response.status_code == 422
    assert "student_id" in response.get_json()["errors"]

def test_api_name_cannot_contain_numbers(client, service_id):
    response = new_ticket(client, service_id, name="Ana 2")
    assert response.status_code == 422
    assert "name" in response.get_json()["errors"]

def test_api_one_active_queue_and_leave_frees_identity(client, service_id):
    other_service = add_service()
    ticket_id = new_ticket(client, service_id).get_json()["id"]
    response = new_ticket(client, other_service)
    assert response.status_code == 422
    assert "service_id" in response.get_json()["errors"]
    assert new_ticket(client, service_id).status_code == 409
    client.patch(f"/api/v1/tickets/{ticket_id}", json={"status": "left"})
    assert new_ticket(client, other_service, email="ben@g.msuiit.edu.ph").status_code == 201

def test_api_student_id_must_start_with_20(client, service_id):
    response = client.post("/api/v1/tickets", json={
        "name": "Ana", "email": "ana@g.msuiit.edu.ph", "student_id": "2124-0013",
        "service_id": service_id, "has_documents": True})
    assert response.status_code == 422
    assert "student_id" in response.get_json()["errors"]