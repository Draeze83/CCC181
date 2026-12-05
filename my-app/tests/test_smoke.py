from app import app
from models import Ticket, db

def test_join_creates_waiting_ticket(client, service_id):
    response = client.post("/join", data={
        "name": "Ana",
        "email": "ana@g.msuiit.edu.ph",
        "student_id": "2024-0013",
        "service_id": service_id,
        "has_documents": "on",
    })
    assert response.status_code == 302
    with app.app_context():
        ticket = db.session.scalar(db.select(Ticket))
        assert ticket.status == "waiting"
        assert ticket.user.email == "ana@g.msuiit.edu.ph"
