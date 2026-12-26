"""Only explicitly reviewed local rows may reach a project, a report or a later export."""

import json
from copy import deepcopy

import pytest

from molweave import bibliography, literature
from molweave.consent import Previews
from tests.bibliography.test_import import BIB, ENDNOTE, NOTE, REFWORKS, RIS
from tests.core.test_discovery import Desk
from tests.core.test_journal_import import DOI, ENTRY, IMPORT, VIEW

OMIT = "UNSELECTED-TEST-RECORD"
REJECT = "SKIPPED-TEST-ITEM"
SENSITIVE = "PRIVATE-TEST-NOTE"


def ris(title, doi=DOI, author="宁 魏", fields="", year="1995"):
    return (
        "TY  - JOUR\n"
        + (f"AU  - {author}\n" if author else "")
        + f"TI  - {title}\nJO  - 虚构期刊\nPY  - {year}\n"
        + (f"DO  - {doi}\n" if doi else "")
        + fields
        + "ER  -\n"
    )


def batch(d, text=None, **settings):
    return (
        dict(
            d.plan,
            text=text if text is not None else d.state["journal_example"],
            source="auto",
            format="auto",
            review_items=True,
        )
        | settings
    )


def confirm(body, view):
    return dict(
        body,
        consent=True,
        selected_indices=view["selected_indices"],
        preview_id=view["preview_id"],
    )


def checked(d, body):
    return confirm(body, d.send(VIEW, body))


@pytest.mark.parametrize(
    ("kind", "text", "source"),
    [
        ("ris", RIS, "vip"),
        ("endnote", ENDNOTE, "cnki"),
        ("refworks", REFWORKS, "cnki"),
        ("noteexpress", NOTE, "wanfang"),
        ("bibtex", BIB, "vip"),
        ("gb-journal", "", "import"),
        ("csl-json", "", "import"),
    ],
)
def test_all_parsers_keep_positions_but_only_commit_selected_rows(service, kind, text, source):
    d = Desk(service)
    if text:
        text = (
            text + "\n" + text.replace("Demo", "Demo2").replace("示例", "另选").replace("演示", "另选")
        )
    else:
        text = d.state["journal_example" if kind == "gb-journal" else "csl_example"]
    assert bibliography.decode_text(text.encode("gb18030"), encoding="gb18030") == text
    body = batch(d, text)
    before = d.read()
    first = d.send(VIEW, body)
    assert first["format"] == kind and first["source"] == source
    assert first["accepted"] + first["skipped"] == len(first["items"]) == first["total"]
    assert [r["index"] for r in first["items"]] == list(range(1, first["total"] + 1))
    target = first["selected_indices"][-1]
    chosen = first["items"][target - 1]
    assert chosen["start_line"] > 0 and chosen["end_line"] >= chosen["start_line"]
    assert chosen["source"] == source and chosen["status"] == "add"
    if kind == "gb-journal":
        assert (chosen["number"], target) == ("8", 3) and first["skipped"] == 1
    view = d.send(VIEW, dict(body, selected_indices=[target]))
    assert view["total"] == first["total"] and view["selected_indices"] == [target]
    assert view["accepted"] == view["added"] == view["exportable"] == 1 and not view["merged"]
    assert d.read() == before
    d.send(IMPORT, confirm(body, first), 409)
    command = confirm(body, view)
    p = d.send(IMPORT, command)
    d.send(IMPORT, command, 409)
    (row,) = [r for r in p["literature"] if r.get("import_format") == kind]
    assert row["title"] == chosen["title"] and row["journal"] == chosen["journal"]
    assert row["authors"] == chosen["authors"] and row["sources"] == [source]
    assert not row["verified"] and not row["method_verified"] and not row["metadata_verified"]
    assert not p["selected_bibliography_ids"] and not p["selected_literature_ids"]
    history = p["search_history"][-1]
    assert history["returned"] == history["added"] == 1 and history["merged"] == 0
    assert history["sources"] == [source] and history["format"] == kind and history["review_items"]
    assert not {"received", "skipped", "selected_indices", "items"} & history.keys()
    d.send("/references", {"ids": [row["id"]]}, 422)


def test_selection_privacy_and_round_trip(service, tmp_path):
    d = Desk(service)
    bad = f"TY  - JOUR\nTI  - {REJECT}\nPY  - 2022\nER  -\n"
    text = "".join(
        [
            ris(OMIT, "10.5555/omit-item", fields="DB  - CNKI\n"),
            bad,
            ris(
                "离线模拟晶胞甲",
                fields=(
                    f"N1  - {SENSITIVE}\nL1  - file:///{SENSITIVE}\n"
                    f"UR  - https://example.invalid/?token={SENSITIVE}\nAN  - {SENSITIVE}\n"
                    "DA  - 1995/11/07/\nLA  - en\nC7  - 010301\nDB  - CQVIP\n"
                ),
            ),
            ris(
                "Synthetic crystals B",
                "10.5555/test-b",
                "Fixture, One",
                fields="SP  - 033101\nDB  - CQVIP\n",
            ),
            ris("最后的待补题录", "10.5555/test-c", author=""),
        ]
    )
    body = batch(d, text, selected_indices=[4, 3])
    before = d.read()
    view = d.send(VIEW, body)
    assert d.read() == before and view["selected_indices"] == [3, 4]
    assert view["skipped"] == 1 and view["total"] == 5
    assert all(not item.get("source_url") for item in view["items"])
    assert SENSITIVE not in str(view) and REJECT not in str(view)
    _, skip, han, single, incomplete = view["items"]
    assert skip["status"] == "skip" and not skip["accepted"] and skip["warnings"]
    assert "拆分" in str(han["warnings"]) and han["authors"] == ["宁 魏"]
    assert (han["article_number"], han["date"], han["language"]) == ("010301", "1995-11-07", "en")
    assert "单页" in str(single["warnings"]) and single["pages"] == "033101"
    assert incomplete["metadata_incomplete"] and not incomplete["authors"] and incomplete["warnings"]
    p = d.send(IMPORT, confirm(body, view))
    (history,) = p["search_history"]
    assert history["sources"] == ["vip"] and history["returned"] == 2
    rows = [r for r in p["literature"] if r.get("import_format") == "ris"]
    assert len(rows) == 2 and all(not r["source_records"][0]["source_id"] for r in rows)
    d.send("/bibliography", dict(d.plan, ids=[r["id"] for r in rows]))
    files = d.archive()
    assert json.loads(files["metadata/searches.json"]) == [history]
    for content in (d.read(), (tmp_path / p["id"] / "project.json").read_bytes(), *files.values()):
        for token in (
            OMIT,
            REJECT,
            SENSITIVE,
            "10.5555/omit-item",
            "最后的待补题录",
            view["preview_id"],
            view["request_sha256"],
        ):
            assert token.encode() not in content
    for report in ("report.md", "report.html"):
        assert "按所选导入 2 条" in files[report].decode()
        assert "重复或合并 0 条" in files[report].decode()
    for ext in ("ris", "enw", "csl.json"):
        asset = f"bibliography.{ext}"
        data = d.read("/" + asset)
        assert data == files["bibliography/" + asset]
        copy = d.send(VIEW, batch(d, data.decode("utf-8-sig")))
        assert copy["accepted"] == copy["merged"] == 2 and copy["added"] == 0
        a, b = sorted(copy["items"], key=lambda r: r["title"], reverse=True)
        assert a["authors"] == ["宁 魏"] and a["date"] == "1995-11-07" and a["language"] == "en"
        assert a["article_number"] == "010301" and b["pages"] == "033101"
        assert all(r["existing"] and r["status"] == "merge" for r in copy["items"])


def test_recompute_duplicate_effect_no_unselected_source_or_claim(service):
    d = Desk(service)
    first = ris(OMIT, author="示例甲", fields="DB  - CNKI\n")
    second = ris("第二种记录", author="示例乙", fields="DB  - CQVIP\n")
    last = ris("第三种记录", author="示例丙", fields="DB  - 万方\n")
    body = batch(d, first + second + last)
    all_rows = d.send(VIEW, body)
    assert (all_rows["accepted"], all_rows["added"], all_rows["merged"]) == (3, 1, 2)
    assert "本批第 2 条" in str(all_rows["items"][0]["warnings"])
    other = all_rows["items"][1]
    assert other["status"] == "merge" and other["duplicate_of"] == 1
    assert "题名" in str(other["warnings"]) and "作者" in str(other["warnings"])
    single = d.send(VIEW, dict(body, selected_indices=[2]))
    assert (single["added"], single["merged"]) == (1, 0)
    assert single["items"][1]["status"] == "add"
    view = d.send(VIEW, dict(body, selected_indices=[3, 2]))
    assert view["selected_indices"] == [2, 3] and view["added"] == view["merged"] == 1
    p = d.send(IMPORT, confirm(body, view))
    (row,) = [r for r in p["literature"] if r["doi"] == DOI]
    assert row["title"] == "第二种记录" and row["sources"] == ["vip", "wanfang"]
    assert len(row["source_records"]) == 2 and OMIT not in str(p)
    assert "本批第 1 条" not in str(p) and row["metadata_differences"]
    already = d.send(VIEW, batch(d, first))
    (item,) = already["items"]
    assert item["existing"] and item["status"] == "merge"
    assert "题名" in str(item["warnings"]) and "作者" in str(item["warnings"])
    assert already["added"] == 0 and already["merged"] == 1


@pytest.mark.parametrize(("indices", "added"), [([1], 1), ([2, 1], 1), ([1, 2, 3], 3), ([2, 3], 2)])
def test_unambiguous_aliases_recomputed_after_selection(service, indices, added):
    d = Desk(service)
    body = batch(
        d,
        "".join(ris("同一标题", doi) for doi in ("", DOI, "10.5555/test-x")),
        selected_indices=indices,
    )
    view = d.send(VIEW, body)
    assert (
        view["added"]
        == sum(row["status"] == "add" for row in view["items"] if row["index"] in indices)
        == added
    )
    p = d.send(IMPORT, confirm(body, view))
    assert p["search_history"][-1]["added"] == added
    assert len([row for row in p["literature"] if row.get("import_format") == "ris"]) == added


@pytest.mark.parametrize(
    "indices",
    [
        [],
        [0],
        [-1],
        [501],
        [1, 1],
        [1, True],
        [1.0],
        ["2"],
        {"index": 1},
        None,
        [4],
        [500],
        list(range(1, 502)),
    ],
)
def test_malformed_selection_never_imports_or_replays(service, indices):
    d = Desk(service)
    before = d.read()
    body = batch(d)
    d.send(VIEW, dict(body, selected_indices=indices), 422)
    ticket = checked(d, body)
    d.send(IMPORT, dict(ticket, selected_indices=indices), 422)
    d.send(IMPORT, ticket, 409)
    assert d.read() == before


def test_revision_and_explicit_confirmation(service, monkeypatch):
    d = Desk(service)
    other = Desk(service)
    before = d.read()
    body = batch(d, ris("虚构甲") + ris("虚构乙", "10.5555/only-b"))
    d.send(VIEW, dict(body, review_items=1), 422)
    d.send(VIEW, dict(body, selected_indices=[1], review_items=False), 422)
    d.send(IMPORT, dict(body, selected_indices=[1], consent=True), 403)
    for patch, code in [
        ({"source": "cnki"}, 409),
        ({"format": "ris"}, 409),
        ({"text": body["text"] + "\n"}, 409),
        ({"selected_indices": [2]}, 409),
        ({"plan_id": "changed"}, 409),
        ({"consent": False}, 403),
        ({"consent": 1}, 422),
        ({"review_items": False}, 422),
    ]:
        ticket = checked(d, body)
        d.send(IMPORT, ticket | patch, code)
        d.send(IMPORT, ticket, 409)
    ticket = checked(d, body)
    d.send(IMPORT, {k: v for k, v in ticket.items() if k != "selected_indices"}, 403)
    d.send(IMPORT, ticket, 409)
    other.send(IMPORT, checked(d, body), 409)
    with monkeypatch.context() as m:
        m.setattr(Previews, "TTL", 0)
        d.send(IMPORT, checked(d, body), 409)
    assert d.read() == before
    stale = checked(d, body)
    d.send("/bibliography", dict(d.plan, ids=[]))
    d.send(IMPORT, stale, 409)


@pytest.mark.parametrize("key", ["journal_example", "csl_example"])
def test_no_downgrade_or_mixing_with_old_tickets(service, key):
    d = Desk(service)
    original = d.read()
    body = batch(d, d.state[key])
    ticket = checked(d, body)
    legacy = {k: v for k, v in body.items() if k != "review_items"}
    d.send(IMPORT, legacy, 403)
    d.send(IMPORT, dict(legacy, consent=True, preview_id=ticket["preview_id"]), 409)
    d.send(IMPORT, ticket, 409)
    old = d.send(VIEW, legacy)
    d.send(IMPORT, dict(ticket, preview_id=old["preview_id"]), 409)
    assert d.read() == original


@pytest.mark.parametrize(
    "text",
    [
        '[{"title":"SECRET-TRAP","title":"not valid"}]',
        '[{"title":"[4] 示例. 篇名[J]. 刊名, 1995."}',
        '[{"id": 5}, [9] 甲乙. 丙丁[J]. 戊己, 1997.',
        "\x00",
        "x" * 2_000_001,
    ],
    ids=["duplicate-key", "bad-array", "mixed", "nul", "long"],
)
def test_whole_format_errors_stay_errors(service, text):
    d = Desk(service)
    before = d.read()
    message = d.send(VIEW, batch(d, text), 422)
    assert "SECRET-TRAP" not in str(message) and d.read() == before


def test_trusted_entries_only_protected_no_authority_from_an_import(service):
    d = Desk(service)
    trusted = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    strict = [trusted["id"]]
    d.send("/references", {"ids": strict})
    original = d.read()
    body = batch(d, ENTRY.replace(DOI, trusted["doi"]))
    view = d.send(VIEW, body)
    assert view["total"] == view["skipped"] == 1 and not view["selected_indices"]
    assert "保留" in str(view["items"][0]["warnings"])
    d.send(IMPORT, dict(confirm(body, view), selected_indices=[1]), 422)
    assert d.read() == original
    body = batch(d, ris("虚构题录不能取代已核题名", trusted["doi"]))
    v = d.send(VIEW, body)
    assert v["items"][0]["existing"] and "题名" in str(v["items"][0]["warnings"])
    p = d.send(IMPORT, confirm(body, v))
    assert p["selected_literature_ids"] == strict
    current = next(r for r in p["literature"] if r["id"] == trusted["id"])
    assert all(
        current[k] == trusted[k]
        for k in ("title", "authors", "verified", "eligible", "method_verified")
    )


def test_refuse_silent_pruning_and_allow_recovery(service):
    d = Desk(service)
    first = batch(d, ris("本机记录"))
    p = d.send(IMPORT, checked(d, first))
    original = next(r for r in p["literature"] if r["doi"] == DOI)
    d.send("/bibliography", dict(d.plan, ids=[original["id"]]))
    before = d.read()
    body = batch(d, ris("冲突年份", year="2012") + ris("另一条", "10.5555/second"))
    v = d.send(VIEW, body)
    assert "勾选" in v["blocked"] and v["unavailable_ids"] == [original["id"]]
    d.send(IMPORT, confirm(body, v), 409)
    assert d.read() == before
    chosen = d.send(VIEW, dict(body, selected_indices=[2]))
    assert not chosen["blocked"] and not chosen["unavailable_ids"] and chosen["added"] == 1
    saved = d.send(IMPORT, confirm(body, chosen))
    assert saved["selected_bibliography_ids"] == [original["id"]]
    assert next(r for r in saved["literature"] if r["id"] == original["id"]) == original


def test_manual_review_preserved_if_an_import_would_invalidate_it(service, monkeypatch):
    d = Desk(service)
    fixture = {
        "DOI": DOI,
        "type": "journal-article",
        "title": ["Synthetic water"],
        "container-title": ["Example Journal"],
        "author": [{"family": "Test"}],
        "published": {"date-parts": [[2026, 2, 1]]},
        "volume": "2",
        "page": "1-3",
    }
    monkeypatch.setattr(literature.online, "_request", lambda params: [deepcopy(fixture)])
    p = d.send("/literature", d.query(terms=["water"], sources=["crossref"]))
    r = next(row for row in p["literature"] if row["doi"] == DOI)
    d.send(
        "/review",
        dict(
            d.plan,
            reference_id=r["id"],
            doi=DOI,
            source_url="https://example.org/article",
            locator="TEST reading 2.1",
            method="wB97XD",
            basis="6-31++G(d,p)",
            relevance="Synthetic check",
            confirmed=True,
        ),
    )
    before = d.read()
    body = batch(d, ris("题名不一致"))
    v = d.send(VIEW, body)
    assert "原文核对" in v["blocked"]
    d.send(IMPORT, confirm(body, v), 409)
    assert d.read() == before


def test_full_batch_limit_and_sparse_selection(service):
    d = Desk(service)
    text = "".join(ris(f"合成测试{i}", f"10.5555/dummy-{i}") for i in range(1, 501))
    body = batch(d, text)
    view = d.send(VIEW, body)
    assert view["accepted"] == view["added"] == view["total"] == 500
    assert len(view["items"]) == 500
    d.send(VIEW, dict(body, text=text + ris("第501条")), 422)
    d.send(IMPORT, confirm(body, view), 409)
    body["selected_indices"] = [500, 1, 247]
    view = d.send(VIEW, body)
    assert view["selected_indices"] == [1, 247, 500] and view["added"] == 3
    p = d.send(IMPORT, confirm(body, view))
    assert {r["title"] for r in p["literature"] if r.get("import_format") == "ris"} == {
        "合成测试1",
        "合成测试247",
        "合成测试500",
    }


def test_unchecked_conflict_does_not_revoke_an_exported_subset(service):
    d = Desk(service)
    body = batch(d, ris("原题名", author="示例甲"))
    p = d.send(IMPORT, checked(d, body))
    old = next(r for r in p["literature"] if r["doi"] == DOI)
    d.send("/bibliography", dict(d.plan, ids=[old["id"]]))
    snapshot = d.send("/export", {})
    export = d.read("/bibliography.ris")
    body = batch(d, ris("原题名", author="示例甲", year="1999") + ris("新题名", "10.5555/sample-a"))
    blocked = d.send(VIEW, body)
    assert "日期" in str(blocked["items"][0]["warnings"])
    assert d.read("/bibliography.ris") == export
    wanted = dict(body, selected_indices=[2])
    project = d.send(IMPORT, checked(d, wanted))
    assert project["selected_bibliography_ids"] == [old["id"]]
    assert d.read("/bibliography.ris") == export
    assert d.client.get(snapshot["url"]).status_code == 200


def test_invalid_new_selection_cancels_old_preview_of_only_this_project(service):
    first, other = Desk(service), Desk(service)
    old = checked(first, batch(first))
    valid = checked(other, batch(other))
    first.send(VIEW, dict(batch(first), selected_indices=[True]), 422)
    first.send(IMPORT, old, 409)
    other.send(IMPORT, valid)


def test_legacy_direct_import_has_no_implicit_selection(service):
    d = Desk(service)
    simple = dict(d.plan, text=ris("兼容测试"))
    d.send(IMPORT, dict(simple, selected_indices=[1]), 422)
    d.send(VIEW, simple, 422)
    p = d.send(IMPORT, simple)
    assert p["search_history"][-1]["added"] == 1 and "review_items" not in p["search_history"][-1]


def test_same_doi_batch_with_many_distinct_source_records_keeps_order_and_unique_snapshots(service):
    d = Desk(service)
    titles = [f"合成来源 {i}" for i in range(200)]
    text = "".join(ris(title) for title in titles + titles[::-1])
    body = batch(d, text)
    view = d.send(VIEW, body)
    assert view["added"] == 1 and view["merged"] == 399
    assert len(view["items"][0]["warnings"]) < 8
    p = d.send(IMPORT, confirm(body, view))
    (record,) = [r for r in p["literature"] if r["doi"] == DOI]
    assert [snapshot["title"] for snapshot in record["source_records"]] == titles
    assert record["title"] == titles[0] and "title" in record["metadata_differences"]
