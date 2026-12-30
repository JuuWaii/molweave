"""Read a synthetic deposit, review a copy and read back three real downloads after restart."""

import json
from copy import deepcopy
from http.client import HTTPConnection

from molweave import bibliography, search_returns
from molweave.cnjournals import _online as domestic
from molweave.literature import doi
from tests.core.test_instances import request, server
from tests.core.test_library import PLAN, Books
from tests.core.test_report_check import inspect, original, unpack

DOI = "10.5555/mw-synthetic-byline-92"
NAMES = ["示例" + marker for marker in "甲乙丙丁戊己"]
NUMBER = "001357"
OMITTED = "FILTERED-TEST-CANARY"
PREVIEW, SAVE = "/curation/preview", "/curation/save"


def deposit():
    # Entirely fictional entry. Use a real directory title/ISSN only for domestic routing.
    return {
        "title": ["Synthetic silicon cell for byline review"],
        "type": "journal-article",
        "DOI": DOI,
        "published-print": {"date-parts": [[2025, 3]]},
        "container-title": ["Acta Physica Sinica"],
        "ISSN": ["1000-3290"],
        "volume": "9",
        "issue": "2",
        "page": NUMBER,
        "author": [
            *({"family": value, "affiliation": [{"name": OMITTED}]} for value in NAMES),
            {"name": "<script>" + OMITTED + "</script>"},
        ],
    }


def candidate(p):
    return next(r for r in p["literature"] if r["doi"] == DOI)


def query(d, monkeypatch):
    calls = []

    def fake(_params):
        calls.append(True)
        return [deposit()]

    monkeypatch.setattr(domestic, "_request_crossref", fake)
    fields = {
        "sources": ["cn_crossref"],
        "terms": ["silicon"],
        "date_from": "2025-01-01",
        "date_to": "2025-12-31",
    }
    v = d.post("/literature/preview", fields)
    assert not calls
    p = d.post("/literature", dict(fields, online=True, consent=True, preview_id=v["preview_id"]))
    assert calls == [True] and OMITTED not in str(p)
    return p


def correction(ref):
    return {
        "reference_id": ref["id"],
        "fields": {
            **{k: ref[k] for k in ("title", "journal", "date", "doi")},
            "authors": NAMES,
            "pages": "",
            "article_number": NUMBER,
        },
        "basis": f"合成示范 DOI {DOI} 已逐行核对署名及文章号",
    }


def get_bytes(port, path):
    conn = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200
        return response.read()
    finally:
        conn.close()


def check_files(files):
    for suffix, author, number, pages in [
        ("enw", "%A ", "%] ", ("%P ",)),
        ("ris", "AU  - ", "C7  - ", ("SP  - ", "EP  - ")),
    ]:
        text = files[suffix].decode()
        lines = text.splitlines()
        assert [s[len(author) :] for s in lines if s.startswith(author)] == NAMES
        assert [s for s in lines if s.startswith(number)] == [number + NUMBER]
        assert not any(s.startswith(pages) for s in lines)
        (row,) = bibliography.parse(text)["records"]
        assert row["authors"] == NAMES and row["doi"] == DOI
        assert not row.get("pages") and row["article_number"] == NUMBER and row["date"] == "2025-03"
    (item,) = json.loads(files["csl.json"])
    assert item["author"] == [{"literal": n} for n in NAMES] and item["DOI"] == DOI
    assert "page" not in item and item["number"] == NUMBER
    assert item["issued"]["date-parts"] == [[2025, 3]]
    for data in files.values():
        assert all(
            s not in data
            for s in (OMITTED.encode(), b"byline_review", b"name_only", "逐行核对".encode())
        )


def test_review_original_and_reopen_through_loopback(service, tmp_path, monkeypatch):
    d = Books(service)
    project = query(d, monkeypatch)
    ref = candidate(project)
    hint = {
        "status": "partial",
        "total": 7,
        "kept": 6,
        "issues": [{"position": 7, "reason": "name_only"}],
    }
    assert ref["authors"] == NAMES and ref["byline_review"] == hint
    assert ref["source_records"][0]["byline_review"] == hint
    assert ref["metadata_incomplete"] and not ref["bibliography_exportable"]
    d.post("/bibliography", {"ids": [ref["id"]]}, 409)
    form = correction(ref)
    for change in (
        {"fields": {key: val for key, val in form["fields"].items() if key != "authors"}},
        {"fields": dict(form["fields"], authors=[NAMES[0] + "\nAU  - injected"])},
        {"fields": dict(form["fields"], byline_review=hint)},
        {"basis": ""},
        {"basis": "https://example.invalid/"},
    ):
        d.post(PREVIEW, form | change, 422)
    v = d.post(PREVIEW, form)
    assert v["record"]["curation"]["original"]["pages"] == NUMBER
    assert v["record"]["article_number"] == NUMBER and not v["record"]["pages"]
    action = dict(form, confirmed=True, preview_id=v["preview_id"])
    d.post(SAVE, dict(action, confirmed=False), 403)
    d.post(SAVE, dict(action, fields={k: v for k, v in form["fields"].items() if k != "pages"}), 409)
    assert d.project() == project
    v = d.post(PREVIEW, form)
    result = d.post(SAVE, dict(action, preview_id=v["preview_id"]))
    d.post(SAVE, dict(action, preview_id=v["preview_id"]), 409)
    assert result["literature"] == project["literature"]
    assert result["search_history"] == project["search_history"]
    assert not result["selected_bibliography_ids"]
    (copy,) = result["curated"]
    assert copy["authors"] == NAMES and "byline_review" not in str(copy)
    assert copy["rankings"] == {"jcr": [], "cas": []} and not any(copy["eligible"].values())
    assert copy["bibliography_exportable"] and not any(
        copy[k] for k in ("verified", "scie", "method_verified")
    )
    d.post("/references", {"ids": [copy["id"]]}, 404)
    d.post("/bibliography", {"ids": [copy["id"]]})
    files = {
        ext: d.client.get(d.path + "/bibliography." + ext).content for ext in ("enw", "ris", "csl.json")
    }
    check_files(files)
    package = original(d.client, d.path)
    assert inspect(d.client, package)["counts"]["bibliography"] == 1
    parts = unpack(package)
    assert OMITTED.encode() not in b"".join(parts.values())
    assert b"byline_review" not in parts[search_returns.FILE]
    assert all(parts["bibliography/bibliography." + ext] == raw for ext, raw in files.items())
    root = tmp_path / d.id
    assert not any(OMITTED.encode() in f.read_bytes() for f in root.rglob("*") if f.is_file())
    manifest = root / "project.json"
    before = manifest.read_bytes()
    with server(tmp_path, tmp_path / "restart.log") as (_, port):
        saved = request(port, d.path)
        assert candidate(saved)["byline_review"] == hint and saved["curated"] == [copy]
        assert saved["selected_bibliography_ids"] == [copy["id"]]
        loaded = {ext: get_bytes(port, d.path + "/bibliography." + ext) for ext in files}
        assert loaded == files
        check_files(loaded)
        assert manifest.read_bytes() == before
        token = request(port, "/api/bootstrap")["token"]
        restored = request(
            port,
            d.path + "/curation/remove",
            {"plan_id": PLAN, "reference_id": copy["id"], "confirmed": True},
            token,
        )
        assert (
            candidate(restored)["byline_review"] == hint and not restored["selected_bibliography_ids"]
        )
        assert not restored["curated"]
    assert OMITTED not in (tmp_path / "restart.log").read_text("utf-8")


def test_legacy_and_inconsistent_receipts_never_invent_an_explanation(service, tmp_path, monkeypatch):
    d = Books(service)
    project = query(d, monkeypatch)
    file = tmp_path / d.id / "project.json"
    stored = json.loads(file.read_bytes())
    row = candidate(stored)
    source = row["source_records"][0]
    source.pop("byline_review")
    row.pop("byline_review")
    stored["version"] = "0.91.0"
    for value in (
        None,
        {
            "total": 7,
            "kept": 6,
            "status": "partial",
            "issues": [{"position": 700, "reason": "name_only"}],
        },
        {"total": 7, "kept": 6, "status": "partial", "issues": [{"position": 7, "reason": OMITTED}]},
    ):
        if value:
            row["byline_review"] = source["byline_review"] = value
        raw = json.dumps(stored).encode()
        file.write_bytes(raw)
        p = d.project()
        assert file.read_bytes() == raw and p["search_history"] == project["search_history"]
        assert "byline_review" not in str(candidate(p)) and OMITTED not in str(p)
        assert candidate(p)["metadata_incomplete"] and not candidate(p)["bibliography_exportable"]
        preview = d.post(PREVIEW, correction(candidate(p)))
        assert preview["record"]["authors"] == NAMES and file.read_bytes() == raw
    exported = d.archive()
    assert OMITTED.encode() not in b"".join(exported.values())


def test_same_revision_diagnostic_change_invalidates_confirmation(service, tmp_path, monkeypatch):
    d = Books(service)
    monkeypatch.setattr(doi, "_request_doi", lambda *_: {"status": "ok", "message": deposit()})
    args = {"dois": [DOI], "source": "crossref"}
    ticket = d.post("/literature/doi/preview", args)
    ref = candidate(
        d.post("/literature/doi", dict(args, preview_id=ticket["preview_id"], consent=True))
    )
    assert ref["source_records"][0]["mode"] == "doi"
    form = correction(ref)
    v = d.post(PREVIEW, form)
    manifest = tmp_path / d.id / "project.json"
    stored = json.loads(manifest.read_bytes())
    row = candidate(stored)
    altered = deepcopy(row["byline_review"])
    altered["issues"][0]["position"] = 2
    row["byline_review"] = row["source_records"][0]["byline_review"] = altered
    manifest.write_text(json.dumps(stored), encoding="utf-8")
    before = manifest.read_bytes()
    d.post(SAVE, dict(form, confirmed=True, preview_id=v["preview_id"]), 409)
    assert not d.project()["curated"] and manifest.read_bytes() == before
    # A page and an article number may legitimately coexist. No inference or silent clearing.
    both = deepcopy(form)
    del both["fields"]["pages"]
    both["fields"]["article_number"] = "A07"
    (record,) = d.save(both)["curated"]
    assert record["pages"] == NUMBER and record["article_number"] == "A07"
    assert candidate(d.project())["byline_review"] == altered
