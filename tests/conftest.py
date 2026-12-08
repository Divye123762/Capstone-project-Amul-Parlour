import os, sys, tempfile, pathlib
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = tempfile.mkdtemp()
os.environ.update(JWT_SECRET="test-secret-which-is-at-least-32-bytes!!", DATABASE_URL=f"sqlite:///{TMP}/test.db",
                  UPLOAD_DIR=f"{TMP}/uploads", NOTIFY_LOG=f"{TMP}/notify.log", LLM_MODE="mock", TOKEN_MINUTES="30")
from fastapi.testclient import TestClient
from app.main import app
from app import seed

@pytest.fixture(scope="module")
def client():
    seed.load(str(ROOT / "seed_data"))      # fresh database for every test file
    with TestClient(app) as c:
        yield c

def auth(client, email, password="Amul@2606"):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}
