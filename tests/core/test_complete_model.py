"""Complete a saved text-only question, without starting a solver or inheriting evidence."""

from __future__ import annotations

import json
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from molweave import __version__, complete_model, examples, workflow
from molweave.compute import _run
from molweave.consent import Previews
from molweave.storage import Store, encode
from tests.core.reference_day_oracle import checkpoint
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_library import FORM
from tests.core.test_report_check import digest, inspect, original, unpack
from tests.core.test_site_energy import _post
from tests.core.test_workbench import submit
from tests.visual.test_structure import CIF

API = "/api/projects"
PREVIEW, CREATE, REVOKE = complete_model.ACTIONS
QUESTION = "气相基态单点能"
XYZ = "3\r\nOHH in Angstrom\r\nO   0 0 0\r\nH .95721 0 0\r\nH -.239 0.92712 0\r\n"
PBE0 = "pbe0-svp"


def _project(c, **options):
    return submit(c, API, **{"name": "水分子", "direction": QUESTION, **options})


def _query(p, **options):
    return {
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "system_id": "s1",
        "format": "xyz",
        "text": XYZ,
        "source": "text",
        "charge": 0,
        "multiplicity": 1,
        **options,
    }


def _preview(c, p, **options):
    q = _query(p, **options)
    view = submit(c, url(p) + PREVIEW, **q)
    st = view["structure"]
    assert view["expires_in"] == Previews.TTL
    assert view["previous_plan_id"] == p["selected_plan_id"]
    assert st["id"] == view["system_id"] == q["system_id"]
    assert st["format"] == view["format"] == q["format"]
    assert view["source"] == q["source"]
    assert view["structure_sha256"] == digest(st["original"].encode())
    assert st["charge"] == q["charge"] and st["multiplicity"] == q["multiplicity"]
    assert st["fragments"] == []
    return view, dict(q, confirmed=True, preview_id=view["preview_id"])


def _create(c, p, view, q):
    new = submit(c, url(p) + CREATE, **q)
    assert new["id"] != p["id"] and new["name"] == view["project_name"]
    assert new["direction"] == p["direction"] and new["solvent"] == p.get("solvent", "")
    assert new["model_origin"] == {
        "source_project_id": p["id"],
        **{k: view[k] for k in ("source", "format", "system_id", "structure_sha256")},
    }
    assert new["plans"] == view["plans"] and view["structure"] in new["structures"]
    assert new["selected_plan_id"] is None
    assert all(f["scope"] == "structure" for f in new["files"])
    assert all(
        not new[k]
        for k in (
            "selected_literature_ids",
            "selected_bibliography_ids",
            "literature",
            "curated",
            "results",
            "search_history",
        )
    )
    assert new["ranking_counts"] == {"jcr": 0, "cas": 0}
    assert new["version"] == __version__
    assert c.get(url(new)).json() == new
    reject(c, url(p) + CREATE, q)
    return new


def _pbe0_input(p):
    # Exercise the exact preparation code used by the runner, with no engine or job.
    plan = workflow.selected(p)
    (sid_name_data,) = _run._open_jobs(p, plan, _run._structures(p, plan, "pyscf"))
    sid, name, raw = sid_name_data
    assert (sid, name) == ("s1", "s1-pyscf")
    job = json.loads(raw)
    assert (job["method"], job["basis"], job["unit"]) == ("PBE0", "def2-SVP", "Angstrom")
    assert (job["charge"], job["multiplicity"], job["fragments"]) == (0, 1, [])
    assert job["atoms"] == [[a["element"], [a[k] for k in "xyz"]] for a in p["structures"][0]["atoms"]]


def test_real_loopback_reopen_saved_evidence_then_select_rebuilt_plan(tmp_path):
    home = tmp_path / "离线 项目"
    with server(home, tmp_path / "first.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        p = request(port, API, {"name": "水分子", "direction": QUESTION}, token)
        base = url(p)
        choose = {"plan_id": PBE0}
        p = request(port, base + "/select", choose, token)
        assert not workflow.selected(p)["ready"] and not p["files"]
        form = {**choose, **FORM}
        proof = request(port, base + "/curation/preview", form, token)
        saved = request(
            port,
            base + "/curation/save",
            dict(form, preview_id=proof["preview_id"], confirmed=True),
            token,
        )
        ref = saved["curated"][0]["id"]
        p, verify_parent = checkpoint(
            home, lambda: request(port, base + "/bibliography", dict(choose, ids=[ref]), token)
        )
        assert p["selected_bibliography_ids"] == [ref]
        query = _query(p)
        old = request(port, base + PREVIEW, query, token)
    before = snapshot(home / p["id"])
    with server(home, tmp_path / "second.log") as (_, port):
        fresh = request(port, "/api/bootstrap")["token"]
        verify_parent(lambda: request(port, base))
        old_form = dict(query, confirmed=True, preview_id=old["preview_id"])
        _post(port, token, base + CREATE, old_form, 403)
        _post(port, fresh, base + CREATE, old_form, 409)
        v = request(port, base + PREVIEW, query, fresh)
        assert v["structure"]["original"] == XYZ and v["structure"]["formula"] == "H2O"
        assert next(plan for plan in v["plans"] if plan["id"] == PBE0)["ready"]
        ticket = dict(query, confirmed=True, preview_id=v["preview_id"])
        child = request(port, base + CREATE, ticket, fresh)
        assert child["selected_plan_id"] is None and not child["curated"] and not child["literature"]
        _post(port, fresh, base + CREATE, ticket, 409)
        child_url = url(child)
        child, verify_child = checkpoint(
            home, lambda: request(port, child_url + "/select", choose, fresh)
        )
        _pbe0_input(child)
        assert not child["results"]
        verify_parent(lambda: request(port, base))
    with server(home, tmp_path / "third.log") as (_, port):
        verify_child(lambda: request(port, url(child)))
        verify_parent(lambda: request(port, base))
        assert child["model_origin"]["source_project_id"] == p["id"]
        assert len(request(port, "/api/bootstrap")["projects"]) == 2
    assert snapshot(home / p["id"]) == before
    for log in tmp_path.glob("*.log"):
        assert not any(
            x.encode() in log.read_bytes() for x in ("OHH in Angstrom", FORM["basis"], token)
        )


def test_preview_is_local_and_published_report_is_independent(service, tmp_path, monkeypatch):
    c, _ = service

    def unexpected(*a, **kw):
        pytest.fail("Completion must not search, generate advice, launch a process or connect")

    monkeypatch.setattr(subprocess, "Popen", unexpected)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    p = _project(c, name="private-marker", systems=[{"name": "水分子", "text": "原描述只在原项目"}])
    p = submit(c, url(p) + "/select", plan_id="electronic-pbe1pbe")
    before = snapshot(tmp_path)
    v, q = _preview(c, p, text="\ufeff" + XYZ)
    assert snapshot(tmp_path) == before
    assert v["structure"]["original"] == XYZ
    assert not any(x in str(v) for x in (p["id"], p["name"], "原描述只在原项目"))
    child = _create(c, p, v, q)
    assert child["structures"][0]["atoms"][1]["x"] == 0.95721
    child = submit(c, url(child) + "/select", plan_id="electronic-pbe1pbe")
    assert any(f["kind"] == "gjf" for f in child["files"])
    raw = original(c, url(child))
    assert inspect(c, raw)["plan"]["ready"]
    files = unpack(raw)
    assert files["structures/s1/s1-original.xyz"] == XYZ.encode()
    for data in files.values():
        for word in (p["id"], p["name"], "model_origin", "原描述只在原项目", v["preview_id"]):
            assert word.encode() not in data
    assert c.get(url(p)).json() == p
    assert all(snapshot(tmp_path)[name] == sha for name, sha in before.items())


def test_teaching_water_requires_manual_state_and_stays_labelled(service, tmp_path):
    c, _ = service
    p = _project(
        c, systems=[{"name": "水分子", "charge": 1, "multiplicity": 2, "fragments": [[1], [2, 3]]}]
    )
    choices = {"source": "example", "text": ""}
    v, q = _preview(c, p, **choices, charge=None, multiplicity=None)
    assert not any(plan["ready"] for plan in v["plans"])
    assert all(s in "".join(v["warnings"]) for s in ("教学", "片段", "未沿用"))
    child = _create(c, p, v, q)
    system = child["systems"][0]
    assert system["charge"] is system["multiplicity"] is None and not system["fragments"]
    assert "teaching" in system["text"] and "教学" in child["name"]
    v, q = _preview(c, p, **choices)
    new = _create(c, p, v, q)
    input_project = submit(c, url(new) + "/select", plan_id=PBE0)
    _pbe0_input(input_project)
    assert complete_model.EXAMPLE in input_project["warnings"]
    assert complete_model.EXAMPLE.encode() in unpack(original(c, url(new)))["metadata/project.json"]
    (tmp_path / p["id"]).rename(tmp_path / "已另存原项目")
    assert c.get(url(new)).json() == input_project


@pytest.mark.parametrize(
    ("fmt", "text", "formula"), [("poscar", examples.SILICON, "Si8"), ("cif", CIF, "Si2")]
)
def test_material_cell_preserves_the_user_role_and_enables_the_existing_writer(
    service, fmt, text, formula
):
    c, _ = service
    p = _project(
        c,
        name="晶体硅",
        direction="晶格常数与周期材料性质",
        systems=[{"name": "晶体硅", "role": "bulk"}],
    )
    v, q = _preview(c, p, format=fmt, text=text)
    st = v["structure"]
    assert st["role"] == "bulk" and st["name"] == "晶体硅" and st["formula"] == formula
    assert st["periodic"] and all(st["pbc"]) and len(st["cell"]) == 3
    child = _create(c, p, v, q)
    chosen = submit(c, url(child) + "/select", plan_id="cp2k-pbe")
    assert workflow.selected(chosen)["ready"]
    assert any(f["path"].startswith("inputs/cp2k/") for f in chosen["files"])


def test_changed_plan_family_and_li_charge_are_not_implicitly_repaired(service):
    c, _ = service
    p = _project(c)
    p = submit(c, url(p) + "/select", plan_id=PBE0)
    v, _ = _preview(c, p, format="poscar", text=examples.SILICON)
    assert not any(r["id"] == PBE0 for r in v["plans"]) and "不再列出" in "".join(v["warnings"])
    assert c.get(url(p)).json() == p
    li = _project(c, name="单水合锂", direction="Li⁺ 与配体的冻结相互作用能 CP BSSE")
    txt = "4\nLi water\nLi 0 -1.95 0\nO 0 0 0\nH 0.757 0.586 0\nH -0.757 0.586 0\n"
    unknown, _ = _preview(c, li, text=txt, charge=None)
    assert not any(r["ready"] for r in unknown["plans"] if r["id"] == "li-cp-pbe0-svp")
    reject(c, url(li) + PREVIEW, _query(li, text=txt, charge=0), 422)
    v, q = _preview(c, li, text=txt, charge=1)
    new = _create(c, li, v, q)
    chosen = submit(c, url(new) + "/select", plan_id="li-cp-pbe0-svp")
    assert workflow.selected(chosen)["ready"] and not chosen["results"]
    assert any(f["scope"] == "plan" for f in chosen["files"])


def test_ordered_mixed_inputs_continue_one_at_a_time(service, tmp_path):
    c, _ = service
    data = [
        {
            "name": "水一",
            "role": "reactant",
            "format": "xyz",
            "text": XYZ,
            "charge": 0,
            "multiplicity": 1,
        },
        {"name": "水二", "role": "product", "text": "第二份待补", "fragments": [[1], [2, 3]]},
        {"name": "水三", "role": "reference", "text": "保留第三份描述、标签及空白  "},
    ]
    p = _project(c, solvent="乙腈", systems=data)
    before = snapshot(tmp_path / p["id"])
    v, q = _preview(c, p, system_id="s2", text=XYZ.replace(".95721", ".963"))
    assert "s3" in "".join(v["warnings"])
    assert v["structure"]["role"] == "product" and not v["structure"]["fragments"]
    new = _create(c, p, v, q)
    assert new["systems"][0] == p["systems"][0] and new["systems"][2] == p["systems"][2]
    assert new["structures"][0] == p["structures"][0]
    assert [s["id"] for s in new["structures"]] == ["s1", "s2"]
    reject(c, url(new) + PREVIEW, _query(new, system_id="s2"))
    v, q = _preview(c, new, system_id="s3")
    last = _create(c, new, v, q)
    assert last["structures"][:2] == new["structures"] and last["solvent"] == "乙腈"
    assert [s["role"] for s in last["systems"]] == ["reactant", "product", "reference"]
    assert before == snapshot(tmp_path / p["id"])
    _, q = _preview(c, p, system_id="s2")
    file = next((tmp_path / p["id"]).rglob("s1-original.xyz"))
    file.write_bytes(file.read_bytes() + b" ")
    reject(c, url(p) + CREATE, q)
    reject(c, url(p) + PREVIEW, _query(p, system_id="s2"))


def test_correction_after_invalid_or_excessive_input_and_only_the_supported_scope(service, tmp_path):
    c, _ = service
    p = _project(c)
    unsafe = _project(c, systems=[{"name": "结构", "role": "macromolecule"}])
    mixed = _project(c, systems=[{"name": "待补"}, {"name": "甲烷", "format": "smiles", "text": "C"}])
    before = snapshot(tmp_path)
    path = url(p) + PREVIEW
    q = _query(p)
    for change in (
        {"text": ""},
        {"text": "private-marker"},
        {"text": XYZ + XYZ},
        {"text": XYZ.replace("OHH", "Bohr")},
        {"text": XYZ.replace("OHH", "charge=1")},
        {"text": XYZ.replace("OHH", "triplet")},
        {"text": XYZ.replace(".95721", "NaN")},
        {"text": XYZ.replace(".95721", "0")},
        {"format": "cif", "text": CIF.replace("'P 1'", "'P -1'")},
        {"format": "poscar", "text": examples.SILICON + "\nvelocity"},
        {"text": "\ufeff\ufeff" + XYZ},
        {"text": XYZ.replace("OHH", "\x00")},
        {"text": "\x01" + XYZ},
        {"charge": True},
        {"multiplicity": False},
        {"multiplicity": 2},
        {"multiplicity": 0},
        {"charge": 999},
        {"multiplicity": 1000},
        {"charge": "0"},
        {"charge": 0.0},
        {"source": "file"},
        {"format": "smiles"},
        {"source": "example"},
        {"source": "example", "text": "", "format": "cif"},
        {"direction": "private-marker"},
        {"source_project_id": p["id"]},
        {"solvent": "水"},
        {"role": "primary"},
        {"fragments": []},
        {"name": "private-marker"},
        {"model_origin": {}},
    ):
        reject(c, path, {**q, **change}, 422)
    for key in q:
        reject(c, path, {k: v for k, v in q.items() if k != key}, 422)
    for headers, code in (
        ({"Origin": "null"}, 403),
        ({"X-MolWeave-Token": "expired"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"X-Api-Key": "private-marker"}, 422),
        ({"Authorization": "private-marker"}, 422),
        ({"Content-Disposition": "attachment"}, 422),
        ({"X-MolWeave-Extra": "private-marker"}, 422),
        ({"Content-Type": "application/zip"}, 415),
    ):
        response = c.post(path, json=q, headers=headers)
        assert response.status_code == code and "private-marker" not in response.text
    reject(c, path + "?extra=private-marker", q, 422)
    for raw in (b'{"system_id":"s1",' + json.dumps(q).encode()[1:], b"\xff", b'{"x":NaN}'):
        assert (
            c.post(path, content=raw, headers={"Content-Type": "application/json"}).status_code == 422
        )
    reject(c, path, dict(q, text="水" * (complete_model.MAX_TEXT // 3 + 1)), 413)
    reject(c, path, dict(q, text=" " * complete_model.MAX_BYTES), 413)
    reject(c, url(unsafe) + PREVIEW, _query(unsafe), 422)
    reject(c, url(mixed) + PREVIEW, _query(mixed))
    reject(c, path, dict(q, system_id="s8"))
    assert snapshot(tmp_path) == before
    v, request_data = _preview(c, p)
    _create(c, p, v, request_data)


def test_grants_bind_the_source_exact_inputs_and_session_but_not_other_tabs(
    service, tmp_path, monkeypatch
):
    c, _ = service
    p = _project(c, systems=[{"name": "水"}, {"name": "第二份水"}])
    other = _project(c)
    before = snapshot(tmp_path)
    path = url(p) + CREATE
    for changes, status in (
        ({"confirmed": False}, 403),
        ({"confirmed": 1}, 422),
        ({"updated_at": "yesterday"}, 409),
        ({"plan_id": PBE0}, 409),
        ({"text": XYZ + "\n"}, 409),
        ({"text": XYZ.replace(".95721", ".959")}, 409),
        ({"format": "poscar", "text": examples.SILICON}, 409),
        ({"charge": None}, 409),
        ({"multiplicity": 3}, 409),
        ({"system_id": "s2"}, 409),
        ({"source": "example", "text": ""}, 409),
        ({"source_project_id": other["id"]}, 422),
    ):
        _, ticket = _preview(c, p)
        reject(c, path, {**ticket, **changes}, status)
        reject(c, path, ticket)
    _, a = _preview(c, p)
    _, b = _preview(c, p)
    key = {"preview_id": a["preview_id"]}
    reject(c, url(other) + REVOKE, key)
    reject(c, url(other) + CREATE, {**_query(other), **key, "confirmed": True})
    reject(c, url(p) + REVOKE, dict(key, text=XYZ), 422)
    assert submit(c, url(p) + REVOKE, **key) == {"revoked": True}
    reject(c, url(p) + REVOKE, key)
    reject(c, path, a)
    assert snapshot(tmp_path) == before
    with monkeypatch.context() as patch:
        patch.setattr(Previews, "TTL", 0)
        _, expired = _preview(c, p)
        reject(c, path, expired)
    assert snapshot(tmp_path) == before
    submit(c, path, **b)
    reject(c, path, b)
    assert len(Store(tmp_path).summaries()) == 3


def test_preview_fingerprint_checks_full_content_and_the_replayed_plans(service, tmp_path, monkeypatch):
    c, _ = service
    p = _project(c)
    _, ticket = _preview(c, p)
    path = url(p) + CREATE
    p = submit(c, url(p) + "/select", plan_id=PBE0)
    reject(c, path, ticket)
    _, ticket = _preview(c, p)
    manifest = tmp_path / p["id"] / "project.json"
    saved = json.loads(manifest.read_bytes())
    # Same time stamp, no identifying change to the source form.
    manifest.write_bytes(encode(dict(saved, search_history=[{"private": "private-marker"}])))
    reject(c, path, ticket)
    manifest.write_bytes(encode(saved))
    reject(c, path, ticket)
    _, ticket = _preview(c, p)
    real = complete_model.chemistry.project_plans

    def changed(new):
        proposals = real(new)
        proposals[0]["title"] = "altered"
        return proposals

    monkeypatch.setattr(complete_model.chemistry, "project_plans", changed)
    reject(c, path, ticket)
    assert len(Store(tmp_path).summaries()) == 1 and c.get(url(p)).json() == p


@pytest.mark.parametrize("case", ["revoke", "revision", "duplicate", "write-error"])
def test_atomic_publication_and_late_cancel(service, tmp_path, monkeypatch, case):
    c, _ = service
    p = _project(c)
    _, q = _preview(c, p)
    path = url(p) + CREATE
    ready, release = Event(), Event()
    save = workflow.save_new

    def pause(store, new):
        save(store, new)
        ready.set()
        assert release.wait(15)
        if case == "write-error":
            raise OSError("private-marker")
        return new

    monkeypatch.setattr(workflow, "save_new", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(c.post, path, json=q)
        try:
            assert ready.wait(15)
            assert len(Store(tmp_path).summaries()) == 1
            if case == "revoke":
                submit(c, url(p) + REVOKE, preview_id=q["preview_id"])
            elif case == "revision":
                store = Store(tmp_path)
                store.save(dict(store.load(p["id"]), name="异步改名"))
            elif case == "duplicate":
                reject(c, path, q)
        finally:
            release.set()
        response = future.result(timeout=15)
    assert response.status_code == (200 if case == "duplicate" else 409)
    assert "private-marker" not in response.text
    assert not list(tmp_path.glob(".new-*"))
    reject(c, path, q)
    assert len(Store(tmp_path).summaries()) == 1 + (case == "duplicate")


def test_old_questions_are_replanned_without_migrating_the_source_or_copying_private_history(
    service, tmp_path
):
    c, _ = service
    p = _project(c, name="水" * 128)
    p = submit(c, url(p) + "/select", plan_id=PBE0)
    store = Store(tmp_path)
    old = store.load(p["id"])
    old["version"] = "0.90.0"
    old["plans"][0]["title"] = "private-marker"
    old["review_originals"] = {"previous": {"notes": "private-marker"}}
    old["search_history"] = [{"query": "private-marker"}]
    old["results"] = [{"observation": "private-marker"}]
    old.pop("solvent")
    store.save(old)
    before = snapshot(tmp_path / p["id"])
    v, q = _preview(c, old)
    child = _create(c, old, v, q)
    assert child["name"].endswith("补充结构") and len(child["name"]) == 128
    assert child["systems"][0]["name"] == "水" * 128
    assert "private-marker" not in str(v) and "private-marker" not in str(store.load(child["id"]))
    assert snapshot(tmp_path / p["id"]) == before


def test_child_receipt_binds_origin_state_and_coordinates(service, tmp_path):
    c, _ = service
    p = _project(c)
    child = _create(c, p, *_preview(c, p))
    file = tmp_path / child["id"] / "project.json"
    clean = file.read_bytes()
    for change in (
        lambda d: d.pop("model_origin"),
        lambda d: d["model_origin"].update(source="example"),
        lambda d: d["model_origin"].update(source_project_id="a" * 32),
        lambda d: d["model_origin"].update(added="private-marker"),
        lambda d: d["events"][0].pop("model_origin_sha256"),
        lambda d: d["systems"][0].update(charge=-1),
        lambda d: d["structures"][0]["atoms"][0].update(x=0.1),
    ):
        data = json.loads(clean)
        change(data)
        file.write_bytes(encode(data))
        result = c.get(url(child))
        assert result.status_code == 409 and "private-marker" not in result.text
        reject(c, url(child) + "/select", {"plan_id": PBE0})
    file.write_bytes(clean)
    assert c.get(url(child)).json() == child
