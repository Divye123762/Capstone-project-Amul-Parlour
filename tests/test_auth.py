"""Part B — Authentication, role authorization, and middleware tests."""
from datetime import datetime, timedelta, timezone
import jwt

from conftest import auth
from app.config import JWT_SECRET
from app.database import SessionLocal
from app.models import User
from app.security import decode_access_token


def test_register_success(client):
    r = client.post(
        "/auth/register",
        json={
            "full_name": "Test Buyer",
            "email": "NewUser@Mail.Test",
            "password": "StrongPassword123",
            "role": "admin",
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["full_name"] == "Test Buyer"
    assert data["email"] == "newuser@mail.test"
    assert data["role"] == "customer"
    assert data["parlour_id"] is None
    assert "password" not in data
    assert "hashed_password" not in data


def test_register_duplicate_email_case_insensitive(client):
    r = client.post(
        "/auth/register",
        json={
            "full_name": "Duplicate Buyer",
            "email": "NEWUSER@mail.test",
            "password": "AnotherPassword1",
        },
    )
    assert r.status_code == 409


def test_register_over_72_bytes_accented_password_returns_422(client):
    pw = "é" * 40  # 40 chars, 80 UTF-8 bytes
    r = client.post(
        "/auth/register",
        json={
            "full_name": "Long Password User",
            "email": "longpw@mail.test",
            "password": pw,
        },
    )
    assert r.status_code == 422
    assert pw not in r.text


def test_login_success_shape_and_claims(client):
    r = client.post(
        "/auth/login",
        json={"email": "customer1@mail.test", "password": "Amul@2606"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 1800
    claims = decode_access_token(body["access_token"])
    assert claims["sub"] == "8"
    assert isinstance(claims["sub"], str)
    assert claims["role"] == "customer"


def test_login_wrong_password_returns_401(client):
    r = client.post(
        "/auth/login",
        json={"email": "customer1@mail.test", "password": "WrongPassword99"},
    )
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid email or password"


def test_login_over_72_bytes_password_returns_401(client):
    pw = "é" * 40  # 80 bytes
    r = client.post(
        "/auth/login",
        json={"email": "customer1@mail.test", "password": pw},
    )
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid email or password"


def test_users_me_seeded_roles_and_missing_or_forged_token(client):
    assert client.get("/users/me").status_code == 401

    forged = jwt.encode(
        {
            "sub": "1",
            "role": "admin",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        },
        "a-completely-different-forged-secret-key!!",
        algorithm="HS256",
    )
    assert (
        client.get("/users/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    )

    me_cust = client.get("/users/me", headers=auth(client, "customer1@mail.test"))
    assert me_cust.status_code == 200
    assert me_cust.json()["id"] == 8
    assert me_cust.json()["role"] == "customer"
    assert me_cust.json()["parlour_id"] is None

    me_mgr = client.get("/users/me", headers=auth(client, "manager1@desk.test"))
    assert me_mgr.status_code == 200
    assert me_mgr.json()["id"] == 2
    assert me_mgr.json()["role"] == "parlour_manager"
    assert me_mgr.json()["parlour_id"] == 1

    me_admin = client.get("/users/me", headers=auth(client, "admin@desk.test"))
    assert me_admin.status_code == 200
    assert me_admin.json()["id"] == 1
    assert me_admin.json()["role"] == "admin"
    assert me_admin.json()["parlour_id"] is None


def test_expired_token_401_has_process_time_header(client):
    expired = jwt.encode(
        {
            "sub": "8",
            "role": "customer",
            "exp": datetime.now(timezone.utc) - timedelta(seconds=5),
        },
        JWT_SECRET,
        algorithm="HS256",
    )
    r = client.get("/users/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401
    assert "x-process-time" in r.headers
    assert float(r.headers["x-process-time"]) >= 0


def test_stored_password_is_bcrypt_hash(client):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == "newuser@mail.test").one()
        assert user.hashed_password != "StrongPassword123"
        assert user.hashed_password.startswith("$2")
    finally:
        db.close()


def test_role_check_and_docs_process_time(client):
    docs_res = client.get("/docs")
    assert docs_res.status_code == 200
    assert float(docs_res.headers["x-process-time"]) >= 0

    assert client.get("/admin/analytics/parlours").status_code == 401

    cust_res = client.get(
        "/admin/analytics/parlours",
        headers=auth(client, "customer1@mail.test"),
    )
    assert cust_res.status_code == 403
    assert cust_res.json() == {"detail": "Access Denied"}

    mgr_res = client.get(
        "/admin/analytics/parlours",
        headers=auth(client, "manager1@desk.test"),
    )
    assert mgr_res.status_code == 403
    assert mgr_res.json() == {"detail": "Access Denied"}

    adm_res = client.get(
        "/admin/analytics/parlours",
        headers=auth(client, "admin@desk.test"),
    )
    assert adm_res.status_code == 200
