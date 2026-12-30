"""Local, anonymous evidence matrices. Only bundled records and synthetic fixtures."""

import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import (
    __version__,
    evidence_compare,
    literature,
    project_indexes,
    reference_day,
)
from molweave.consent import Previews
from molweave.literature import comparison
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_discovery import Desk
from tests.core.test_library import Books
from tests.core.test_merged_library import BASIS, disk, manual, request

SHOW = "/references/compare"
SAVE = SHOW + "/download"
GOLD = "10.1038/s41467-025-65637-8"
MULTI = "10.3390/ijms26125806"
HBOND = "10.3390/molecules30234525"
DAY = date(2026, 12, 21)


class Clock(date):
    day = DAY

    @classmethod
    def today(cls):
        return cls.day


@pytest.fixture(autouse=True)
def freeze(monkeypatch, literature_clock):
    monkeypatch.setattr(reference_day, "local_day", Clock.today)
    monkeypatch.setattr(Clock, "day", DAY)


def project(service, name, plan):
    client, state = service
    demo = next(p for p in state["examples"] if p["name"] == name)
    body = {k: v for k, v in demo.items() if k != "description"}
    body["name"] = "LOCAL-PRIVATE-PROJECT"
    path = "/api/projects/" + client.post("/api/projects", json=body).json()["id"]
    response = client.post(path + "/select", json={"plan_id": plan})
    assert response.status_code == 200, response.text[:120]
    return response.json()


def path(p):
    return "/api/projects/" + p["id"]


def show(c, *projects):
    response = c.post(path(projects[0]) + SHOW, json=request(*projects))
    assert response.status_code == 200, response.text[:150]
    assert response.headers["cache-control"] == "no-store"
    view = response.json()
    assert view["expires_in"] == Previews.TTL
    assert view["as_of"] == Clock.day.isoformat()
    assert [p["id"] for p in view["projects"]] == [p["id"] for p in projects]
    ticket = dict(request(*projects), confirmed=True, preview_id=view["preview_id"])
    return view, ticket


def attachment(c, ticket, status=200):
    response = c.post(path(ticket["projects"][0]) + SAVE, json=ticket)
    assert response.status_code == status, response.content[:180]
    assert response.headers["cache-control"] == "no-store"
    if status != 200:
        assert "content-disposition" not in response.headers
        return response.text
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="MolWeave-evidence-compare.zip"'
    )
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None and len(z.namelist()) == len(set(z.namelist()))
        files = {name: z.read(name) for name in z.namelist()}
    sums = files.pop("SHA256SUMS").decode().splitlines()
    assert sums == [f"{sha256(files[k]).hexdigest()}  {k}" for k in sorted(files)]
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "evidence-compare" and manifest["version"] == __version__
    assert set(manifest["files"]) == {*files, "SHA256SUMS"}
    assert {"LICENSE", "NOTICE", "software/CITATION.cff", "README.txt"} <= files.keys()
    archive = b"".join(files.values())
    assert all(k["id"].encode() not in archive for k in ticket["projects"])
    assert ticket["preview_id"].encode() not in archive
    return files


def check_matrix(c, view, ticket):
    files = attachment(c, ticket)
    report = json.loads(files["evidence.json"])
    assert report["projects"] == [
        {k: v for k, v in p.items() if k not in {"id", "updated_at"}} for p in view["projects"]
    ]
    assert {**report, "projects": view["projects"]} == {
        k: v for k, v in view.items() if k not in {"preview_id", "expires_in"}
    }
    assert report["software"]["version"] == __version__
    assert json.loads(files["manifest.json"])["counts"] == view["counts"]
    assert files["evidence.csv"].startswith(b"\xef\xbb\xbf")
    table = list(csv.DictReader(io.StringIO(files["evidence.csv"].decode("utf-8-sig"))))
    assert len(table) == view["counts"]["records"]
    locations = [(g["id"], r) for g in view["groups"] for r in g["records"]]
    for line, (n, r) in zip(table, locations, strict=True):
        assert line["组号"] == str(n) and line["项目序号"] == f"P{r['project']}"
        assert line["原清单行"] == str(r["position"]) and line["DOI"] == r["doi"]
        assert line["原文定位"] == r["locator"]
        assert line["符合已保存筛选"] == ("是" if r["eligible"]["saved"] else "否")
    return files


def group(view, doi):
    (g,) = [g for g in view["groups"] if g["doi"] == doi]
    return g


def test_same_paper_distinct_steps_real_gates_and_origins(service, tmp_path):
    c = service[0]
    water = project(service, "水二聚体", "binding-wb97xd")
    point = project(service, "水二聚体", "pbe0-svp")
    li = project(service, "二甘醇二甲醚与锂离子", "li-pbe0-svp")
    cp = project(service, "二甘醇二甲醚与锂离子", "li-cp-pbe0-svp")
    crystal = project(service, "晶体硅", "cp2k-pbe")
    d3 = project(service, "晶体硅", "cp2k-pbe-d3")
    rid = next(r["id"] for r in point["literature"] if r["doi"] == GOLD)
    point = c.post(
        path(point) + "/references", json={"ids": [rid], "scheme": "cas", "ranks": ["1", "2"]}
    ).json()
    projects = [water, point, cp, li, d3, crystal]
    before = disk(tmp_path)
    view, ticket = show(c, *projects)
    for i, p in enumerate(projects, 1):
        q = {"plan_id": p["selected_plan_id"]}
        single = c.post(path(p) + "/references/checklist", json=q).json()
        col = view["projects"][i - 1]
        assert col["summary"] == single["summary"] and col["saved_filter"] == single["saved_filter"]
        rows = sorted(
            (r["position"], r) for g in view["groups"] for r in g["records"] if r["project"] == i
        )
        assert [n for n, _ in rows] == list(range(1, 1 + len(single["rows"])))
        for (_, r), original in zip(rows, single["rows"], strict=True):
            for k in (
                "doi",
                "title",
                "selected",
                "eligible",
                "date_status",
                "issues",
                "method_verified",
                "locator",
                "cited_method",
                "cited_basis",
                "scie",
                "coverage",
                "issns",
            ):
                assert r[k] == original[k]
    gold = group(view, GOLD)
    assert not gold["differences"]
    assert [r["project"] for r in gold["records"]] == [1, 2, 3, 4, 5, 6]
    assert all(r["locator"] == "PMC12657935" for r in gold["records"])
    water_gold, sp, counter, ion = gold["records"][:4]
    assert water_gold["coverage"] == "candidate" and not water_gold["eligible"]["saved"]
    assert sp["coverage"] == "method" and sp["selected"] and all(sp["eligible"].values())
    assert "不覆盖反平衡" in sp["relevance"] and "图 1j" in sp["relevance"]
    for r, code in ((counter, "li_cp_gate"), (ion, "plan_gate")):
        assert not any(r["eligible"].values()) and not r["selected"]
        assert code in {item["code"] for item in r["issues"]}
    a, b = group(view, MULTI)["records"][:2]
    assert a["locator"] == b["locator"] == "PMC12192813"
    assert (a["cited_method"], b["cited_method"]) == ("MP2", "B3LYP-D3")
    assert "表 2" not in a["relevance"] and "表 2" in b["relevance"]
    assert not (a["method_verified"] or b["method_verified"])
    assert [
        r["eligible"]["saved"]
        for r in group(view, "10.1038/s41467-025-68113-5")["records"]
        if r["project"] > 4
    ] == [False, True]
    assert view["counts"]["partial"] and view["counts"]["all"]
    files = check_matrix(c, view, ticket)
    assert b"LOCAL-PRIVATE-PROJECT" not in b"".join(files.values())
    assert "Li24" not in str(view["projects"])
    assert "24 个原子" not in str(view["projects"])
    assert not any(k.endswith((".ris", ".enw")) and not k.startswith("software/") for k in files)
    html = files["index.html"].decode()
    assert "图 1j" in html and "索引与分区出处" in html
    source = group(view, GOLD)["records"][0]["scie_source"]
    assert source and html.count("<li>" + source + "</li>") == 1
    assert disk(tmp_path) == before


def test_normalize_identity_no_title_matching_and_no_ordinary_promotion(service, tmp_path):
    c = service[0]
    a, b = [Books(service) for _ in range(2)]
    key = "10.5555/demo.9"
    manual(a, doi=key, title="合成：甲", date="2018-01-01")
    manual(b, doi=key, title="合成：乙", date="2020")
    for book in (a, b):
        manual(book, title="共同题名无 DOI")
        manual(book, title="共同题名不同 DOI", doi="10.5555/x" + ("1" if book is a else "2"))
    p, q = a.project(), b.project()
    where = tmp_path / b.id / "project.json"
    data = json.loads(where.read_bytes())
    data["curated"][0].update(doi="https://doi.org/10.5555/DEMO.9", method_verified=True, scie=True)
    where.write_text(json.dumps(data), encoding="utf8")
    orig = disk(tmp_path)
    view, ticket = show(c, p, q)
    g = group(view, key)
    assert {"题名", "年份"} <= set(g["differences"])
    assert [r["title"] for r in g["records"]] == ["合成：甲", "合成：乙"]
    assert all(
        r["ordinary_only"] and not r["scie"] and not any(r["eligible"].values()) for r in g["records"]
    )
    assert view["counts"]["no_doi"] == 2 and view["counts"]["conflicts"] == 1
    assert all(
        len(g["records"]) == 1
        for g in view["groups"]
        if not g["doi"] or g["doi"].startswith("10.5555/x")
    )
    assert not any("id" in r for g in view["groups"] for r in g["records"])
    files = check_matrix(c, view, ticket)
    assert BASIS.encode() not in b"".join(files.values())
    assert disk(tmp_path) == orig


def test_manual_review_and_user_tables_are_not_carried_across(service, monkeypatch, tmp_path):
    a, b = Desk(service), Desk(service)
    key = "10.5555/mw-synthetic-compare"
    paper = {
        "DOI": key,
        "title": ["Synthetic frequency test record"],
        "type": "journal-article",
        "volume": "1",
        "page": "1-2",
        "container-title": ["Synthetic Comparison Journal"],
        "author": [{"family": "Fixture"}],
        "published": {"date-parts": [[2026, 1, 4]]},
    }
    monkeypatch.setattr(literature.online, "_request", lambda params: [paper])
    for d in [a, b]:
        p = d.send("/literature", d.query(terms=["HIDDEN-TEST-TERMS"], sources=["crossref"]))
    a_ref = next(r for r in p["literature"] if r["doi"] == key)
    a.send(
        "/review",
        {
            **a.plan,
            "reference_id": a_ref["id"],
            "doi": key,
            "source_url": "https://example.org/HIDDEN-URL",
            "locator": "HIDDEN-LOC section 2",
            "method": "HIDDEN-METHOD",
            "basis": "HIDDEN-BASIS",
            "relevance": "HIDDEN-NOTE synthetic fixture only",
            "confirmed": True,
        },
    )
    header = "journal,issn,year,category,rank,source,index,index_source,jif\n"
    for scheme, entries in [
        ("jcr", ["2024,Synthetic old,Q1", "2025,Test A,Q2", "2025,Test B,Q3"]),
        ("cas", ["2023,Test C,1"]),
    ]:
        text = header + "".join(
            f"Synthetic Comparison Journal,,{s},HIDDEN-TABLE,SCIE,HIDDEN-INDEX,\n" for s in entries
        )
        a.send("/rankings", {"text": text, "scheme": scheme, "trusted": True})
    one = a.send("/references", {"ids": [], "scheme": "jcr", "ranks": ["Q1"]})
    original = disk(tmp_path)
    view, ticket = show(a.client, one, p)
    r, unverified = group(view, key)["records"]
    assert r["eligible"] == {"jcr": True, "cas": True, "saved": False}
    assert [(item["category"], item["year"]) for item in r["rankings"]["jcr"]] == [
        ("Test A", 2025),
        ("Test B", 2025),
    ]
    assert r["rankings"]["cas"][0]["year"] == 2023 and r["evidence_type"] == "user"
    assert "saved_rank" in {x["code"] for x in r["issues"]}
    assert not unverified["scie"] and not unverified["method_verified"]
    assert not any(unverified["eligible"].values())
    assert "HIDDEN-" not in str(view)
    assert b"HIDDEN-" not in b"".join(check_matrix(a.client, view, ticket).values())
    assert disk(tmp_path) == original
    a.send("/references", {"ids": [a_ref["id"]], "scheme": "jcr", "ranks": ["Q2"]})
    attachment(a.client, ticket, 409)


@pytest.fixture
def pair(service):
    books = [Books(service, "TEST-PRIVATE-LABEL") for _ in range(2)]
    return books[0].client, [b.project() for b in books]


def test_empty_legacy_drafts_foreign_plan_and_stale_selection(pair, tmp_path, monkeypatch):
    c, (a, b) = pair
    first = tmp_path / a["id"] / "project.json"
    second = tmp_path / b["id"] / "project.json"
    source = json.loads(first.read_bytes())
    source["version"] = "0.1.0"
    for key in ("curated", "selected_bibliography_ids", "search_history", "review_originals"):
        source.pop(key, None)
    for ref in source["literature"]:
        for k in ("sources", "source_records", "document_type", "import_format", "language"):
            ref.pop(k, None)
    hb = next(r for r in source["literature"] if r["doi"] == HBOND)
    source["selected_literature_ids"] = [hb["id"]]
    first.write_text(json.dumps(source), encoding="utf8")
    empty = json.loads(second.read_bytes())
    for ref in empty["literature"]:
        ref.update(plan_id="other", title="NOT-IN-THIS-PLAN")
    second.write_text(json.dumps(empty), encoding="utf8")
    # Manifest-only. A read must not traverse job artifacts or the parent of a frame.
    monkeypatch.setattr(Store, "load", lambda *a: pytest.fail("unexpected full project read"))
    before = disk(tmp_path)
    view, ticket = show(c, a, b)
    assert not view["counts"]["shared"] and not view["counts"]["partial"]
    assert not view["projects"][1]["summary"]["total"]
    assert view["projects"][0]["summary"]["selected_valid"] == 1
    assert "NOT-IN-THIS-PLAN" not in str(view)
    assert "未列" in check_matrix(c, view, ticket)["index.html"].decode()
    Clock.day = date(2100, 1, 1)
    attachment(c, ticket, 409)
    view, ticket = show(c, a, b)
    r = group(view, HBOND)["records"][0]
    assert view["counts"]["invalid"] == 1 and r["selected"] and not r["eligible"]["saved"]
    assert "date_expired" in {i["code"] for i in r["issues"]}
    check_matrix(c, view, ticket)
    assert disk(tmp_path) == before
    source.update(literature=[], selected_literature_ids=[])
    first.write_text(json.dumps(source), encoding="utf8")
    view, ticket = show(c, a, b)
    assert not view["groups"] and not any(view["counts"].values())
    attachment(c, ticket, 404)


def test_reorder_expiry_revision_and_session(pair, service, tmp_path, monkeypatch):
    c, (a, b) = pair
    third = Books(service).project()
    _, old = show(c, a, b, third)
    _, ticket = show(c, a, b, third)
    attachment(c, old, 409)
    for keys in ((b, a, third), (a, third, b), (a, third)):
        attachment(c, dict(ticket, **request(*keys)), 409)
    attachment(c, dict(ticket, confirmed=False), 403)
    for override in ({"confirmed": 1}, {"confirmed": "true"}, {"scope": "filtered"}, {"preview_id": 0}):
        attachment(c, {**ticket, **override}, 422)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4095)
    ) as other:
        other.headers["X-MolWeave-Token"] = other.get("/api/bootstrap").json()["token"]
        attachment(other, ticket, 409)
    attachment(c, ticket)
    second = tmp_path / b["id"] / "project.json"
    saved = second.read_bytes()
    second.write_bytes(saved + b" ")
    attachment(c, ticket, 409)
    second.write_bytes(saved)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        attachment(c, show(c, a, b)[1], 409)
    for change in (
        {"updated_at": "other"},
        {"version": "0.65.999"},
        {"schema_version": True},
        {"selected_plan_id": "hf-sto3g"},
        {"selected_literature_ids": ["gone"]},
    ):
        second.write_text(json.dumps({**json.loads(saved), **change}), encoding="utf8")
        assert c.post(path(a) + SHOW, json=request(a, b)).status_code == 409
    second.unlink()
    assert c.post(path(a) + SHOW, json=request(a, b)).status_code == 409


@pytest.mark.parametrize("suffix", [SHOW, SAVE])
def test_local_only_strict_input(pair, suffix):
    c, (a, b) = pair
    url = path(a) + suffix
    q = request(a, b) if suffix == SHOW else show(c, a, b)[1]
    assert c.get(url).status_code == 405
    for headers, code in [
        ({"Authorization": "DO-NOT-ECHO"}, 422),
        ({"X-Api-Key": "DO-NOT-ECHO"}, 422),
        ({"Origin": "null"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"X-MolWeave-Token": "DO-NOT-ECHO"}, 403),
        ({"Content-Type": "text/plain"}, 415),
    ]:
        response = c.post(url, json=q, headers=headers)
        assert response.status_code == code and "DO-NOT-ECHO" not in response.text
    assert c.post(url + "?leak=x", json=q).status_code == 422
    assert c.post(url, json={"x": "a" * 8192}).status_code == 413
    for content in (
        b'{"projects":[],"projects":[]}',
        b'{"projects":[NaN]}',
        b"\xff",
        b"[" * 1200 + b"]" * 1200,
    ):
        assert (
            c.post(url, content=content, headers={"Content-Type": "application/json"}).status_code
            == 422
        )
    x, y = q["projects"]
    for items in (
        [],
        [x],
        [x, x],
        [y, x],
        [x, y] * 4,
        [x, dict(y, plan_id=None)],
        [x, dict(y, id="../other")],
        [x, dict(y, rows=[])],
        [x, dict(y, updated_at=4)],
    ):
        assert c.post(url, json=dict(q, projects=items)).status_code == 422
    assert c.post(url, json=dict(q, filter="eligible")).status_code == 422


def test_while_exporting_lock_release_and_last_moment_revalidation(
    service, pair, tmp_path, monkeypatch
):
    c, (a, b) = pair
    extra = Books(service)
    _, ticket = show(c, a, b)
    start, release = Event(), Event()
    original = comparison.download

    def pause(view):
        start.set()
        assert release.wait(timeout=10)
        return original(view)

    monkeypatch.setattr(comparison, "download", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(attachment, c, ticket, 409)
        try:
            assert start.wait(timeout=10)
            assert c.post(path(a) + SHOW, json=request(a, b)).status_code == 409
            assert c.post(path(b) + "/references", json={"ids": []}).status_code == 409
            extra.post("/references", {"ids": []})
            f = tmp_path / b["id"] / "project.json"
            f.write_bytes(f.read_bytes() + b" ")
        finally:
            release.set()
        assert "变化" in pending.result(timeout=10)
    attachment(c, ticket, 409)
    _, ticket = show(c, a, b)

    def midnight(view):
        blob = original(view)
        Clock.day = date(2026, 12, 22)
        return blob

    monkeypatch.setattr(comparison, "download", midnight)
    attachment(c, ticket, 409)
    Clock.day = DAY
    monkeypatch.setattr(comparison, "download", original)
    attachment(c, ticket)


def test_unsafe_sources_invalid_bytes_budget_and_recovery(pair, tmp_path, monkeypatch):
    c, (a, b) = pair
    route = path(a) + SHOW
    q = request(a, b)
    target = tmp_path / b["id"] / "project.json"
    raw = target.read_bytes()
    for content in (b'{"id":"x","id":"y"}', b"[]", b"\xff", b"[" * 2000 + b"]" * 2000):
        target.write_bytes(content)
        assert c.post(route, json=q).status_code == 409
    data = json.loads(raw)
    for field in ("method_verified", "metadata_verified"):
        data = json.loads(raw)
        data["literature"][0][field] = "false"
        target.write_text(json.dumps(data), encoding="utf8")
        assert c.post(route, json=q).status_code == 409
    data = json.loads(raw)
    data["literature"][0]["source_records"][0]["doi"] = "10.5555/inconsistent"
    target.write_text(json.dumps(data), encoding="utf8")
    assert c.post(route, json=q).status_code == 409
    target.write_bytes(raw)
    real = target.with_name("original.json")
    target.rename(real)
    try:
        target.symlink_to(real)
    except (OSError, NotImplementedError):
        # A regular-file check also rejects hard links on Windows without symlink permission.
        target.hardlink_to(real)
    assert c.post(route, json=q).status_code == 409
    target.unlink()
    real.rename(target)
    for module, key in ((project_indexes, "MAX_TOTAL"), (evidence_compare, "MAX_VIEW")):
        with monkeypatch.context() as m:
            m.setattr(module, key, 8)
            assert c.post(route, json=q).status_code == 409
    show(c, a, b)


def test_public_projection_is_inert_and_ignores_free_text(service, tmp_path):
    first, second = Books(service), Books(service)
    manual(first, title="合成文献", doi="10.5555/fixture")
    file = tmp_path / first.id / "project.json"
    data = json.loads(file.read_bytes())
    draft = data["curated"][0]
    draft.update(
        title="＝2+2 <script>alert(1)</script>",
        keywords=["DO-NOT-ECHO"],
        pages="password=DO-NOT-ECHO",
        journal="/tmp/DO-NOT-ECHO",
    )
    data["direction"] = "DO-NOT-ECHO"
    data["search_history"] = [{"query": "DO-NOT-ECHO"}]
    data["plans"][0]["summary"] = "cookie=DO-NOT-ECHO"
    data["literature"][0].update(relevance="DO-NOT-ECHO", search_terms=["DO-NOT-ECHO"])
    file.write_text(json.dumps(data), encoding="utf8")
    view, ticket = show(first.client, first.project(), second.project())
    files = check_matrix(first.client, view, ticket)
    assert "DO-NOT-ECHO" not in str(view) and b"DO-NOT-ECHO" not in b"".join(files.values())
    html = files["index.html"].decode()
    assert "<script" not in html and "&lt;script&gt;" in html
    assert "default-src 'none'" in html
    assert "'＝2+2" in files["evidence.csv"].decode()


def test_3000_independent_rows_and_one_too_many(service, tmp_path):
    a, b = Books(service), Books(service)
    projects = []
    for book in (a, b):
        record = manual(book, title="模拟的同名无 DOI 材料")
        p = book.project()
        projects.append(p)
        file = tmp_path / book.id / "project.json"
        data = json.loads(file.read_bytes())
        data.update(literature=[], curated=[dict(record, id=f"bib-{i:020x}") for i in range(1500)])
        for i, item in enumerate(data["curated"]):
            item["title"] += str(i)
        file.write_text(json.dumps(data), encoding="utf8")
    view, ticket = show(a.client, *projects)
    assert view["counts"]["records"] == view["counts"]["groups"] == view["counts"]["no_doi"] == 3000
    assert not view["counts"]["shared"]
    check_matrix(a.client, view, ticket)
    data["curated"].append(dict(record, id="bib-last", title="另一条测试题录"))
    file.write_text(json.dumps(data), encoding="utf8")
    assert a.client.post(a.path + SHOW, json=request(*projects)).status_code == 409


def test_unicode_spoof_and_same_project_duplicates_are_not_cross_project_hits(pair, tmp_path):
    c, (a, b) = pair
    for i, p in enumerate((a, b)):
        where = tmp_path / p["id"] / "project.json"
        data = json.loads(where.read_bytes())
        template = data["literature"][0]
        data["literature"] = [
            dict(
                template,
                id=ref["id"],
                doi="10.5555/x" + ("K" if i else "K"),
                title="教学题录",
                pmcid="",
                method_verified=False,
                metadata_verified=False,
                source_records=[],
                sources=["crossref"],
            )
            for ref in data["literature"][:2]
        ]
        where.write_text(json.dumps(data), encoding="utf8")
    view, ticket = show(c, a, b)
    assert view["counts"]["records"] == 4 and view["counts"]["no_doi"] == 2
    assert view["counts"]["shared"] == view["counts"]["partial"] == 0
    assert [r["position"] for r in group(view, "10.5555/xk")["records"]] == [1, 2]
    check_matrix(c, view, ticket)


def test_refuse_detached_verdict_and_unbounded_table_expansion(pair, tmp_path):
    c, (a, b) = pair
    target = tmp_path / a["id"] / "project.json"
    route = path(a) + SHOW
    saved = target.read_bytes()
    data = json.loads(saved)
    original = next(r for r in data["literature"] if r["doi"] == HBOND)
    original.update(doi="10.5555/not valid", source_records=[])
    target.write_text(json.dumps(data), encoding="utf8")
    # The existing checklist already drops this invalid spelling. It cannot
    # keep its earlier eligibility or join any of the second project's rows.
    view, _ = show(c, a, b)
    (solo,) = [g for g in view["groups"] if not g["doi"]]
    assert len(solo["records"]) == 1 and not any(solo["records"][0]["eligible"].values())
    for change in (
        {"doi": "10.5555/K", "source_records": []},
        {"sources": ["crossref"], "pmcid": "", "source_records": []},
    ):
        data = json.loads(saved)
        trusted = next(r for r in data["literature"] if r["doi"] == HBOND)
        trusted.update(change)
        target.write_text(json.dumps(data), encoding="utf8")
        assert c.post(route, json=request(a, b)).status_code == 409
    data = json.loads(saved)
    data["rankings"]["jcr"] = [{"issn": data["literature"][0]["issns"][0]}] * 18001
    target.write_text(json.dumps(data), encoding="utf8")
    err = c.post(route, json=request(a, b))
    assert err.status_code == 409 and "过多分区" in err.text
    target.write_bytes(saved)
    show(c, a, b)
