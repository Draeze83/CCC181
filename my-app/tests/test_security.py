from app import app

def test_secret_key_from_env():
    # NFR-08: the session signing key comes from the environment, not the source code
    assert app.secret_key == "test"

def test_session_cookie_samesite_lax():
    # Lax stops other sites from auto-submitting POSTs that carry the student's session
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"

def test_nul_byte_rejected(client, service_id):
    # Postgres text cannot store NUL, so it must be a 400 instead of a DataError 500
    response = client.post("/join", data={
        "name": "a\x00b",
        "email": "ana@g.msuiit.edu.ph",
        "student_id": "2024-0013",
        "service_id": service_id,
        "has_documents": "on",
    })
    assert response.status_code == 400
    assert client.post("/staff/counters", data={"name": "x\x00"}).status_code == 400
