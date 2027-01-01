"""Fictional journal records only. No live upstream, alerts or published DOI cases."""

from copy import deepcopy
from datetime import date
from urllib.parse import urlencode

import pytest

from molweave import cnjournals, literature, retrieval
from molweave.cnjournals import _online
from molweave.literature import doi, online, updates
from molweave.storage import Conflict
from tests.literature.test_doi_lookup import execute, statuses, work

PAPER = "10.5555/mock-rotor"
CHANGE = "10.5555/mock-change"
OTHER = "10.5555/mock-second"
TODAY = date(2026, 12, 21)
WINDOW = {"date_from": "2025-01-01", "date_to": "2026-10-01", "as_of": TODAY}


def association(kind="retraction", target=CHANGE, **kwargs):
    return {
        "type": kind,
        "DOI": target,
        "source": "publisher",
        "updated": {"date-parts": [[2026, 3]]},
        **kwargs,
    }


def item(identifier=PAPER, **fields):
    return work(identifier, **fields)["message"]


def test_projection_does_not_count_two_providers_as_two_notices():
    raw = item(
        **{
            "updated-by": [
                association(),
                association(
                    target=CHANGE.upper(),
                    source="retraction-watch",
                    updated={"date-parts": [[2024, 2, 29]]},
                ),
            ]
        }
    )
    original = deepcopy(raw)
    view = updates.inspect(raw)
    assert view["status"] == "retraction" and raw == original
    (event,) = view["events"]
    assert (event["direction"], event["doi"], event["kind"]) == ("updated-by", CHANGE, "retraction")
    assert event["evidence"] == [
        {"source": "publisher", "date": "2026-03"},
        {"source": "retraction-watch", "date": "2024-02-29"},
    ]
    assert "example.invalid" not in str(view) and "private" not in str(view)
    assert not online._parse(raw, exact=True)


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({}, "none"),
        ({"updated-by": [], "update-to": []}, "none"),
        ({"is-retracted": True}, "retraction"),
        ({"is-retracted": "true"}, "unknown"),
        ({"updated-by": [association("withdrawal")]}, "retraction"),
        ({"updated-by": [association("partial-retraction")]}, "retraction"),
        ({"updated-by": [association("expression_of_concern")]}, "concern"),
        ({"updated-by": [association("Expression of Concern")]}, "concern"),
        ({"updated-by": [association("correction")]}, "correction"),
        ({"updated-by": [association("erratum")]}, "correction"),
        ({"updated-by": [association("corrigendum")]}, "correction"),
        ({"update-to": [association("correction")]}, "notice"),
        ({"update-to": [association()]}, "notice"),
        ({"updated-by": [association("unseen")]}, "unknown"),
        ({"updated-by": False}, "unknown"),
        ({"updated-by": None}, "unknown"),
        ({"updated-by": [None]}, "unknown"),
        ({"update-to": [{}]}, "unknown"),
        ({"updated-by": [association("correction", target="javascript:invalid")]}, "unknown"),
        ({"updated-by": [association()] * 33}, "unknown"),
        ({"updated-by": [association(target=PAPER)]}, "conflict"),
        ({"updated-by": [association(label="Correction")]}, "conflict"),
        ({"updated-by": [association(), association("correction")]}, "conflict"),
        ({"updated-by": [association()], "is-retracted": False}, "conflict"),
        ({"updated-by": [association()], "update-to": [association("correction")]}, "conflict"),
    ],
)
def test_roles_and_unusable_evidence(fields, status):
    raw = item(**fields)
    assert updates.inspect(raw)["status"] == status
    for exact in (True, False):
        candidate = online._parse(raw, exact=exact)
        assert bool(candidate) == (status in ("none", "correction"))
        if candidate:
            assert candidate.get("update_note") == (updates.NOTE if status == "correction" else None)


@pytest.mark.parametrize(
    "title",
    [
        "Retraction: Model rotors",
        "<i>WITHDRAWN</i>: a fictional model",
        "Editorial Expression of Concern: Test",
        "Expression of concern about model data",
        "Publisher Correction: Lattices",
        "更正：虚构材料",
        "关于《转子模型》的撤稿声明",
        "【已撤回】分子模型",
        "編輯部關切聲明：轉子",
        "结构 (RETRACTED)",
        "原子模型【撤稿】",
    ],
)
def test_notice_title_boundaries(title):
    assert not online._parse(item(title=[title]), exact=True)
    assert updates.notice(title)


@pytest.mark.parametrize(
    "title",
    [
        "Retractionless analysis",
        "Corrections to lattice estimates",
        "Bond retraction in a model",
        "On expression of concern signals",
        "勘探材料吸收光谱",
        "影响更正因子的参数",
    ],
)
def test_substrings_not_notices(title):
    assert not updates.notice(title)
    assert online._parse(item(title=[title]))


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        ([2025], "2025"),
        ([2025, 6], "2025-06"),
        ([2025, 2, 29], ""),
        ([2026, 1, True], ""),
        ([0], ""),
        ([2025, 6, 7, 8], ""),
        (None, ""),
    ],
)
def test_bad_date_and_source_not_echoed(parts, expected):
    event = association(
        updated={"date-parts": [parts]}, source="https://example.invalid/key", target="file:///private"
    )
    view = updates.inspect(item(**{"updated-by": [event]}))
    assert view["status"] == "retraction" and view["notes"]
    assert view["events"][0]["doi"] == ""
    assert view["events"][0]["evidence"] == [{"source": "unknown", "date": expected}]
    assert "invalid" not in str(view) and "private" not in str(view)


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    ("kind", "kept"), [("retraction", False), ("correction", True), ("expression-of-concern", False)]
)
def test_later_notice_does_not_let_original_slip_through_or_affect_another_doi(
    monkeypatch, kind, kept, reverse
):
    def response(key, _deadline):
        return work(key, **({"update-to": [association(kind, PAPER)]} if key == CHANGE else {}))

    monkeypatch.setattr(doi, "_request_doi", response)
    batch = [PAPER, CHANGE, OTHER]
    if reverse:
        batch.reverse()
    rows = execute(batch)
    assert {r["doi"] for r in rows} == ({PAPER, OTHER} if kept else {OTHER})
    assert statuses(rows) == [
        ("ok" if code == OTHER or (code == PAPER and kept) else "unsupported") for code in batch
    ]
    assert sum(r["count"] for r in rows.search_info["providers"]) == len(rows)
    assert all(("update_note" in r) == (r["doi"] == PAPER) for r in rows)
    assert "通知" in str(rows.warnings)


def test_nonmatching_doi_cannot_publish_an_alert_about_another(monkeypatch):
    def response(key, _deadline):
        return work(OTHER, **{"update-to": [association(target=PAPER)]}) if key == CHANGE else work(key)

    monkeypatch.setattr(doi, "_request_doi", response)
    rows = execute([CHANGE, PAPER])
    assert statuses(rows) == ["mismatch", "ok"] and [r["doi"] for r in rows] == [PAPER]


@pytest.mark.parametrize("sources", [["crossref"], ["cn_crossref"], ["crossref", "cn_crossref"]])
def test_pre_130_topic_restore_validates_whole_query_no_reuse_of_old_select(sources):
    history = literature.preview_search({}, {}, terms=["spin"], sources=sources, **WINDOW)
    old = deepcopy(history)
    for query in old["queries"]:
        params = query["params"]
        new = params["select"]
        assert new.endswith(",update-to,updated-by")
        prev = params["select"] = new.removesuffix(",updated-by")
        query["url"] = query["endpoint"] + "?" + urlencode(params)
        query["query"] = query["query"].replace("select=" + new, "select=" + prev)
    snapshot = deepcopy(old)
    assert retrieval.replay_topic({}, {}, old, as_of=TODAY)[1]["queries"] == history["queries"]
    assert old == snapshot
    old["queries"][0]["url"] += "&extra=1"
    with pytest.raises(Conflict):
        retrieval.replay_topic({}, {}, old, as_of=TODAY)


def test_domestic_checks_notice_and_keeps_the_corrected_papers_position(monkeypatch):
    def sample(key, kind):
        return item(
            key,
            title=["转子上的自旋模型"],
            ISSN=["1674-7224"],
            **{"container-title": ["SCIENTIA SINICA Chimica"], "updated-by": [association(kind)]},
        )

    sent = []

    def query(params):
        sent.append(params)
        return [sample(PAPER, "retraction"), sample(OTHER, "correction")]

    monkeypatch.setattr(_online, "_request_crossref", query)
    rows = cnjournals.search_crossref(["自旋"], WINDOW["date_from"], WINDOW["date_to"], 5)
    assert sent[0]["select"].endswith(",update-to,updated-by")
    assert rows.status == "partial" and len(rows) == 1
    assert (
        rows[0]["position"] == 2 and rows[0]["doi"] == OTHER and rows[0]["update_note"] == updates.NOTE
    )
    assert "撤稿" in str(rows.warnings)


def test_doaj_only_a_single_confirmed_identifier_can_suppress_another_source():
    def notice(*codes):
        return {
            "bibjson": {
                "identifier": [{"id": code, "type": "doi"} for code in codes],
                "is_retracted": True,
            }
        }

    flags = updates.other_source([notice(PAPER), notice(CHANGE, OTHER), {"bibjson": None}], doaj=True)
    assert flags == {PAPER: "retraction"}
    assert updates.screen([{"doi": PAPER}, {"doi": OTHER}], flags) == [{"doi": OTHER}]
