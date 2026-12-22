"""No provider requests, no project persisted, no administrator settings read."""

from collections import deque
from types import SimpleNamespace

import pytest

from molweave.assistant import _transport


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    fake = {"MOLWEAVE_AI_BASE_URL": "http://127.0.0.1:9876/v1", "MOLWEAVE_AI_MODEL": "local/model:7b"}
    monkeypatch.setattr(_transport, "os", SimpleNamespace(environ=fake))
    monkeypatch.setattr(_transport, "_recent", deque())
    return fake


@pytest.fixture
def project():
    plan = {
        "id": "water",
        "method": "B3LYP",
        "basis": "6-31G(d,p)",
        "direction": "振动光谱",
        "steps": ["核查频率及振型"],
        "keywords": ["infrared"],
        "warnings": ["PRIVATE"],
        "ready": False,
    }
    return {
        "id": "PRIVATE",
        "name": "PRIVATE",
        "direction": "简谐近似下的红外强度",
        "systems": [{"name": "乙醇", "format": "smiles", "text": "CCO"}],
        "structures": [{"xyz": "PRIVATE"}],
        "selected_plan_id": plan["id"],
        "plans": [plan],
        "files": [{"path": "PRIVATE"}],
        "events": [{"action": "PRIVATE"}],
        "rankings": {"jcr": ["PRIVATE"]},
        "literature": [],
        "review_originals": {"x": "PRIVATE"},
        "results": [{"summary": "PRIVATE"}],
    }


@pytest.fixture
def answer():
    return {
        "explanation": "可用同一方法比较振型。需检查弥散函数对低频模式的影响。",
        "terms": ["infrared spectroscopy", "harmonic approximation", "B3LYP"],
        "warnings": ["请核查收敛条件。"],
        "evidence_ids": [],
    }
