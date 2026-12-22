"""Loopback API only. Pin rolling eligibility and isolate host AI settings."""

from datetime import date
from functools import partial

import pytest
from fastapi.testclient import TestClient

from molweave import literature
from molweave.server import create_app


@pytest.fixture
def service(tmp_path, monkeypatch):
    for name in ("search_literature", "apply_rankings", "review_reference", "preview_search"):
        monkeypatch.setattr(
            literature, name, partial(getattr(literature, name), as_of=date(2026, 12, 21))
        )
    for name in ("BASE_URL", "MODEL", "API_KEY"):
        monkeypatch.delenv("MOLWEAVE_AI_" + name, raising=False)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as c:
        state = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = state["token"]
        yield c, state
