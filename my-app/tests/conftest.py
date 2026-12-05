import os
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

# Point the app at the test database before importing it; load_dotenv() in
# app.py does not override variables that are already set.
_url = make_url(dotenv_values(Path(__file__).parent.parent / ".env")["DATABASE_URL"])
# lock_timeout makes a missing row lock fail fast instead of hanging the test run
os.environ["DATABASE_URL"] = (_url.set(database="qonnect_test").render_as_string(hide_password=False)
                              + "?options=-c%20lock_timeout%3D2000")
os.environ["SECRET_KEY"] = "test"

from app import app  # noqa: E402
from models import Service, Ticket, User, db  # noqa: E402

@pytest.fixture(autouse=True)
def service_id():
    """Fresh tables for every test (the models carry all CHECKs and the partial unique index)."""
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        service = Service(name="Enrollment", prefix="E", avg_minutes=5)
        db.session.add(service)
        db.session.commit()
        return service.id

@pytest.fixture
def client():
    return app.test_client()

@pytest.fixture
def other_client():
    """A second browser with its own session cookie."""
    return app.test_client()

@pytest.fixture
def make_ticket(service_id):
    """Create a student and a waiting ticket directly in the database; returns the ticket id."""
    count = 0

    def _make_ticket(name="Test Student", student_id=None, email=None, service_id=service_id):
        nonlocal count
        count += 1
        student_id = student_id or f"2024-{count:04d}"
        email = email or f"student{count}@g.msuiit.edu.ph"
        with app.app_context():
            ticket = Ticket(user=User(name=name, email=email, student_id=student_id),
                            service_id=service_id)
            db.session.add(ticket)
            db.session.commit()
            return ticket.id

    return _make_ticket
