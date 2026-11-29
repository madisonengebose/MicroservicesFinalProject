import os
import tempfile
from datetime import datetime, timedelta, timezone

_tmpdir = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ["JWT_SECRET"] = "test-secret-0123456789abcdef0123456789"

import jwt
import pytest
from fastapi.testclient import TestClient

from app.main import app


def make_token(is_admin=False, sub="1"):
    """Mint a token exactly as paint-service would (same secret + claims)."""
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": sub, "is_admin": is_admin, "iat": now,
                       "exp": now + timedelta(hours=1)},
                      os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def user_headers():
    return {"Authorization": f"Bearer {make_token()}"}


@pytest.fixture
def admin_headers():
    return {"Authorization": f"Bearer {make_token(is_admin=True)}"}
