"""Part C — End-to-end Scenario S tests for orders, stock, analytics, documents, and CORS."""
from pathlib import Path

from conftest import auth
from app.config import NOTIFY_LOG, UPLOAD_DIR
from app.database import SessionLocal
from app.models import Order, Product


def _get_stock(product_id: int) -> int:
    db = SessionLocal()
    try:
        return db.get(Product, product_id).stock
    finally:
        db.close()


def test_S0_initial_analytics(client):
    r = client.get("/admin/analytics/parlours", headers=auth(client, "admin@desk.test"))
    assert r.status_code == 200
    got = [
        (row["parlour_id"], row["completed_orders"], row["completed_revenue_inr"], row["avg_order_value_inr"])
        for row in r.json()
    ]
    assert got == [
        (3, 52, 31405, 603.9),
        (2, 44, 30370, 690.2),
        (1, 54, 27349, 506.5),
        (5, 26, 19095, 734.4),
        (4, 31, 9454, 305.0),
        (6, 0, 0, None),
    ]


def test_S1_customer1_places_order_301(client):
    assert _get_stock(4) == 51
    assert _get_stock(1) == 30

    r = client.post(
        "/orders",
        headers=auth(client, "customer1@mail.test"),
        json={
            "parlour_id": 1,
            "pickup_slot": "11:00",
            "items": [{"product_id": 4, "quantity": 2}, {"product_id": 1, "quantity": 3}],
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == 301
    assert body["status"] == "placed"
    assert body["total_inr"] == 685
    assert [it["product_id"] for it in body["items"]] == [1, 4]
    assert body["items"][0]["name"] == "Chaas 200 ml"
    assert body["items"][1]["name"] == "Ghee 500 ml"

    assert _get_stock(4) == 49
    assert _get_stock(1) == 27


def test_S2_five_orders_deplete_stock(client):
    assert _get_stock(15) == 28
    headers = auth(client, "customer1@mail.test")
    ids = []
    for _ in range(5):
        r = client.post(
            "/orders",
            headers=headers,
            json={
                "parlour_id": 3,
                "pickup_slot": "09:00",
                "items": [{"product_id": 15, "quantity": 5}],
            },
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    assert ids == [302, 303, 304, 305, 306]
    assert _get_stock(15) == 3


def test_S3_sixth_order_atomic_409(client):
    assert _get_stock(11) == 33
    assert _get_stock(15) == 3

    r = client.post(
        "/orders",
        headers=auth(client, "customer1@mail.test"),
        json={
            "parlour_id": 3,
            "pickup_slot": "09:00",
            "items": [{"product_id": 11, "quantity": 1}, {"product_id": 15, "quantity": 5}],
        },
    )
    assert r.status_code == 409
    assert _get_stock(15) == 3
    assert _get_stock(11) == 33


def test_S4_order_rejections(client):
    headers = auth(client, "customer1@mail.test")

    # quantity 6 -> 422
    r1 = client.post(
        "/orders",
        headers=headers,
        json={"parlour_id": 1, "pickup_slot": "11:00", "items": [{"product_id": 1, "quantity": 6}]},
    )
    assert r1.status_code == 422

    # slot 10:00 -> 422
    r2 = client.post(
        "/orders",
        headers=headers,
        json={"parlour_id": 1, "pickup_slot": "10:00", "items": [{"product_id": 1, "quantity": 1}]},
    )
    assert r2.status_code == 422

    # empty items -> 422
    r3 = client.post(
        "/orders",
        headers=headers,
        json={"parlour_id": 1, "pickup_slot": "11:00", "items": []},
    )
    assert r3.status_code == 422

    # product 4 twice -> 422
    r4 = client.post(
        "/orders",
        headers=headers,
        json={
            "parlour_id": 1,
            "pickup_slot": "11:00",
            "items": [{"product_id": 4, "quantity": 1}, {"product_id": 4, "quantity": 1}],
        },
    )
    assert r4.status_code == 422

    # product 999 -> 404
    r5 = client.post(
        "/orders",
        headers=headers,
        json={"parlour_id": 1, "pickup_slot": "11:00", "items": [{"product_id": 999, "quantity": 1}]},
    )
    assert r5.status_code == 404

    # product 6 (parlour 2) at parlour 1 -> 400
    r6 = client.post(
        "/orders",
        headers=headers,
        json={"parlour_id": 1, "pickup_slot": "11:00", "items": [{"product_id": 6, "quantity": 1}]},
    )
    assert r6.status_code == 400

    db = SessionLocal()
    try:
        assert db.query(Order).count() == 306
    finally:
        db.close()


def test_S5_order_visibility_and_list(client):
    r_c2 = client.get("/orders/301", headers=auth(client, "customer2@mail.test"))
    assert r_c2.status_code == 404

    c1_headers = auth(client, "customer1@mail.test")
    r_c1 = client.get("/orders/301", headers=c1_headers)
    assert r_c1.status_code == 200

    r_list = client.get("/orders?limit=2", headers=c1_headers)
    assert r_list.status_code == 200
    assert [o["id"] for o in r_list.json()] == [306, 305]

    assert client.get("/orders?limit=0", headers=c1_headers).status_code == 422
    assert client.get("/orders?skip=-1", headers=c1_headers).status_code == 422


def test_S6_status_walk_rejections(client):
    assert (
        client.patch(
            "/orders/301/status",
            headers=auth(client, "manager2@desk.test"),
            json={"status": "accepted"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            "/orders/301/status",
            headers=auth(client, "customer2@mail.test"),
            json={"status": "cancelled"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            "/orders/301/status",
            headers=auth(client, "customer1@mail.test"),
            json={"status": "accepted"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            "/orders/301/status",
            headers=auth(client, "manager1@desk.test"),
            json={"status": "ready"},
        ).status_code
        == 409
    )
    assert (
        client.patch(
            "/orders/301/status",
            headers=auth(client, "manager1@desk.test"),
            json={"status": "bogus"},
        ).status_code
        == 422
    )


def test_S7_status_walk_and_notification(client):
    m1 = auth(client, "manager1@desk.test")
    c1 = auth(client, "customer1@mail.test")
    adm = auth(client, "admin@desk.test")

    r1 = client.patch("/orders/301/status", headers=m1, json={"status": "accepted"})
    assert r1.status_code == 200
    assert r1.json()["status"] == "accepted"

    r2 = client.patch("/orders/301/status", headers=c1, json={"status": "cancelled"})
    assert r2.status_code == 409

    r3 = client.patch("/orders/301/status", headers=m1, json={"status": "preparing"})
    assert r3.status_code == 200
    assert r3.json()["status"] == "preparing"

    r4 = client.patch("/orders/301/status", headers=m1, json={"status": "ready"})
    assert r4.status_code == 200
    assert r4.json()["status"] == "ready"

    log_lines = Path(NOTIFY_LOG).read_text(encoding="utf-8").splitlines()
    assert "ORDER 301 READY notify customer1@mail.test" in log_lines

    r5 = client.patch("/orders/301/status", headers=adm, json={"status": "collected"})
    assert r5.status_code == 200
    assert r5.json()["status"] == "collected"

    r6 = client.patch("/orders/301/status", headers=adm, json={"status": "cancelled"})
    assert r6.status_code == 409


def test_S8_customer_cancel_restores_stock(client):
    assert _get_stock(8) == 56
    c2 = auth(client, "customer2@mail.test")

    r_create = client.post(
        "/orders",
        headers=c2,
        json={
            "parlour_id": 2,
            "pickup_slot": "13:00",
            "items": [{"product_id": 8, "quantity": 4}],
        },
    )
    assert r_create.status_code == 201
    assert r_create.json()["id"] == 307
    assert _get_stock(8) == 52

    r_cancel = client.patch("/orders/307/status", headers=c2, json={"status": "cancelled"})
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "cancelled"
    assert _get_stock(8) == 56


def test_S9_updated_analytics(client):
    r = client.get("/admin/analytics/parlours", headers=auth(client, "admin@desk.test"))
    assert r.status_code == 200
    rows = r.json()
    assert [row["parlour_id"] for row in rows[:3]] == [3, 2, 1]
    p1 = next(row for row in rows if row["parlour_id"] == 1)
    assert p1["completed_orders"] == 55
    assert p1["completed_revenue_inr"] == 28034
    assert p1["avg_order_value_inr"] == 509.7
    last = rows[-1]
    assert (last["parlour_id"], last["completed_orders"], last["completed_revenue_inr"], last["avg_order_value_inr"]) == (
        6,
        0,
        0,
        None,
    )


def test_S10_documents_upload_and_download(client):
    m1 = auth(client, "manager1@desk.test")
    m2 = auth(client, "manager2@desk.test")
    c1 = auth(client, "customer1@mail.test")

    r_up = client.post(
        "/parlours/1/documents",
        headers=m1,
        files={"file": ("../../evil.txt", b"hello milk", "text/plain")},
    )
    assert r_up.status_code == 201, r_up.text
    assert r_up.json() == {"filename": "evil.txt", "size": 10}

    expected_path = Path(UPLOAD_DIR) / "parlour_1" / "evil.txt"
    assert expected_path.is_file()
    assert expected_path.read_bytes() == b"hello milk"
    assert not (Path(UPLOAD_DIR).parent / "evil.txt").exists()

    assert (
        client.post(
            "/parlours/1/documents",
            headers=m2,
            files={"file": ("note.txt", b"hi", "text/plain")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/parlours/1/documents",
            headers=c1,
            files={"file": ("note.txt", b"hi", "text/plain")},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/parlours/999/documents",
            headers=c1,
            files={"file": ("note.txt", b"hi", "text/plain")},
        ).status_code
        == 403
    )

    r_dl = client.get("/parlours/1/documents/evil.txt", headers=m1)
    assert r_dl.status_code == 200
    assert r_dl.content == b"hello milk"

    r_missing = client.get("/parlours/1/documents/nope.txt", headers=m1)
    assert r_missing.status_code == 404


def test_S11_cors_preflight(client):
    r_ok = client.options(
        "/orders",
        headers={
            "Origin": "http://localhost:5500",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.headers.get("access-control-allow-origin") == "http://localhost:5500"

    r_bad = client.options(
        "/orders",
        headers={
            "Origin": "http://evil.test",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert "access-control-allow-origin" not in r_bad.headers
