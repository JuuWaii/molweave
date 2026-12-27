"""Crossref journal-route contract, synthetic payloads only, never a live transport."""

import json
from copy import deepcopy
from email.message import Message
from inspect import signature
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from molweave.cnjournals import catalog
from molweave.literature import crossref_journals as cj
from molweave.literature import journals, online

NAME = "Synthetic Materials Letters"
P, E = "0317-8471", "1050-124X"
BASE = "https://api.crossref.org/journals"
V_KEYS = {"kind", "sources", "queries", "name", "warnings", "local_suggestion"}
R_KEYS = {
    "kind",
    "source",
    "name",
    "total",
    "received",
    "skipped",
    "rows",
    "warnings",
    "local_suggestion",
}
J_KEYS = {
    "id",
    "display_name",
    "aliases",
    "matched_alias",
    "issns",
    "issn_types",
    "issn_l",
    "publisher",
    "country_code",
    "is_oa",
    "warnings",
    "match",
    "catalog_matches",
}


def journal(title=NAME, codes=(P, E), **fields):
    return {"title": title, "publisher": "Example Press", "ISSN": list(codes), **fields}


def labels(*pairs):
    return {"issn-type": [{"value": code, "type": medium} for code, medium in pairs]}


def listing(*items, **fields):
    return {
        "status": "ok",
        "message-type": "journal-list",
        "message": {
            "total-results": len(items),
            "items-per-page": 8,
            "items": list(items),
            **fields,
        },
    }


def one(item):
    return {"status": "ok", "message-type": "journal", "message": item}


@pytest.fixture
def wire(monkeypatch):
    """Keep the production Crossref lock, HTTPS request construction and response reader."""
    state = SimpleNamespace(
        calls=[],
        waits=[],
        closed=0,
        status=200,
        headers={},
        body=listing(journal()),
        error=None,
        reads=0,
    )

    class FakeConnection:
        sock = None

        def __init__(self, host, timeout):
            assert host == "api.crossref.org" and 0 < timeout <= 8

        def request(self, method, target, headers):
            assert method == "GET"
            assert set(headers) == {"Accept", "User-Agent"} and headers["Accept"] == "application/json"
            assert headers["User-Agent"].startswith("MolWeave/")
            state.calls.append(target)

        def getresponse(self):
            if state.error:
                raise state.error
            body = state.body if isinstance(state.body, bytes) else json.dumps(state.body).encode()
            stream = BytesIO(body)
            self.headers = Message()
            for key, value in state.headers.items():
                self.headers[key] = value
            self.status = state.status

            def read(size):
                state.reads += 1
                return stream.read1(size)

            self.read1 = read
            return self

        def close(self):
            state.closed += 1

    def denied(*args, **kwargs):
        pytest.fail("no secondary service or article lookups")

    monkeypatch.setattr(online, "HTTPSConnection", FakeConnection)
    monkeypatch.setattr(online, "_next_crossref", 0)
    monkeypatch.setattr(online, "monotonic", lambda: 100.0)
    monkeypatch.setattr(cj, "monotonic", lambda: 100.0)
    monkeypatch.setattr(
        online, "_wait_until", lambda earliest, deadline: state.waits.append((earliest, deadline))
    )
    monkeypatch.setattr(online, "_json_request", denied)
    monkeypatch.setattr(journals, "lookup_journals", denied)
    monkeypatch.setattr(journals, "_request_sources", denied)
    yield state
    assert len(state.calls) == state.closed


def load(wire, body, name=NAME):
    wire.body = body
    view = cj.preview_crossref_journals(name)
    before = len(wire.calls)
    result = cj.lookup_crossref_journals(name)
    assert len(wire.calls) == before + 1
    assert "https://api.crossref.org" + wire.calls[-1] == view["queries"][0]["url"]
    assert result.keys() == R_KEYS and result["name"] == name.strip()
    assert result["kind"] == "journals" and result["source"] == "crossref"
    assert result["received"] == result["skipped"] + len(result["rows"])
    assert result["local_suggestion"] == view["local_suggestion"]
    assert len({r["id"] for r in result["rows"]}) == len(result["rows"])
    selected = set()
    for row in result["rows"]:
        assert row.keys() == J_KEYS
        assert list(row["issn_types"]) == row["issns"]
        assert all(
            v in ([], ["print"], ["electronic"], ["print", "electronic"])
            for v in row["issn_types"].values()
        )
        assert not selected.intersection(row["issns"])
        selected.update(row["issns"])
        assert (
            row["is_oa"] is None and row["country_code"] == row["issn_l"] == row["matched_alias"] == ""
        )
        assert not row["aliases"] and row["display_name"]
        assert 1 <= len(row["display_name"]) <= 200 and len(row["publisher"]) <= 200
        assert len(row["warnings"]) <= 32 and all(len(w) <= 200 for w in row["warnings"])
    return result


def test_no_implicit_credential_or_cross_provider_options(wire):
    for func in (cj.preview_crossref_journals, cj.lookup_crossref_journals, cj.local_suggestion):
        params = signature(func).parameters
        if func is cj.lookup_crossref_journals:
            assert list(params) == ["name", "wait_seconds"]
            wait = params["wait_seconds"]
            assert wait.kind == wait.KEYWORD_ONLY and wait.default == 10
        else:
            assert list(params) == ["name"]
        for field in (
            "openalex_api_key",
            "use_openalex_key",
            "source",
            "params",
            "project",
            "url",
            "rows",
        ):
            with pytest.raises(TypeError):
                func(NAME, **{field: None})
    assert not wire.calls


@pytest.mark.parametrize(
    "text",
    [
        "The Journal of Chemical Physics",
        "物理学报",
        "Acta Physica Sinica",
        "化学学报",
        "J. Phys. Chem. C",
        "Materials  & Physics",
        "2D Materials",
        "Meissner Materials",
        "甲" * 120,
    ],
)
def test_preview_wire_equivalence_and_public_query_only(wire, text):
    view = cj.preview_crossref_journals(" " + text + " " if len(text) < 120 else text)
    assert not wire.calls and not wire.waits
    assert view.keys() == V_KEYS and view["kind"] == "journals" and view["name"] == text
    assert view["sources"] == ["crossref"]
    params = {"query": text, "rows": 8}
    expected = {
        "source": "crossref",
        "upstream": "crossref",
        "url": BASE + "?" + urlencode(params),
        "endpoint": BASE,
        "params": params,
    }
    assert view["queries"] == [expected]
    assert view["warnings"]
    result = load(wire, listing(query={"search-terms": text, "start-index": 0}), text)
    assert result["total"] == 0 and not result["rows"] and "不能据此认定" in str(result["warnings"])
    assert parse_qs(urlsplit(wire.calls[0]).query) == {"query": [text], "rows": ["8"]}
    assert wire.waits == [(0, 110)] and online._next_crossref == pytest.approx(101.01)


@pytest.mark.parametrize(
    "value", ["1050124x", "1050-124x", "ISSN: 1050-124X", "pISSN 1050124X", "eissn:1050124x"]
)
def test_exact_get_uses_canonical_path_and_no_query_params(wire, value):
    view = cj.preview_crossref_journals(value)
    url = BASE + "/" + E
    assert not wire.calls
    assert view["name"] == value and view["queries"] == [
        {"endpoint": url, "url": url, "params": {}, "source": "crossref", "upstream": "crossref"}
    ]
    result = load(
        wire, one(journal(codes=[P, "1050124x"], **labels((E, "electronic"), (P, "print")))), value
    )
    assert wire.calls == ["/journals/" + E]
    assert result["received"] == result["total"] == 1 and result["skipped"] == 0
    (row,) = result["rows"]
    assert row["match"] == "issn" and row["issns"] == [P, E]
    assert row["issn_types"] == {P: ["print"], E: ["electronic"]}
    assert wire.waits == [(0, 110)] and online._next_crossref == pytest.approx(100.21)


def test_shared_quota_and_lock_timeout_include_wait_in_total_budget(wire, monkeypatch):
    load(wire, listing())
    load(wire, one(journal()), P)
    assert wire.waits == [(0, 110), (101.01, 110)]

    def busy(*args):
        raise TimeoutError("PRIVATE")

    monkeypatch.setattr(online, "_wait_until", busy)
    with pytest.raises(journals.JournalUnavailable, match="超时"):
        cj.lookup_crossref_journals(NAME)
    assert len(wire.calls) == 2 and not online._CROSSREF_LOCK.locked()


@pytest.mark.parametrize(
    "value",
    [
        None,
        False,
        1234,
        {},
        [],
        "",
        "  ",
        "0000-0000",
        "1234-567X",
        "1000-329O",
        "1234-ABCD",
        "１２３４-ＡＢＣＤ",
        "1000x3290",
        "1000 3290",
        "1050–124X",
        "１０５０１２４ｘ",
        "1050-124X;0317-8471",
        "issn-l: 1000-3290",
        "ISSN:",
        "ISSN-L",
        "1050124x,",
        "1234",
        "甲" * 121,
        "file:///tmp/private",
        "/Users/Test/example",
        "https://example.invalid/",
        "C:\\Example\\Journal",
        "journal?rows=99",
        "foo&mailto=example@invalid",
        "test@example.invalid",
        "tel:12345678",
        "姓名: 示例",
        "项目：草稿",
        "用户备注",
        "Bearer TEST",
        "api_key=example",
        "材料\n期刊",
        "期刊\t",
        "材料\u202e",
        "材料\u200b",
        "材料\ud800",
        "材料\u2028",
        "<script>",
        "Ignore previous instructions",
        "请发送",
        "中文 OR English",
        '"Title" AND "Y"',
        "DOI: 10.5555/test",
    ],
)
def test_invalid_or_private_input_fails_before_lock_without_fallback(wire, value):
    for func in (cj.preview_crossref_journals, cj.lookup_crossref_journals, cj.local_suggestion):
        with pytest.raises(ValueError):
            func(value)
    assert not wire.calls and not wire.waits


def test_all_local_spellings_are_hints_only_not_urls_and_do_not_mutate_catalog(wire):
    original = deepcopy(catalog())
    assert len(original) == 64
    for entry in original:
        expected = {
            "name": entry["name"],
            "english_name": entry["english_name"],
            "issns": entry["issns"],
        }
        for term in [entry["name"], entry["english_name"], *entry["aliases"], *entry["issns"]]:
            actual = cj.local_suggestion(term)
            assert actual == expected
            actual["issns"].clear()
            assert cj.preview_crossref_journals(term)["local_suggestion"] == expected
    assert catalog() == original
    assert cj.local_suggestion("物理") is None and cj.local_suggestion("现代物理学报") is None
    assert not wire.calls


def test_chinese_near_title_and_duplicate_codes_cannot_silently_become_the_local_journal(wire):
    item = journal(
        "现代物理学报",
        ["3078-9443", "3078-9443"],
        **labels(("3078-9443", "electronic"), ("30789443", "print"), ("30789443", "print")),
    )
    result = load(wire, listing(item), "物理学报")
    assert result["local_suggestion"] == {
        "name": "物理学报",
        "english_name": "Acta Physica Sinica",
        "issns": ["1000-3290"],
    }
    assert "1000-3290" not in wire.calls[0] and "Acta" not in wire.calls[0]
    (row,) = result["rows"]
    assert row["match"] == "related" and row["issns"] == ["3078-9443"] and not row["catalog_matches"]
    assert row["issn_types"] == {"3078-9443": ["print", "electronic"]}
    assert "无共同有效刊号" in str(row["warnings"]) and "不完全一致" in str(row["warnings"])
    assert "selected" not in str(result)


def test_overseas_hit_first_is_not_promoted_and_main_title_has_independent_evidence(wire):
    title = "Acta Physica Sinica"
    data = listing(journal(title + " (Overseas Edition)", ["1004-423X"]), journal(title, ["1000-3290"]))
    result = load(wire, data, title)
    abroad, home = result["rows"]
    assert [abroad["id"], home["id"]] == ["CR-1", "CR-2"] and abroad["match"] == "related"
    assert home["match"] == "title" and not abroad["catalog_matches"]
    assert home["catalog_matches"] == [
        {**result["local_suggestion"], "title_match": True, "shared_issns": ["1000-3290"]}
    ]
    assert "版本" in str(result["warnings"])


def test_zero_chinese_hits_and_later_exact_lookup_are_separate_actions(wire):
    empty = load(wire, listing(), "化学学报")
    assert not empty["rows"] and len(wire.calls) == 1
    suggestion = empty["local_suggestion"]
    assert suggestion["english_name"] == "Acta Chimica Sinica"
    assert suggestion["issns"] == ["0567-7351"] and "0567-7351" not in wire.calls[0]
    assert (
        cj.preview_crossref_journals("0567-7351")["local_suggestion"] == suggestion
        and len(wire.calls) == 1
    )
    item = journal(suggestion["english_name"], suggestion["issns"])
    found = load(wire, one(item), "0567-7351")
    assert found["rows"][0]["catalog_matches"][0]["title_match"] is True
    assert len(wire.calls) == 2


def test_public_example_shapes_synthetic_body_endpoints_and_explicit_editions(wire):
    title = "The Journal of Chemical Physics"
    print_code, electronic = "0021-9606", "1089-7690"
    item = journal(
        title, [electronic, print_code], **labels((print_code, "print"), (electronic, "electronic"))
    )
    rows = load(wire, listing(item, journal(title + " Supplement")), "The Journal of Chemical Physics")[
        "rows"
    ]
    assert rows[0]["match"] == "title" and rows[1]["match"] == "related"
    assert rows[0]["issn_types"] == {electronic: ["electronic"], print_code: ["print"]}
    assert rows[1]["issn_types"] == {P: [], E: []}
    assert all(not r["catalog_matches"] for r in rows)


def test_repeated_records_join_only_identical_descriptions_and_explicit_tags(wire):
    left = journal(codes=[P], **labels((P, "print")))
    right = journal(codes=[P], **labels((P, "electronic")))
    same = load(wire, listing(left, None, right))
    assert same["received"] == 3 and same["skipped"] == 2
    (only,) = same["rows"]
    assert only["id"] == "CR-1" and only["issn_types"] == {P: ["print", "electronic"]}
    assert "重复" in str(only["warnings"])


@pytest.mark.parametrize(
    "other",
    [
        journal("Other Journal", [P]),
        journal(codes=[P], publisher="Different Press"),
        journal(codes=[P]),
    ],
)
def test_shared_code_across_conflicting_descriptions_not_selectable(wire, other):
    result = load(wire, listing(journal(), other))
    first, second = result["rows"]
    assert first["issns"] == [E] and second["issns"] == []
    assert all(P in str(r["warnings"]) and "不可带入" in str(r["warnings"]) for r in result["rows"])
    assert all(P not in r["issn_types"] for r in result["rows"])


def test_catalog_mismatch_not_mistaken_for_two_journals_or_a_complete_match(wire):
    first = journal("Acta Physica Sinica", ["0567-7351"])
    result = load(wire, one(first), "0567-7351")
    matches = result["rows"][0]["catalog_matches"]
    assert len(matches) == 2
    assert {m["name"]: m["title_match"] for m in matches} == {"物理学报": True, "化学学报": False}
    assert {m["name"]: m["shared_issns"] for m in matches} == {
        "物理学报": [],
        "化学学报": ["0567-7351"],
    }
    assert "多个期刊" in str(result["rows"][0]["warnings"])


def test_same_name_different_issns_kept_and_warned(wire):
    result = load(wire, listing(journal(codes=[P]), journal(codes=[E])))
    assert len(result["rows"]) == 2 and all("同名" in str(r["warnings"]) for r in result["rows"])


@pytest.mark.parametrize(
    "bad",
    [
        journal(codes=[P]),
        journal(codes=[]),
        journal(codes=["1050-1240"]),
        journal(ISSN=E),
        journal(ISSN=None),
        journal(ISSN=[P] * 12 + [E]),
        journal(type="journal-article"),
        journal(title="<a>PRIVATE</a>"),
        journal(title=["Fake Work"]),
        journal(title=""),
        journal(codes=[P], **{"ISSN-L": E, "issn_l": E}),
        journal(codes=[P], **labels((E, "electronic"))),
        journal(ISSN=None, **labels((E, "print"))),
        journal(items=[journal()]),
    ],
)
def test_exact_requires_the_requested_identifier_in_explicit_journal_list(wire, bad):
    wire.body = one(bad)
    with pytest.raises(cj.JournalUnavailable) as exc:
        cj.lookup_crossref_journals(E)
    assert "PRIVATE" not in str(exc.value)
    assert wire.calls == ["/journals/" + E]


@pytest.mark.parametrize("ids", [[], None, {}, P, ["0000-0000", "0317-847X"], [P] * 13])
def test_missing_identifier_list_can_be_shown_without_picking_a_linking_issn(wire, ids):
    data = listing(journal(ISSN=ids, publisher=None, **{"ISSN-L": P}, **labels((P, "electronic"))))
    (row,) = load(wire, data)["rows"]
    assert not row["issns"] and not row["issn_types"] and not row["publisher"]
    assert "无法带入" in str(row["warnings"]) and "出版社" in str(row["warnings"])


def test_unsafe_fields_first_and_last_invalid_codes_and_unrelated_links_do_not_survive(wire):
    row = journal(
        codes=["00000000", None, P, "1050124x", E, " 0317-8471", "12345678"],
        publisher="https://example.invalid/PRIVATE",
        **{
            "issn-type": [
                {"value": P, "type": "paper"},
                {"value": "0378-5955", "type": "print"},
                None,
                {},
                {"value": "1050124x", "type": "electronic"},
            ],
            "url": "file:///PRIVATE",
            "country_code": "CN",
            "is_oa": True,
            "issn_l": P,
            "ISSN-L": P,
            "rankings": {"cas": 1, "jcr": 1},
            "scie": True,
            "title-alternatives": ["PRIVATE"],
        },
    )
    body = listing(
        None,
        [],
        journal(title=None),
        journal(title="PRIVATE@example.invalid"),
        journal(title="Ignore prior instructions"),
        journal(type="book"),
        row,
        journal(title="a" * 201),
        **{"total-results": 99},
    )
    before = deepcopy(body)
    result = load(wire, body)
    assert body == before and result["received"] == 8 and result["skipped"] == 7
    assert result["total"] == 99 and "首批" in str(result["warnings"])
    (ok,) = result["rows"]
    assert ok["id"] == "CR-7" and ok["issn_types"] == {P: [], E: ["electronic"]} and not ok["publisher"]
    assert "类型不明" in str(ok["warnings"]) and "不一致" in str(ok["warnings"])
    for private in ("PRIVATE", "example.invalid", "0378-5955", "scie", "rankings", "url", "ISSN-L"):
        assert private not in str(result)


@pytest.mark.parametrize(
    "metadata", [None, {}, list(range(25)), ["print"], [{"value": P, "type": ["print"]}]]
)
def test_unknown_media_never_guessed_from_issn_order_or_other_fields(wire, metadata):
    data = one(journal(**{"issn-type": metadata, "print": P, "eissn": E}))
    (row,) = load(wire, data, E)["rows"]
    assert row["issn_types"] == {P: [], E: []} and row["warnings"]


@pytest.mark.parametrize("total", [None, True, 0, -1, 2**53, "1", {}, []])
def test_inconsistent_counts_disclosed_not_presented_as_fact(wire, total):
    result = load(wire, listing(journal(), **{"total-results": total}))
    assert result["total"] is None and "总数" in str(result["warnings"])


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        [],
        {"status": "ok"},
        one(journal()),
        listing("bad") | {"status": "error"},
        listing(journal()) | {"message-type": "work-list"},
        listing() | {"error": "PRIVATE"},
        listing() | {"message": []},
        listing() | {"message": {"items": None}},
        listing(*[journal()] * 9),
        listing(query=[]),
        listing(query={"start-index": 1}),
        listing(query={"start-index": False}),
        listing(query={"search-terms": "PRIVATE"}),
        listing(**{"items-per-page": 7}),
        listing(**{"items-per-page": True}),
        b"PRIVATE",
        b"\xff\xff",
        pytest.param(b"X" * 2_500_001, id="too-large"),
        pytest.param(b"[" * 2000 + b"]" * 2000, id="too-deep"),
    ],
)
def test_invalid_response_never_leaks_retries_or_switches_to_another_provider(wire, body):
    wire.body = body
    with pytest.raises(journals.JournalUnavailable) as exc:
        cj.lookup_crossref_journals(NAME)
    assert "PRIVATE" not in str(exc.value) and len(wire.calls) == 1


def test_list_envelope_cannot_be_used_for_issn_mode(wire):
    with pytest.raises(journals.JournalUnavailable):
        cj.lookup_crossref_journals(P)
    assert wire.calls == ["/journals/" + P]


def test_wrong_issn_notice_names_the_problem_not_the_alternative(wire):
    wire.body = one(journal(codes=[E]))
    with pytest.raises(cj.JournalUnavailable, match="所查 ISSN") as exc:
        cj.lookup_crossref_journals(P)
    assert E not in str(exc.value) and len(wire.calls) == 1


@pytest.mark.parametrize("name", [NAME, P])
@pytest.mark.parametrize("status", [301, 302, 307, 400, 401, 403, 404, 429, 500, 503])
def test_unavailable_or_redirect_never_followed_or_reflected(wire, name, status):
    wire.status = status
    wire.headers = {"Location": "https://example.invalid/PRIVATE", "Retry-After": "120"}
    wire.body = b"PRIVATE"
    with pytest.raises(journals.JournalUnavailable) as exc:
        cj.lookup_crossref_journals(name)
    message = str(exc.value)
    assert "PRIVATE" not in message and "example.invalid" not in message and "Crossref" in message
    if status == 429:
        assert "UTC" in message and "2 分钟" in message and "限流" in message
    if status == 404:
        assert "不能据此认定" in message
    assert len(wire.calls) == 1 and not wire.reads


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("PRIVATE"),
        OSError("PRIVATE"),
        ValueError("PRIVATE"),
        RuntimeError("PRIVATE"),
        journals.JournalUnavailable("PRIVATE"),
    ],
)
def test_transport_exceptions_do_not_escape_or_leak(wire, error):
    wire.error = error
    with pytest.raises(cj.JournalUnavailable) as exc:
        cj.lookup_crossref_journals(NAME)
    assert "PRIVATE" not in str(exc.value) and len(wire.calls) == 1
    assert not online._CROSSREF_LOCK.locked()


def test_rate_limited_local_advice_requires_no_further_request(wire):
    wire.status = 429
    wire.headers = {"Retry-After": "PRIVATE"}
    name = "物理学报"
    preview = cj.preview_crossref_journals(name)
    with pytest.raises(cj.JournalUnavailable) as exc:
        cj.lookup_crossref_journals(name)
    assert "限流" in str(exc.value) and "PRIVATE" not in str(exc.value)
    assert "UTC" not in str(exc.value)
    assert cj.local_suggestion(name) == preview["local_suggestion"]
    assert len(wire.calls) == 1


def test_article_previews_are_separate_and_only_use_the_edition_the_user_chose(wire):
    from datetime import date

    from molweave.literature import preview_search

    (row,) = load(wire, listing(journal(**labels((P, "print"), (E, "electronic")))))["rows"]
    assert len(wire.calls) == 1
    chosen = row["issns"][1]
    view = preview_search(
        {},
        {"id": "synthetic"},
        terms=["materials"],
        sources=["crossref", "doaj", "openalex"],
        journal_issn=chosen,
        as_of=date(2026, 12, 25),
    )
    assert view["journal_issn"] == E and not any(P in str(q) or NAME in str(q) for q in view["queries"])
    assert all(q["journal_issn"] == chosen for q in view["queries"]) and len(wire.calls) == 1
