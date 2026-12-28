"""Full API tests use only built-in examples. Public bibliography window pinned for repeatability."""

from __future__ import annotations

import hashlib
import io
import json
import os
import time
from zipfile import ZipFile

import pytest


def submit(c, url, **data):
    response = c.post(url, json=data)
    assert response.status_code == 200, response.text[:220]
    return response.json()


def start(service, fmt, pid=None):
    c, state = service
    item = next(ex for ex in state["examples"] if ex["systems"][0]["format"] == fmt)
    p = submit(c, "/api/projects", **{k: v for k, v in item.items() if k != "description"})
    base = "/api/projects/" + p["id"]
    assert len(p["plans"]) >= 2 and c.get(base).json() == p
    if not pid:
        pid = p["plans"][0]["id"]
    return c, base, submit(c, base + "/select", plan_id=pid)


def reset_plan(c, base, target):
    assert c.post(base + "/select", json={"plan_id": target}).status_code == 409
    preview = submit(c, base + "/select/preview", plan_id=target)
    assert preview["requires_confirmation"]
    return submit(c, base + "/select", plan_id=target, preview_id=preview["preview_id"], confirmed=True)


def archive(c, base):
    result = submit(c, base + "/export")
    binary = c.get(result["url"])
    assert binary.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(binary.content)) as z:
        assert z.testzip() is None
        for line in z.read("SHA256SUMS").decode().splitlines():
            value, name = line.split("  ")
            assert hashlib.sha256(z.read(name)).hexdigest() == value
        for item in result["files"]:
            assert c.get(item["url"]).content == z.read("references/" + item["path"])
        return {name: z.read(name) for name in z.namelist()}


def test_select_filters_export_and_reselect(service):
    c, base, p = start(service, "xyz", "binding-wb97xd")
    assert p["figures"] and not p["results"]
    deck = next(f for f in p["files"] if f["kind"] == "gjf")
    assert b"Freq" in c.get(deck["url"]).content
    ref = next(r for r in p["literature"] if r["eligible"]["jcr"] and not r["eligible"]["cas"])
    cas = next(r for r in p["literature"] if r["eligible"]["cas"])
    rid = ref["id"]
    request = {"ids": [rid], "scheme": "cas", "ranks": ["1", "2"]}
    assert c.post(base + "/references", json=request).status_code == 422
    for r, scheme, ranks in [(ref, "jcr", ["Q1", "Q2"]), (cas, "cas", ["1", "2"])]:
        submit(c, base + "/references", scheme=scheme, ranks=ranks, ids=[r["id"]])
        files = archive(c, base)
        assert json.loads(files["manifest.json"])["ranking_filter"]["scheme"] == scheme
        assert json.loads(files["metadata/evidence.json"]) == [r]
        for ext in ("ris", "enw"):
            content = files["references/references." + ext].decode()
            assert r["doi"] in content
        assert f'src="{p["figures"][0]["path"]}"' in files["report.html"].decode()
        page = files["report.html"].decode()
        assert f'href="https://doi.org/{r["doi"]}"' in page
        assert f'href="https://pmc.ncbi.nlm.nih.gov/articles/{r["pmcid"]}/"' in page
        assert page.count('target="_blank" rel="noreferrer noopener"') == 2
        assert "<details>" in page and "<script" not in page
    selection = reset_plan(c, base, "hf-sto3g")
    assert not selection["selected_literature_ids"]
    assert c.get(deck["url"]).status_code == 404 and c.get(p["figures"][0]["url"]).status_code == 200
    assert [f for f in archive(c, base) if f.endswith(".ris")] == ["software/MolWeave.ris"]


def test_accepted_and_rejected_tables(service):
    c, base, p = start(service, "xyz", "binding-wb97xd")
    header = "journal,issn,year,category,rank,source\n"
    bad = header + "Journal,,2026,综合,1,测试\n"
    assert (
        c.post(base + "/rankings", json={"trusted": True, "scheme": "cas", "text": bad}).status_code
        == 422
    )
    # A deliberately lower rank must revoke an earlier selection. No new scientific claims.
    ref = next(r for r in p["literature"] if r["eligible"]["jcr"])
    submit(c, base + "/references", ids=[ref["id"]])
    table = header + f",{ref['issn']},2025,Testing,Q4,local test only\n"
    changed = submit(c, base + "/rankings", scheme="jcr", trusted=True, text=table)
    assert "rankings" not in changed and changed["ranking_counts"]["jcr"] == 1
    assert not changed["selected_literature_ids"]
    assert not next(r for r in changed["literature"] if r["id"] == ref["id"])["eligible"]["jcr"]
    restored = submit(c, base + "/rankings", scheme="jcr", trusted=True, text="")
    assert restored["literature"] == p["literature"]


def test_periodic_path_and_planning(service):
    c, base, p = start(service, "poscar", "cp2k-pbe")
    assert p["structures"][0]["periodic"]
    files = archive(c, base)
    assert any(name.endswith(".inp") and b"&CELL" in data for name, data in files.items())
    assert not any(name.endswith(".gjf") for name in files)
    c, base, p = start(service, "description")
    assert not p["structures"] and not p["results"] and not p["files"]
    assert not any(q["ready"] for q in p["plans"])
    assert c.post(base + "/run", json={"engine": "pyscf", "consent": True}).status_code == 409
    assert "仅供规划" in archive(c, base)["report.html"].decode()


def test_no_automatic_execution_or_path_setting(service):
    c, base, p = start(service, "xyz", "hf-sto3g")
    assert not p["results"]
    assert (
        c.post(
            base + "/run", json={"engine": "pyscf", "consent": True, "plan_id": "outdated"}
        ).status_code
        == 409
    )
    assert (
        c.post(base + "/run", json={"engine": "pyscf", "consent": True, "path": "abc"}).status_code
        == 422
    )
    # Deliberately incomplete test text
    p = submit(c, base + "/import", system_id="s1", text="Error termination of Gaussian 09\n")
    assert p["results"][-1]["status"] == "failed"
    assert all(f["scope"] == "structure" for f in p["figures"])
    assert not reset_plan(c, base, "binding-wb97xd")["results"]


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_PYSCF") != "1", reason="本机 PySCF 需单独授权")
def test_user_confirmed_dft_and_archive(service):
    c, base, p = start(service, "xyz", "pbe0-svp")
    job = submit(c, base + "/run", engine="pyscf", consent=True, plan_id=p["selected_plan_id"])
    deadline = time.monotonic() + 310
    while job["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.1)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    data = archive(c, base)
    snap = json.loads(data["metadata/project.json"])
    result = snap["results"][0]
    assert result["source"] == "pyscf" and result["basis"] == "def2-SVP"
    assert len(result["steps"]) == 5 and result["interaction_cp_kj_mol"] == pytest.approx(
        -19.745, abs=0.03
    )
    assert any(fig["scope"] == "result" for fig in snap["figures"])
    for quantity in ("density", "orbital"):
        assert any(
            f"/fields/s1-{quantity}/" in fig["path"] and "本机 PySCF" in fig["caption"]
            for fig in snap["figures"]
        )
    if os.getenv("MOLWEAVE_TEST_PYMOL") == "1":
        job = submit(c, base + "/run", engine="pymol", consent=True, plan_id=p["selected_plan_id"])
        deadline = time.monotonic() + 130
        while job["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.1)
            job = c.get("/api/jobs/" + job["id"]).json()
        assert job["status"] == "success", job
        files = archive(c, base)
        project = json.loads(files["metadata/project.json"])
        views = [f for f in project["figures"] if "/pymol/" in f["path"]]
        assert len(views) == 6 and len(project["results"]) == 1
        for view in views:
            assert view["geometry_source"] == "input" and view["field_run_id"] == result["run_id"]
            assert view["run_id"] != result["run_id"]
            assert files[view["path"]].startswith(b"\x89PNG")


def test_external_cube_is_data_not_computation(service):
    c, base, p = start(service, "description")
    text = "synthetic test\nfixture\n1 0 0 0\n2 1 0 0\n2 0 1 0\n1 0 0 1\n8 0 0 0 0\n1 2 3 4\n"
    data = {"system_id": "s1", "quantity": "density", "text": text, "slice_index": 1}
    assert c.post(base + "/cube", json={**data, "slice_index": 2}).status_code == 422
    assert c.get(base).json()["files"] == p["files"]
    updated = submit(c, base + "/cube", **data)
    assert not updated["results"] and updated["figures"][-1]["path"].endswith("-cube.png")
    assert any(
        path.endswith(".cube") and body == text.encode() for path, body in archive(c, base).items()
    )


@pytest.mark.parametrize(("tag", "verdict"), [("a", "partial"), ("b", "success")])
def test_real_cp2k_import_preserves_missing_force_evidence(service, tag, verdict):
    from pathlib import Path

    c, base, _p = start(service, "poscar", "cp2k-pbe")
    text = (Path(__file__).parents[1] / "solid" / f"crystal-{tag}-pbe.txt").read_text("utf8")
    updated = submit(c, base + "/import", system_id="s1", engine="cp2k", text=text)
    r = updated["results"][-1]
    assert r["source"] == "import" and r["status"] == verdict
    assert r["energy_eh"] == pytest.approx(-31.491228455435234, abs=1e-10)
    files = archive(c, base)
    assert any(name.endswith("/cp2k.log") and data == text.encode() for name, data in files.items())
    assert any(name.endswith("-forces.csv") for name in files) == (verdict == "success")


def test_incompatible_dispersion_keeps_original_verdict(service):
    from pathlib import Path

    c, base, _ = start(service, "poscar", "cp2k-pbe")
    text = (Path(__file__).parents[1] / "solid" / "crystal-b-pbe-d3.txt").read_text("utf8")
    updated = submit(c, base + "/import", system_id="s1", engine="cp2k", text=text)
    result = updated["results"][-1]
    assert result["parser_status"] == "success" and result["status"] == "partial"
    assert result["association"] == "mismatch" and "D3" in " ".join(updated["warnings"])


def test_rdkit_then_multiframe_analysis(service):
    c, base, p = start(service, "xyz", "binding-wb97xd")
    example = service[1]["trajectory_example"]
    p = submit(c, base + "/trajectory", system_id=example["system_id"], text=example["text"])
    assert len(p["results"]) == 1 and p["results"][0]["source"] == "trajectory"
    assert p["results"][0]["values"][0]["value"] == 4
    files = archive(c, base)
    assert "手工位移" in files["report.html"].decode()
    assert any(
        name.endswith("trajectory.xyz") and raw == example["text"].encode()
        for name, raw in files.items()
    )

    butane = next(e for e in service[1]["examples"] if e["systems"][0]["text"] == "CCCC")
    new = submit(c, "/api/projects", **{k: v for k, v in butane.items() if k != "description"})
    url = "/api/projects/" + new["id"]
    selected = submit(c, url + "/select", plan_id="rdkit-conformers")
    assert not selected["results"]
    req = {"engine": "rdkit", "plan_id": "rdkit-conformers"}
    assert c.post(url + "/run", json={**req, "consent": False}).status_code == 403
    job = submit(c, url + "/run", **req, consent=True)
    deadline = time.monotonic() + 60
    while job["status"] in {"queued", "running"} and time.monotonic() < deadline:
        time.sleep(0.05)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    result = archive(c, url)
    p = json.loads(result["metadata/project.json"])
    assert [r["source"] for r in p["results"]] == ["rdkit"]
    assert any(n.endswith("-conformers.sdf") for n in result)
    assert any(f["scope"] == "result" for f in p["figures"])


def test_reaction_endpoints_and_manual_review(service):
    c, state = service
    item = next(e for e in state["examples"] if e["systems"][0]["role"] == "reactant")
    p = submit(c, "/api/projects", **{k: v for k, v in item.items() if k != "description"})
    p = submit(c, "/api/projects/" + p["id"] + "/select", plan_id="ts-qst2")
    assert any(f["kind"] == "gjf_manual" for f in p["files"])
    assert all("irc-" not in f["path"] for f in p["files"] if f["kind"] == "gjf")
    assert not p["results"]


def test_user_review_is_reversible_without_waiving_scie(service, monkeypatch):
    """Synthetic provider and rankings, never used as scientific content."""
    from molweave.literature import online

    raw = {
        "DOI": "10.0000/test-fixture",
        "title": ["Synthetic record for API tests"],
        "type": "journal-article",
        "volume": "4",
        "page": "1-2",
        "container-title": ["Fixture Journal"],
        "author": [{"family": "Fixture"}],
        "published": {"date-parts": [[2026, 2, 1]]},
    }
    monkeypatch.setattr(online, "_request", lambda params: [raw])
    c, base, p = start(service, "xyz", "binding-wb97xd")
    current = submit(c, base + "/literature", online=True, consent=True)
    ref = next(r for r in current["literature"] if r["doi"] == raw["DOI"])
    assert not ref["verified"]
    ids = {"reference_id": ref["id"], "plan_id": p["selected_plan_id"]}
    data = {
        **ids,
        "doi": ref["doi"],
        "source_url": "https://example.org/fixture",
        "locator": "Test section 2.1",
        "method": "wB97XD",
        "basis": "6-31++G(d,p)",
        "relevance": "Fixture only, validate the review flow",
    }
    assert c.post(base + "/review", json={**data, "confirmed": False}).status_code == 403
    assert (
        c.post(base + "/review", json={**data, "confirmed": True, "plan_id": "other"}).status_code
        == 409
    )
    updated = submit(c, base + "/review", **data, confirmed=True)
    assert "review_originals" not in updated
    assert not next(r for r in updated["literature"] if r["id"] == ref["id"])["verified"]
    assert c.post(base + "/references", json={"ids": [ref["id"]]}).status_code == 422
    table = "journal,issn,year,category,rank,source,index,index_source,jif\nFixture Journal,,2025,Testing,Q2,Fixture edition,SCIE,Test index,\n"
    submit(c, base + "/rankings", scheme="jcr", trusted=True, text=table)
    submit(c, base + "/literature", online=True, consent=True)
    selected = submit(c, base + "/references", ids=[ref["id"]])
    assert selected["selected_literature_ids"] == [ref["id"]]
    files = archive(c, base)
    for name in ["report.html", "references/references.ris", "references/references.enw"]:
        assert "用户核对原文" in files[name].decode()
    assert b"https://example.org/fixture" in files["report.html"]
    assert b'href="https://example.org/' not in files["report.html"]
    restored = submit(c, base + "/unreview", **ids)
    assert restored["selected_literature_ids"] == []
    assert not next(r for r in restored["literature"] if r["id"] == ref["id"])["verified"]


def test_external_links_cannot_come_from_imported_urls():
    from molweave.report import article_links, display_value

    ref = {
        "url": "https://example.com",
        "pmcid": "PMC123",
        "method_verified": True,
        "full_text_url": "https://evil.example.com/articles/PMC123/",
    }
    for doi in (
        "10.1234/../../x",
        "10.4444/%23",
        "10.4444/x#bad",
        '10.4444/xx"onclick="x',
        "10.4444//x",
    ):
        assert not list(article_links(dict(ref, doi=doi)))
    user = dict(
        ref,
        user_review={"confirmed": True},
        full_text_url="https://pmc.ncbi.nlm.nih.gov/articles/PMC123/",
    )
    assert not list(article_links(user))
    assert display_value(2.3e-15) == "2.3e-15"


def test_gaussian_comparison_is_opt_in_and_checks_measurements(service):
    # Synthetic fixture used only to exercise gates and rollback.
    text = """ #p HF/STO-3G freq=raman
 Charge = 0 Multiplicity = 1
 NAtoms= 3 NActive= 3
 Standard orientation:
 ---------------------------------------------------------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 ---------------------------------------------------------------------
 1 8 0 0.000 0.0 0.0
 2 1 0 0.9572 0.000 0.0
 3 1 0 -0.239 0.927 0.0
 ---------------------------------------------------------------------
 SCF Done: E(RHF) = -7.50000D+01 A.U. after 9 cycles
 Frequencies --   123.000  3500.0  3600.0
 IR Inten    --   1.23 2.34 3.45
 Raman Activ --   0.0 12.0 1.10
 Normal termination of Gaussian 09 at Fri Jun 17 19:00:00 2016.
"""
    c, base, p = start(service, "pdb")
    params = {"engine": "gaussian", "system_id": "s1", "comparison": True, "text": text}
    plain = submit(c, base + "/import", system_id="s1", text=text)
    assert plain["results"][-1]["association"] == "mismatch"
    assert len(plain["figures"]) == len(p["figures"])
    for changes in (
        {"text": text.replace("1 8 0", "1 7 0")},
        {"text": text.replace("Charge = 0", "Charge = 1")},
        {"text": text.replace("Multiplicity = 1", "Multiplicity = 3")},
        {"text": text.replace("Charge = 0 Multiplicity = 1", "")},
        {"text": text.replace("Normal termination", "Error termination")},
        {"text": text.replace("3600.0", "")},
        {"text": text.replace(" 3 1 0 -0.239 0.927 0.0", "")},
        {"comparison": 1},
        {"engine": "cp2k"},
    ):
        response = c.post(base + "/import", json={**params, **changes})
        assert response.status_code == 422, str(changes)[:140]
    assert c.get(base).json() == plain
    other = submit(c, base + "/import", **params)
    record = other["results"][-1]
    assert record["comparison"] and record["status"] == "partial"
    assert record["association"] == "comparison" and record["parser_status"] == "success"
    assert record["method"].lower() == "hf" and record["basis"].lower() == "sto-3g"
    view = submit(
        c,
        base + "/research-doc/preview",
        plan_id=other["selected_plan_id"],
        include_results=True,
        include_references=False,
        include_bibliography=False,
        title="",
    )
    summary = str(view["sections"])
    assert view["counts"]["results"] == 2
    assert "外部导入" in summary and "外部对照" in summary and "不计为本机运行" in summary
    assert "SCF Done" not in summary and "本机 Gaussian" not in summary
    mark = "外部对照·非所选方案"
    figures = other["figures"][len(p["figures"]) :]
    assert figures and all(
        f["comparison"] and mark in f["caption"] and mark in f["title"] for f in figures
    )
    assert any("拉曼" in f["title"] for f in figures)
    files = archive(c, base)
    assert all(mark in files[f].decode() for f in ["report.html", "report.md"])
    assert json.loads(files["manifest.json"])["comparison_count"] == 1
    assert any("/comparison/" in name and name.endswith("-view.tcl") for name in files)
    for fmt in ("description", "xyz", "poscar"):
        _, base2, _ = start(service, fmt)
        assert c.post(base2 + "/import", json=params).status_code == 422


@pytest.mark.skipif(not os.getenv("MOLWEAVE_TEST_G09_LOGS"), reason="需自备公开 Gaussian 09 测试数据")
@pytest.mark.parametrize(
    "name",
    [
        "BSL_opt_freq_DFT.out",
        "Dahlgren_TS.log",
        "OPT_td_g09.out",
        "benzene_freq.log",
        "dvb_gopt_unconverged.log",
        "dvb_raman_revA.02.out",
        "dvb_td_revA.02.out",
        "irc_point.log",
        "water_gaussian.inp.log",
    ],
)
def test_public_log_as_independent_reference(service, name):
    from pathlib import Path

    from molweave.compute import parse_gaussian_log

    c, _ = service
    text = (Path(os.environ["MOLWEAVE_TEST_G09_LOGS"]) / name).read_text("latin1")
    log = parse_gaussian_log(text)
    direction = (
        "红外与拉曼光谱"
        if log.get("frequencies")
        else ("紫外可见光谱" if log.get("excited_states") else "几何优化")
    )
    p = submit(
        c,
        "/api/projects",
        name="外部日志回读",
        direction=direction,
        systems=[
            {
                "name": "已知原子顺序",
                "format": "xyz",
                "text": log["xyz"],
                "charge": log["charge"],
                "multiplicity": log["multiplicity"],
            }
        ],
    )
    base = "/api/projects/" + p["id"]
    plan = p["plans"][0]["id"]
    p = submit(c, base + "/select", plan_id=plan)
    params = {"text": text, "engine": "gaussian", "system_id": "s1"}
    plain = submit(c, base + "/import", **params)
    assert len(plain["figures"]) == len(p["figures"])
    if name == "dvb_gopt_unconverged.log":
        assert c.post(base + "/import", json={**params, "comparison": True}).status_code == 422
        assert c.get(base).json() == plain
        return
    compared = submit(c, base + "/import", **params, comparison=True)
    result = compared["results"][-1]
    assert (
        result["comparison"] and result["parser_status"] == "success" and result["status"] == "partial"
    )
    assert all(result[key] == log[key] for key in ("method", "basis", "xyz"))
    figs = compared["figures"][len(p["figures"]) :]
    assert figs and all(f["comparison"] and "外部对照" in f["caption"] for f in figs)
    for key, ext in [
        ("raman_activities", "-raman.png"),
        ("ir_intensities", "-ir.png"),
        ("excited_states", "-excited.png"),
    ]:
        if log.get(key):
            assert any(f["path"].endswith(ext) for f in figs), [f["path"].split("/")[-1] for f in figs]


def glyme_project(service):
    c, state = service
    example = next(item for item in state["examples"] if "二甘醇二甲醚" in item["name"])
    p = submit(c, "/api/projects", **{k: v for k, v in example.items() if k != "description"})
    base = "/api/projects/" + p["id"]
    p = submit(c, base + "/select", plan_id="xtb-gfn2")
    assert p["selected_plan_id"] == "xtb-gfn2" and not p["results"]
    return c, base, p


def test_xtb_inputs_without_worker_or_consent(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    c, base, p = glyme_project(service)
    assert not c.get("/api/bootstrap").json()["capabilities"]["xtb"]["available"]
    assert all(not f["path"].endswith(".gjf") for f in p["files"])
    data = archive(c, base)
    assert data["inputs/xtb/s1-xtb.xyz"].splitlines()[0] == b"24"
    assert b"GFN2-xTB" in data["inputs/xtb/s1-xtb-job.json"]
    job = {"engine": "xtb", "plan_id": "xtb-gfn2", "consent": True}
    for variant, code in [
        ({"consent": False}, 403),
        ({"plan_id": "pbe0-svp"}, 409),
        ({"executable": "test"}, 422),
        ({}, 409),
    ]:
        assert c.post(base + "/run", json={**job, **variant}).status_code == code
    assert not c.get(base).json()["results"]


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需授权使用独立 tblite 环境")
def test_xtb_glyme_lithium_archive(service):
    c, base, p = glyme_project(service)
    job = submit(c, base + "/run", engine="xtb", plan_id=p["selected_plan_id"], consent=True)
    deadline = time.monotonic() + 310
    while job["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.1)
        job = c.get("/api/jobs/" + job["id"]).json()
    assert job["status"] == "success", job
    data = archive(c, base)
    snapshot = json.loads(data["metadata/project.json"])
    (result,) = snapshot["results"]
    assert result["source"] == "xtb" and result["method"] == "GFN2-xTB"
    assert result["energy_eh"] == pytest.approx(-32.12154978, abs=5e-6)
    assert result["atom_count"] == 24 and result["charge"] == 1
    assert sum(result["atomic_charges_e"]) == pytest.approx(1.0, abs=1e-5)
    assert len(result["force_vectors_au"]) == 24
    for force, gradient in zip(result["force_vectors_au"], result["gradient_eh_bohr"], strict=True):
        assert force == pytest.approx([-x for x in gradient])
    assert any(path.endswith(".csv") and path.startswith("results/") for path in data)
    assert any(f["path"].endswith("-forces.png") for f in snapshot["figures"])
    assert "GFN2-xTB" in data["report.html"].decode()
