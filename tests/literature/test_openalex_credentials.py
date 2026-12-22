"""Offline-only transport tests. All token values and article records are synthetic."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from email.message import Message
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from molweave import cnjournals, literature
from molweave.cnjournals import _online as domestic
from molweave.literature import _openalex as access
from molweave.literature import online

KEY = "TEST-OPENALEX-ONLY-0001"
SECOND = "TEST-OPENALEX+ONLY/0002=="
DAY = date(2026, 12, 22)
DOI = "10.5555/test-synthetic-1"
OTHER = "10.5555/test-synthetic-2"
PLAN = {"id": "test-plan"}
HOST = "api.openalex.org"
DAYS = ("2025-01-01", DAY.isoformat())
TERMS = ["锂离子"]
ALL = ["cnjournals", "openalex", "crossref", "cn_crossref", "doaj", "cn_doaj", "europe_pmc"]


def article(doi):
    return {
        "id": "https://openalex.org/W123456",
        "type": "article",
        "doi": doi,
        "is_retracted": False,
        "title": "锂离子测试题录",
        "authorships": [{"raw_author_name": "测试甲"}],
        "language": "zh",
        "publication_year": 2025,
        "publication_date": "2025-09-08",
        "primary_location": {
            "source": {"display_name": "物理化学学报", "issn": ["1000-6818"], "type": "journal"}
        },
    }


@pytest.fixture
def transport(monkeypatch):
    state = SimpleNamespace(calls=[], closed=0, status=200, headers={}, error=None, echo=None)

    class FakeHTTPS:
        sock = None
        debug = 1

        def __init__(self, host, timeout):
            self.host = host
            assert 0 < timeout <= 10

        def set_debuglevel(self, level):
            self.debug = level

        def request(self, method, path, headers):
            assert method == "GET"
            if "Authorization" in headers:
                assert self.debug == 0
            self.path = path
            state.calls.append((self.host, path, dict(headers)))

        def getresponse(self):
            self.status = 200
            self.headers = Message()
            self.headers["Content-Type"] = "application/json"
            if self.host == HOST:
                if state.error:
                    raise state.error
                self.status = state.status
                for k, v in state.headers.items():
                    self.headers[k] = v
                body = (
                    article(unquote(self.path.split("/doi:")[1]))
                    if "/doi:" in self.path
                    else {"results": [article(DOI)]}
                )
                if state.echo:
                    body = state.echo(body)
            elif self.host == "api.crossref.org":
                item = {
                    "title": ["锂离子测试题录"],
                    "type": "journal-article",
                    "DOI": DOI,
                    "container-title": ["物理化学学报"],
                    "author": [{"family": "测试甲"}],
                    "published": {"date-parts": [[2025, 9, 8]]},
                }
                body = {"status": "ok", "message": {"items": [item]} if "?" in self.path else item}
            elif self.host == "www.ebi.ac.uk":
                body = {"resultList": {"result": []}}
            else:
                assert self.host == "doaj.org"
                body = {"results": []}
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.read1 = BytesIO(raw).read1
            return self

        def close(self):
            state.closed += 1

    for module in (online, domestic):
        monkeypatch.setattr(module, "HTTPSConnection", FakeHTTPS)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    monkeypatch.setattr(online, "_next_crossref", 0.0)
    monkeypatch.setattr(online, "_next_doaj", 0.0)
    yield state
    assert state.closed == len(state.calls)


def search(sources, key=KEY, terms=TERMS):
    return literature.search_literature(
        {}, PLAN, online=True, sources=sources, terms=terms, as_of=DAY, openalex_api_key=key
    )


def batch(key=KEY, *dois, source="openalex", project=None):
    return literature.lookup_dois(
        project or {},
        PLAN,
        online=True,
        dois=list(dois or [DOI]),
        source=source,
        openalex_api_key=key,
        as_of=DAY,
    )


def statuses(rows):
    public = json.dumps([rows, vars(rows)], ensure_ascii=False).casefold()
    for private in (KEY, SECOND, "Bearer ", "Authorization", "openalex_api_key"):
        assert private.casefold() not in public
    return [p["status"] for p in rows.search_info["providers"]]


@pytest.mark.parametrize("key", [None, KEY, SECOND])
def test_all_seven_searches_match_the_preview_and_only_the_two_openalex_views_use_auth(transport, key):
    preview = literature.preview_search({}, PLAN, sources=ALL, terms=TERMS, as_of=DAY)
    assert not transport.calls
    rows = search(ALL, key)
    assert sorted(f"https://{h}{p}" for h, p, _ in transport.calls) == sorted(
        query["url"] for query in preview["queries"]
    )
    for host, _, headers in transport.calls:
        assert headers.get("Authorization") == ("Bearer " + key if key and host == HOST else None)
    assert statuses(rows)[:3] == ["ok", "ok", "ok"]
    assert len(rows) == 1 and not rows[0]["verified"] and not rows[0]["method_verified"]
    assert set(rows[0]["upstreams"]) == {"openalex", "crossref"}


def test_two_independent_doi_legs_then_anonymous(transport):
    for source, key in (("crossref", None), ("openalex", SECOND), ("openalex", None)):
        rows = batch(key, DOI, DOI.upper(), source=source)
        assert statuses(rows) == ["ok"]
        host, path, headers = transport.calls[-1]
        assert (
            "https://" + host + path
            == literature.preview_dois([DOI], source=source)["queries"][0]["url"]
        )
        assert headers.get("Authorization") == ("Bearer " + key if key else None)
        assert len(rows) == 1 and not rows[0]["verified"]
    assert len(transport.calls) == 3


def test_simultaneous_projects_and_following_batch_never_share_auth(transport):
    def one(index):
        key = (KEY, SECOND, None)[index % 3]
        return batch(key, DOI + str(index), project={"name": "test-project-" + str(index)})

    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows in pool.map(one, range(9)):
            assert statuses(rows) == ["ok"]
    assert len(transport.calls) == 9
    for host, path, headers in transport.calls:
        assert host == HOST
        key = (KEY, SECOND, None)[int(path[-1]) % 3]
        assert headers.get("Authorization") == ("Bearer " + key if key else None)
    assert statuses(batch(None)) == ["ok"]
    assert "Authorization" not in transport.calls[-1][2]


@pytest.mark.parametrize(
    "code, expected", [(401, "auth_error"), (403, "auth_error"), (429, "rate_limited")]
)
@pytest.mark.parametrize("first", ["cnjournals", "openalex", "doi"])
def test_denied_or_limited_stops_only_this_upstream(transport, monkeypatch, code, expected, first):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 22, 10, 1, 24, tzinfo=UTC)

    monkeypatch.setattr(access, "datetime", Clock)
    transport.status = code
    transport.headers = {"Retry-After": "43896", "Location": "https://example.invalid/" + KEY}
    transport.echo = lambda _: {"error": KEY}
    if first == "doi":
        rows = batch(KEY, DOI, OTHER)
        assert statuses(rows) == [expected, "skipped"]
    else:
        other = "openalex" if first == "cnjournals" else "cnjournals"
        rows = search([first, "crossref", other])
        assert statuses(rows) == [expected, "ok", "skipped"]
        assert len(rows) == 1 and rows[0]["upstreams"] == ["crossref"]
    assert [h for h, _, _ in transport.calls].count(HOST) == 1
    provider = rows.search_info["providers"][0]
    if code == 429:
        assert provider["retry_after_seconds"] == 43896
        assert provider["retry_at"] == "2026-12-22T22:13:00+00:00"
        assert "2026-12-22 22:13:00 UTC" in provider["message"]
    else:
        assert str(code) in provider["message"] and "retry_at" not in provider
    assert provider["message"] in rows.warnings


@pytest.mark.parametrize("source", ["openalex", "cnjournals", "doi"])
@pytest.mark.parametrize(
    "mode",
    ["header", "field", "escaped", "normalized", "html", "url", "malformed", "redirect", "exception"],
)
def test_untrusted_success_error_and_redirect_do_not_echo_anything(
    transport, caplog, capsys, source, mode
):
    if mode == "header":
        transport.headers = {"X-Test": KEY}
    elif mode == "redirect":
        transport.status = 302
        transport.headers = {"Location": "https://example.invalid/" + KEY}
    elif mode == "exception":
        transport.error = OSError("TEST exception " + KEY)
    elif mode == "malformed":
        transport.echo = lambda _: b"broken " + KEY.encode()
    elif mode == "escaped":
        transport.echo = lambda item: (
            json.dumps({**item, "ignored": KEY}).replace(KEY, r"\u0054" + KEY[1:]).encode()
        )
    else:

        def contaminate(body):
            item = body["results"][0] if "results" in body else body
            item["title"] = {
                "field": KEY,
                "html": KEY.replace("-", "&#45;"),
                "url": KEY.replace("-", "%2D"),
                "normalized": KEY[:5] + "<i></i>" + KEY[5:].lower(),
            }[mode]
            return body

        transport.echo = contaminate
    rows = batch() if source == "doi" else search([source])
    assert statuses(rows) == ["error"] and not rows and len(transport.calls) == 1
    assert KEY not in caplog.text + str(capsys.readouterr())
    assert "example.invalid" not in str(vars(rows))


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        123,
        {},
        "",
        "TEST-12",
        "TEST" + "a" * 253,
        "TEST-中文-only",
        KEY + "\n",
        KEY + " ",
        " " + KEY,
        "Bearer " + KEY,
        KEY + "===",
        KEY + "=x",
    ],
)
def test_invalid_values_fail_before_any_query(value, transport):
    with pytest.raises(ValueError) as err:
        literature.validate_openalex_key(value)
    assert KEY not in str(err.value)
    if value is not None:
        with pytest.raises(ValueError):
            search(ALL, value)
    assert not transport.calls


def test_reject_wrong_host_mode_or_public_overlap_before_connecting(transport):
    for value in ("TEST-123", "TEST" + "A" * 252, "TEST-._~+/-=="):
        assert literature.validate_openalex_key(value) is None
    for action in (
        lambda: batch(KEY, source="crossref"),
        lambda: search(["crossref", "doaj"]),
        lambda: search(ALL, terms=[KEY]),
        lambda: batch(KEY, DOI, "10.5555/" + KEY.lower()),
        lambda: literature.search_literature({}, PLAN, openalex_api_key=KEY),
        lambda: online._read_json("api.crossref.org", "/works?", 0, openalex_api_key=KEY),
        lambda: online._read_json(HOST, "/other", 0, openalex_api_key=KEY),
        lambda: domestic._read_json(HOST + ".invalid", {}, openalex_api_key=KEY),
    ):
        with pytest.raises(ValueError) as err:
            action()
        assert KEY.lower() not in str(err.value).lower()
    assert not transport.calls


def test_domestic_direct_search_preserves_date_and_limit_hints(transport):
    transport.status = 429
    transport.headers = {"Retry-After": "77"}
    rows = cnjournals.search(TERMS, *DAYS, openalex_api_key=KEY)
    assert not rows and rows.rate_limited and rows.status == "rate_limited"
    assert rows.retry_after_seconds == 77 and datetime.fromisoformat(rows.retry_at).tzinfo == UTC
    assert KEY not in str(vars(rows))


@pytest.mark.parametrize(
    "hint, seconds",
    [
        ("Tue, 22 Dec 2026 22:13:00 GMT", 43896),
        ("Tue, 22 Dec 2026 08:00:00 GMT", 0),
        ("Fri, 22 Dec 2026 22:13:00 GMT", None),
        ("Tue, 32 Dec 2026 22:13:00 GMT", None),
        (KEY, None),
        ("001 2", None),
    ],
)
def test_retry_hint_is_a_valid_time_or_omitted(transport, monkeypatch, hint, seconds):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 22, 10, 1, 24, tzinfo=UTC)

    monkeypatch.setattr(access, "datetime", Clock)
    transport.status = 429
    transport.headers = {"Retry-After": hint}
    rows = batch()
    assert statuses(rows) == ["rate_limited"]
    provider = rows.search_info["providers"][0]
    assert provider.get("retry_after_seconds") == seconds
    assert ("retry_at" in provider) == (seconds is not None)
    assert hint not in provider["message"]


@pytest.mark.parametrize("first", ["openalex", "cnjournals", "doi"])
def test_reflection_in_unused_metadata_stops_the_remaining_openalex_requests(transport, first):
    transport.echo = lambda body: {**body, "ignored-test-field": KEY}
    if first == "doi":
        rows = batch(KEY, DOI, OTHER)
    else:
        other = "openalex" if first == "cnjournals" else "cnjournals"
        rows = search([first, other])
    assert not rows and statuses(rows) == ["error", "skipped"]
    assert len(transport.calls) == 1


@pytest.mark.parametrize("source", ["openalex", "cnjournals", "doi"])
def test_unexpected_transport_error_with_reflected_credentials_is_isolated(transport, source):
    class SyntheticTransportError(Exception):
        pass

    transport.error = SyntheticTransportError(KEY.replace("-", "%2D"))
    if source == "doi":
        rows = batch(KEY, DOI, OTHER)
        assert statuses(rows) == ["error", "skipped"]
    else:
        other = "openalex" if source == "cnjournals" else "cnjournals"
        rows = search([source, other, "crossref"])
        assert statuses(rows) == ["error", "skipped", "ok"]
        assert len(rows) == 1 and rows[0]["upstreams"] == ["crossref"]
    assert sum(h == HOST for h, _, _ in transport.calls) == 1
    assert "%2D" not in " ".join(rows.warnings)
