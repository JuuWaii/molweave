"""Loopback API only. Pin rolling eligibility and isolate host AI settings."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from molweave import reference_day
from molweave.server import create_app


@pytest.fixture
def literature_clock(monkeypatch):
    # Pin the service clock (including projection metadata), not individual operations.
    monkeypatch.setattr(reference_day, "local_day", lambda: date(2026, 12, 21))


@pytest.fixture
def service(tmp_path, monkeypatch, literature_clock):
    for name in ("BASE_URL", "MODEL", "API_KEY"):
        monkeypatch.delenv("MOLWEAVE_AI_" + name, raising=False)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as c:
        state = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = state["token"]
        yield c, state
