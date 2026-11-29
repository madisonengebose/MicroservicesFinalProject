import os
import tempfile

_tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ["PBKDF2_ITERATIONS"] = "1000"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin-password"

import pytest
from fastapi.testclient import TestClient

from app.main import app 


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _token(client, username):
    return client.post("/auth/login", json={"username": username}).json()["access_token"]


@pytest.fixture
def alice(client):
    return {"Authorization": f"Bearer {_token(client, 'alice')}"}


@pytest.fixture
def bob(client):
    return {"Authorization": f"Bearer {_token(client, 'bob')}"}


@pytest.fixture
def admin(client):
    r = client.post("/auth/login", json={"username": "admin", "password": "admin-password"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
