import os
import tempfile
from pathlib import Path

# Must be set BEFORE the app is imported so tests use a throw-away database and a frozen date.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp) / 'test.db'}"
os.environ["PHARMAMESH_TODAY"] = "2026-11-17"
os.environ["PHARMAMESH_DATA_DIR"] = str(Path(_tmp) / "data")
os.environ["PHARMAMESH_MODEL_DIR"] = str(Path(_tmp) / "model_cache")

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine, ensure_schema
from app.main import app
from app.services import forecasting
from app.services.auth import reset_rate_limits, upsert_store_account


@pytest.fixture(autouse=True)
def _clean_auth_mail_env(monkeypatch):
    """Isolate tests from developer .env SMTP/environment settings."""
    monkeypatch.setenv("PHARMAMESH_ENV", "development")
    monkeypatch.setenv("SMTP_HOST", "")
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    monkeypatch.setenv("SMTP_FROM", "noreply@pharmamesh.local")


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    ensure_schema(engine)
    forecasting.reset_cache(clear_disk=True)
    reset_rate_limits()
    data_path = Path(os.environ["PHARMAMESH_DATA_DIR"])
    if data_path.exists():
        for p in data_path.glob("*"):
            if p.is_file():
                p.unlink()
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def client(db):
    return TestClient(app)


def auth_headers(client: TestClient, db, store_id: int = 1, username: str | None = None, password: str = "StorePass#123") -> dict:
    uname = username or f"test_store_{store_id}"
    upsert_store_account(db, store_id, uname, password)
    res = client.post("/auth/login", json={"store_id": store_id, "username": uname, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def login_client(client: TestClient, db, store_id: int = 1) -> TestClient:
    client.headers.update(auth_headers(client, db, store_id=store_id))
    return client
