"""Read-only multi-question planning, comparable to ordinary single-goal projects."""

import io
import json
from hashlib import sha256
from html.parser import HTMLParser
from zipfile import ZipFile

import pytest

from molweave import __version__, chemistry, lithium, questions, workflow
from molweave.consent import Previews
from molweave.storage import Store, encode
from tests.core.test_workbench import start, submit

API = "/api/projects"
WATER = ["氢键相互作用能", "振动光谱与红外频率", "电荷分布"]
Q = "/questions/"


def example(state, name):
    x = next(e for e in state["examples"] if e["name"] == name)
    return {k: v for k, v in x.items() if k != "description"}


def preview(c, base, texts=WATER):
    view = submit(c, base + Q + "preview", questions=texts)
    assert view["expires_in"] == 600
    assert [row["direction"] for row in view["rows"]] == [s.strip() for s in texts]
    return view, {"questions": texts, "preview_id": view["preview_id"]}


def download(c, base, query):
    response = c.post(base + Q + "download", json=query)
    assert response.status_code == 200, response.text[:200]
    assert response.headers["content-type"] == "application/zip"
    assert (
        response.headers["content-disposition"] == 'attachment; filename="MolWeave-research-plan.zip"'
    )
    assert response.headers["cache-control"] == "no-store"
    return response.content


def snapshot(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize(
    "name,texts,number,target",
    [
        ("水二聚体", WATER, 1, "pbe0-svp"),
        ("水二聚体", WATER, 2, "vibration-b3lyp"),
        ("水二聚体", WATER, 3, None),
        ("丙酮", ["溶剂效应与溶剂化自由能", "红外光谱"], 1, "solvation-iefpcm"),
        ("丁烷", ["构象热力学与布居", "红外光谱"], 1, "rdkit-conformers"),
        ("晶体硅", ["晶体能量和力", "晶体硅的周期材料电子性质"], 2, "cp2k-pbe-d3"),
        (
            "二甘醇二甲醚与锂离子",
            ["Li⁺ 与配体的冻结相互作用能 CP BSSE", "离子配位团簇能量"],
            1,
            lithium.CP,
        ),
        ("二甘醇二甲醚与锂离子", ["气相 Li⁺ 络合物总能单点复算", "离子配位团簇能量"], 2, lithium.PLAN),
        ("聚乙烯薄膜", ["表面吸附", "聚合物构象采样"], 1, "ensemble-ff"),
    ],
)
def test_new_project_matches_single_direction(
    service, tmp_path, name, texts, number, target, monkeypatch
):
    c, state = service
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    data = example(state, name)
    p = submit(c, API, **data)
    base = API + "/" + p["id"]
    initial = snapshot(tmp_path / p["id"])
    view, query = preview(c, base, texts)
    submitted = dict(query, question_id=f"q{number}", plan_id=target, confirmed=True)
    child = submit(c, base + Q + "create", **submitted)
    assert c.post(base + Q + "create", json=submitted).status_code == 409
    assert c.post(base + Q + "download", json=query).status_code == 409
    assert len(Store(tmp_path).summaries()) == 2
    direct = submit(c, API, **dict(data, direction=texts[number - 1]))
    assert child["id"] not in (p["id"], direct["id"])
    assert child["plans"] == direct["plans"] == view["rows"][number - 1]["plans"]
    if target:
        direct = submit(c, API + "/" + direct["id"] + "/select", plan_id=target)
    for k in (
        "systems",
        "solvent",
        "name",
        "direction",
        "structures",
        "selected_plan_id",
        "literature",
        "warnings",
    ):
        assert child[k] == direct[k], k
    for k in ("events", "files", "figures"):
        assert len(child[k]) == len(direct[k])
    assert [(f["path"], f["sha256"]) for f in child["files"]] == [
        (f["path"], f["sha256"]) for f in direct["files"]
    ]
    assert child["selected_plan_id"] == target and not child["results"]
    assert c.get(API + "/" + child["id"]).json() == child
    assert c.get(base).json() == p and snapshot(tmp_path / p["id"]) == initial
    if target == lithium.CP:
        assert child["plans"][0]["id"] == target
        assert (
            submit(c, API + "/" + child["id"] + "/pyscf/li-cp/preview", plan_id=target)["scf_count"]
            == 5
        )
    if name == "晶体硅":
        assert view["systems"][0]["periodic"] and view["rows"][0]["related"] == ["q2"]
        assert any(f["path"].startswith("inputs/cp2k/") for f in child["files"])
    if name == "聚乙烯薄膜":
        assert view["systems"][0]["atom_count"] == 0
        assert not any(f["scope"] == "plan" for f in child["files"])


def test_read_only_source_with_saved_choices_and_history(service, tmp_path):
    c, base, project = start(service, "xyz", "binding-wb97xd")
    record = next(r for r in project["literature"] if r["eligible"]["jcr"])
    submit(c, base + "/references", scheme="jcr", ranks=["Q1", "Q2"], ids=[record["id"]])
    store = Store(tmp_path)
    source = store.load(project["id"])
    source.update(
        search_history=[{"private": "SYNTHETIC_HIDDEN_HISTORY"}],
        review_originals={"synthetic": {"private": "SYNTHETIC_HIDDEN_NOTE"}},
        results=[{"engine": "synthetic", "observations": ["SYNTHETIC_HIDDEN_RESULT"]}],
    )
    store.save(source)
    before = snapshot(tmp_path)
    view, query = preview(c, base)
    assert snapshot(tmp_path) == before
    assert "SYNTHETIC_HIDDEN" not in str(view)
    binary = download(c, base, query)
    assert binary == download(c, base, query)
    assert snapshot(tmp_path) == before
    child = submit(c, base + Q + "create", **query, question_id="q2", confirmed=True)
    assert [e["action"] for e in child["events"]] == ["create"]
    for k in (
        "selected_literature_ids",
        "selected_bibliography_ids",
        "literature",
        "results",
        "curated",
        "search_history",
    ):
        assert not child[k]
    assert child["ranking_counts"] == {"jcr": 0, "cas": 0}
    assert "SYNTHETIC_HIDDEN" not in str(store.load(child["id"]))
    assert store.load(project["id"]) == source


class PassivePage(HTMLParser):
    def handle_starttag(self, tag, attrs):
        assert tag in {
            "html",
            "head",
            "meta",
            "style",
            "title",
            "body",
            "header",
            "h1",
            "h2",
            "h3",
            "p",
            "aside",
            "section",
            "article",
            "b",
            "strong",
            "small",
            "ul",
            "ol",
            "li",
            "footer",
            "br",
        }
        assert tag in {"html", "meta"} or not attrs


def test_brief_scope_public_terms_and_escaped_text(service):
    c, state = service
    data = example(state, "水二聚体")
    system = data["systems"][0]
    system["name"] = "SYNTH_HIDDEN_SYSTEM"
    lines = system["text"].splitlines()
    lines[1] = "SYNTH_HIDDEN_XYZ_COMMENT"
    system["text"] = "\n".join(lines)
    data.update(name="SYNTH_HIDDEN_NAME", direction="SYNTH_HIDDEN_PARENT 氢键")
    source = submit(c, API, **data)
    base = API + "/" + source["id"]
    texts = [
        "  氢键相互作用能  ",
        "反平衡校正与氢键相互作用能",
        "光谱 <script>示例</script> & 标记",
        "电荷分布",
    ]
    view, query = preview(c, base, texts)
    assert [r["related"] for r in view["rows"][:2]] == [["q2"], ["q1"]]
    assert {"hydrogen bond", "氢键"} <= set(view["rows"][0]["public_terms"])
    assert all(1 <= len(row["public_terms"]) <= 12 for row in view["rows"])
    assert view["systems"] == [
        {
            "id": "s1",
            "format": "xyz",
            "charge": 0,
            "multiplicity": 1,
            "role": "complex",
            "periodic": False,
            "atom_count": 6,
            "fragment_count": 2,
        }
    ]
    assert "SYNTH_HIDDEN" not in str(view)
    with ZipFile(io.BytesIO(download(c, base, query))) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {
            "index.html",
            "plan.json",
            "SHA256SUMS",
            "NOTICE",
            "LICENSE",
            "software/CITATION.cff",
            "software/MolWeave.enw",
            "software/MolWeave.bib",
            "software/ATTRIBUTION.txt",
            "software/MolWeave.ris",
        }
        checks = {
            name: h
            for h, name in (line.split("  ") for line in z.read("SHA256SUMS").decode().splitlines())
        }
        assert checks == {
            name: sha256(z.read(name)).hexdigest() for name in z.namelist() if name != "SHA256SUMS"
        }
        for name in z.namelist():
            body = z.read(name).decode()
            for forbidden in ("SYNTH_HIDDEN", lines[2], source["id"], view["preview_id"], "<script>"):
                assert forbidden not in body
        page = z.read("index.html").decode()
        PassivePage().feed(page)
        assert "@media print" in page and "default-src 'none'" in page and "url(" not in page
        assert "&lt;script&gt;" in page and "MolWeave contributors" in page
        assert "与 Q2 同一首选" in page.split("<section>")[0]
        report = json.loads(z.read("plan.json"))
    assert report["version"] == __version__ and report["kind"] == "MolWeave-research-plan"
    assert report["systems"] == view["systems"]
    assert [r["direction"] for r in report["rows"]] == [q.strip() for q in texts]
    for row, expected in zip(report["rows"], view["rows"], strict=True):
        assert row["next_step"] in page and row["plans"] == expected["plans"]


def test_partial_data_and_repeated_route_explain_what_is_missing(service):
    c, _ = service
    p = submit(c, API, name="小分子", direction="光谱")
    view, query = preview(c, API + "/" + p["id"], ["振动光谱", "拉曼光谱"])
    assert view["systems"][0]["charge"] is None
    assert view["rows"][0]["related"] == ["q2"]
    assert any("相同" in w for w in view["warnings"])
    for row in view["rows"]:
        assert row["notes"] and row["next_step"] and all(not plan["ready"] for plan in row["plans"])
        assert all(plan["blockers"] for plan in row["plans"])
    with ZipFile(io.BytesIO(download(c, API + "/" + p["id"], query))) as z:
        text = z.read("index.html").decode()
        assert "待确认" in text and "暂不可准备" in text and "缺项" in text


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [WATER[0]],
        WATER * 2,
        ["   ", WATER[0]],
        ["A B", " AB"],
        ["a" * 1201, WATER[0]],
        [1, WATER[0]],
        [None, WATER[1]],
        {"q1": WATER[0], "q2": WATER[1]},
        [True, WATER[1]],
        ["配位\u202e反应", WATER[1]],
        ["第一问\n第二问", WATER[0]],
        ["A\u0000", WATER[0]],
        ["Li 1.0 2.0 -0.003", WATER[2]],
        ["file:///example.xyz", WATER[2]],
        ["https://example.invalid/test", WATER[2]],
        ["~/example.xyz", WATER[2]],
        ["原子 /tmp/demo.xyz", WATER[2]],
        ["模型：folder/preview.xyz", WATER[2]],
        ["C:\\synthetic\\molecule", WATER[2]],
        ["user@example.invalid", WATER[2]],
        ["api_key: SYNTHETIC_ONLY", WATER[2]],
        ["生物操作", WATER[0]],
    ],
)
def test_questions_reject_invalid_group_without_reflecting_input(service, bad):
    c, _ = service
    p = submit(c, API, name="普通小分子", direction="振动")
    result = c.post(API + "/" + p["id"] + Q + "preview", json={"questions": bad})
    assert result.status_code == 422 and result.json()["error"]
    assert "SYNTHETIC_ONLY" not in result.text


def test_local_only_strict_payload(service, tmp_path):
    c, _ = service
    p = submit(c, API, name="H2O", direction="振动")
    base = API + "/" + p["id"] + Q
    initial = snapshot(tmp_path)
    for endpoint in questions.ACTIONS:
        path = API + "/" + p["id"] + endpoint
        for headers in ({"authorization": "test"}, {"x-api-key": "test"}):
            assert c.post(path, json={"questions": WATER}, headers=headers).status_code == 422
        assert c.post(path + "?source=synthetic", json={"questions": WATER}).status_code == 422
        assert c.post(path, json={"questions": WATER}, headers={"origin": "null"}).status_code == 403
        assert (
            c.post(path, json={"questions": WATER}, headers={"X-MolWeave-Token": "test"}).status_code
            == 403
        )
        response = c.post(path, json={"questions": WATER, "UNEXPECTED_SYNTHETIC": "test"})
        assert response.status_code == 422 and "UNEXPECTED_SYNTHETIC" not in response.text
    for data in (
        b'{"questions":null,"questions":["A","B"]}',
        b'{"questions":["a","\\ud800"]}',
        b"\xff",
        b"[" * 4000 + b"]" * 4000,
        b'{"questions":[1e1000, true]}',
    ):
        r = c.post(base + "preview", content=data, headers={"content-type": "application/json"})
        assert r.status_code == 422
    response = c.post(base + "preview", json={"questions": ["*" * questions.MAX_BYTES, "B"]})
    assert response.status_code == 413
    assert snapshot(tmp_path) == initial


def test_method_punctuation_and_chinese_name_survive_unchanged(service):
    c, _ = service
    p = submit(c, API, name="小分子", direction="光谱")
    texts = ["1,2-二甲氧基乙烷的构象", "PBE0 /def2-SVP 单点能", "C–H 的伸缩振动", "CO⁺ / Co 电子态"]
    preview(c, API + "/" + p["id"], texts)


@pytest.mark.parametrize(
    "problem", ["project", "edited", "name", "version", "expiry", "wrong-plan", "no-question", "choice"]
)
def test_wrong_or_expired_ticket_cannot_create(service, tmp_path, monkeypatch, problem):
    c, _ = service
    original = submit(c, API, name="水", direction="振动")
    other = submit(c, API, name="水", direction="振动")
    base = API + "/" + original["id"]
    if problem == "expiry":
        monkeypatch.setattr(Previews, "TTL", -1)
    view = submit(c, base + Q + "preview", questions=WATER)
    query = {"questions": WATER, "preview_id": view["preview_id"]}
    body = {"question_id": "q1", "confirmed": True}
    if problem == "project":
        base = API + "/" + other["id"]
    elif problem == "edited":
        query["questions"] = list(reversed(WATER))
    elif problem in ("name", "version"):
        # Challenge the input binding even without a revision change.
        record = tmp_path / original["id"] / "project.json"
        saved = json.loads(record.read_bytes())
        if problem == "name":
            saved["systems"][0]["name"] = "氢氧化合物"
        else:
            saved["version"] = "0.27.0"
        record.write_bytes(encode(saved))
    elif problem == "wrong-plan":
        body["plan_id"] = view["rows"][1]["plans"][0]["id"]
    elif problem == "no-question":
        body["question_id"] = "q4"
    elif problem == "choice":
        submit(c, base + "/select", plan_id=original["plans"][0]["id"])
    initial = snapshot(tmp_path)
    if problem not in {"wrong-plan", "no-question"}:
        assert c.post(base + Q + "download", json=query).status_code == 409
    assert c.post(base + Q + "create", json={**query, **body}).status_code == 409
    assert snapshot(tmp_path) == initial


def test_confirmation_and_rollback_on_failed_plan_writer(service, monkeypatch, tmp_path):
    c, base, source = start(service, "xyz")
    _, query = preview(c, base)
    body = dict(query, question_id="q2", plan_id="vibration-b3lyp")
    assert c.post(base + Q + "create", json=body).status_code == 403
    assert c.post(base + Q + "create", json={**body, "confirmed": 1}).status_code == 422
    view, query = preview(c, base)
    assert view["rows"][1]["plans"][0]["ready"]
    initial = snapshot(tmp_path)

    def broken(*args):
        raise ValueError("合成写入失败")

    monkeypatch.setattr(chemistry, "write_gaussian_inputs", broken)
    confirmed = dict(body, **query, confirmed=True)
    response = c.post(base + Q + "create", json=confirmed)
    assert response.status_code == 422 and "合成写入失败" in response.text
    assert c.post(base + Q + "create", json=confirmed).status_code == 409
    assert snapshot(tmp_path) == initial and not list(tmp_path.glob(".new-*"))
    assert c.get(base).json() == source


def test_child_plan_reset_removes_previous_files_only_in_child(service, tmp_path):
    c, base, source = start(service, "xyz")
    view, query = preview(c, base)
    target, other = view["rows"][1]["plans"][:2]
    child = submit(
        c, base + Q + "create", **query, question_id="q2", plan_id=target["id"], confirmed=True
    )
    origin = snapshot(tmp_path / source["id"])
    store = Store(tmp_path)
    old = [store.file(child, f) for f in child["files"] if f["scope"] == "plan"]
    structures = [store.file(child, f) for f in child["files"] if f["scope"] == "structure"]
    assert old and structures
    child_path = API + "/" + child["id"]
    change = submit(c, child_path + "/select/preview", plan_id=other["id"])
    assert not change["requires_confirmation"] and change["counts"]["results"] == 0
    switched = submit(c, child_path + "/select", plan_id=other["id"])
    assert switched["selected_plan_id"] == other["id"]
    assert not any(f.exists() for f in old) and all(f.is_file() for f in structures)
    assert snapshot(tmp_path / source["id"]) == origin


def test_legacy_project_reranks_only_child(service, tmp_path):
    c, base, source = start(service, "xyz")
    store = Store(tmp_path)
    old = store.load(source["id"])
    old["version"] = "0.1.0"
    old.pop("solvent")
    old["plans"] = [{**old["plans"][0], "title": "旧项目专属说明"}]
    old["plans"][0].pop("recipe_version")
    store.save(old)
    saved = snapshot(tmp_path / source["id"])
    view, query = preview(c, base)
    assert old["plans"][0]["title"] not in str(view)
    child = submit(c, base + Q + "create", **query, question_id="q1", confirmed=True)
    assert child["version"] == __version__ and all(p.get("recipe_version") for p in child["plans"])
    assert child["solvent"] == "" and child["selected_plan_id"] is None
    assert snapshot(tmp_path / source["id"]) == saved


def test_binding_includes_newly_prepared_geometry(service, monkeypatch):
    c, base, _ = start(service, "xyz")
    _, query = preview(c, base)
    original = workflow.prepare

    def vary(data):
        project = original(data)
        project["structures"][0]["atoms"][0]["x"] += 1e-5
        return project

    monkeypatch.setattr(workflow, "prepare", vary)
    assert c.post(base + Q + "download", json=query).status_code == 409
    assert (
        c.post(base + Q + "create", json=dict(query, question_id="q1", confirmed=True)).status_code
        == 409
    )


def test_source_change_while_staging_forces_a_new_preview(service, tmp_path, monkeypatch):
    c, base, source = start(service, "xyz")
    _, query = preview(c, base)
    store = Store(tmp_path)
    select = workflow.select

    def concurrent_edit(*args, **kwargs):
        result = select(*args, **kwargs)
        assert [p["id"] for p in store.summaries()] == [source["id"]]
        p = store.load(source["id"])
        p["direction"] = "几何优化"
        store.save(p)
        return result

    monkeypatch.setattr(workflow, "select", concurrent_edit)
    body = dict(query, confirmed=True, question_id="q1", plan_id="hf-sto3g")
    assert c.post(base + Q + "create", json=body).status_code == 409
    assert [p["id"] for p in store.summaries()] == [source["id"]]
    assert not list(tmp_path.glob(".new-*"))
    assert c.get(base).json()["direction"] == "几何优化"
