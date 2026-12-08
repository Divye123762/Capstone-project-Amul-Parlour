"""Part D — Offline complaint triage, fallback, and similarity search tests."""
from conftest import auth
import mock_desk_ai
from app import triage
from app.database import SessionLocal
from app.models import Complaint


def test_cosine_similarity_and_mock_embed():
    assert triage.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert abs(triage.cosine_similarity([3.0, 4.0], [3.0, 4.0]) - 1.0) < 1e-9
    assert triage.cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0

    emb1 = mock_desk_ai.mock_embed("The paneer was sour")
    assert len(emb1) == 256
    nonzero = [i for i, v in enumerate(emb1) if v != 0.0]
    assert nonzero == [150, 208]

    emb2 = mock_desk_ai.mock_embed("sour paneer")
    assert abs(triage.cosine_similarity(emb1, emb2) - 1.0) < 1e-9

    emb3 = mock_desk_ai.mock_embed("hair in the ice cream")
    assert triage.cosine_similarity(emb1, emb3) == 0.0


def test_similarity_reference_queries_on_fresh_seed(client):
    adm = auth(client, "admin@desk.test")

    expected_cases = [
        ("waited a long time at the counter for my order", [(42, 0.507093), (27, 0.474342), (47, 0.424264)]),
        ("found a hair in my ice cream", [(10, 0.707107), (60, 0.707107), (24, 0.204124)]),
        ("I was charged twice on my bill", [(13, 0.436436), (18, 0.436436), (33, 0.436436)]),
        ("staff were rude at the counter", [(4, 0.3849), (59, 0.3849), (34, 0.365148)]),
        ("the dahi tasted sour and stale", [(31, 0.408248), (26, 0.377964), (51, 0.377964)]),
    ]
    for q, expected in expected_cases:
        r = client.get("/complaints/similar", params={"q": q, "k": 3}, headers=adm)
        assert r.status_code == 200, r.text
        got = r.json()
        assert [row["id"] for row in got] == [eid for eid, _ in expected]
        for row, (_, escore) in zip(got, expected):
            assert abs(row["score"] - escore) <= 0.00001


def test_complaints_access_control_and_validation(client):
    c1 = auth(client, "customer1@mail.test")
    m1 = auth(client, "manager1@desk.test")
    adm = auth(client, "admin@desk.test")

    assert client.get("/complaints", headers=c1).status_code == 403
    assert client.get("/complaints/similar", params={"q": "paneer"}, headers=c1).status_code == 403

    r_mgr = client.get("/complaints", headers=m1)
    assert r_mgr.status_code == 200
    assert all(c["parlour_id"] == 1 for c in r_mgr.json())

    r_adm = client.get("/complaints", headers=adm)
    assert r_adm.status_code == 200
    assert len(r_adm.json()) == 60

    r_p1 = client.get("/complaints", params={"priority": "P1"}, headers=adm)
    assert r_p1.status_code == 200
    assert len(r_p1.json()) == 11
    assert all(c["priority"] == "P1" for c in r_p1.json())

    assert client.get("/complaints/similar", params={"q": "ab"}, headers=adm).status_code == 422
    assert client.get("/complaints/similar", params={"q": "paneer", "k": 11}, headers=adm).status_code == 422


def test_create_complaint_hygiene_p1_and_null_truth(client):
    c1 = auth(client, "customer1@mail.test")
    r = client.post(
        "/complaints",
        headers=c1,
        json={
            "parlour_id": 1,
            "text": "I found a hair strand in my ice cream tub and it was dirty.",
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["id"] == 61
    assert data["category"] == "hygiene"
    assert data["priority"] == "P1"
    assert data["sentiment"] == "negative"
    assert data["needs_review"] is False

    db = SessionLocal()
    try:
        row = db.get(Complaint, 61)
        assert row.true_category is None
        assert row.true_priority is None
    finally:
        db.close()


def test_create_complaint_glitch_retry_succeeds(client):
    c1 = auth(client, "customer1@mail.test")
    r = client.post(
        "/complaints",
        headers=c1,
        json={
            "parlour_id": 1,
            "text": "The paneer was sour #glitch please check",
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["category"] == "quality"
    assert data["priority"] == "P2"
    assert data["needs_review"] is False


def test_create_complaint_fallback_when_chat_always_invalid(client, monkeypatch):
    monkeypatch.setattr(triage, "chat", lambda messages: "NOT VALID JSON AT ALL")
    c1 = auth(client, "customer1@mail.test")
    text = "One two three four five six seven eight nine ten eleven twelve thirteen"
    r = client.post(
        "/complaints",
        headers=c1,
        json={"parlour_id": 1, "text": text},
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["category"] == "other"
    assert data["priority"] == "P3"
    assert data["sentiment"] == "neutral"
    assert data["needs_review"] is True
    assert data["summary"] == "One two three four five six seven eight nine ten eleven twelve"


def test_extra_rule_switch(monkeypatch):
    text = "Nobody at the counter helped me find my order."
    monkeypatch.delenv("TRIAGE_EXTRA_RULE", raising=False)
    res_off, _ = triage.triage_complaint(text)
    assert res_off.category.value == "other"

    monkeypatch.setenv("TRIAGE_EXTRA_RULE", "1")
    res_on, _ = triage.triage_complaint(text)
    assert res_on.category.value == "staff"
