"""Synthetic journal references enter the ordinary library only by explicit preview."""

import json

import pytest

from molweave import bibliography, literature
from molweave.consent import Previews
from tests.core.test_discovery import Desk
from tests.core.test_workbench import archive

IMPORT = "/literature/import"
VIEW = IMPORT + "/preview"
DOI = "10.5555/mw-mock-journal"
ENTRY = "[14] 示例甲. 水与醚的结构（虚构）[J/OL]. 示例期刊, 1998, 1(3): e104. DOI:" + DOI


def payload(d, text=None, **overrides):
    return {
        **d.plan,
        "source": "import",
        "format": "gb-journal",
        "text": text if text is not None else d.state["journal_example"],
        **overrides,
    }


def approve(d, body):
    view = d.send(VIEW, body)
    return {**body, "consent": True, "preview_id": view["preview_id"]}


def journal_rows(p):
    return [r for r in p["literature"] if r.get("import_format") == "gb-journal"]


def test_example_preview_selection_and_three_way_readback(service, tmp_path):
    d = Desk(service)
    raw = d.state["journal_example"]
    text = bibliography.decode_text(raw.replace("\n", "\r\n").encode("gb18030"))
    assert text == raw
    suppressed = "PRIVATE-UNSUPPORTED-BOOK"
    body = payload(d, text.replace("材料练习手册", suppressed), format="auto", source="auto")
    original = d.read()
    preview = d.send(VIEW, body)
    assert preview["format"] == "gb-journal" and preview["source"] == "import"
    assert [preview[k] for k in ("total", "accepted", "skipped", "exportable", "added")] == [
        4,
        3,
        1,
        2,
        3,
    ]
    rows = preview["items"]
    assert [(r["number"], r["start_line"], r["end_line"]) for r in rows] == [
        ("2", 1, 2),
        ("5", 3, 3),
        ("8", 4, 4),
        ("9", 5, 5),
    ]
    assert rows[0]["authors"] == ["示例甲", "示例乙"]
    assert rows[0]["pages"] == "4-9" and rows[0]["volume"] == "2" and rows[0]["issue"] == "1"
    assert rows[1]["metadata_incomplete"] and rows[1]["authors"] == ["示例丙"]
    assert rows[2]["authors"] == ["EXAMPLE A"]
    assert not rows[3]["accepted"] and not rows[3]["title"] and rows[3]["year"] is None
    assert all(r["warnings"] for r in rows)
    assert "text" not in preview and suppressed not in str(preview)
    assert d.read() == original
    command = dict(body, consent=True, preview_id=preview["preview_id"])
    p = d.send(IMPORT, command)
    d.send(IMPORT, command, 409)
    assert d.send(VIEW, body)["added"] == 0
    history = p["search_history"][-1]
    assert history["kind"] == "import" and history["format"] == "gb-journal"
    assert [history[k] for k in ("received", "returned", "skipped", "added")] == [4, 3, 1, 3]
    assert history["terms"] == history["queries"] == [] and history["warnings"]
    assert not p["selected_bibliography_ids"] and not p["selected_literature_ids"]
    saved = journal_rows(p)
    assert len(saved) == 3
    for r in saved:
        assert not r["method_verified"] and not r["verified"] and not any(r["eligible"].values())
        assert not r["metadata_verified"] and not r["scie"]
        assert r["sources"] == ["import"] and not r["doi"] and r["date"] == str(r["year"])
        assert not r["source_records"][0]["source_id"]
        d.send("/references", {"ids": [r["id"]]}, 422)
    d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in saved]), 409)
    d.read("/bibliography.csl.json", 404)
    complete = [r for r in saved if r["bibliography_exportable"]]
    assert len(complete) == 2
    d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in complete]))
    files = archive(d.client, d.base)
    assert json.loads(files["metadata/searches.json"])[-1] == history
    assert not json.loads(files["metadata/evidence.json"])
    for content in (d.read(), (tmp_path / p["id"] / "project.json").read_bytes(), *files.values()):
        assert suppressed.encode() not in content
        assert preview["preview_id"].encode() not in content
    for report in ("report.md", "report.html"):
        assert "期刊引用文本" in files[report].decode()
        assert "接纳 3 条" in files[report].decode() and "跳过 1 条" in files[report].decode()
    for ext in ("ris", "enw", "csl.json"):
        filename = "bibliography." + ext
        output = d.read("/" + filename)
        assert output == files["bibliography/" + filename]
        reread = bibliography.parse(output.decode("utf-8-sig"))
        assert len(reread["records"]) == 2
        expected = {r["title"]: r for r in complete}
        for row in reread["records"]:
            for field in ("authors", "journal", "year", "volume", "issue", "pages", "doi"):
                assert row[field] == expected[row["title"]][field], (ext, field)
    assert json.loads(output)[0]["author"][0].keys() == {"literal"}


def test_consent_revision_and_format_are_bound_even_with_auto_detection(service, monkeypatch):
    d = Desk(service)
    other = Desk(service)
    original = d.read()
    body = payload(d)
    d.send(IMPORT, {**body, "format": "auto"}, 403)
    d.send(IMPORT, dict(body, consent=True), 403)
    d.send(IMPORT, dict(approve(d, body), consent=False), 403)
    d.send(IMPORT, dict(approve(d, body), consent=1), 422)
    d.send(VIEW, dict(body, api_key="TEST-NOT-A-CREDENTIAL"), 422)
    d.send(VIEW, dict(body, source="cnki"), 422)
    for mod in (
        {"format": "auto"},
        {"source": "auto"},
        {"text": body["text"] + " "},
        {"format": "csl-json", "text": d.state["csl_example"]},
    ):
        attempt = approve(d, body)
        d.send(IMPORT, attempt | mod, 409)
        d.send(IMPORT, attempt, 409)
    for endpoint in (VIEW, IMPORT):
        secret = "test-only-extra-field-name"
        assert secret not in str(d.send(endpoint, {**body, secret: 2}, 422))
        assert d.client.post(d.base + endpoint + "?query=test", json=body).status_code == 422
        assert (
            d.client.post(
                d.base + endpoint, json=body, headers={"authorization": "TEST-ONLY"}
            ).status_code
            == 422
        )
    for fmt, text, expected in (
        ("auto", '[{"broken":', 422),
        ("ris", "TY  - JOUR\nTI  - Demo\nJO  - Fixture\nPY  - 1997\nER  -\n", 409),
    ):
        ticket = approve(d, body)
        d.send(IMPORT, dict(ticket, format=fmt, text=text), expected)
        d.send(IMPORT, ticket, 409)
    other.send(IMPORT, approve(d, body), 409)
    ticket = approve(d, body)
    d.send(
        "/literature/doi", dict(d.plan, dois=[DOI], consent=True, preview_id=ticket["preview_id"]), 409
    )
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        d.send(IMPORT, approve(d, body), 409)
    assert d.read() == original
    stale = approve(d, body)
    d.send("/bibliography", dict(d.plan, ids=[]))
    d.send(IMPORT, stale, 409)


@pytest.mark.parametrize("start", ['[{"id":"broken",', "[1,2,", '{"items":[', '[{"id":"x"}]\n'])
def test_json_is_never_rescued_as_citations(service, start):
    d = Desk(service)
    for fmt in ("auto", "gb-journal", "csl-json"):
        d.send(VIEW, payload(d, start + "\n" + ENTRY, format=fmt), 422)
    assert not json.loads(d.read())["search_history"]


def test_protected_doi_and_no_accepted_rows(service):
    d = Desk(service)
    verified = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [verified["id"]]})
    strict_export = d.read("/references.csl.json")
    dup = ENTRY.replace(DOI, verified["doi"])
    before = d.read()
    blocked = d.send(VIEW, payload(d, dup))
    assert blocked["accepted"] == blocked["added"] == 0 and blocked["skipped"] == 1
    assert "保留" in str(blocked["items"][0]["warnings"])
    request = approve(d, payload(d, dup))
    d.send(IMPORT, request, 422)
    d.send(IMPORT, request, 409)
    assert d.read() == before
    mixed = payload(d, dup + "\n" + d.state["journal_example"])
    project = d.send(IMPORT, approve(d, mixed))
    assert project["selected_literature_ids"] == [verified["id"]]
    assert project["search_history"][-1]["skipped"] == 2
    assert d.read("/references.csl.json") == strict_export
    assert next(r for r in project["literature"] if r["id"] == verified["id"]) == verified


def test_user_attestation_is_not_replaced_by_pasted_conflict(service, monkeypatch):
    d = Desk(service)
    fixture = {
        "DOI": DOI,
        "title": ["Synthetic study of water"],
        "type": "journal-article",
        "volume": "1",
        "page": "9-12",
        "container-title": ["Example Journal"],
        "author": [{"family": "Fixture"}],
        "published": {"date-parts": [[2026, 2, 1]]},
    }
    monkeypatch.setattr(literature.online, "_request", lambda params: [fixture])
    project = d.send("/literature", d.query(terms=["water"], sources=["crossref"]))
    r = next(row for row in project["literature"] if row["doi"] == DOI)
    reviewed = d.send(
        "/review",
        dict(
            d.plan,
            reference_id=r["id"],
            doi=DOI,
            source_url="https://example.org/article",
            locator="TEST reading 2.1",
            method="wB97XD",
            basis="6-31++G(d,p)",
            relevance="Synthetic method check only",
            confirmed=True,
        ),
    )
    dup = payload(d, ENTRY + "\n" + d.state["journal_example"])
    project = d.send(IMPORT, approve(d, dup))

    def get_record(p):
        return next(row for row in p["literature"] if row["id"] == r["id"])

    assert get_record(project)["user_review"] and get_record(project) == get_record(reviewed)


def test_duplicates_incomplete_metadata_and_explicit_correction(service):
    d = Desk(service)
    text = (
        ENTRY
        + "\n"
        + ENTRY.replace("[14]", "[21]").replace("水与醚", "水和醚").replace(DOI, DOI.upper())
    )
    preview = d.send(VIEW, payload(d, text))
    assert preview["accepted"] == 2 and preview["added"] == 1
    first, dup = preview["items"]
    assert first["doi"] == dup["doi"] == DOI and "重复" in str(dup["warnings"])
    p = d.send(IMPORT, approve(d, payload(d, text)))
    (row,) = journal_rows(p)
    assert row["title"] == first["title"] and row["metadata_differences"]
    assert len(row["source_records"]) == 2 and not row["method_verified"]
    saved = d.send(IMPORT, approve(d, payload(d)))
    missing = next(row for row in journal_rows(saved) if row["metadata_incomplete"])
    correction = dict(
        d.plan, reference_id=missing["id"], fields={"volume": "3"}, basis="虚构示例，仅演示核对"
    )
    d.send("/curation/preview", correction, 422)
    correction["fields"] = {
        k: missing[k] for k in ("title", "journal", "date", "volume", "issue", "pages")
    }
    correction["fields"]["authors"] = ["示例丙", "示例丁"]
    view = d.send("/curation/preview", correction)
    after = d.send("/curation/save", dict(correction, confirmed=True, preview_id=view["preview_id"]))
    (item,) = after["curated"]
    assert not item["verified"] and not any(item["eligible"].values())
    assert after["literature"] == saved["literature"]
    d.send("/bibliography", dict(d.plan, ids=[item["id"]]))
    assert json.loads(d.read("/bibliography.csl.json"))[0]["author"] == [
        {"literal": "示例丙"},
        {"literal": "示例丁"},
    ]


def test_article_numbers_are_text_and_pages_stay_separate(service):
    d = Desk(service)
    text = """[4] 示例甲. 氧化物测试甲[J]. 示例期刊, 1997, 3(2): 010301.
[8] 示例乙. 氧化物测试乙[J]. 示例期刊, 1997, 3(4): 033101.
[23] 示例丙. 氧化物测试丙[J]. 示例期刊, 1997, 3(5): 123."""
    bare = d.send(VIEW, payload(d, text))
    assert bare["accepted"] == 3
    assert not any(token in str(bare["warnings"]) for token in ("010301", "033101"))
    numbered = ("010301", "033101", "123")
    for row, number in zip(bare["items"], numbered, strict=True):
        assert not row["article_number"] and not row["pages"]
        assert "页码" in str(row["warnings"]) and "文章号" in str(row["warnings"])
        assert number in str(row["warnings"])
    corrected = text.replace(": 0", ": 文章号 0").replace(": 123", ": 页码 123")
    body = payload(d, corrected)
    d.send(IMPORT, dict(body, preview_id=bare["preview_id"], consent=True), 409)
    view = d.send(VIEW, body)
    assert [(r["article_number"], r["pages"]) for r in view["items"]] == [
        ("010301", ""),
        ("033101", ""),
        ("", "123"),
    ]
    saved = d.send(IMPORT, dict(body, preview_id=view["preview_id"], consent=True))
    rows = journal_rows(saved)
    d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in rows]))
    files = d.archive()
    for ext in ("ris", "enw", "csl.json"):
        raw = files["bibliography/bibliography." + ext].decode("utf-8-sig")
        if ext == "csl.json":
            csl = json.loads(raw)
            assert sorted(r["number"] for r in csl if "number" in r) == ["010301", "033101"]
            assert [r["page"] for r in csl if "page" in r] == ["123"]
        else:
            article, page = ("C7  - ", "SP  - ") if ext == "ris" else ("%] ", "%P ")
            assert page + "123" in raw.splitlines()
            for number in numbered[:2]:
                assert article + number in raw.splitlines()
                assert page + number not in raw.splitlines()
        decoded = bibliography.parse(raw)
        assert sorted((r["article_number"], r["pages"]) for r in decoded["records"]) == [
            ("", "123"),
            ("010301", ""),
            ("033101", ""),
        ]
