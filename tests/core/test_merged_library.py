"""Local, synthetic ordinary books. No client-supplied citations at either merge endpoint."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, bibliography, merged_library
from molweave.consent import Previews
from molweave.literature.merged import Library
from molweave.server import create_app
from tests.core import test_library, test_stored_sources
from tests.core.test_library import PLAN, Books

stored_lookups = test_library.sources
ROUTE = "/merged-library"
DOI = "10.5555/materials.9(2)"
BASIS = "仅作本机核对不分享的说明"
TITLE = "离线晶体结构的测试与对照"
FIELDS = {
    "title": TITLE,
    "authors": ["宁 魏", "陈示例", "Demo, Ann"],
    "journal": "示例学刊",
    "date": "2024-02-29",
    "language": "zh",
    "volume": "02",
    "issue": "03",
    "article_number": "010301",
    "keywords": ["不转出的研究标签"],
    "classifications": ["O64"],
}


def manual(book, **changes):
    project = book.save({"fields": {**FIELDS, **changes}, "basis": BASIS})
    return project["curated"][-1]


def select(book, *rows):
    return book.post("/bibliography", {"ids": [row["id"] for row in rows]})


def request(*projects):
    return {
        "projects": [
            {"id": p["id"], "plan_id": p["selected_plan_id"], "updated_at": p["updated_at"]}
            for p in projects
        ]
    }


def send(book, q, status=200, *, download=False, **args):
    path = book.path + ROUTE + ("/download" if download else "/preview")
    response = book.client.post(path, json=q, **args)
    assert response.status_code == status, response.content[:200]
    assert response.headers["cache-control"] == "no-store"
    if status != 200:
        assert "application/zip" not in response.headers["content-type"]
        return response.json()["error"]
    if not download:
        return response.json()
    assert response.headers["content-disposition"].endswith('"MolWeave-merged-library.zip"')
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        files = {name: archive.read(name) for name in archive.namelist()}
    assert json.loads(files["manifest.json"])["files"] == sorted(files)
    assert files["SHA256SUMS"].decode().splitlines() == [
        f"{sha256(files[name]).hexdigest()}  {name}" for name in sorted(files) if name != "SHA256SUMS"
    ]
    return files


def selection(q, view, *ids):
    return dict(q, preview_id=view["preview_id"], variant_ids=list(ids))


def read_three(files):
    return [
        bibliography.parse(files["bibliography." + ext].decode())["records"]
        for ext in ("ris", "enw", "csl.json")
    ]


def disk(home):
    return {
        f.relative_to(home): sha256(f.read_bytes()).hexdigest() for f in home.rglob("*") if f.is_file()
    }


def test_choose_one_intact_version_same_selection_and_order_everywhere(service, tmp_path):
    a, b, c = [Books(service, "同名私人项目测试") for _ in range(3)]
    wrong = manual(
        a,
        doi=DOI,
        title="不用的冲突题名",
        date="2021",
        authors=["略去的旧作者"],
        issue="17",
        article_number="8999",
        pages="31-38",
        language="en",
    )
    other = manual(
        a,
        title="Free film < 2 nm & lattice",
        doi="10.5555/layer",
        authors=["Example, Jo"],
        language="en",
        date="2013-05",
        pages="37-49",
        article_number="",
    )
    excluded = manual(a, title="勾选后在合并预览取消", doi="10.5555/excluded")
    manual(a, title="不在普通选集中的条目", doi="10.5555/unselected")
    data = manual(b, doi="https://doi.org/10.5555/MATERIALS.9%282%29")
    copied = manual(c, doi="DOI: " + DOI.upper())
    first = select(a, wrong, other, excluded)
    second = select(b, data)
    third = select(c, copied)
    # A legacy saved DOI spelling, not merely an input already normalized in the editor.
    p = tmp_path / c.id / "project.json"
    raw = json.loads(p.read_bytes())
    raw["curated"][0].update(doi="http://dx.doi.org/" + DOI.upper(), search_terms=["私人研究条件"])
    p.write_text(json.dumps(raw), encoding="utf-8")
    before = disk(tmp_path)
    q = request(first, second, third)
    view = send(a, q)
    assert view["counts"] == {"input": 5, "groups": 3, "conflicts": 1, "folded": 1, "similar": 0}
    assert [p["count"] for p in view["projects"]] == [3, 1, 1]
    assert BASIS not in str(view) and "私人研究条件" not in str(view)
    conflict, second_group, _ = view["groups"]
    assert conflict["doi"] == DOI
    assert set(conflict["differences"]) == {
        "title",
        "authors",
        "language",
        "year",
        "date",
        "pages",
        "issue",
        "article_number",
    }
    old, chosen = conflict["variants"]
    assert [x["project"] for x in chosen["origins"]] == [2, 3]
    assert all(x["kind"] == "人工新建" for x in chosen["origins"])
    assert chosen["record"]["authors"] == FIELDS["authors"]
    send(a, selection(q, view, old["id"], chosen["id"]), 422, download=True)
    # Submit in reverse order. Even when the selected variant comes from a later project,
    # its group's first appearance defines the final order, not its variant id.
    cmd = selection(q, view, second_group["variants"][0]["id"], chosen["id"])
    files = send(a, cmd, download=True)
    assert files == send(a, cmd, download=True)
    assert files["NOTICE"] and files["LICENSE"] and files["software/CITATION.cff"]
    manifest = json.loads(files["manifest.json"])
    assert (
        manifest["kind"] == "merged-library"
        and manifest["version"] == __version__
        and manifest["count"] == 2
    )
    assert manifest["items"][0]["origins"] == chosen["origins"]
    assert manifest["items"][1]["origins"][0]["position"] == 2
    text = b"".join(files.values()).decode()
    for hidden in (
        a.id,
        b.id,
        c.id,
        wrong["id"],
        copied["id"],
        first["name"],
        old["record"]["title"],
        "略去的旧作者",
        "私人研究条件",
        "不转出的研究标签",
        "不在普通选集中的条目",
        "10.5555/excluded",
        excluded["title"],
        BASIS,
        PLAN,
        "s1.xyz",
        view["preview_id"],
        service[1]["token"],
    ):
        assert hidden not in text
    html = files["review.html"].decode()
    assert "Free film &lt; 2 nm &amp; lattice" in html and "<script" not in html and "href=" not in html
    assert "来源 2" in html and "来源 3" in html and "文章号 010301" in html
    csl = json.loads(files["bibliography.csl.json"])
    assert [r["id"] for r in csl] == [r["csl_id"] for r in manifest["items"]]
    assert csl[0]["author"] == [{"literal": x} for x in FIELDS["authors"]]
    assert csl[0]["issued"] == {"date-parts": [[2024, 2, 29]]} and "page" not in csl[0]
    assert csl[1]["issued"] == {"date-parts": [[2013, 5]]} and "number" not in csl[1]
    for rows in read_three(files):
        assert [r["title"] for r in rows] == [TITLE, other["title"]]
        assert rows[0]["authors"] == FIELDS["authors"] and rows[0]["doi"] == DOI
        assert rows[0]["article_number"] == "010301" and not rows[0]["pages"]
        assert rows[1]["pages"] == "37-49" and not rows[1]["article_number"]
        assert [r["date"] for r in rows] == ["2024-02-29", "2013-05"]
        assert [r["language"] for r in rows] == ["zh", "en"]
        assert rows[0]["issue"] == "03" and rows[0]["volume"] == "02"
    assert disk(tmp_path) == before


def test_distinct_ids_missing_doi_and_loose_title_hints_never_collapse_versions(service):
    books = [Books(service) for _ in range(6)]
    params = [
        {},
        {"pages": "12", "article_number": ""},
        {},
        {"doi": "10.5555/alpha"},
        {"doi": "10.5555/beta", "title": TITLE + "。"},
        {"title": TITLE + "（补充）"},
    ]
    projects = [select(b, manual(b, **args)) for b, args in zip(books, params, strict=True)]
    q = request(*projects)
    view = send(books[0], q)
    assert view["counts"] == {"input": 6, "groups": 5, "folded": 1, "conflicts": 0, "similar": 5}
    first, *_ = view["groups"]
    assert first["similar"] == [2, 3, 4, 5]
    assert [o["project"] for o in first["variants"][0]["origins"]] == [1, 3]
    files = send(books[0], selection(q, view, 1, 2, 3, 4, 5), download=True)
    items = json.loads(files["bibliography.csl.json"])
    assert len({item["id"] for item in items}) == len(items) == 5
    assert [item.get("DOI") for item in items] == [None, None, "10.5555/alpha", "10.5555/beta", None]
    assert items[0]["number"] == "010301" and items[1]["page"] == "12"
    assert all(len(rows) == 5 for rows in read_three(files))


def test_calibrated_user_copy_only_no_unselected_sources_or_strict_proof(
    service, stored_lookups, tmp_path
):
    book, other = Books(service), Books(service)
    eligible = next(r for r in book.before["literature"] if r["eligible"]["jcr"])
    book.post("/references", {"ids": [eligible["id"]]})
    ref = test_stored_sources.seed(book)
    form = test_stored_sources.draft(book, ref)
    form["fields"].update(
        authors=["甲测试", "乙测试"],
        date="2014-03-15",
        pages="",
        article_number="033101",
        language="zh",
    )
    revised = book.post("/curation/save", test_stored_sources.approve(book, form))["curated"][0]
    first = select(book, revised)
    second = select(other, manual(other, doi=revised["doi"], title="另一版本不采用"))
    q = request(first, second)
    before = disk(tmp_path)
    view = send(book, q)
    assert view["counts"]["input"] == 2 and view["counts"]["conflicts"] == 1
    origin = view["groups"][0]["variants"][0]["origins"][0]
    assert origin["kind"] == "人工校补" and "OpenAlex" in origin["sources"]
    files = send(book, selection(q, view, 1), download=True)
    for rows in read_three(files):
        assert rows[0]["authors"] == ["甲测试", "乙测试"]
        assert rows[0]["article_number"] == "033101" and rows[0]["date"] == "2014-03-15"
    out = b"".join(files.values()).decode()
    for secret in (
        test_stored_sources.BASIS,
        eligible["doi"],
        "另一版本不采用",
        "stored_source",
        "source_sha256",
        "search_terms",
        "ranking_counts",
        "eligib",
        "user_review",
    ):
        assert secret not in out
    assert disk(tmp_path) == before and len(stored_lookups) == 2
    source = tmp_path / book.id / "project.json"
    p = json.loads(source.read_text(encoding="utf-8"))
    p["curated"][0]["curation"]["stored_source"]["source_sha256"] = "0" * 64
    source.write_text(json.dumps(p), encoding="utf-8")
    send(book, q, 409)
    send(book, selection(q, view, 1), 409, download=True)


def test_csl_parts_reuse_and_manual_never_infer_name_splits(service):
    a, b = Books(service), Books(service)
    body = {"text": service[1]["csl_example"], "format": "csl-json", "source": "import"}
    imported = a.post("/literature/import/preview", body)
    rows = a.post("/literature/import", dict(body, preview_id=imported["preview_id"], consent=True))[
        "literature"
    ]
    r = next(r for r in rows if r.get("import_format") == "csl-json" and r.get("language") == "en")
    src = {"source_project_id": a.id}
    copy = next(v for v in b.post("/curation/reuse/list", src)["records"] if v["title"] == r["title"])
    params = dict(src, ids=[copy["id"]])
    approved = b.post("/curation/reuse/preview", params)
    saved = b.post("/curation/reuse", dict(params, preview_id=approved["preview_id"], confirmed=True))
    q = request(select(a, r), select(b, saved["curated"][0]))
    v = send(a, q)
    assert v["counts"]["groups"] == 2 and v["counts"]["similar"] == 2
    first, second = v["groups"]
    assert "Example" in first["variants"][0]["record"]["author_details"]
    assert not second["variants"][0]["record"]["author_details"]
    assert second["variants"][0]["origins"][0]["kind"] == "跨项目复用"
    files = send(a, selection(q, v, 1, 2), download=True)
    assert [i["author"] for i in json.loads(files["bibliography.csl.json"])] == [
        [{"family": "Example", "given": "Alex"}],
        [{"literal": "Example, Alex"}],
    ]


@pytest.fixture
def couple(service):
    a, b = Books(service), Books(service)
    return (
        a,
        b,
        request(select(a, manual(a, doi=DOI)), select(b, manual(b, date="2010", title="第二项"))),
    )


def test_empty_project_legacy_and_overlapping_builtins(service, tmp_path):
    a, b = Books(service), Books(service)
    pending = a.client.post(
        "/api/projects", json={"name": "未选方案", "direction": "分子间相互作用"}
    ).json()
    p = tmp_path / b.id / "project.json"
    old = json.loads(p.read_bytes())
    old["version"] = "0.1.0"
    for key in ("curated", "selected_bibliography_ids", "search_history"):
        old.pop(key, None)
    for row in old["literature"]:
        row.pop("bibliography_exportable", None)
    p.write_text(json.dumps(old), encoding="utf-8")
    q = request(a.before, b.before, pending)
    empty = send(a, q)
    assert all(p["reason"] and not p["count"] for p in empty["projects"])
    assert "未选方案" in empty["projects"][-1]["reason"]
    assert not empty["groups"]
    send(a, selection(q, empty, 1), 422, download=True)
    # A strict selection alone still contributes nothing. Only an explicit ordinary check matters.
    r = next(row for row in a.before["literature"] if row["eligible"]["jcr"])
    strict = a.post("/references", {"ids": [r["id"]]})
    assert not send(a, request(strict, b.before))["groups"]
    another = Books(service)
    q = request(select(a, r), select(another, r), b.before, pending)
    v = send(a, q)
    assert v["counts"] == {"input": 2, "groups": 1, "folded": 1, "similar": 0, "conflicts": 0}
    assert v["groups"][0]["variants"][0]["origins"][0]["kind"] == "一般文库"
    payload = send(a, selection(q, v, 1), download=True)
    assert len(json.loads(payload["bibliography.csl.json"])) == 1
    output = b"".join(payload.values()).decode()
    assert r["doi"] in output and r["evidence"] not in output
    assert a.project()["selected_literature_ids"] == [r["id"]]


def test_invalid_and_stale_requests_confined_to_loopback(couple):
    a, b, q = couple
    url = a.path + ROUTE + "/preview"
    left, right = q["projects"]
    for items in (
        [left],
        [right, left],
        [left, left],
        [left, dict(right, id="../a")],
        [left, dict(right, id=123)],
        [left, dict(right, version="wrong")],
        [dict(left, plan_id=None), right],
        [left, *[dict(right, id=f"{i:032x}") for i in range(8)]],
    ):
        send(a, {"projects": items}, 422)
    for change in (
        dict(right, updated_at="stale"),
        dict(right, plan_id="different"),
        dict(right, id="9" * 32),
        dict(right, plan_id=None),
    ):
        send(a, {"projects": [left, change]}, 409)
    for header, value, status in (
        ("Origin", "https://example.invalid", 403),
        ("X-MolWeave-Token", "synthetic", 403),
        ("Authorization", "TEST-REJECT", 422),
        ("X-Api-Key", "TEST-REJECT", 422),
    ):
        text = send(a, q, status, headers={header: value})
        assert value not in text
    assert a.client.post(url + "?term=unknown", json=q).status_code == 422
    for s, status in (
        ('{"projects":[],"projects":' + json.dumps(q["projects"]) + "}", 422),
        ('{"projects":NaN}', 422),
        ("[" * 1100 + "]" * 1100, 422),
        (" " * 32769, 413),
    ):
        response = a.client.post(url, content=s.encode(), headers={"Content-Type": "application/json"})
        assert response.status_code == status
    v = send(a, q)
    for ids in [[], [0], [3], [False], [1, 1], ["1"], [2.0], [None], [1] * 2001]:
        send(a, selection(q, v, *ids), 422, download=True)
    msg = send(a, dict(selection(q, v, 1), record="PRIVATE-INPUT"), 422, download=True)
    assert "PRIVATE-INPUT" not in msg
    send(b, selection(q, v, 1), 422, download=True)
    send(b, selection(request(b.project(), a.project()), v, 1), 409, download=True)
    # A different project set or a fresh view cannot borrow the previous ticket.
    c = Books((a.client, a.client.get("/api/bootstrap").json()))
    send(a, selection(request(a.project(), c.project()), v, 1), 409, download=True)
    new = send(a, q)
    send(a, selection(q, v, 1), 409, download=True)
    send(a, selection(q, new, 2), download=True)


def test_no_reuse_on_expiry_project_change_or_new_session(couple, tmp_path, monkeypatch):
    a, b, q = couple
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        expired = send(a, q)
        send(a, selection(q, expired, 2), 409, download=True)
    v = send(a, q)
    command = selection(q, v, 1)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 9123)
    ) as another:
        another.headers["X-MolWeave-Token"] = another.get("/api/bootstrap").json()["token"]
        assert another.post(a.path + ROUTE + "/download", json=command).status_code == 409
        assert another.post(a.path + ROUTE + "/preview", json=q).json()["groups"] == v["groups"]
    # Even a project omitted from the final selection must still match the preview.
    changed = select(b)
    send(a, command, 409, download=True)
    changed_q = request(a.project(), changed)
    send(a, selection(changed_q, v, 1), 409, download=True)
    new = send(a, changed_q)
    second = next(p["id"] for p in b.before["plans"] if p["id"] != PLAN)
    confirm = b.post("/select/preview", {"plan_id": second})
    switch = b.post(
        "/select", {"plan_id": second, "preview_id": confirm["preview_id"], "confirmed": True}
    )
    send(a, selection(changed_q, new, 1), 409, download=True)
    send(a, selection(request(a.project(), switch), new, 1), 409, download=True)
    assert send(a, request(a.project(), switch))["projects"][1]["count"] == 0


def test_recheck_source_bytes_legacy_and_private_fields(couple, tmp_path):
    a, b, q = couple
    p = tmp_path / b.id / "project.json"
    old = json.loads(p.read_bytes())
    old["version"] = "0.8.1"
    # Free text in labels or notes is ignored even if the raw manifest carries it.
    old["curated"][0].update(
        sources=["manual", "private-project-label"],
        keywords=["private-terms"],
        source_records=[{"source": "import", "metadata_url": "https://private.invalid/url"}],
        evidence="private-evidence",
        relevance="private-relevance",
    )
    old["rankings"]["jcr"] = [{"extra": "private-ranking"}]

    def put(value):
        p.write_text(json.dumps(value), encoding="utf-8")

    put(old)
    view = send(a, q)
    cmd = selection(q, view, 1, 2)
    assert "private-" not in str(view)
    assert b"private-" not in b"".join(send(a, cmd, download=True).values())
    for changes in (
        {"name": "项目改名"},
        {"version": "0.53.0"},
        {"selected_bibliography_ids": []},
        {"curated": [dict(old["curated"][0], title="同时间改题名")]},
        {"events": [{"time": "same timestamp"}]},
    ):
        put(dict(old, **changes))
        send(a, cmd, 409, download=True)
    for bad in (
        {"selected_bibliography_ids": ["missing"]},
        {"selected_bibliography_ids": [True]},
        {"name": "\udfff"},
        {"name": ""},
        {"schema_version": True},
        {"version": "0.999.0"},
        {"id": a.id},
        {"curated": old["curated"] * 2},
        {"curated": []},
    ):
        put(dict(old, **bad))
        send(a, q, 409)
    for bad in (
        {"title": "<script>private-value</script>"},
        {"journal": "https://private-value.invalid"},
        {"authors": ["private-value\nER  - "]},
        {"volume": "file:///private-value"},
        {"pages": "/Users/private-value/data"},
        {"doi": "10.5555/private-value?key=q"},
        {"date": "2024-02-30"},
        {"date": "2021"},
        {"metadata_incomplete": True},
        {"plan_id": "other-plan"},
        {"bibliography_exportable": False},
    ):
        put(dict(old, curated=[dict(old["curated"][0], **bad)]))
        assert "private-value" not in send(a, q, 409)
    p.write_text('{"id":"private","id":"private"}', encoding="utf-8")
    send(a, q, 409)
    put(old)
    shadow = tmp_path / "shadow"
    shadow.hardlink_to(p)
    send(a, q, 409)
    shadow.unlink()
    send(a, q)
    p.unlink()
    send(a, cmd, 409, download=True)


def test_competition_and_replacement_while_generating_archive(couple, service, tmp_path, monkeypatch):
    a, b, q = couple
    c = Books(service)
    cmd = selection(q, send(a, q), 1)
    started, release = Event(), Event()
    original = Library.download

    def delay(self, ids):
        started.set()
        assert release.wait(timeout=10)
        return original(self, ids)

    monkeypatch.setattr(Library, "download", delay)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(send, a, cmd, 409, download=True)
        try:
            assert started.wait(timeout=10)
            send(a, q, 409)
            send(b, request(b.project(), a.project()), 409)
            a.post("/bibliography", {"ids": []}, 409)
            b.post("/bibliography", {"ids": []}, 409)
            select(c)  # An unrelated project is still writable.
            p = tmp_path / b.id / "project.json"
            p.write_bytes(p.read_bytes() + b" ")
        finally:
            release.set()
        assert "变化" in future.result(timeout=10)
    # Both claims were released on failure.
    send(a, q)
    select(b)


def test_full_budget_and_dense_title_hints(service, tmp_path, monkeypatch):
    books = [Books(service) for _ in range(8)]
    a = books[0]
    sources = []
    for offset, book in enumerate(books):
        sources.append(select(book, manual(book, doi=DOI)))
        file = tmp_path / book.id / "project.json"
        data = json.loads(file.read_bytes())
        (row,) = data["curated"]
        data["curated"] = [
            dict(row, id=f"bib-{i:020x}", doi=f"10.5555/layer.{offset}.{i}") for i in range(250)
        ]
        data["selected_bibliography_ids"] = [r["id"] for r in data["curated"]]
        file.write_text(json.dumps(data), encoding="utf-8")
    q = request(*sources)
    v = send(a, q)
    assert [p["count"] for p in v["projects"]] == [250] * 8
    assert v["counts"] == {"input": 2000, "groups": 2000, "conflicts": 0, "folded": 0, "similar": 2000}
    assert all(g["similar_count"] == 1999 and len(g["similar"]) == 12 for g in v["groups"])
    files = send(a, selection(q, v, *range(2000, 0, -1)), download=True)
    assert [r["DOI"] for r in json.loads(files["bibliography.csl.json"])] == [
        f"10.5555/layer.{n}.{i}" for n in range(8) for i in range(250)
    ]
    assert files["bibliography.ris"].count(b"ER  - ") == files["bibliography.enw"].count(b"%0 ") == 2000
    for key in ("MAX_LIBRARY", "MAX_TOTAL", "MAX_PROJECT"):
        with monkeypatch.context() as m:
            m.setattr(merged_library, key, 8)
            send(a, q, 409)
    file = tmp_path / books[-1].id / "project.json"
    data = json.loads(file.read_bytes())
    extra = dict(data["curated"][0], id="bib-last", doi="10.5555/last")
    data["curated"].append(extra)
    data["selected_bibliography_ids"].append(extra["id"])
    file.write_text(json.dumps(data), encoding="utf-8")
    assert "2000" in send(a, q, 409)
