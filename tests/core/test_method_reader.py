"""Only project context crosses loopback. No online requests or real papers."""

import json

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, method_reader
from molweave.server import create_app
from tests.core.test_library import FORM, PLAN, Books
from tests.core.test_reference_trace import disk
from tests.core.test_workbench import submit

ROUTE = "/method-reader/context"
SECRET = "FICTITIOUS-LOCAL-TEXT"


def query(p, rid=None):
    return {"plan_id": p["selected_plan_id"], "updated_at": p["updated_at"], "reference_id": rid}


def test_local_module_and_current_context_are_read_only(service, tmp_path):
    desk = Books(service, SECRET)
    c = desk.client
    before = disk(tmp_path)
    module = c.get("/assets/method-clues.mjs")
    assert module.status_code == 200 and module.content == method_reader.MODULE.read_bytes()
    assert module.headers["content-type"].startswith("text/javascript")
    for forbidden in (
        "fetch(",
        "XMLHttpRequest",
        "localStorage",
        "sessionStorage",
        "document.",
        "eval(",
        "import(",
        "navigator.",
        "console.",
    ):
        assert forbidden not in module.text
    payload = query(desk.before)
    res = c.post(desk.path + ROUTE, json=payload)
    assert res.status_code == 200
    assert all("no-store" in r.headers["cache-control"] for r in [module, res])
    ctx = res.json()
    assert ctx == desk.post(ROUTE, payload)
    assert len(ctx["binding"]) == 64 and ctx["version"] == __version__
    assert ctx["citation"] == {"doi": "", "year": ""}
    assert not {
        desk.id,
        SECRET,
        "systems",
        "keywords",
        "token",
        "abstract",
        "license",
        "eligible",
        "preview_id",
    }.intersection(ctx)
    assert SECRET not in res.text and desk.id not in res.text
    assert {t["label"] for t in ctx["targets"]} >= {"ωB97X-D", "结构优化", "频率分析"}
    assert disk(tmp_path) == before
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        fresh = submit(other, desk.path + ROUTE, **payload)
        assert ctx["binding"] != fresh["binding"]
        assert {**ctx, "binding": fresh["binding"]} == fresh


def test_old_project_current_plan_visible_correction_and_same_second_change(service, tmp_path):
    d = Books(service)
    p = d.save(dict(FORM, basis=SECRET))
    f = tmp_path / d.id / "project.json"
    raw = json.loads(f.read_bytes())
    raw["version"] = "0.42.0"
    f.write_text(json.dumps(raw))
    before = disk(tmp_path)
    row = p["curated"][0]
    q = query(p, row["id"])
    ctx = d.post(ROUTE, q)
    assert ctx["citation"] == {"year": "2014", "doi": ""}
    assert all(key not in str(ctx) for key in (row["title"], SECRET, d.id))
    old = d.post(ROUTE, query(p))
    assert old["binding"] != ctx["binding"]
    d.post(ROUTE, dict(q, reference_id="ref-" + "1" * 20), 409)
    d.post(ROUTE, dict(q, plan_id="pbe0-svp"), 409)
    d.post(ROUTE, dict(q, updated_at="stale"), 409)
    assert disk(tmp_path) == before
    raw["curated"][0]["title"] = "修订合成条目"
    f.write_text(json.dumps(raw))
    assert ctx["binding"] != d.post(ROUTE, q)["binding"]
    raw["curated"][0]["plan_id"] = "pbe0-svp"
    f.write_text(json.dumps(raw))
    d.post(ROUTE, q, 409)


def test_context_never_receives_an_excerpt_or_confers_review(service, tmp_path):
    d = Books(service)
    c, url = d.client, d.path + ROUTE
    data = query(d.before)
    before = disk(tmp_path)
    raw = json.dumps(data)
    for kwargs, code in [
        ({"json": {**data, "text": SECRET}}, 422),
        ({"json": {**data, "reference_id": SECRET}}, 422),
        ({"json": {**data, "reference_id": 0}}, 422),
        ({"json": {**data, "updated_at": "x" * 3000}}, 413),
        (
            {
                "content": raw[:-1] + ',"reference_id":null}',
                "headers": {"content-type": "application/json"},
            },
            422,
        ),
        ({"json": data, "headers": {"authorization": SECRET}}, 422),
        ({"json": data, "headers": {"X-MolWeave-Token": "invalid"}}, 403),
        ({"json": data, "params": {"excerpt": SECRET}}, 422),
        ({"json": {"plan_id": PLAN, "updated_at": "now"}}, 422),
    ]:
        r = c.post(url, **kwargs)
        assert r.status_code == code and SECRET not in r.text
    assert disk(tmp_path) == before
    p = d.before
    r = next(row for row in p["literature"] if row.get("doi"))
    context = d.post(ROUTE, query(p, r["id"]))
    assert context["citation"]["doi"] == r["doi"].lower()
    assert "review" not in context and "approved" not in context
    assert disk(tmp_path) == before


@pytest.mark.parametrize(
    "index,plan,labels",
    [
        (0, "pbe0-svp", {"PBE0", "def2-SVP", "单点能", "反平衡校正", "气相"}),
        (0, "hf-sto3g", {"HF", "STO-3G"}),
        (1, "vibration-b3lyp", {"B3LYP", "频率分析"}),
        (1, "vibration-pbe1pbe", {"PBE0"}),
        (2, "solvation-smd", {"SMD"}),
        (
            5,
            "cp2k-pbe-d3",
            {"CP2K", "PBE", "D3", "GTH-PBE", "DZVP-MOLOPT-SR-GTH", "CUTOFF 500 Ry", "REL_CUTOFF 60 Ry"},
        ),
        (10, "xtb-gfn2", {"GFN2-xTB", "气相"}),
        (10, "li-cp-pbe0-svp", {"PBE0", "def2-SVP", "反平衡校正"}),
        (14, "xtb-alpb", {"ALPB", "气相", "GFN2-xTB"}),
    ],
)
def test_plan_specific_terms_are_not_borrowed_from_other_routes(service, index, plan, labels):
    c, state = service
    ex = state["examples"][index]
    p = submit(c, "/api/projects", **{k: v for k, v in ex.items() if k != "description"})
    base = "/api/projects/" + p["id"]
    p = submit(c, base + "/select", plan_id=plan)
    ctx = submit(c, base + ROUTE, **query(p))
    found = {t["label"] for t in ctx["targets"]}
    assert labels <= found, (labels - found, found)
    if plan.startswith("li-cp-"):
        assert any("分片" in m for m in ctx["limitations"])
    if plan.startswith("xtb-"):
        assert not any(t["kind"] == "basis" for t in ctx["targets"])
    if plan != "cp2k-pbe-d3":
        assert "CUTOFF 500 Ry" not in found


def test_unknown_plan_fields_are_never_forwarded():
    result = method_reader._targets(
        {"id": "new", "method": SECRET, "basis": SECRET, "task": "unknown", "ready": False}
    )
    assert result["targets"] == [] and result["limitations"]
    assert SECRET not in str(result)
