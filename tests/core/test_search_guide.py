"""Only a named set of public terms may follow an explicit plan into the editor."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from html import escape
from threading import Barrier
from zipfile import ZipFile

import pytest

from molweave import chemistry
from molweave.literature import online, plan_terms
from molweave.storage import Store
from tests.core.test_partial_dates import item
from tests.core.test_questions import API, WATER, Q, download, example, preview, snapshot
from tests.core.test_workbench import archive, start, submit

LOOKUP = "/literature"
GUIDE = LOOKUP + "/guide"
SEARCH = LOOKUP + "/preview"


def _guide(row, key):
    return next(s for s in row["search_guides"] if s["plan_id"] == key)


def _focus(guide, key):
    return next(s["terms"] for s in guide["focuses"] if s["id"] == key)


def _body(ticket, row, guide, focus="goal"):
    return {
        **ticket,
        "confirmed": True,
        "question_id": row["id"],
        "plan_id": guide["plan_id"],
        "search_choice": {"guide_id": guide["guide_id"], "focus_id": focus},
    }


def _revision(p):
    return {"plan_id": p["selected_plan_id"], "updated_at": p["updated_at"]}


def test_question_and_alternative_have_distinct_readable_reasons(service):
    c, base, _ = start(service, "xyz")
    view, ticket = preview(c, base, [*WATER, "Counterpoise and hydrogen bond interaction energy"])
    first, second, third, fourth = view["rows"]
    cp = _guide(first, "pbe0-svp")
    assert _focus(cp, "method") == ["PBE0", "def2-SVP"]
    assert _focus(cp, "correction") == ["PBE0", "counterpoise correction", "BSSE"]
    assert _focus(cp, "goal") == ["PBE0", "interaction energy"]
    assert _focus(cp, "zh") == ["水二聚体", "相互作用能"]
    assert _focus(_guide(fourth, "pbe0-svp"), "zh") == ["水二聚体", "反平衡校正"]
    assert _focus(_guide(third, "pbe0-svp"), "goal") == ["PBE0", "charge distribution"]
    assert _focus(_guide(second, "vibration-b3lyp"), "goal") == ["B3LYP", "infrared spectroscopy"]
    assert _focus(_guide(second, "vibration-wb97xd"), "method") == ["ωB97X-D", "6-311++G(d,p)"]
    assert "PBE0" not in first["public_terms"]
    assert "def2-SVP" not in str(second["search_guides"])
    assert "6-31++G" not in str(cp) and "STO-3G" not in str(cp)
    assert len({g["guide_id"] for r in view["rows"] for g in r["search_guides"]}) == sum(
        len(r["plans"]) for r in view["rows"]
    )
    with ZipFile(io.BytesIO(download(c, base, ticket))) as z:
        report = json.loads(z.read("plan.json"))
        html = z.read("index.html").decode()
    assert "尚未查询" in html and ticket["preview_id"] not in str(report)
    articles = iter(html.split("<article>")[1:])
    for row, saved in zip(view["rows"], report["rows"], strict=True):
        assert saved["search_guides"] == row["search_guides"]
        for p, g in zip(row["plans"], row["search_guides"], strict=True):
            assert p["id"] == g["plan_id"]
            article = next(articles).split("</article>")[0]
            assert p["id"] in article
            assert 1 <= len(g["focuses"]) <= 5
            displayed = {t for group in g["groups"] for t in group["terms"]}
            for group in [*g["groups"], *g["focuses"]]:
                assert escape(group["reason"]) in article
                assert escape(" · ".join(group["terms"])) in article
                assert set(group["terms"]) <= displayed


@pytest.mark.parametrize(
    ("name", "texts", "plan", "focus", "expected"),
    [
        (
            "二甘醇二甲醚与锂离子",
            ["离子配位团簇能量", "Li⁺ 与配体的冻结相互作用能 CP BSSE"],
            "xtb-gfn2",
            "zh",
            ["锂离子", "聚醚", "配位化学"],
        ),
        (
            "二甘醇二甲醚与锂离子",
            ["Li⁺ 与配体的冻结相互作用能 CP BSSE", "离子配位团簇能量"],
            "li-cp-pbe0-svp",
            "correction",
            ["PBE0", "counterpoise correction", "BSSE"],
        ),
        (
            "晶体硅",
            ["晶体能量和力", "晶体硅的周期材料电子性质"],
            "cp2k-pbe",
            "method",
            ["CP2K", "PBE", "DZVP-MOLOPT-SR-GTH", "GTH-PBE"],
        ),
        ("晶体硅", ["晶体能量和力", "晶体硅的周期材料电子性质"], "cp2k-pbe-d3", "zh", ["硅", "原子力"]),
        (
            "丁烷",
            ["构象热力学与布居", "红外光谱"],
            "rdkit-conformers",
            "method",
            ["ETKDGv3", "MMFF94s"],
        ),
        (
            "水二聚体",
            ["Raman spectrum", "Infrared spectroscopy"],
            "vibration-b3lyp",
            "goal",
            ["B3LYP", "Raman spectroscopy"],
        ),
    ],
)
def test_guide_is_same_for_new_project_and_child(service, tmp_path, name, texts, plan, focus, expected):
    c, state = service
    data = example(state, name)
    p = submit(c, API, **data)
    base = API + "/" + p["id"]
    before = snapshot(tmp_path / p["id"])
    view, ticket = preview(c, base, texts)
    row = view["rows"][0]
    g = _guide(row, plan)
    assert _focus(g, focus) == expected
    if plan in ("xtb-gfn2", "rdkit-conformers"):
        assert all(s["kind"] != "basis" for s in g["groups"])
        assert "def2" not in str(g) and "PBE0" not in str(g)
    child = submit(c, base + Q + "create", **_body(ticket, row, g, focus))
    draft = child.pop("search_draft")
    assert draft == {
        "project_id": child["id"],
        **_revision(child),
        "question_id": "q1",
        "terms": expected,
        "guide_id": g["guide_id"],
        "focus_id": focus,
    }
    direct = submit(c, API, **dict(data, direction=texts[0]))
    chosen = submit(c, API + "/" + direct["id"] + "/select", plan_id=plan)
    for project in (chosen, child):
        dest = API + "/" + project["id"]
        untouched = snapshot(tmp_path / project["id"])
        assert not project["search_history"] and c.get(dest).json() == project
        link = submit(c, dest + GUIDE, **_revision(project))
        assert link == {"project_id": project["id"], **_revision(project), "guide": g}
        assert snapshot(tmp_path / project["id"]) == untouched
        assert "search_draft" not in str(Store(tmp_path).load(project["id"]))
    assert snapshot(tmp_path / p["id"]) == before


def test_periodic_questions_keep_the_same_setup_but_distinguish_the_observable(service):
    c, state = service
    p = submit(c, API, **example(state, "晶体硅"))
    view, _ = preview(c, API + "/" + p["id"], ["晶格振动和声子", "周期晶体的能带结构", "k 点收敛"])
    for row, goal in zip(view["rows"], ("phonons", "band structure", "k-point sampling"), strict=True):
        g = _guide(row, "cp2k-pbe")
        assert _focus(g, "goal") == ["CP2K", "PBE", goal]
        assert _focus(g, "sampling") == ["CP2K", "Monkhorst-Pack", "k-point sampling"]
        assert any("另行计算" in note for note in g["notes"])
        assert not any(term in str(g) for term in ("PBE-D3", "Quantum ESPRESSO", "def2-SVP"))
        assert _focus(_guide(row, "cp2k-pbe-d3"), "goal") == ["CP2K", "PBE-D3", goal]


def test_no_untrusted_text_or_search_until_manual_confirmation_and_export(
    service, tmp_path, monkeypatch
):
    calls = []
    paper = dict(item([2025, 2, 1]), title=["Synthetic water dimer calculation"])

    def fake(params):
        calls.append(params)
        return [paper]

    monkeypatch.setattr(online, "_request", fake)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    c, state = service
    data = example(state, "水二聚体")
    data.update(name="PRIVATE_PROJECT", direction="PRIVATE_ORIGINAL 结合能")
    s = data["systems"][0]
    s["name"] = "PRIVATE_SYSTEM"
    lines = s["text"].splitlines()
    lines[1] = "PRIVATE_XYZ"
    s["text"] = "\n".join(lines)
    p = submit(c, API, **data)
    base = API + "/" + p["id"]
    view, ticket = preview(c, base, ["PRIVATE_QUESTION 氢键相互作用能", "PRIVATE_OTHER 振动频率"])
    row = view["rows"][0]
    g = _guide(row, "pbe0-svp")
    child = submit(c, base + Q + "create", **_body(ticket, row, g, "method"))
    dest = API + "/" + child["id"]
    draft = child["search_draft"]
    assert draft["terms"] == ["PBE0", "def2-SVP"]
    advice = submit(c, dest + GUIDE, **_revision(child))
    assert "PRIVATE" not in str([g, draft, advice]) and not calls
    form = {
        "plan_id": "pbe0-svp",
        "terms": [*draft["terms"], "water dimer"],
        "date_from": "2025-01-01",
        "date_to": "2025-12-31",
        "page": 2,
        "limit": 3,
        "sources": ["crossref"],
        "journal_issn": "0253-2786",
    }
    stamp = {"updated_at": child["updated_at"]}
    v1 = submit(c, dest + SEARCH, **form, **stamp)
    v2 = submit(c, dest + SEARCH, **form, **stamp)
    assert "PRIVATE" not in str(v2["queries"]) and v2["terms"] == form["terms"]
    assert "按检索框" in v2["rationale"] and "生成建议" not in v2["rationale"]
    command = dict(form, online=True, consent=True, preview_id=v2["preview_id"])
    assert c.post(dest + LOOKUP, json=dict(command, preview_id=v1["preview_id"])).status_code == 409
    assert c.post(dest + LOOKUP, json=dict(command, consent=False)).status_code == 403
    assert not calls
    looked = submit(c, dest + LOOKUP, **command)
    assert len(calls) == 1
    assert c.post(dest + LOOKUP, json=command).status_code == 409
    assert c.post(dest + SEARCH, json={**form, **stamp}).status_code == 409
    assert c.post(dest + GUIDE, json=_revision(child)).status_code == 409
    assert len(calls) == 1 and not c.get(base).json()["search_history"]
    entry = looked["search_history"][0]
    assert entry["terms"] == form["terms"] and entry["journal_issn"] == "0253-2786"
    assert all(t in str(calls) for t in form["terms"])
    for raw in (
        "PRIVATE_",
        lines[2],
        "counterpoise",
        g["guide_id"],
        child["id"],
        child["updated_at"],
        "search_choice",
        "focus_id",
    ):
        assert raw not in str(calls)
    hit = next(r for r in looked["literature"] if r.get("doi") == paper["DOI"])
    assert not hit["verified"] and not any(hit["eligible"].values())
    assert c.post(dest + "/references", json={"ids": [hit["id"]]}).status_code == 422
    submit(c, dest + "/bibliography", plan_id="pbe0-svp", ids=[hit["id"]])
    files = archive(c, dest)
    assert json.loads(files["metadata/searches.json"]) == [entry] and "guide_id" not in str(entry)
    assert not any(f.startswith("references/references.") for f in files)
    for ext in ("ris", "enw", "csl.json"):
        assert paper["DOI"] in files[f"bibliography/bibliography.{ext}"].decode()
    assert "search_draft" not in str(Store(tmp_path).load(child["id"]))


def test_binding_does_not_accept_cross_row_other_project_or_unlisted_focus(service, tmp_path):
    c, base, _ = start(service, "xyz")
    _, other, _ = start(service, "xyz")
    before = snapshot(tmp_path)
    for error in (
        "row",
        "question",
        "choice",
        "plan",
        "missing",
        "project",
        "guide",
        "online",
        "terms",
    ):
        view, ticket = preview(c, base)
        row = view["rows"][0]
        g = _guide(row, "pbe0-svp")
        data = _body(ticket, row, g)
        url = base
        if error == "row":
            # Same PBE0 identifier is present for two questions, with distinct analyses.
            assert _guide(view["rows"][2], "pbe0-svp")
            data.update(question_id="q3")
        elif error == "question":
            data["questions"] = [*WATER[:2], "Raman spectrum"]
        elif error == "choice":
            data["search_choice"]["focus_id"] = "invented"
        elif error == "plan":
            data.update(plan_id="hf-sto3g")
        elif error == "missing":
            del data["plan_id"]
        elif error == "project":
            url = other
        elif error == "guide":
            data["search_choice"]["guide_id"] = "f" * 64
        elif error == "online":
            data.update(online=True)
        elif error == "terms":
            data["search_choice"]["terms"] = ["PRIVATE_REPLACEMENT"]
        result = c.post(url + Q + "create", json=data)
        assert result.status_code == (422 if error in ("terms", "online") else 409)
        assert "PRIVATE_REPLACEMENT" not in result.text
        if result.status_code == 409:
            replay = _body(ticket, row, g)
            assert c.post(base + Q + "create", json=replay).status_code == 409
    assert before == snapshot(tmp_path)


def test_concurrent_double_submit_creates_one_local_draft(service, tmp_path):
    c, base, p = start(service, "xyz")
    view, ticket = preview(c, base)
    row = view["rows"][1]
    data = _body(ticket, row, _guide(row, "vibration-b3lyp"))
    gate = Barrier(2)

    def create(_):
        gate.wait(timeout=5)
        return c.post(base + Q + "create", json=data)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    child = next(r.json() for r in results if r.status_code == 200)
    assert child["search_draft"]["terms"] == ["B3LYP", "infrared spectroscopy"]
    assert c.post(base + Q + "create", json=data).status_code == 409
    assert {s.parent.name for s in tmp_path.glob("*/project.json")} == {p["id"], child["id"]}


def test_unsupported_questions_and_method_text_cannot_produce_freeform_words(service):
    c, _ = service
    source = submit(c, API, name="物质", direction="目标尚不清楚")
    base = API + "/" + source["id"]
    view, ticket = preview(c, base, ["目标尚不清楚", "红外光谱"])
    row = view["rows"][0]
    g = row["search_guides"][0]
    assert g["groups"] == g["focuses"] == [] and g["notes"]
    assert c.post(base + Q + "create", json=_body(ticket, row, g)).status_code == 409
    blocked = view["rows"][1]["search_guides"][0]
    assert blocked["focuses"] and any("仅供规划" in s for s in blocked["notes"])
    unknown = dict(
        row["plans"][0],
        id="teaching",
        basis="LOCAL_BASIS",
        method="LOCAL_LABEL",
        keywords=["LOCAL_KEYWORD"],
    )
    suggestions = plan_terms.guide(dict(source, direction="LOCAL_DIRECTION"), unknown)
    assert "LOCAL_" not in str(suggestions) and not suggestions["focuses"]


def test_legacy_readonly_guide_rejects_stale_or_nonstandard_saved_recipe(service, tmp_path):
    c, base, project = start(service, "xyz", "pbe0-svp")
    store = Store(tmp_path)
    old = store.load(project["id"])
    old["version"] = "0.49.0"
    old["plans"] = [dict(reversed(list(p.items()))) for p in old["plans"]]
    store.save(old)
    req = _revision(old)
    before = snapshot(tmp_path)
    g = submit(c, base + GUIDE, **req)
    assert _focus(g["guide"], "method") == ["PBE0", "def2-SVP"]
    for fields, status in [
        ({"plan_id": "hf-sto3g"}, 409),
        ({"updated_at": "older"}, 409),
        ({"terms": ["unreviewed"]}, 422),
        ({"online": True}, 422),
        ({"updated_at": None}, 422),
        ({"plan_id": 1}, 422),
    ]:
        assert c.post(base + GUIDE, json={**req, **fields}).status_code == status
    assert snapshot(tmp_path) == before
    for changed in ("method", "keywords", "scope"):
        bad = deepcopy(old)
        chosen = next(p for p in bad["plans"] if p["id"] == req["plan_id"])
        if changed == "scope":
            bad["systems"][0]["role"] = "macromolecule"
        elif changed == "method":
            chosen["method"] = "NOT_PUBLIC"
        else:
            chosen["keywords"].append("NOT_PUBLIC")
        store.save(bad)
        r = c.post(base + GUIDE, json=_revision(bad))
        assert r.status_code == 409 and "NOT_PUBLIC" not in r.text


def test_all_plan_guides_are_valid_editor_choices_for_each_default_example(service):
    c, state = service
    for sample in state["examples"]:
        source = submit(c, API, **example(state, sample["name"]))
        if any(s["role"] == "macromolecule" for s in source["systems"]):
            continue
        base = API + "/" + source["id"]
        options = chemistry.project_plans(source)
        for plan in options:
            g = plan_terms.guide(source, plan)
            assert len({f["id"] for f in g["focuses"]}) == len(g["focuses"]) <= 5
            for f in g["focuses"]:
                assert 1 <= len(f["terms"]) <= 5
                assert f["terms"] == plan_terms._validate_terms(
                    f["terms"], source, ["cn_crossref", "crossref"]
                )
        p = submit(c, base + "/select", plan_id=options[0]["id"])
        assert submit(c, base + GUIDE, **_revision(p))["guide"] == plan_terms.guide(source, options[0])
