"""The only lookups in these tests are the isolated synthetic seed records."""

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from molweave import library
from molweave.server import create_app
from tests.core import test_library
from tests.core.test_library import DOI, PLAN, Books, lookup

stored_lookups = test_library.sources

STORED = "/curation/stored"
PREVIEW = "/curation/preview"
SAVE = "/curation/save"
BASIS = "合成题录按印刷版署名复核"


def seed(desk, *, reverse=False):
    for source in ("openalex", "crossref") if reverse else ("crossref", "openalex"):
        p = lookup(desk, source)
    return next(r for r in p["literature"] if r["doi"] == DOI)


def draft(desk, ref):
    key = {"reference_id": ref["id"]}
    v = desk.post(STORED, key)
    option = next(item for item in v["options"] if item["source"] == "openalex")
    assert option["usable"], option["warnings"]
    return {
        **key,
        "snapshot_id": v["snapshot_id"],
        "source_index": option["index"],
        "fields": option["fields"],
        "basis": BASIS,
    }


def approve(desk, form):
    return dict(form, preview_id=desk.post(PREVIEW, form)["preview_id"], confirmed=True)


def test_offline_copy_with_no_requery_keeps_the_original_and_all_three_libraries(
    service, stored_lookups, tmp_path
):
    d = Books(service)
    strict = next(r["id"] for r in d.before["literature"] if r["eligible"]["jcr"])
    d.post("/references", {"ids": [strict]})
    original = seed(d)
    assert not original["authors"] and original["metadata_incomplete"]
    assert not original["bibliography_exportable"]
    d.post("/bibliography", {"ids": [original["id"]]}, 409)
    before = d.project()
    file = tmp_path / d.id / "project.json"
    disk = file.read_bytes()
    view = d.post(STORED, {"reference_id": original["id"]})
    assert view["expires_in"] == 600 and view["doi"] == DOI
    assert "metadata_url" not in str(view) and "search_terms" not in str(view)
    first, second = view["options"]
    assert first["source"] == "crossref" and not first["usable"] and first["warnings"]
    assert first["date_precision"] == "month" and first["fields"]["date"] == "2014-03"
    assert second["source"] == "openalex" and second["usable"], second
    assert second["date_precision"] == "year" and second["fields"]["date"] == "2014"
    assert second["fields"]["authors"] == ["甲 测试", "乙 测试"]
    assert "authors" in second["differences"] and "date" in second["differences"]
    form = draft(d, original)
    form["fields"].update(authors=["测试甲", "测试乙"], pages="", article_number="010301")
    ticket = approve(d, form)
    assert file.read_bytes() == disk
    after = d.post(SAVE, ticket)
    d.post(SAVE, ticket, 409)
    (book,) = after["curated"]
    assert book["sources"] == ["openalex", "manual"]
    assert not book["pages"] and not book["verified"] and not book["method_verified"]
    assert not book["scie"] and not any(book["eligible"].values())
    assert book["curation"]["original"] == view["original"]
    origin = book["curation"]["stored_source"]
    assert origin["fields"] == second["fields"] and origin["index"] == 2
    assert origin["changed_fields"] == ["authors", "pages", "article_number"]
    selected = {k: second[k] for k in ("index", "source", "mode", "searched_at", "fields")}
    expected = json.dumps(selected, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert origin["source_sha256"] == sha256(expected.encode()).hexdigest()
    assert after["literature"] == before["literature"] and after["selected_literature_ids"] == [strict]
    assert (
        not after["selected_bibliography_ids"] and after["search_history"] == before["search_history"]
    )
    assert (
        ticket["preview_id"] not in file.read_text() and ticket["snapshot_id"] not in file.read_text()
    )
    assert BASIS.encode() not in b"".join(d.archive().values())
    d.post("/references", {"ids": [book["id"]]}, 404)
    d.post(STORED, {"reference_id": original["id"]}, 409)
    d.post("/bibliography", {"ids": [book["id"]]})
    files = d.archive()
    assert json.loads(files["bibliography/records.json"]) == [book]
    assert [r["id"] for r in json.loads(files["metadata/evidence.json"])] == [strict]
    for name in ("report.md", "report.html"):
        assert "本机已存来源第 2 条 OpenAlex" in files[name].decode()
        assert "署名、页码、文章号" in files[name].decode()
    for ext in ("ris", "enw", "csl.json"):
        name = "bibliography." + ext
        data = files["bibliography/" + name]
        assert d.client.get(d.path + "/" + name).content == data
        assert BASIS.encode() not in data and b"source_sha256" not in data
        assert DOI.encode() in data and b"010301" in data
        assert data.index("测试甲".encode()) < data.index("测试乙".encode())
        assert DOI.encode() not in files["references/references." + ext]
    assert json.loads(data)[0]["issued"]["date-parts"] == [[2014]]
    assert stored_lookups == [("crossref", DOI), ("openalex", DOI)]


def test_draft_cannot_mix_snapshots_approvals_fields_or_evidence(service, stored_lookups):
    d = Books(service)
    ref = seed(d)
    old = d.project()
    key = {"reference_id": ref["id"]}
    d.post(STORED, {"reference_id": next(r["id"] for r in old["literature"] if r["verified"])}, 422)
    d.post(STORED, dict(key, source="openalex"), 422)
    d.post(STORED, dict(key, plan_id="wrong"), 409)
    form = draft(d, ref)
    for change in (
        {"reference_id": None},
        {"source_index": 1},
        {"source_index": 0},
        {"source_index": 3},
        {"source_index": True},
        {"source_index": None},
        {"snapshot_id": None},
        {"source_index": "2"},
        {"comparison_id": "forbidden"},
        {"basis": " "},
        {"fields": dict(form["fields"], doi="10.5555/other")},
        {"fields": {k: v for k, v in form["fields"].items() if k != "pages"}},
        {"fields": dict(form["fields"], rankings={})},
        {"stored_source": {"source": "crossref"}},
        {"source_sha256": "a" * 64},
        {"use_openalex_key": False},
    ):
        d.post(PREVIEW, form | change, 422)
    d.post(
        PREVIEW,
        {**key, "fields": form["fields"], "basis": BASIS, "comparison_id": form["snapshot_id"]},
        409,
    )
    d.post(PREVIEW, dict(form, snapshot_id="1" * 32), 409)
    second = Books(service)
    assert seed(second)["id"] == ref["id"]
    second.post(PREVIEW, form, 409)
    t = approve(d, form)
    d.post(SAVE, dict(t, confirmed=False), 403)
    d.post(SAVE, t, 409)
    t = approve(d, form)
    d.post(SAVE, dict(t, snapshot_id=draft(d, ref)["snapshot_id"]), 409)
    d.post(SAVE, t, 409)
    t = approve(d, form)
    d.post(SAVE, dict(t, fields=dict(form["fields"], title="另一个合成题名")), 409)
    d.post(SAVE, t, 409)
    t = approve(d, form)
    later = approve(d, dict(form, basis="另一依据"))
    d.post(SAVE, t, 409)
    d.post(SAVE, dict(later, source_index=1), 422)
    d.post(SAVE, later, 409)
    assert d.project() == old


@pytest.mark.parametrize("event", ["edit", "sequence", "source", "new-search", "expiry"])
def test_stale_stored_version_is_never_used(service, stored_lookups, tmp_path, monkeypatch, event):
    d = Books(service)
    ref = seed(d)
    form = draft(d, ref)
    ticket = approve(d, form)
    file = tmp_path / d.id / "project.json"
    if event == "expiry":
        now = library.time.monotonic()
        from types import SimpleNamespace

        monkeypatch.setattr(library, "time", SimpleNamespace(monotonic=lambda: now + 601))
    elif event == "new-search":
        lookup(d, "openalex")
    else:
        p = json.loads(file.read_bytes())
        r = next(r for r in p["literature"] if r["doi"] == DOI)
        if event == "edit":
            r["volume"] = "12"
        elif event == "sequence":
            r["source_records"].reverse()
        else:
            r["source_records"][1]["metadata_incomplete"] = True
        # Defeat a revision-only check by deliberately retaining the modification timestamp.
        file.write_text(json.dumps(p))
    disk = file.read_bytes()
    d.post(SAVE, ticket, 409)
    d.post(PREVIEW, form, 409)
    assert file.read_bytes() == disk


def test_saved_selection_remove_reuse_and_restart(service, stored_lookups, tmp_path):
    d = Books(service, "仅限当前项目示例名")
    ref = seed(d, reverse=True)
    assert ref["bibliography_exportable"]
    d.post("/bibliography", {"ids": [ref["id"]]})
    form = draft(d, ref)
    v = d.post(PREVIEW, form)
    assert "取消" in str(v["warnings"])
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1", client=("127.0.0.1", 4081)) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        d.client = c
        d.post(PREVIEW, form, 409)
        d.post(SAVE, {**form, "preview_id": v["preview_id"], "confirmed": True}, 409)
        ready = d.save(draft(d, ref))
        assert not ready["selected_bibliography_ids"]
        (book,) = ready["curated"]
        assert not book["curation"]["stored_source"]["changed_fields"]
        d.post("/bibliography", {"ids": [book["id"]]})
    d.client = service[0]
    assert d.project()["curated"] == [book]
    assert json.loads(d.archive()["bibliography/records.json"]) == [book]
    other = Books(service)
    options = other.post("/curation/reuse/list", {"source_project_id": d.id})
    copied = next(r for r in options["records"] if r["doi"] == DOI)
    assert copied["curation"] == {"kind": "reused"} and copied["sources"] == [
        "openalex",
        "manual",
        "reuse",
    ]
    assert not any(t in str(options) for t in (d.id, BASIS, "stored_source", "仅限当前项目示例名"))
    remove = {"reference_id": book["id"], "confirmed": True}
    reverted = d.post("/curation/remove", remove)
    assert not reverted["curated"] and not reverted["selected_bibliography_ids"]
    assert ref == next(r for r in reverted["literature"] if r["doi"] == DOI)
    new = d.save(draft(d, ref))
    assert new["curated"][0]["id"] != book["id"]
    d.post("/curation/remove", remove, 404)
    assert d.project() == new


def test_concurrent_save_writes_exactly_one_copy(service, stored_lookups):
    d = Books(service)
    ticket = approve(d, draft(d, seed(d)))

    def save(_id):
        response = d.client.post(d.path + SAVE, json=dict(ticket, plan_id=PLAN))
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, range(2))) == [200, 409]
    assert len(d.project()["curated"]) == 1


def test_incomplete_display_and_confirmed_copies_never_echo_hidden_notes(
    service, stored_lookups, tmp_path
):
    d = Books(service)
    ref = seed(d)
    file = tmp_path / d.id / "project.json"
    p = json.loads(file.read_bytes())
    source = next(r for r in p["literature"] if r["id"] == ref["id"])
    source["source_records"][0].update(title="mailto:test@example.invalid", language="unknown")
    source["source_records"][1].update(user_note="TEST-PRIVATE-NOTE", title_hits=["TEST-SEARCH-HIT"])
    file.write_text(json.dumps(p))
    view = d.post(STORED, {"reference_id": ref["id"]})
    assert not view["options"][0]["fields"]["title"]
    copy = d.save(draft(d, ref))["curated"][0]
    assert "source_records" not in view and copy["source_records"] == []
    for result in (view, copy):
        for private in (
            "test@example.invalid",
            "TEST-PRIVATE-NOTE",
            "TEST-SEARCH-HIT",
            "metadata_url",
        ):
            assert private not in str(result)
    assert len(stored_lookups) == 2


def test_self_contained_copy_survives_plan_switch_but_corrupt_origin_does_not_export(
    service, stored_lookups, tmp_path
):
    d = Books(service)
    ref = seed(d)
    selected = d.save(draft(d, ref))
    (copy,) = selected["curated"]
    other = next(r["id"] for r in selected["plans"] if r["id"] != PLAN)
    view = d.post("/select/preview", {"plan_id": other})
    switched = d.post(
        "/select", {"plan_id": other, "preview_id": view["preview_id"], "confirmed": True}
    )
    assert not switched["curated"] and BASIS not in str(switched)
    returned = d.post("/select")
    assert returned["curated"] == [copy] and not returned["selected_bibliography_ids"]
    assert not any(r["doi"] == DOI for r in returned["literature"])
    d.post("/bibliography", {"ids": [copy["id"]]})
    assert json.loads(d.archive()["bibliography/records.json"]) == [copy]
    file = tmp_path / d.id / "project.json"
    p = json.loads(file.read_bytes())
    p["curated"][0]["curation"]["stored_source"]["fields"]["authors"].reverse()
    file.write_text(json.dumps(p))
    for ext in ("ris", "enw", "csl.json"):
        assert d.client.get(d.path + "/bibliography." + ext).status_code == 422
    d.post("/export", {}, 422)
    assert not d.post("/curation/remove", {"reference_id": copy["id"], "confirmed": True})["curated"]
    assert len(stored_lookups) == 2


def test_complete_date_and_language_after_reuse_and_combined_export(service, stored_lookups):
    from molweave import bibliography

    source = Books(service, "隔离的合成题录源项目")
    original = seed(source)
    form = draft(source, original)
    form["fields"].update(date="2022-11-07", language="en", article_number="010301", pages="")
    (book,) = source.save(form)["curated"]
    assert book["date"] == "2022-11-07" and book["language"] == "en"
    target = Books(service)
    key = {"source_project_id": source.id}
    version = target.post("/curation/reuse/list", key)
    picked = next(row for row in version["records"] if row["doi"] == DOI)
    choice = {**key, "ids": [picked["id"]]}
    ticket = target.post("/curation/reuse/preview", choice)
    saved = target.post(
        "/curation/reuse", {**choice, "preview_id": ticket["preview_id"], "confirmed": True}
    )
    assert not saved["selected_bibliography_ids"] and not saved["selected_literature_ids"]
    assert saved["curated"][0]["curation"]["kind"] == "reused"
    other = target.save(
        {
            "basis": BASIS,
            "fields": {**test_library.CITATION, "date": "2014-03", "pages": "13-16", "language": "zh"},
        }
    )
    target.post("/bibliography", {"ids": [item["id"] for item in other["curated"]]})
    files = target.archive()
    assert not json.loads(files["metadata/evidence.json"])
    for ext in ("ris", "enw", "csl.json"):
        name = "bibliography." + ext
        data = files["bibliography/" + name]
        assert data == target.client.get(target.path + "/" + name).content
        assert all(
            value.encode() not in data
            for value in (source.id, BASIS, "stored_source", "source_records", "隔离的合成题录源项目")
        )
        rows = bibliography.parse(bibliography.decode_text(data))["records"]
        assert len(rows) == 2
        by_date = {r["date"]: r for r in rows}
        reused, manual = by_date["2022-11-07"], by_date["2014-03"]
        assert (
            reused["language"] == "en" and reused["doi"] == DOI and reused["article_number"] == "010301"
        )
        assert manual["language"] == "zh" and manual["pages"] == "13-16"
        assert not any(r.get("verified") or r.get("scie") for r in rows)
    assert source.project()["curated"] == [book]
    assert stored_lookups == [("crossref", DOI), ("openalex", DOI)]
