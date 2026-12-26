"""The local CSL path shares the citation filters but never grants verification."""

import io
import json
from datetime import date
from functools import partial
from zipfile import ZipFile

from molweave import literature
from molweave.consent import Previews
from molweave.storage import Store
from tests.core.test_discovery import Desk
from tests.core.test_workbench import archive


def payload(d, **fields):
    return dict(d.plan, source="import", format="csl-json", text=d.state["csl_example"]) | fields


def approved(d, **fields):
    params = payload(d, **fields)
    v = d.send("/literature/import/preview", params)
    return {**params, "preview_id": v["preview_id"], "consent": True}


def path(kind):
    return "/" + kind + ".csl.json"


def test_preview_is_read_only_and_bound_to_original_bytes_and_revision(service, monkeypatch):
    d = Desk(service)
    other = Desk(service)
    original = d.read()
    request = payload(d, source="auto", format="auto")
    view = d.send("/literature/import/preview", request)
    assert view["plan_id"] == request["plan_id"] and view["source"] == "import"
    assert view["format"] == "csl-json"
    assert (
        view["total"]
        == view["accepted"]
        == view["exportable"]
        == view["added"]
        == len(view["items"])
        == 2
    )
    assert not view["skipped"] and "text" not in view
    command = {**request, "preview_id": view["preview_id"], "consent": True}
    d.send("/literature/import", request, 403)
    d.send("/literature/import", dict(command, consent=False), 403)
    d.send("/literature/import/preview", command, 422)
    for change in ({"source": "auto"}, {"format": "auto"}, {"text": request["text"] + " "}):
        ticket = approved(d)
        d.send("/literature/import", ticket | change, 409)
        d.send("/literature/import", ticket, 409)
    other.send("/literature/import", approved(d), 409)
    d.send("/literature/import/preview", dict(request, plan_id="wrong"), 409)
    d.send("/literature/import/preview", dict(request, path="file.json"), 422)
    d.send("/literature/import/preview", dict(request, text='[{"ignored":"PRIVATE-CHECK"}]'), 422)
    d.send("/literature/import/preview", dict(request, text='[{"title":"one","title":"two"}]'), 422)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        d.send("/literature/import", approved(d), 409)
    assert d.read() == original
    saved = d.send("/literature/import", command)
    d.send("/literature/import", command, 409)
    assert saved["search_history"][-1]["added"] == 2
    assert not saved["selected_bibliography_ids"] and not saved["selected_literature_ids"]
    assert b"preview_id" not in d.read() and view["preview_id"].encode() not in d.read()
    stale = approved(d)
    assert d.send("/literature/import/preview", request)["added"] == 0
    d.send("/bibliography", dict(d.plan, ids=[]))
    d.send("/literature/import", stale, 409)


def test_duplicates_dropped_fields_incomplete_authors_and_archive_provenance(service):
    d = Desk(service)
    zh, en = json.loads(d.state["csl_example"])
    private = "OMIT-UNTRUSTED"
    source = dict(
        zh,
        id=private,
        URL="file:///" + private,
        source=private,
        note=private,
        rankings={"jcr": [private]},
        scie=True,
        eligible={"jcr": True},
        full_text_url=private,
        verified=True,
        keyword=private,
        author_note=private,
    )
    missing = {**en, "author": []}
    bad = {**en, "type": "software"}
    text = json.dumps([source, missing, bad, source])
    v = d.send("/literature/import/preview", payload(d, text=text))
    assert [v[k] for k in ("total", "accepted", "skipped", "added", "exportable")] == [4, 3, 1, 2, 2]
    assert private not in str(v) and v["warnings"]
    p = d.send(
        "/literature/import", dict(payload(d, text=text), preview_id=v["preview_id"], consent=True)
    )
    assert private not in str(p)
    info = p["search_history"][-1]
    assert info["format"] == "csl-json" and info["sources"] == ["import"]
    assert [info[k] for k in ("received", "returned", "skipped", "added")] == [4, 3, 1, 2]
    imported = {r["language"]: r for r in p["literature"] if r.get("import_format") == "csl-json"}
    for row in imported.values():
        assert not row["verified"] and not row["method_verified"] and not any(row["eligible"].values())
        assert row["sources"] == ["import"] and row["source_records"][0]["source_id"] == ""
        d.send("/references", {"ids": [row["id"]]}, 422)
    d.send("/bibliography", dict(d.plan, ids=[imported["en"]["id"]]), 409)
    d.read(path("bibliography"), 404)
    d.send("/bibliography", dict(d.plan, ids=[imported["zh"]["id"]]))
    files = archive(d.client, d.base)
    assert not any(private.encode() in f for f in files.values())
    assert json.loads(files["metadata/searches.json"])[-1] == info
    assert not json.loads(files["metadata/evidence.json"])
    assert b"csl-json" in files["metadata/project.json"]
    assert en["title"].encode() not in files["candidates/candidates.csl.json"]
    assert json.loads(files["bibliography/bibliography.csl.json"])[0]["author"] == zh["author"]


def test_selections_and_archives_are_independent_and_legacy_formats_unchanged(service, monkeypatch):
    d = Desk(service)
    for kind in ("references", "bibliography", "software", "../other"):
        d.read(path(kind), 404)
    first = d.send("/export", {})
    assert not first["files"]
    assert all(f["kind"] == "candidates" for f in first["csl_files"])
    assert d.client.get(first["url"] + path("references")).status_code == 404
    saved = d.send("/literature/import", approved(d))
    imported = [r for r in saved["literature"] if r.get("import_format") == "csl-json"]
    assert len(imported) == 2
    d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in imported]))
    strict = next(r for r in saved["literature"] if r["eligible"]["jcr"] and not r["eligible"]["cas"])
    cas = next(r for r in saved["literature"] if r["eligible"]["cas"])
    d.send("/references", {"scheme": "cas", "ranks": ["1", "2"], "ids": [strict["id"]]}, 422)
    for ref, scheme, ranks in [(strict, "jcr", ["Q1", "Q2"]), (cas, "cas", ["1", "2"])]:
        d.send("/references", {"scheme": scheme, "ranks": ranks, "ids": [ref["id"]]})
        snapshot = d.send("/export", {})
        assert [f["path"] for f in snapshot["files"]] == ["references.ris", "references.enw"]
        snapshots = {f["kind"]: f for f in snapshot["csl_files"]}
        assert set(snapshots) == {"bibliography", "references", "candidates"}
        with ZipFile(io.BytesIO(d.client.get(snapshot["url"]).content)) as z:
            manifest = json.loads(z.read("manifest.json"))
            assert manifest["ranking_filter"] == {"scheme": scheme, "ranks": ranks}
            for kind, f in snapshots.items():
                response = d.client.get(d.base + path(kind))
                assert (
                    response.headers["content-disposition"] == f'attachment; filename="{kind}.csl.json"'
                )
                assert response.headers["content-type"] == "application/vnd.citationstyles.csl+json"
                assert f["url"] == snapshot["url"] + path(kind) and f["path"] == kind + path(kind)
                assert response.content == z.read(f["path"]) == d.client.get(f["url"]).content
                assert f["path"].encode() in z.read("report.html") and f["path"].encode() in z.read(
                    "report.md"
                )
                items = json.loads(response.content)
                assert len(items) == manifest["csl_counts"][kind] > 0
                if kind == "references":
                    assert len(items) == 1 and items[0]["DOI"] == ref["doi"]
                    old = response.content
                elif kind == "bibliography":
                    assert [i["title"] for i in items] == [r["title"] for r in imported]
                    assert all("DOI" not in item for item in items)
                else:
                    assert ref["doi"].encode() not in response.content
            for f in snapshot["files"]:
                assert d.client.get(f["url"]).content == z.read("references/" + f["path"])
            for ext in ("ris", "enw"):
                assert d.read("/bibliography." + ext) == z.read("bibliography/bibliography." + ext)
                assert d.read("/candidates." + ext)
    # A current download cannot reuse an expired verification. An existing ZIP is a dated snapshot.
    monkeypatch.setattr(
        literature, "apply_rankings", partial(literature.apply_rankings, as_of=date(2100, 1, 1))
    )
    d.read(path("references"), 422)
    d.send("/export", {}, 422)
    assert d.client.get(snapshots["references"]["url"]).content == old
    assert len(json.loads(d.read(path("bibliography")))) == 2
    d.send("/bibliography", dict(d.plan, ids=[]))
    d.read(path("bibliography"), 404)
    assert d.client.get(snapshots["bibliography"]["url"]).status_code == 200


def test_no_blank_libraries_or_fallback_to_current_data_in_old_snapshots(service, tmp_path):
    d = Desk(service)
    store = Store(tmp_path)
    p = store.load(d.project["id"])
    p["literature"] = []
    store.save(p)
    fresh = d.send("/export", {})
    assert not fresh["csl_files"]
    files = d.archive()
    assert not any(n.endswith(".csl.json") for n in files)
    assert not json.loads(files["manifest.json"])["csl_counts"]
    for kind in ("references", "bibliography", "candidates"):
        d.read(path(kind), 404)
    d.send("/literature/import", approved(d))
    assert len(json.loads(d.read(path("candidates")))) == 2
    for name in (
        "candidates.csl.json",
        "bibliography.csl.json",
        "other.csl.json",
        "csl.json",
        "json",
        "references.json",
    ):
        assert d.client.get(fresh["url"] + "/" + name).status_code == 404


def test_same_doi_cannot_replace_verified_metadata_or_restore_proof(service):
    d = Desk(service)
    verified = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [verified["id"]]})
    before = json.loads(d.read(path("references")))[0]
    forged = dict(
        before,
        title="Synthetic conflicting citation",
        author=[{"literal": "Example"}],
        verified=True,
        ranking="Fake ranking",
        note="fake evidence",
    )
    p = d.send("/literature/import", approved(d, text=json.dumps([forged])))
    assert p["selected_literature_ids"] == [verified["id"]]
    row = next(r for r in p["literature"] if r["id"] == verified["id"])
    assert row["title"] == verified["title"] and row["authors"] == verified["authors"]
    assert row["metadata_differences"] and len(row["source_records"]) >= 2
    after = json.loads(d.read(path("references")))[0]
    assert {k: v for k, v in after.items() if k != "source"} == {
        k: v for k, v in before.items() if k != "source"
    }
