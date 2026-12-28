"""Offline topic searches: resume one exact source, never a URL from storage."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from email.message import Message
from threading import Event
from types import SimpleNamespace

import pytest

from molweave import literature, workflow
from molweave.cnjournals import _online as domestic
from molweave.literature import online, terms
from molweave.models import RestoreSearch
from molweave.storage import Conflict
from tests.core.test_discovery import Desk
from tests.core.test_partial_dates import item

ROUTE = "/literature"
PREVIEW = ROUTE + "/preview"
RESTORE = ROUTE + "/restore"
SOURCES = list(online.UPSTREAMS)
PUBLIC = {"terms": ["water dimer"], "date_from": "2022-03-05", "date_to": "2025-04-16", "limit": 7}
EXAMPLE = "TEST-OPENALEX-NOT-A-REAL-KEY"
EMPTY = {"status": "ok", "message": {"items": []}, "results": [], "resultList": {"result": []}}


@pytest.fixture
def wire(monkeypatch):
    """One fake monotonic clock across dispatcher, quota locks and two HTTPS adapters."""
    state = SimpleNamespace(
        calls=[], closed=0, now=100.0, advance=0, delay=0, eof=0, code=200, response=EMPTY
    )

    def sleep(seconds):
        assert seconds >= 0
        state.now += seconds

    class Peer:
        def __init__(self, host, *, timeout):
            self.host, self.sock = host, self
            self.timeouts = []
            self.settimeout(timeout)

        def settimeout(self, t):
            assert 0 < t <= 30
            self.timeouts.append(t)

        def request(self, method, path, headers):
            assert method == "GET"
            self.url = f"https://{self.host}{path}"
            self.headers_sent = headers
            state.calls.append(self)
            sleep(state.advance)

        def getresponse(self):
            if self.timeouts[-1] < state.delay:
                sleep(self.timeouts[-1])
                raise TimeoutError("private exception text")
            sleep(state.delay)
            headers = Message()
            headers["Content-Type"] = "application/json"
            if state.code != 200:
                headers["Location"] = "https://example.invalid/private-reply"
                headers["Retry-After"] = "119"
            blocks = [json.dumps(state.response).encode(), b""]

            def read(n):
                assert state.code == 200 and 0 < n <= 65536
                block = blocks.pop(0)
                if not block:
                    sleep(state.eof)
                return block

            self.sock = None  # Connection: close detaches the socket before the last block.
            return SimpleNamespace(status=state.code, headers=headers, read1=read)

        def close(self):
            state.closed += 1

    for mod in (domestic, online):
        monkeypatch.setattr(mod, "HTTPSConnection", Peer)
        monkeypatch.setattr(mod, "monotonic", lambda: state.now)
    monkeypatch.setattr(online, "sleep", sleep)
    monkeypatch.setattr(online, "_next_doaj", 0)
    monkeypatch.setattr(online, "_next_crossref", 0)
    return state


def preview(d, **args):
    settings = {**d.plan, **PUBLIC, "sources": ["crossref"], **args}
    view = d.send(PREVIEW, settings)
    return view, dict(settings, online=True, consent=True, preview_id=view["preview_id"])


def restore(d, p, source, index=-1):
    n = len(p["search_history"]) + index if index < 0 else index
    return d.send(RESTORE, dict(d.plan, index=n, source=source, updated_at=p["updated_at"]))


@pytest.mark.parametrize("source", SOURCES)
def test_wait_is_local_single_use_and_checks_the_last_byte(service, wire, source):
    d = Desk(service)
    wire.delay = 11
    first, action = preview(d, sources=[source])
    assert first["wait_seconds"] == 10 and not wire.calls
    p = d.send(ROUTE, action)
    hit = p["search_history"][-1]
    assert hit["providers"][0]["status"] == "timeout" and hit["wait_seconds"] == 10
    assert wire.calls[0].timeouts[0] == 8 and wire.closed == 1
    d.send(ROUTE, action, 409)
    form = restore(d, p, source)
    assert form["options"] == dict(PUBLIC, sources=[source], page=1)
    assert wire.closed == 1
    long, action = preview(d, **form["options"], wait_seconds=30)
    assert first["queries"] == long["queries"] and long["wait_seconds"] == 30
    p = d.send(ROUTE, action)
    assert p["search_history"][-1]["providers"][0]["status"] == "empty"
    assert wire.calls[1].timeouts[0] == 30 and wire.closed == 2
    assert wire.calls[0].url == wire.calls[1].url == first["queries"][0]["url"]
    assert all("wait" not in c.url and "Authorization" not in c.headers_sent for c in wire.calls)
    assert all(t <= 19 for t in wire.calls[1].timeouts[2:])
    assert "wait_seconds" not in restore(d, p, source)["options"]
    d.send(ROUTE, action, 409)
    assert len(wire.calls) == 2
    for seconds in (10, 30):
        wire.delay, wire.eof = 2, seconds - 2
        _, action = preview(d, sources=[source], wait_seconds=seconds)
        hit = d.send(ROUTE, action)["search_history"][-1]
        assert hit["providers"][0]["status"] == "timeout" and hit["returned"] == 0
    assert wire.closed == len(wire.calls) == 4


@pytest.mark.parametrize("source", ["crossref", "cn_crossref", "doaj", "cn_doaj"])
@pytest.mark.parametrize("seconds", [10, 30])
def test_rate_gate_and_dispatch_do_not_restart_the_clock(service, wire, source, seconds):
    d = Desk(service)
    gate = "_next_" + online.UPSTREAMS[source]
    setattr(online, gate, wire.now + seconds)
    _, action = preview(d, sources=[source], wait_seconds=seconds)
    provider = d.send(ROUTE, action)["search_history"][-1]["providers"][0]
    assert provider["status"] == "skipped" and provider["reason"] == "local_timeout"
    assert not wire.calls
    setattr(online, gate, wire.now + seconds - 3)
    wire.advance = 2
    _, action = preview(d, sources=[source], wait_seconds=seconds)
    provider = d.send(ROUTE, action)["search_history"][-1]["providers"][0]
    assert provider["status"] == "empty" and wire.calls[0].timeouts[:2] == [3, 1]
    assert wire.closed == 1


def test_dispatch_delay_is_counted_before_the_worker_starts(service, wire, monkeypatch):
    d = Desk(service)
    view, action = preview(d, sources=["openalex"], wait_seconds=30)

    class DelayedPool(ThreadPoolExecutor):
        def submit(self, *args, **kwargs):
            wire.now += 30
            return super().submit(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(online, "ThreadPoolExecutor", DelayedPool)
        result = d.send(ROUTE, action)["search_history"][-1]["providers"][0]
        assert result["status"] == "skipped" and result["reason"] == "local_timeout"
    assert not wire.calls
    # A budget cannot be borrowed by an adapter constructing a different URL.
    view["queries"][0]["url"] += "&page=2"
    [(_, result)] = online.retrieve(view)
    assert result["status"] == "error" and not wire.calls
    _, action = preview(d, sources=["openalex"])
    d.send(ROUTE, action)
    assert len(wire.calls) == 1 and wire.calls[0].timeouts[0] == 8


@pytest.mark.parametrize(
    "status,label",
    [(401, "auth_error"), (403, "auth_error"), (429, "rate_limited"), (302, "error"), (503, "error")],
)
@pytest.mark.parametrize("source", ["cnjournals", "openalex", "cn_crossref", "doaj"])
def test_denial_is_not_a_retry_or_a_blank_page(service, wire, status, label, source):
    d = Desk(service)
    wire.code = status
    keyed = online.UPSTREAMS[source] == "openalex"
    _, action = preview(d, sources=[source], wait_seconds=30, use_openalex_key=keyed)
    if keyed:
        action["openalex_api_key"] = EXAMPLE
    p = d.send(ROUTE, action)
    result = p["search_history"][-1]["providers"][0]
    assert result["status"] == label and result["count"] == 0
    if status == 429:
        assert result["retry_after_seconds"] == 119 and "UTC" in result["message"]
    assert EXAMPLE not in str(p) and "private-reply" not in str(p)
    assert (
        "Authorization" in wire.calls[0].headers_sent
        if keyed
        else "Authorization" not in wire.calls[0].headers_sent
    )
    assert EXAMPLE not in wire.calls[0].url
    d.send(ROUTE, action, 409)
    assert wire.closed == len(wire.calls) == 1


def test_no_inherited_key_or_reflection_and_no_backdoor_to_other_endpoints(service, wire):
    d = Desk(service)
    for bad in (None, 0, 9, 31, "30", 30.0, True, [30]):
        d.send(PREVIEW, dict(d.plan, wait_seconds=bad, sources=["openalex"]), 422)
    for sources in (["crossref", "cn_crossref"], ["doaj", "openalex"], None):
        d.send(PREVIEW, dict(d.plan, sources=sources, wait_seconds=30), 422)
    d.send(ROUTE + "/doi/preview", dict(d.plan, dois=["10.0000/test"], wait_seconds=30), 422)
    d.send("/assistant/preview", dict(d.plan, wait_seconds=30), 422)
    d.send(ROUTE, {"online": True, "consent": True, "wait_seconds": 30}, 403)
    for seconds, change, status in ((10, 30, 409), (30, 10, 409), (30, "30", 422), (30, 31, 422)):
        _, action = preview(d, wait_seconds=seconds)
        d.send(ROUTE, dict(action, wait_seconds=change), status)
        d.send(ROUTE, action, 409)
    _, action = preview(d, wait_seconds=30)
    d.send(ROUTE, dict(action, openalex_api_key=EXAMPLE), 422)
    d.send(ROUTE, action, 409)
    assert not wire.calls
    _, action = preview(d, sources=["openalex"], use_openalex_key=True, wait_seconds=30)
    wire.response = {"results": [], "untrusted": EXAMPLE}
    p = d.send(ROUTE, dict(action, openalex_api_key=EXAMPLE))
    assert p["search_history"][-1]["providers"][0]["status"] == "error"
    assert EXAMPLE not in str(p)
    form = restore(d, p, "openalex")
    assert "key" not in str(form) and "wait_seconds" not in str(form)
    view, action = preview(d, **form["options"])
    assert view["wait_seconds"] == 10 and not view["use_openalex_key"]
    wire.response = EMPTY
    d.send(ROUTE, action)
    assert "Authorization" not in wire.calls[-1].headers_sent
    assert all(EXAMPLE.encode() not in content for content in d.archive().values())


@pytest.mark.parametrize(
    "options",
    [
        {"sources": SOURCES, "openalex_journals_only": True, "include_partial_dates": True},
        {
            "sources": ["openalex", "crossref", "doaj"],
            "page": 10,
            "journal_issn": "10003290",
            "openalex_journals_only": True,
        },
        {
            "sources": ["cnjournals", "cn_crossref", "cn_doaj"],
            "page": 8,
            "terms": ["物理学报", "water cluster"],
            "include_partial_dates": True,
        },
        {
            "sources": ["crossref", "openalex", "cn_crossref", "doaj", "cn_doaj", "cnjournals"],
            "page": 5,
            "terms": ["水二聚体", "hydrogen bond"],
        },
    ],
)
def test_preserve_actual_single_query_across_mixed_filters_and_old_history(service, wire, options):
    d = Desk(service)
    view, action = preview(d, **options)
    p = d.send(ROUTE, action)
    calls = len(wire.calls)
    assert sorted(c.url for c in wire.calls) == sorted(q["url"] for q in view["queries"])
    saved = p["search_history"][0]
    before = d.read()
    for i, source in enumerate(view["sources"]):
        form = restore(d, p, source)
        restored = form["options"]
        assert restored["sources"] == [source]
        assert restored["page"] == view["page"]
        assert restored["terms"] == view["terms"]
        for k in ("limit", "date_from", "date_to", "journal_issn"):
            assert restored.get(k) == view.get(k)
        expected = []
        if source not in online.DOMESTIC_SOURCES and view.get("include_partial_dates"):
            expected.append("include_partial_dates")
        if source != "openalex" and view.get("openalex_journals_only"):
            expected.append("openalex_journals_only")
        assert form["removed_options"] == expected and len(form["warnings"]) == len(expected)
        fresh = d.send(PREVIEW, dict(d.plan, **restored))
        assert fresh["queries"] == [view["queries"][i]] and fresh["wait_seconds"] == 10
        assert not fresh["use_openalex_key"]
        assert fresh.get("include_partial_dates", False) == (
            source in online.DOMESTIC_SOURCES and options.get("include_partial_dates", False)
        )
        assert fresh.get("openalex_journals_only", False) == (
            source == "openalex" and options.get("openalex_journals_only", False)
        )
        assert saved["wait_seconds"] == 10
        old = deepcopy(p)
        old["search_history"][0].pop("wait_seconds")
        old["version"] = "0.44.0"
        req = RestoreSearch(**d.plan, source=source, index=0, updated_at=p["updated_at"])
        assert workflow.restore_search(old, req) == form
    assert d.read() == before and len(wire.calls) == calls


def test_no_guesses_and_no_request_from_tampered_or_wrong_revision(service, wire):
    d = Desk(service)
    _, body = preview(d, page=2)
    p = d.send(ROUTE, body)
    options = dict(d.plan, index=0, updated_at=p["updated_at"], source="crossref")
    for change in (
        {"source": "cn_crossref"},
        {"index": 1},
        {"plan_id": "other"},
        {"updated_at": "stale"},
    ):
        d.send(RESTORE, options | change, 409)
    for change in (
        {"index": True},
        {"index": 0.0},
        {"index": -1},
        {"source": "crossref "},
        {"wait_seconds": 30},
        {"terms": ["changed"]},
        {"openalex_api_key": EXAMPLE},
        {EXAMPLE: True},
    ):
        assert EXAMPLE not in str(d.send(RESTORE, options | change, 422))
    assert d.client.post(d.base + RESTORE + "?window=1", json=options).status_code == 422
    original = p["search_history"][0]
    first = original["queries"][0]
    result = original["providers"][0]
    edits = [
        {"kind": "doi"},
        {"kind": "import"},
        {"plan_id": "other"},
        {"page": False},
        {"page": None},
        {"limit": 50},
        {"limit": 7.0},
        {"date_from": None},
        {"date_to": "2025-04-15"},
        {"sources": ["crossref", "crossref"]},
        {"terms": ["changed"]},
        {"wait_seconds": 90},
        {"queries": []},
        {"queries": [first, first]},
        {"queries": [dict(first, url="https://example.invalid/private")]},
        {"queries": [dict(first, params={})]},
        {"providers": [dict(result, source="cn_crossref")]},
        {"providers": [dict(result, page=1)]},
        {"providers": [dict(result, upstream="openalex")]},
        {"providers": [result, result]},
        {"providers": [dict(result, date_stats={"partial": 1})]},
        {"include_partial_dates": True},
        {"journal_issn": "1000-3290"},
        {"openalex_journals_only": True},
    ]
    for edit in edits:
        invalid = dict(p, search_history=[original | edit])
        with pytest.raises(Conflict):
            workflow.restore_search(invalid, RestoreSearch(**options))
    missing_status = dict(p, search_history=[original | {"providers": []}])
    assert workflow.restore_search(missing_status, RestoreSearch(**options))["options"]["page"] == 2
    _, pending = preview(d, wait_seconds=30)
    assert restore(d, p, "crossref")["options"]["page"] == 2
    d.send(ROUTE, pending, 409)
    assert len(wire.calls) == 1 and not any(EXAMPLE.encode() in b for b in d.archive().values())


@pytest.mark.parametrize("edit", ["save", "supersede", "duplicate", "expiry"])
def test_project_edits_available_during_request_and_no_stale_write(service, monkeypatch, edit):
    d = Desk(service)
    waiting, release = Event(), Event()
    calls = []

    def delayed(params):
        calls.append(dict(params))
        waiting.set()
        assert release.wait(6)
        return [item([2023, 3, 10])]

    monkeypatch.setattr(online, "_request", delayed)
    _, body = preview(d, wait_seconds=30)
    before = json.loads(d.read())
    with ThreadPoolExecutor(max_workers=1) as pool:
        original = pool.submit(d.client.post, d.base + ROUTE, json=body)
        try:
            assert waiting.wait(5)
            d.send(ROUTE, body, 409)
            if edit == "save":
                selected = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
                before = d.send("/references", {"ids": [selected["id"]]})
            elif edit == "supersede":
                _, other = preview(d, terms=["water cluster"])
                d.send(ROUTE, other, 409)
            elif edit == "expiry":
                from molweave import consent

                monkeypatch.setattr(consent, "time", SimpleNamespace(monotonic=lambda: 1e12))
        finally:
            release.set()
        response = original.result(timeout=6)
    assert response.status_code == (200 if edit == "duplicate" else 409)
    d.send(ROUTE, body, 409)
    actual = json.loads(d.read())
    if edit != "duplicate":
        assert actual == before and not actual["search_history"]
    else:
        assert len(actual["search_history"]) == 1 and actual["search_history"][0]["added"] == 1
    assert len(calls) == 1


def test_partial_then_only_timed_out_source_preserves_selections_and_report(service, monkeypatch):
    d = Desk(service)
    formal = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [formal["id"]]})
    fetched = []
    catalogue = item([2023, 3, 1])
    incomplete = item([2024, 4, 1])
    incomplete["author"] += [{"name": "PRIVATE-INSTITUTION-ONLY"}]
    uncertain = item([2025])

    def general(params):
        fetched.append("crossref")
        return [catalogue]

    def journal(params):
        fetched.append("cn_crossref")
        if fetched.count("cn_crossref") == 1:
            raise TimeoutError("upstream-private-text")
        return [incomplete, uncertain, catalogue]

    monkeypatch.setattr(online, "_request", general)
    monkeypatch.setattr(domestic, "_request_crossref", journal)
    monkeypatch.setattr(online, "_wait_until", lambda *_: None)
    v, command = preview(
        d,
        sources=["crossref", "cn_crossref"],
        terms=["carbonyl oxidative addition", "有机化学"],
        page=2,
        include_partial_dates=True,
    )
    first = d.send(ROUTE, command)
    assert [p["status"] for p in first["search_history"][0]["providers"]] == ["ok", "timeout"]
    record = next(r for r in first["literature"] if r.get("doi") == catalogue["DOI"])
    chosen = d.send("/bibliography", dict(d.plan, ids=[record["id"]]))
    selected = restore(d, chosen, "cn_crossref")["options"]
    single, action = preview(d, **selected, wait_seconds=30)
    assert single["queries"] == [v["queries"][1]]
    p = d.send(ROUTE, action)
    assert fetched == ["crossref", "cn_crossref", "cn_crossref"]
    hit = p["search_history"][1]
    assert hit["returned"] == 3 and hit["added"] == 2
    result = hit["providers"][0]
    assert (
        result["status"] == "partial" and result["incomplete_records"] == result["imprecise_dates"] == 1
    )
    assert result["date_stats"]["partial"] == 1
    assert p["selected_literature_ids"] == [formal["id"]]
    assert p["selected_bibliography_ids"] == [record["id"]]
    merged = next(r for r in p["literature"] if r["id"] == record["id"])
    assert set(merged["sources"]) == {"cn_crossref", "crossref"}
    missing = next(r for r in p["literature"] if r.get("doi") == incomplete["DOI"])
    assert (
        missing["authors"] and missing["metadata_incomplete"] and not missing["bibliography_exportable"]
    )
    assert not any(missing["eligible"].values())
    d.send("/bibliography", dict(d.plan, ids=[missing["id"]]), 409)
    d.send("/references", {"ids": [missing["id"]]}, 422)
    files = d.archive()
    assert json.loads(files["metadata/searches.json"]) == p["search_history"]
    for fmt in ("ris", "enw", "csl.json"):
        assert catalogue["DOI"].encode() in files["bibliography/bibliography." + fmt]
        assert incomplete["DOI"].encode() not in files["bibliography/bibliography." + fmt]
        assert catalogue["DOI"].encode() not in files["references/references." + fmt]
    for report in ("report.md", "report.html"):
        text = files[report].decode()
        for label in (
            "本机等待上限 10 秒",
            "本机等待上限 30 秒",
            "请求超时",
            "部分可用",
            "题录不完整",
            "边界保留 1 条",
        ):
            assert label in text
    assert not any(
        b"PRIVATE-INSTITUTION-ONLY" in b or b"upstream-private-text" in b for b in files.values()
    )


def test_formula_is_not_a_substance_or_automatic_search_name():
    for formula in ("H4O2", "C8H16LiO4", "C2H4F2"):
        p = {
            "name": "private-project",
            "systems": [
                {"id": "s1", "name": "sample-file.sdf", "format": "xyz", "text": "secret-coordinate"}
            ],
            "structures": [{"id": "s1", "formula": formula}],
        }
        preview = literature.preview_search(p, {"method": "PBE0", "id": "test"})
        assert preview["systems"] == [formula] and preview["terms"][0] == formula
        assert "不能唯一确定" in str(preview["warnings"])
        for hidden in (
            "crown",
            "water dimer",
            "difluoroethane",
            "sample-file",
            "private-project",
            "secret-coordinate",
        ):
            assert hidden not in str(preview["queries"])
        assert not terms.suggest_terms([formula])["rows"][0]["suggestions"]
    for zh, en in (
        ("水二聚体", "water dimer"),
        ("二氟乙烷", "difluoroethane"),
        ("12-冠-4", "12-crown-4"),
        ("15-冠-5", "15-crown-5"),
        ("溶剂化环境", "solvation environment"),
        ("配位环境", "coordination environment"),
        ("12-冠-4 锂离子", "12-crown-4 lithium ion"),
    ):
        for source, target in ((zh, en), (en, zh)):
            options = terms.suggest_terms([source])["rows"][0]["suggestions"]
            assert [o["text"] for o in options if o["kind"] == "equivalent"] == [target]
    dif = terms.suggest_terms(["二氟乙烷"])["rows"][0]["suggestions"]
    assert [o["text"] for o in dif if o["kind"] == "related"] == [
        "1,1-difluoroethane",
        "1,2-difluoroethane",
    ]
