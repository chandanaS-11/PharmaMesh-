import os
import tempfile
from pathlib import Path

# Must be set BEFORE the app is imported so tests use a throw-away database and a frozen date.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp) / 'test.db'}"
os.environ["PHARMAMESH_TODAY"] = "2026-11-17"

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.services import forecasting


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    forecasting.reset_cache()
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def client(db):
    return TestClient(app)
