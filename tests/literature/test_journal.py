"""Single-ISSN retrieval uses public test numbers, synthetic articles and no live requests."""

import json
from copy import deepcopy
from datetime import date
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from molweave.literature import (
    apply_rankings,
    export_bibliography,
    export_candidates,
    export_csl,
    export_endnote,
    merge_references,
    online,
    preview_search,
    search_literature,
)
from molweave.literature.reading import public_title
from molweave.literature.stored import stored_sources

DAY = date(2026, 12, 22)
PROJECT = {"name": "private-example", "direction": "氢键", "systems": []}
PLAN = {"id": "test"}
SOURCES = ["crossref", "doaj"]
PRINT = "0317-8471"
ELECTRONIC = "1050-124X"
DOI = "10.5555/journal-test"


@pytest.fixture(autouse=True)
def no_external_calls(monkeypatch):
    def deny(*_args, **_kwargs):
        pytest.fail("unapproved network request")

    monkeypatch.setattr(online, "HTTPSConnection", deny)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)


def options(**more):
    return {
        "sources": SOURCES,
        "terms": ["hydrogen bond", "Li+", "水"],
        "date_from": "2022-01-01",
        "date_to": DAY.isoformat(),
        "as_of": DAY,
        "page": 2,
        "limit": 4,
        "journal_issn": "1050124x",
        **more,
    }


def preview(**more):
    return preview_search(PROJECT, PLAN, **options(**more))


def run(**more):
    return search_literature(PROJECT, PLAN, online=True, **options(**more))


@pytest.mark.parametrize("code", ["1050-124x", "1050-124X", "1050124x", "1050124X"])
def test_normalized_code_and_existing_page_terms_and_date_fields(code):
    view = preview(journal_issn=code)
    assert view["journal_issn"] == ELECTRONIC and view["sources"] == SOURCES
    cr, da = view["queries"]
    assert all(q["journal_issn"] == ELECTRONIC and ELECTRONIC in q["query"] for q in (cr, da))
    assert "private-" not in str(view)
    url = urlsplit(cr["url"])
    assert (url.netloc, url.path) == ("api.crossref.org", "/works")
    fields = parse_qs(url.query)
    assert fields["query.title"] == ["hydrogen bond"]
    assert fields["query.bibliographic"] == ["hydrogen bond Li+ 水"]
    assert fields["offset"] == ["4"] and fields["rows"] == ["4"]
    assert fields["filter"] == [
        "type:journal-article,from-pub-date:2022-01-01,until-pub-date:2026-12-22,issn:1050-124X"
    ]
    url = urlsplit(da["url"])
    assert url.netloc == "doaj.org" and url.query == "pageSize=4&page=2"
    expr = da["params"]["expression"]
    assert unquote(url.path) == "/api/search/articles/" + expr
    assert expr.startswith('bibjson.journal.issns:"1050-124X" AND bibjson.title:"hydrogen bond"')
    assert 'bibjson.abstract:"水"' in expr and 'bibjson.title:"Li+"' in expr
    assert expr.endswith("AND bibjson.year:[2022 TO 2026]")


@pytest.mark.parametrize(
    "code",
    [
        "",
        " ",
        "0000-0000",
        "00000000",
        "1234-567X",
        "0317847x",
        "1050124×",
        "1050–124x",
        "１０５０１２４ｘ",
        "10X01240",
        " ISSN 1050-124X",
        "1050-124X ",
        "1050124X\n",
        "1050-124X,0317-8471",
        "1050124X&mail=a@b",
        10501240,
        True,
        [],
        {},
    ],
)
def test_invalid_code_rejected_before_request(code):
    with pytest.raises(ValueError, match="ISSN"):
        preview(journal_issn=code)
    with pytest.raises(ValueError, match="ISSN"):
        run(journal_issn=code)


@pytest.mark.parametrize("other", ["europe_pmc", "cnjournals", "cn_crossref", "cn_doaj"])
def test_unsupported_or_mixed_never_pruned_by_software(other):
    for sources in ([other], ["doaj", other, "crossref"]):
        with pytest.raises(ValueError, match="Crossref.*DOAJ"):
            preview(sources=sources, page=1)
        with pytest.raises(ValueError, match="Crossref.*DOAJ"):
            run(sources=sources, page=1)


def test_preview_auto_terms_only_and_no_inherited_default_or_legacy_query():
    view = preview(journal_issn="03178471", terms=None)
    assert view["terms"] and view["journal_issn"] == PRINT
    assert all(PRINT not in term for term in view["terms"])
    with pytest.raises(ValueError, match="ISSN"):
        preview_search(PROJECT, PLAN, journal_issn=PRINT)
    with pytest.raises(ValueError, match="检索词"):
        preview(terms=[])
    for online_option in (True, False):
        with pytest.raises(ValueError, match="ISSN"):
            search_literature(PROJECT, PLAN, online=online_option, journal_issn=PRINT)
    assert preview_search(PROJECT, PLAN) == preview_search(PROJECT, PLAN, journal_issn=None)
    assert "journal_issn" not in str(preview(journal_issn=None))


def crossref(codes):
    return {
        "DOI": DOI,
        "ISSN": codes,
        "title": ["Hydrogen bond in a fixture"],
        "type": "journal-article",
        "container-title": ["Synthetic journal"],
        "published": {"date-parts": [[2026, 2, 3]]},
        "author": [{"family": "Test"}],
    }


def doaj(codes, *typed):
    return {
        "id": "b" * 32,
        "bibjson": {
            "title": "Hydrogen bond in a fixture",
            "journal": {"title": "Synthetic journal", "issns": codes},
            "year": "2026",
            "month": "02",
            "day": "03",
            "author": [{"name": "Test"}],
            "identifier": [{"type": "doi", "id": DOI}, *typed],
        },
    }


def test_filtered_then_merged_without_filling_issns_or_raising_evidence(monkeypatch, tmp_path):
    calls = []

    def stub(host, target, deadline):
        calls.append("https://" + host + target)
        if host == "api.crossref.org":
            return {
                "status": "ok",
                "message": {
                    "items": [
                        crossref([]),
                        crossref([PRINT]),
                        crossref(["1050-124X", "10501240"]),
                        crossref([PRINT, "1050124x", ELECTRONIC]),
                    ]
                },
            }
        assert host == "doaj.org"
        return {
            "results": [
                doaj([PRINT], {"type": "eissn", "id": ELECTRONIC}),
                doaj([PRINT, ELECTRONIC], {"type": "pissn", "id": PRINT}),
                doaj([], {"type": "other", "id": ELECTRONIC}),
                doaj([ELECTRONIC + " "]),
            ]
        }

    monkeypatch.setattr(online, "_read_json", stub)
    view = preview()
    refs = run()
    assert sorted(calls) == sorted(q["url"] for q in view["queries"])
    assert refs.search_info["journal_issn"] == ELECTRONIC and refs.search_info["returned"] == 1
    for provider in refs.search_info["providers"]:
        assert provider["status"] == "partial" and provider["rejected_issn"] == 3
        assert provider["journal_issn"] == ELECTRONIC and provider["count"] == 1
        assert "排除 3 条" in provider["message"]
    (ref,) = refs
    assert not ref["verified"] and not ref["scie"] and not any(ref["eligible"].values())
    assert ref["domestic"] is None and ref["issn"] == PRINT
    assert ref["sources"] == SOURCES
    assert [s["position"] for s in ref["source_records"]] == [4, 2]
    for s in ref["source_records"]:
        assert s["page"] == 2 and s["journal_issn"] == ELECTRONIC and s["issns"] == [PRINT, ELECTRONIC]
    assert not export_endnote(refs, tmp_path)["files"]
    assert export_bibliography(refs, tmp_path)["files"]
    assert export_candidates(refs, tmp_path)["files"]
    for stem in ("candidates", "bibliography"):
        for ext, tag in (("ris", "SN  - "), ("enw", "%@ ")):
            data = (tmp_path / f"{stem}.{ext}").read_text(encoding="utf-8")
            assert tag + PRINT in data and tag + ELECTRONIC not in data
            assert "单刊 ISSN " + ELECTRONIC in data and "第 2 页" in data


@pytest.mark.parametrize("source", SOURCES)
def test_no_verified_issn_no_lookup_of_journal_or_fallback(monkeypatch, source):
    calls = []

    def stub(provider, params):
        calls.append(provider)
        if provider == "crossref":
            other = crossref([PRINT])
            other["title"] = [ELECTRONIC]
            other["issn-type"] = [{"value": ELECTRONIC, "type": "electronic"}]
            return {"status": "ok", "message": {"items": [other, crossref(ELECTRONIC), crossref(None)]}}
        return {"results": [doaj([PRINT]), doaj([], {"type": "url", "id": ELECTRONIC}), doaj(None)]}

    monkeypatch.setattr(online, "_json_request", stub)
    refs = run(sources=[source])
    assert not refs and calls == [source]
    (provider,) = refs.search_info["providers"]
    assert provider["status"] == "empty" and provider["rejected_issn"] == 3
    assert "刊号" in provider["message"] and ELECTRONIC in provider["message"]


@pytest.mark.parametrize("kind", ["eissn", "pissn", "issn"])
def test_typed_doaj_issn_without_journal_array_or_doi(monkeypatch, kind):
    paper = doaj([])
    paper["bibjson"]["journal"].pop("issns")
    paper["bibjson"]["identifier"] = [{"type": kind, "id": "1050124x"}]
    monkeypatch.setattr(online, "_request_doaj", lambda _: [paper])
    (ref,) = run(sources=["doaj"])
    assert ref["issns"] == [ELECTRONIC] and not ref["doi"] and not ref["verified"]


def test_merge_legacy_unfiltered_and_distinct_exact_conditions_one_doi(monkeypatch):
    monkeypatch.setattr(online, "_request", lambda _: [crossref([PRINT, ELECTRONIC])])

    def find(code):
        return run(sources=["crossref"], journal_issn=code)[0]

    first, second, third = find(None), find(PRINT), find(ELECTRONIC)
    (combined,) = apply_rankings(merge_references([first, second, third, second]), {}, as_of=DAY)
    assert [r.get("journal_issn") for r in combined["source_records"]] == [None, PRINT, ELECTRONIC]
    assert all("单刊 ISSN " + code in combined["evidence"] for code in (PRINT, ELECTRONIC))
    assert not combined["metadata_differences"] and not combined["verified"]


def alex(*, codes=(PRINT, ELECTRONIC), kind="article", venue="journal", **more):
    return {
        "id": "https://openalex.org/W123456",
        "title": "Hydrogen bond in a fixture",
        "doi": DOI,
        "type": kind,
        "primary_location": {
            "source": {
                "display_name": "Synthetic journal",
                "type": venue,
                "issn": list(codes) if isinstance(codes, tuple) else codes,
                "issn_l": ELECTRONIC,
            }
        },
        "is_retracted": False,
        "authorships": [{"raw_author_name": "Test"}],
        "publication_date": "2026-02-03",
        "publication_year": 2026,
        **more,
    }


@pytest.mark.parametrize("flag", [None, True, False])
@pytest.mark.parametrize("code", [None, ELECTRONIC])
def test_openalex_article_preview_exact_parameters_and_mixed_source_scope(monkeypatch, flag, code):
    opts = {"sources": [*SOURCES, "openalex"], "journal_issn": code}
    if flag is not None:
        opts["openalex_journals_only"] = flag
    view = preview(**opts)
    cr, da, oa = view["queries"]
    assert "openalex_journals_only" not in str((cr, da))
    assert "private-" not in str(view)
    filt = "from_publication_date:2022-01-01,to_publication_date:2026-12-22,is_retracted:false"
    if code or flag:
        filt += ",primary_location.source.type:journal,type:article|review"
    if code:
        filt += ",primary_location.source.issn:" + code
    assert oa["params"]["filter"] == filt
    assert oa["params"]["page"] == 2 and oa["params"]["per_page"] == 4
    assert parse_qs(urlsplit(oa["url"]).query)["filter"] == [filt]
    assert oa["url"].startswith("https://api.openalex.org/works?")
    calls = []

    def stub(host, target, deadline):
        calls.append("https://" + host + target)
        if host == "api.crossref.org":
            return {"status": "ok", "message": {"items": [crossref([PRINT, ELECTRONIC])]}}
        if host == "doaj.org":
            return {"results": [doaj([PRINT, ELECTRONIC])]}
        assert host == "api.openalex.org"
        return {"results": [alex()], "meta": {"page": 2, "per_page": 4}}

    monkeypatch.setattr(online, "_read_json", stub)
    refs = run(**opts)
    assert sorted(calls) == sorted(q["url"] for q in view["queries"])
    (ref,) = refs
    assert ref["sources"] == opts["sources"]
    assert not ref["verified"] and not any(ref["eligible"].values()) and not ref["scie"]
    first, second, third = ref["source_records"]
    assert "openalex_journals_only" not in str((first, second))
    providers = refs.search_info["providers"]
    assert "openalex_journals_only" not in str(providers[:2])
    for actual in (view, oa, refs.search_info, third, providers[2]):
        if flag:
            assert actual["openalex_journals_only"] is True
        else:
            assert "openalex_journals_only" not in actual
        assert actual.get("journal_issn") == code
    assert providers[2].get("rejected_journal_type") == (0 if flag or code else None)
    assert providers[2].get("rejected_issn") == (0 if code else None)


@pytest.mark.parametrize("flag", [1, 0, "true", 1.0, [], {}, None])
def test_openalex_articles_only_strict_boolean(flag):
    opts = {"journal_issn": None, "sources": ["openalex"], "openalex_journals_only": flag}
    for call in (preview, run):
        with pytest.raises(ValueError, match="布尔"):
            call(**opts)


def test_openalex_articles_only_needs_explicit_generic_source_and_interactive_search():
    for sources in (["cnjournals"], SOURCES, ["doaj", "europe_pmc"]):
        for call in (preview, run):
            with pytest.raises(ValueError, match="OpenAlex"):
                call(journal_issn=None, sources=sources, page=1, openalex_journals_only=True)
    for use_network in (True, False):
        with pytest.raises(ValueError, match="OpenAlex"):
            search_literature(PROJECT, PLAN, online=use_network, openalex_journals_only=True)


@pytest.mark.parametrize(
    "codes",
    [
        None,
        [],
        PRINT,
        ELECTRONIC,
        [PRINT],
        ["0000-0000"],
        [ELECTRONIC, {}],
        [ELECTRONIC, "0317-847X"],
        [PRINT] * 12 + [ELECTRONIC],
    ],
)
def test_no_substitution_from_linking_or_other_location_or_malformed_list(monkeypatch, codes):
    other = alex()["primary_location"]
    row = alex(codes=codes, locations=[other], best_oa_location=other)
    monkeypatch.setattr(online, "_request_openalex", lambda _: [row])
    refs = run(sources=["openalex"])
    (info,) = refs.search_info["providers"]
    assert not refs and info["status"] == "empty"
    assert info["rejected_issn"] == 1 and info["rejected_journal_type"] == 0
    assert "刊号" in info["message"] and "已跳过" not in info["message"]


@pytest.mark.parametrize("code", [ELECTRONIC, None])
def test_raw_type_and_primary_source_checked_before_issn_and_position_retained(monkeypatch, code):
    items = [
        alex(kind=v)
        for v in (
            "software",
            "dataset",
            "preprint",
            "book",
            "proceedings-article",
            "article-journal",
            None,
        )
    ]
    items.extend(alex(venue=v, codes=[]) for v in ("conference", "repository", "other", None))
    items.extend([None, {}, alex(primary_location=None), alex(primary_location={"source": []})])
    bad = len(items)
    items.extend(
        [
            alex(codes=[], doi="10.5555/missing"),
            alex(kind="review", codes=[PRINT, "1050124x", ELECTRONIC]),
        ]
    )
    monkeypatch.setattr(online, "_request_openalex", lambda _: items)
    refs = run(sources=["openalex"], journal_issn=code, openalex_journals_only=True, limit=len(items))
    (info,) = refs.search_info["providers"]
    assert info["rejected_journal_type"] == bad and info.get("rejected_issn") == (1 if code else None)
    assert info["status"] == "partial" and info["count"] == len(refs) == (1 if code else 2)
    assert "主来源或文献类型" in info["message"] and "已跳过" not in info["message"]
    main = next(r for r in refs if r["doi"] == DOI)
    assert main["document_type"] == "review" and main["source_records"][0]["position"] == bad + 2
    if code:
        assert main["issns"] == [PRINT, ELECTRONIC] and main["issn"] == PRINT


def test_openalex_default_broad_without_issn_and_date_and_notice_rules_retained(monkeypatch):
    items = [alex(kind="book"), alex(venue="conference", doi="10.5555/conf")]
    monkeypatch.setattr(online, "_request_openalex", lambda _: items)
    opts = {"sources": ["openalex"], "journal_issn": None}
    assert preview(**opts) == preview(**opts, openalex_journals_only=False)
    assert sorted(r["document_type"] for r in run(**opts)) == ["book", "conference"]
    assert not run(**opts, openalex_journals_only=True)
    items[:] = [
        alex(is_retracted=True),
        alex(publication_date="2021-01-03", publication_year=2021),
        alex(publication_date="2026-01-01"),
        alex(publication_date="2026-12-23"),
    ]
    # An explicit retraction must survive an otherwise usable duplicate.
    blocked = run(sources=["openalex"])
    assert not blocked
    (warning,) = blocked.search_info["providers"]
    assert warning["count"] == 0 and DOI in warning["message"] and "撤稿" in warning["message"]
    # Check the original date/type gates independently with a different work.
    items[0] = alex(is_retracted=True, doi="10.5555/withdrawn-fixture", id="https://openalex.org/W9999")
    refs = run(sources=["openalex"])
    (info,) = refs.search_info["providers"]
    (row,) = refs
    assert row["date"] == "2026" and not row["verified"]
    assert info["imprecise_dates"] == 1 and info["rejected_journal_type"] == info["rejected_issn"] == 0
    assert "已跳过 3 条" in info["message"]


def test_matching_edition_trails_remain_distinct_usable_and_ordinary_only(monkeypatch, tmp_path):
    monkeypatch.setattr(online, "_request_openalex", lambda _: [alex()])
    rows = [
        run(sources=["openalex"], journal_issn=code, openalex_journals_only=flag)[0]
        for code in (None, ELECTRONIC)
        for flag in (False, True)
    ]
    (row,) = apply_rankings(merge_references([*rows, rows[3]]), {}, as_of=DAY)
    assert len(row["source_records"]) == 4
    assert public_title(row)["ai_eligible"] and all(s["usable"] for s in stored_sources(row)["options"])
    assert not row["verified"] and not row["metadata_differences"]
    assert not export_endnote([row], tmp_path)["files"]
    assert export_bibliography([row], tmp_path)["files"]
    for ext in ("ris", "enw"):
        text = (tmp_path / f"bibliography.{ext}").read_text(encoding="utf-8")
        assert "仅期刊论文和综述" in text and "单刊 ISSN " + ELECTRONIC in text
    (csl,) = json.loads(export_csl([row], kind="bibliography"))
    assert csl["ISSN"] == PRINT and csl["DOI"] == DOI and "普通书目" in csl["note"]
    for changes in (
        {"openalex_journals_only": 1},
        {"journal_issn": "1000-3290"},
        {"document_type": "other"},
        {"mode": "doi"},
    ):
        tampered = deepcopy(rows[3])
        tampered["source_records"][0].update(changes)
        assert not stored_sources(tampered)["options"][0]["usable"]
        assert not public_title(tampered)["ai_eligible"]


def test_low_level_parameters_never_interpolate_non_issn_or_extend_incompatible_sources():
    args = (["materials"], "2025-01-01", "2026-01-01", 5)
    for source in ("crossref", "openalex", "doaj"):
        with pytest.raises(ValueError, match="ISSN"):
            online.parameters(source, *args, journal_issn=PRINT + ",type:book")
    for options in ({"legacy": True}, {"openalex_journals_only": 1}):
        with pytest.raises(ValueError, match="OpenAlex"):
            online.parameters("openalex", *args, **{"openalex_journals_only": True, **options})
    with pytest.raises(ValueError, match="OpenAlex"):
        online.parameters("crossref", *args, openalex_journals_only=True)


def test_shared_upstream_limit_neither_retries_nor_applies_only_flag_to_domestic(monkeypatch):
    from molweave import cnjournals
    from molweave.literature import _openalex

    calls = []

    def blocked(*args, **kwargs):
        calls.append((args, kwargs))
        raise _openalex.RateLimited("120")

    monkeypatch.setattr(cnjournals, "search", blocked)
    opt = {
        "sources": ["cnjournals", "openalex"],
        "terms": ["锂离子"],
        "page": 1,
        "journal_issn": None,
        "openalex_journals_only": True,
    }
    rows = run(**opt)
    assert not rows and len(calls) == 1 and not calls[0][1]
    cn, general = rows.search_info["providers"]
    assert cn["status"] == "rate_limited" and cn["retry_after_seconds"] == 120
    assert (
        "openalex_journals_only" not in cn
        and "openalex_journals_only" not in rows.search_info["queries"][0]
    )
    assert general["status"] == "skipped" and general["openalex_journals_only"] is True
    assert general["rejected_journal_type"] == 0 and "未发送" in general["message"]


def test_direct_issn_with_chinese_and_english_titles_uses_existing_directory_only(monkeypatch):
    from molweave.literature import journals

    record = journals.local_journals("Acta Physica Sinica")["rows"][0]
    code = record["issns"][0]
    assert code == "1000-3290"
    a = alex(codes=[code], title="Teaching example of a crystal", language="en")
    b = alex(
        codes=[code],
        doi="10.5555/sample-zh",
        id="https://openalex.org/W123457",
        title="晶体教学示例",
        language="zh",
    )
    a["primary_location"]["source"]["display_name"] = "Acta Physica Sinica"
    b["primary_location"]["source"]["display_name"] = "物理学报"
    monkeypatch.setattr(online, "_request_openalex", lambda _: [a, b])
    refs = run(sources=["openalex"], journal_issn=code, terms=["晶体"])
    assert {r["title"] for r in refs} == {a["title"], b["title"]}
    assert {r["language"] for r in refs} == {"zh", "en"}
    assert all(
        r["domestic"] is True and not r["verified"] and not any(r["eligible"].values()) for r in refs
    )
