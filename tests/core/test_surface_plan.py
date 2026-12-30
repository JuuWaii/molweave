"""A text-only slab plan, local paper search drafts and offline deliverables."""

import io
import json
import socket
import subprocess
from zipfile import ZipFile

import pytest

from molweave import chemistry, workflow
from molweave.models import NewProject
from molweave.storage import Store
from tests.core import test_research_doc as doc
from tests.core.reference_day_oracle import checkpoint
from tests.core.test_instances import request, server
from tests.core.test_questions import API, download, preview, snapshot
from tests.core.test_report_check import inspect, original, unpack
from tests.core.test_workbench import submit

OXIDE = ("二氧化钛锐钛矿表面和水", "比较不同位点的吸附能与表面羟基化")
METAL = ("铂 (111) 表面的 CO", "不同吸附位点的吸附能和红外频移")
D3 = "cp2k-pbe-d3"


@pytest.mark.parametrize(
    "case,en,zh,special,absent",
    [
        (OXIDE, ["TiO2", "anatase", "water"], ["二氧化钛", "锐钛矿", "水"], "羟基化", "(101)"),
        (METAL, ["Pt(111)", "carbon monoxide"], ["铂(111)", "一氧化碳"], "振动", "羟基化"),
    ],
)
def test_from_name_to_report_and_editable_search(service, monkeypatch, case, en, zh, special, absent):
    def fail(*args, **kw):
        pytest.fail("Preview or report contacted a remote service or launched a process")

    c, _ = service
    monkeypatch.setattr(socket.socket, "connect", fail)
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    monkeypatch.setattr(subprocess, "Popen", fail)
    name, direction = case
    p = submit(c, API, name=name + " PRIVATE-LABEL", direction=direction)
    base = API + "/" + p["id"]
    assert not p["selected_plan_id"] and not p["structures"] and not p["files"]
    assert all(p["systems"][0][key] is None for key in ("charge", "multiplicity"))
    assert not any(x["ready"] for x in p["plans"])
    assert absent not in str(p["plans"])
    assert special in str(p["plans"][0]["surface_study"]["follow_up"])
    assert c.post(base + "/select", json={"plan_id": "binding-wb97xd"}).status_code != 200
    p = submit(c, base + "/select", plan_id=D3)
    assert p["selected_plan_id"] == D3 and not p["files"]
    g = submit(c, base + "/literature/guide", plan_id=D3, updated_at=p["updated_at"])["guide"]
    choices = {f["id"]: f["terms"] for f in g["focuses"]}
    assert choices["topic"] == [*en, "adsorption"]
    assert choices["zh"] == [*zh, "吸附"]
    url = base + "/literature/preview"
    view = submit(c, url, plan_id=D3, sources=["crossref", "openalex"])
    assert view["terms"] == [*en, "adsorption", "PBE-D3"]
    custom = submit(c, url, plan_id=D3, terms=choices["zh"], sources=["cn_crossref", "cnjournals"])
    assert custom["terms"] == choices["zh"]
    assert custom["sources"] == ["cn_crossref", "cnjournals"]
    for v in (view, custom):
        assert v["preview_id"]
        for hidden in ("PRIVATE-LABEL", direction, name, "wB97XD", "binding-wb97xd"):
            assert hidden not in json.dumps(v, ensure_ascii=False)
    assert c.post(url, json={"plan_id": D3, "terms": ["bad:field"]}).status_code == 422
    assert (
        c.post(base + "/run", json={"plan_id": D3, "engine": "cp2k", "consent": True}).status_code
        == 409
    )
    assert not p["search_history"] and not p["results"] and c.get(base).json() == p
    # The question, choices and references must also survive both writing paths.
    package = original(c, base)
    receipt = inspect(c, package)
    assert not receipt["results"] and not receipt["plan"]["ready"] and receipt["plan"]["id"] == D3
    files = unpack(package)
    assert not any(f.endswith((".inp", ".gjf", ".cif", ".xyz")) for f in files)
    opts = {"plan_id": D3}
    outline = doc.preview(c, base, **opts)
    assert not outline["ready"] and not outline["counts"]["results"]
    article = doc.manuscript(doc.download(c, base, outline, **opts))
    for body in (files["report.md"].decode(), files["report.html"].decode(), article):
        for term in ("覆盖度", "清洁表面", "孤立吸附物", "负值", "热修正", "吸附自由能", special):
            assert term in body
        assert "仅生成起始输入" not in body and "可下载输入" not in body


def test_roles_and_question_scope_brief_and_child(service, tmp_path):
    c, _ = service
    p = submit(
        c,
        API,
        name="本机 PRIVATE",
        direction="项目基础说明",
        systems=[
            {"name": "氧化物", "role": "surface", "text": "二氧化钛 锐钛矿 (101)"},
            {"name": "水", "role": "adsorbate"},
        ],
    )
    base = API + "/" + p["id"]
    before = snapshot(tmp_path / p["id"])
    view, ticket = preview(c, base, ["位点能差与表面羟基化", "吸附前后的红外频移"])
    a, b = view["rows"]
    assert "羟基化" in str(a["plans"]) and "红外频移" not in str(a["plans"])
    assert "羟基化" not in str(b["plans"]) and "红外频移" in str(b["plans"])
    assert "anatase(101)" in a["public_terms"] and "water" in b["public_terms"]
    assert "PRIVATE" not in str(view)
    with ZipFile(io.BytesIO(download(c, base, ticket))) as z:
        data = json.loads(z.read("plan.json"))
        assert data["rows"][1]["plans"] == b["plans"]
        assert "清洁表面" in z.read("index.html").decode()
    selected = b["search_guides"][1]
    child = submit(
        c,
        base + "/questions/create",
        **ticket,
        question_id=b["id"],
        plan_id=selected["plan_id"],
        confirmed=True,
        search_choice={"guide_id": selected["guide_id"], "focus_id": "topic"},
    )
    assert child["selected_plan_id"] == "cp2k-pbe"
    assert child["search_draft"]["terms"] == ["TiO2", "anatase(101)", "water", "adsorption"]
    assert not child["files"] and not child["search_history"]
    assert snapshot(tmp_path / p["id"]) == before


def test_old_recipe_read_only_new_question_separate(service, tmp_path):
    c, _ = service
    name, direction = METAL
    old = workflow.prepare(NewProject(name=name, direction=direction))
    old["version"] = "0.90.0"
    old["plans"] = chemistry.project_plans(old)
    assert [p["id"] for p in old["plans"]] == ["binding-wb97xd", "mp2-cp", "binding-tz"]
    store = Store(tmp_path)
    workflow.save_new(store, old)
    base = API + "/" + old["id"]
    selected = submit(c, base + "/select", plan_id="binding-wb97xd")
    before = snapshot(tmp_path / old["id"])
    v = submit(
        c, base + "/literature/guide", plan_id="binding-wb97xd", updated_at=selected["updated_at"]
    )
    assert v["guide"]["plan_id"] == "binding-wb97xd"
    assert not any("surface_study" in p for p in c.get(base).json()["plans"])
    view, ticket = preview(c, base, [direction, "吸附能"])
    assert view["rows"][0]["plans"][0]["id"] == D3
    child = submit(c, base + "/questions/create", **ticket, question_id="q1", confirmed=True)
    assert child["plans"][0]["surface_study"] and not child["selected_plan_id"]
    assert snapshot(tmp_path / old["id"]) == before


def test_real_loopback_restart_and_scope(tmp_path):
    home = tmp_path / "表面"
    with server(home, tmp_path / "one.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        p = request(port, API, {"name": METAL[0], "direction": METAL[1]}, token)
        base = API + "/" + p["id"]
        saved, verify = checkpoint(
            home, lambda: request(port, base + "/select", {"plan_id": D3}, token)
        )
        assert saved["selected_plan_id"] == D3
    with server(home, tmp_path / "two.log") as (_, port):
        new = request(port, "/api/bootstrap")["token"]
        assert new != token
        verify(lambda: request(port, base))
        v = request(port, base + "/literature/preview", {"plan_id": D3, "sources": ["crossref"]}, new)
        assert v["terms"] == ["Pt(111)", "carbon monoxide", "adsorption", "PBE-D3"]
        verify(lambda: request(port, base))
