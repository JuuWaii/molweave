"""The two-field path in the reading guide, using the loopback API with no engines."""

import json
import socket
import subprocess

import pytest

from tests.core.test_report_check import inspect, original
from tests.core.test_workbench import start, submit


@pytest.mark.parametrize(
    ("name", "direction", "first", "word"),
    [
        ("水与乙醇", "气相分子间相互作用与氢键如何分析", "binding-wb97xd", "hydrogen bond"),
        ("聚醚材料", "比较链构象和溶剂对结构的影响", "ensemble-ff", "polyether"),
        ("晶体硅", "晶格常数与周期材料性质", "cp2k-pbe", "silicon"),
    ],
)
def test_text_only_plan_to_literature_and_report(service, monkeypatch, name, direction, first, word):
    def unexpected(*args, **kwargs):
        pytest.fail("Local planning attempted a connection or started a process")

    c, _ = service
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(subprocess, "Popen", unexpected)
    p = submit(c, "/api/projects", name=name, direction=direction)
    base = "/api/projects/" + p["id"]
    assert not p["structures"] and not p["solvent"] and not p["selected_plan_id"]
    assert p["systems"] == [
        {
            "id": "s1",
            "name": name,
            "role": "primary",
            "format": "description",
            "text": name,
            "fragments": [],
            "charge": None,
            "multiplicity": None,
        }
    ]
    plans = p["plans"]
    assert len(plans) >= 2 and plans[0]["id"] == first
    for plan in plans:
        assert plan["method"] and plan["rationale"] and plan["steps"]
        assert not plan["ready"] and any("三维" in s for s in plan["blockers"])
    assert not p["files"] and not p["results"]
    p = submit(c, base + "/select", plan_id=first)
    assert p["selected_plan_id"] == first
    assert not p["files"] and not p["results"] and not p["search_history"]
    view = submit(c, base + "/literature/preview", plan_id=first, terms=[word], sources=["crossref"])
    assert view["terms"] == [word] and view["sources"] == ["crossref"] and view["preview_id"]
    sent = json.dumps(view["queries"], ensure_ascii=False)
    assert name not in sent and direction not in sent
    assert c.get(base).json() == p
    blocked = c.post(base + "/run", json={"engine": "pyscf", "plan_id": first, "consent": True})
    assert blocked.status_code == 409 and c.get(base).json() == p
    receipt = inspect(c, original(c, base))
    assert not receipt["plan"]["ready"] and not receipt["results"]
    assert receipt["systems"] == [{"id": "s1", "format": "description", "atoms": 0, "periodic": False}]


def test_new_blank_form_is_separate_from_the_existing_water_example(service):
    c, old, water = start(service, "xyz", "binding-wb97xd")
    assert water["structures"] and water["files"]
    title = "水与乙醇" * 32
    data = {
        "name": title,
        "direction": "比较氢键作用及结合能",
        "solvent": "",
        "systems": [
            {
                "name": title,
                "role": "primary",
                "format": "description",
                "text": "",
                "charge": None,
                "multiplicity": None,
                "fragments": [],
            }
        ],
    }
    for invalid in ({"name": title + "!"}, {"direction": " \n "}, {"systems": [{"name": ""}]}):
        assert c.post("/api/projects", json={**data, **invalid}).status_code == 422
    fresh = submit(c, "/api/projects", **data)
    assert fresh["id"] != water["id"] and fresh["name"] == title
    assert fresh["systems"] == [{**data["systems"][0], "id": "s1", "text": title}]
    assert all(not fresh[k] for k in ("solvent", "files", "structures", "figures", "results"))
    assert c.get(old).json() == water
