"""Synthetic local WoS-style teaching data. No database or external EndNote process."""

import json

import pytest
from fastapi.testclient import TestClient

from molweave import bibliography
from molweave.consent import Previews
from molweave.server import create_app
from tests.bibliography.test_wos import OTHER, PRIVATE, RECORD, REVIEW, file
from tests.core.test_discovery import Desk
from tests.core.test_import_review import IMPORT, VIEW, batch, checked, confirm

A = RECORD.replace("PD ", PRIVATE + "\nPD ")
B = REVIEW.replace("Díaz, R", "Díaz, R\n   赵, 甲")
UNSELECTED = REVIEW.replace("Fictional study of", "UNSELECTED-TEST-SAMPLE")
DIFFERENT = RECORD.replace("氩原子", "DIFFERENT-TITLE")
TEXT = file(A, OTHER, B, UNSELECTED, DIFFERENT)


def imported(project):
    return [r for r in project["literature"] if r.get("import_format") == "wos"]


def test_reviewed_selection_three_formats_restart_and_report(service, tmp_path):
    d = Desk(service)
    before = d.read()
    body = batch(d, TEXT)
    current = d.send(VIEW, body)
    assert current["format"] == "wos" and current["source"] == "import"
    assert current["total"] == 5 and current["selected_indices"] == [1, 3, 4, 5]
    assert (current["skipped"], current["merged"], current["added"]) == (1, 1, 3)
    first, book, third, _, dup = current["items"]
    assert first["authors"] == ["Zhang, Qing", "Zhang, Lan", "Müller, Ana"] and first["date"] == "2025"
    assert (
        first["issns"] == [first["print_issn"], first["electronic_issn"]] == ["1234-5679", "2049-3630"]
    )
    assert not book["accepted"] and book["issns"] == [] and not book["print_issn"] and book["warnings"]
    assert third["document_type"] == "review" and third["pages"] == "S001-S009"
    assert dup["duplicate_of"] == 1 and "题名" in str(dup["warnings"])
    assert "THROW" not in str(current) and "OMIT-BOOK" not in str(current)
    explicit = batch(d, TEXT, format="wos", source="import", selected_indices=[3, 1])
    subset = d.send(VIEW, explicit)
    assert subset["selected_indices"] == [1, 3] and subset["added"] == subset["exportable"] == 2
    assert d.read() == before
    d.send(IMPORT, confirm(body, current), 409)
    cmd = confirm(explicit, subset)
    saved = d.send(IMPORT, cmd)
    d.send(IMPORT, cmd, 409)
    assert not saved["selected_literature_ids"] and not saved["selected_bibliography_ids"]
    rows = imported(saved)
    assert len(rows) == 2
    for row in rows:
        assert row["sources"] == ["import"] and not row["upstreams"] and row["coverage"] == "candidate"
        assert not any(row["eligible"].values())
        assert not any(row[k] for k in ("scie", "verified", "method_verified", "metadata_verified"))
        assert row["rankings"] == {"jcr": [], "cas": []}
        assert not row["keywords"] and not row["classifications"] and not row["source_id"]
        (source,) = row["source_records"]
        assert (
            source["source"] == "import"
            and source["mode"] == "import"
            and source["import_format"] == "wos"
        )
        if row["doi"]:
            assert source["print_issn"] == "1234-5679" and source["electronic_issn"] == "2049-3630"
        d.send("/references", {"ids": [row["id"]]}, 422)
    (history,) = saved["search_history"]
    assert history["format"] == "wos" and history["sources"] == ["import"] and history["review_items"]
    assert history["returned"] == history["added"] == 2 and not history["merged"]
    assert not {"items", "selected_indices", "skipped", "received"} & history.keys()
    d.read("/bibliography.ris", 404)
    saved = d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in rows]))
    files = d.archive()
    assert json.loads(files["metadata/searches.json"]) == [history]
    assert not json.loads(files["metadata/evidence.json"])
    for suffix in ("md", "html"):
        report = files["report." + suffix].decode()
        assert "Web of Science" in report and "按所选导入 2 条" in report
    for data in [d.read(), (tmp_path / saved["id"] / "project.json").read_bytes(), *files.values()]:
        for marker in (
            "THROW",
            "912347895642",
            "OMIT-BOOK",
            "DIFFERENT-TITLE",
            "UNSELECTED-TEST-SAMPLE",
            subset["preview_id"],
            subset["request_sha256"],
        ):
            assert marker.encode() not in data
    stale = checked(d, body)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8943", client=("127.0.0.1", 2308)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        assert c.post(d.base + IMPORT, json=stale).status_code == 409
        restored = c.get(d.base).json()
        assert (
            imported(restored) == rows
            and restored["selected_bibliography_ids"] == saved["selected_bibliography_ids"]
        )
        for ext in ("ris", "enw", "csl.json"):
            name = "bibliography." + ext
            data = c.get(d.base + "/" + name).content
            assert files["bibliography/" + name] == data
            text = data.decode("utf-8-sig")
            if ext == "enw":
                assert "%] 010301" in text and "%@ 2049-3630" in text
            if ext == "ris":
                assert "C7  - 010301" in text and "SN  - 2049-3630" in text
            parsed = bibliography.parse_items(text)
            assert parsed["skipped"] == 0 and parsed["total"] == 2
            for row in parsed["records"]:
                expected = next(r for r in rows if r["title"] == row["title"])
                for field in (
                    "authors",
                    "title",
                    "journal",
                    "language",
                    "date",
                    "year",
                    "doi",
                    "issns",
                    "volume",
                    "issue",
                    "pages",
                    "article_number",
                ):
                    assert row[field] == expected[field], (ext, field)
            reread = c.post(d.base + VIEW, json=batch(d, text)).json()
            assert (
                reread["added"] == 0
                and reread["merged"] == 2
                and all(r["existing"] for r in reread["items"])
            )


@pytest.mark.parametrize("fmt", ["wos", "auto"])
def test_no_legacy_or_unreviewed_commit(service, fmt):
    d = Desk(service)
    before = d.read()
    legacy = dict(d.plan, format=fmt, text=TEXT)
    d.send(IMPORT, legacy, 403)
    d.send(VIEW, legacy, 403)
    new = batch(d, TEXT, format=fmt, selected_indices=[1])
    command = checked(d, new)
    d.send(IMPORT, dict(legacy, preview_id=command["preview_id"], consent=True), 403)
    d.send(IMPORT, command, 409)
    d.send(IMPORT, dict(new, consent=True), 403)
    d.send(IMPORT, new, 403)
    assert d.read() == before


def test_preview_is_scoped_selection_conditions_and_expiry(service, monkeypatch):
    a = Desk(service)
    b = Desk(service)
    before = a.read()
    body = batch(a, TEXT, selected_indices=[3])
    for change, code in [
        ({"text": TEXT.replace("THROW", "ignored-change")}, 409),
        ({"source": "import"}, 409),
        ({"source": "cnki"}, 422),
        ({"format": "wos"}, 409),
        ({"selected_indices": [1]}, 409),
        ({"selected_indices": [2]}, 422),
        ({"consent": False}, 403),
        ({"plan_id": "other"}, 409),
        ({"selected_indices": [3, 3]}, 422),
        ({"selected_indices": [True]}, 422),
        ({"selected_indices": [6]}, 422),
    ]:
        command = checked(a, body)
        a.send(IMPORT, command | change, code)
        a.send(IMPORT, command, 409)
    wrong = checked(a, body)
    b.send(IMPORT, wrong, 409)
    a.send(IMPORT, wrong, 409)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        a.send(IMPORT, checked(a, body), 409)
    command = checked(a, body)
    a.send(VIEW, dict(body, text=TEXT[:-3]), 422)
    a.send(IMPORT, command, 409)
    assert a.read() == before
    stale = checked(a, body)
    new = next(plan for plan in a.project["plans"] if plan["id"] != a.plan["plan_id"])
    changed = a.send("/select", {"plan_id": new["id"]})
    a.send(IMPORT, stale, 409)
    assert not imported(changed) and not imported(json.loads(a.read()))


def test_same_doi_select_later_original_and_preserve_saved_choices(service):
    d = Desk(service)
    pick = batch(d, TEXT, selected_indices=[5])
    v = d.send(VIEW, pick)
    assert v["items"][4]["duplicate_of"] == 1 and v["items"][4]["status"] == "add" and v["added"] == 1
    chosen = d.send(IMPORT, confirm(pick, v))
    (r,) = imported(chosen)
    assert "DIFFERENT-TITLE" in r["title"] and len(r["source_records"]) == 1
    assert all("第 1 条" not in w for w in chosen["search_history"][-1]["warnings"])
    d.send("/bibliography", dict(d.plan, ids=[r["id"]]))
    old = d.read("/bibliography.ris")
    incoming = batch(d, file(A))
    view = d.send(VIEW, incoming)
    assert view["items"][0]["existing"] and "题名" in str(view["items"][0]["warnings"])
    assert view["merged"] == 1 and view["added"] == 0
    saved = d.send(IMPORT, confirm(incoming, view))
    (merged,) = imported(saved)
    assert (
        merged["title"] == r["title"] and len(merged["source_records"]) == 2 and not merged["verified"]
    )
    assert saved["selected_bibliography_ids"] == [r["id"]]
    conflict = batch(d, file(RECORD.replace("2025", "1999")))
    refused = d.send(VIEW, conflict)
    assert refused["blocked"] and "日期" in str(refused["items"][0]["warnings"])
    d.send(IMPORT, confirm(conflict, refused), 409)
    assert d.read("/bibliography.ris") != b"" and b"DIFFERENT-TITLE" in old


def test_missing_or_incomplete_byline_is_not_exportable(service):
    d = Desk(service)
    body = batch(d, file(REVIEW.replace("AU Díaz, R", PRIVATE), RECORD.replace("   Müller, A\n", "")))
    view = d.send(VIEW, body)
    assert view["accepted"] == 2 and not view["exportable"]
    assert all(row["metadata_incomplete"] for row in view["items"])
    p = d.send(IMPORT, confirm(body, view))
    d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in imported(p)]), 409)
    d.read("/bibliography.enw", 404)


def test_invalid_group_and_empty_import_preserve_state(service):
    d = Desk(service)
    before = d.read()
    body = batch(d, file(OTHER, REVIEW.replace("AU Díaz, R", "CA Example Team")))
    view = d.send(VIEW, body)
    assert view["skipped"] == 2 and not view["selected_indices"] and not view["accepted"]
    assert not any(i["issns"] or i["title"] for i in view["items"])
    d.send(IMPORT, dict(confirm(body, view), selected_indices=[2]), 422)
    assert d.read() == before


def test_batch_limit_does_not_allow_suffix_loss_or_selection_renumbering(service):
    d = Desk(service)
    body = batch(d, file(*(REVIEW.replace("α-Al₂O₃", f"sample {i}") for i in range(1, 501))))
    view = d.send(VIEW, body)
    assert view["added"] == 500 and view["total"] == 500
    d.send(VIEW, dict(body, text=body["text"].replace("\nEF", "\n" + OTHER + "\nEF")), 422)
    selection = checked(d, dict(body, selected_indices=[500, 1]))
    p = d.send(IMPORT, selection)
    assert [r["title"].split()[-1] for r in imported(p)] == ["1", "500"]
    assert p["search_history"][-1]["returned"] == 2


def test_same_doi_one_issn_different_labels_are_not_interchangeable(service):
    d = Desk(service)
    one = RECORD.replace("EI 2049-3630\n", "")
    view = d.send(VIEW, batch(d, file(one, one.replace("SN ", "EI "))))
    a, b = view["items"]
    assert a["issns"] == b["issns"] == ["1234-5679"]
    assert b["duplicate_of"] == 1 and "印刷或电子刊号" in str(b["warnings"])
