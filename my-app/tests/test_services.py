from app import app
from models import Service, db

def services():
    with app.app_context():
        return [(s.name, s.avg_minutes) for s in db.session.scalars(db.select(Service))]

def test_service_minutes_out_of_range(client, service_id):
    # Minutes beyond Postgres integer range used to crash with a DataError (500)
    for minutes in ("99999999999", "241"):
        response = client.post("/staff/services", data={
            "name": "Payments", "prefix": "P", "avg_minutes": minutes})
        assert response.status_code == 302
        response = client.post(f"/staff/services/{service_id}/edit", data={
            "name": "Enrollment", "avg_minutes": minutes, "active": "on"})
        assert response.status_code == 302
        assert services() == [("Enrollment", 5)]

def test_service_minutes_upper_bound_accepted(client, service_id):
    response = client.post("/staff/services", data={
        "name": "Payments", "prefix": "P", "avg_minutes": "240"})
    assert response.status_code == 302
    response = client.post(f"/staff/services/{service_id}/edit", data={
        "name": "Enrollment", "avg_minutes": "240", "active": "on"})
    assert response.status_code == 302
    assert sorted(services()) == [("Enrollment", 240), ("Payments", 240)]
