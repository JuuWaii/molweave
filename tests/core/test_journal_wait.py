"""The approved local wait budget must not change an upstream query or its audience."""

from __future__ import annotations

import json
from email.message import Message
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from molweave.literature import crossref_journals, journals, online
from tests.core.test_discovery import Desk
from tests.literature import test_crossref_journals as cr
from tests.literature import test_journals as oa

ONLINE = ["/journals/", "/journals/crossref/"]
FAKE = "TEST-ONLY-NOT-A-REAL-CREDENTIAL"


@pytest.fixture
def transport(monkeypatch):
    # Only the clock and the wire are replaced. Exercise real request construction,
    # public rate gates, credential rules, response projection and one-use tickets.
    state = SimpleNamespace(
        calls=[], timeouts=[], closed=0, now=500.0, headers={}, status=200, delay=0, tail=0, echo=""
    )

    class Peer:
        def __init__(self, host, timeout):
            assert host in ("api.openalex.org", "api.crossref.org")
            self.host = host
            self.sock = self
            self.settimeout(timeout)

        def settimeout(self, t):
            state.timeouts.append(t)
            self.wait = t

        def request(self, method, target, headers):
            assert method == "GET"
            state.calls.append((f"https://{self.host}{target}", headers))
            state.now += 1
            self.target = target

        def getresponse(self):
            state.now += min(self.wait, state.delay)
            if self.wait < state.delay:
                raise TimeoutError
            if self.target.startswith("/sources?"):
                body = oa.payload(oa.entry(9))
            elif self.target.startswith("/journals/"):
                body = cr.one(cr.journal())
            else:
                assert self.target.startswith("/journals?")
                body = cr.listing(cr.journal())
            body["ignored"] = state.echo
            stream = BytesIO(json.dumps(body).encode())

            def read(size):
                assert state.status == 200
                part = stream.read1(size)
                if not part:
                    state.now += state.tail
                return part

            h = Message()
            for k, v in state.headers.items():
                h[k] = v
            return SimpleNamespace(status=state.status, headers=h, read1=read)

        def close(self):
            state.closed += 1

    monkeypatch.setattr(online, "HTTPSConnection", Peer)
    monkeypatch.setattr(online, "_next_crossref", 0)
    for mod in (online, crossref_journals, journals):
        monkeypatch.setattr(mod, "monotonic", lambda: state.now)
    yield state
    assert state.closed == len(state.calls)


def start(d, path, name=cr.NAME, wait=10, keyed=False):
    body = dict(d.plan, name=name, with_favorites=True, wait_seconds=wait)
    if keyed:
        body.update(use_openalex_key=True)
    v = d.send(path + "preview", body)
    assert v["wait_seconds"] == wait and v["with_favorites"] is True
    assert "favorites" not in v and FAKE not in str(v)
    args = dict(body, consent=True, preview_id=v["preview_id"])
    if keyed:
        args["openalex_api_key"] = FAKE
    return v, args


@pytest.mark.parametrize(
    "path,name,keyed",
    [
        (ONLINE[1], cr.P, False),
        (ONLINE[1], cr.NAME, False),
        (ONLINE[0], cr.NAME, True),
        (ONLINE[0], cr.NAME, False),
    ],
)
def test_an_extended_wait_is_bound_to_the_same_query_once(service, transport, path, name, keyed):
    d = Desk(service)
    initial = d.read()
    legacy = d.send(path + "preview", dict(d.plan, name=name))
    assert "wait_seconds" not in legacy and "with_favorites" not in legacy
    short, one = start(d, path, name, 10, keyed)
    assert not transport.calls
    transport.delay = 11
    err = d.send(path + "lookup", one, 503)
    assert "超时" in err["error"] and FAKE not in str(err)
    d.send(path + "lookup", one, 409)
    assert transport.timeouts == [8, 8]
    transport.timeouts.clear()
    long, two = start(d, path, name, 30, keyed)
    assert len(transport.calls) == 1 and short["queries"] == long["queries"] == legacy["queries"]
    got = d.send(path + "lookup", two)
    assert got["favorites"]["options"][0] == {
        "row_id": "CR-1" if path == ONLINE[1] else "S9",
        "issn": cr.P,
        "reason": "",
    }
    assert FAKE not in str(got)
    d.send(path + "lookup", two, 409)
    assert transport.timeouts == [30, 29, 18, 18]
    assert len(transport.calls) == 2 and transport.calls[0] == transport.calls[1]
    url, headers = transport.calls[1]
    assert url == short["queries"][0]["url"] and FAKE not in url
    assert all(value not in url for value in ("wait", "favorite", "api_key", "private-fixture-name"))
    assert headers.get("Authorization") == ("Bearer " + FAKE if keyed else None)
    # Only this confirmed directory request gets the longer socket wait.
    transport.delay = 0
    transport.timeouts.clear()
    v = d.send(path + "preview", dict(d.plan, name=name))
    old = d.send(path + "lookup", dict(d.plan, name=name, consent=True, preview_id=v["preview_id"]))
    assert "favorites" not in old and "wait_seconds" not in old
    assert transport.timeouts == [8, 8, 8, 8]
    assert (
        len(transport.calls) == 3
        and "Authorization" not in transport.calls[-1][1]
        and d.read() == initial
    )


@pytest.mark.parametrize("path", ONLINE)
def test_change_or_cancel_before_submit_retires_just_this_preview(service, transport, path):
    d = Desk(service)
    for change in (
        {"wait_seconds": 10},
        {"with_favorites": False},
        {"wait_seconds": 31},
        {"wait_seconds": True},
        {"wait_seconds": "30"},
        {"wait_seconds": 30.0},
        {"timeout": 30},
        {"wait_seconds": None},
        {"with_favorites": 1},
        {"name": cr.NAME + " Changed"},
    ):
        _, body = start(d, path, wait=30)
        res = d.client.post(d.base + path + "lookup", json={**body, **change})
        assert res.status_code in (409, 422)
        d.send(path + "lookup", body, 409)
    _, declined = start(d, path, wait=30)
    d.send(path + "lookup", dict(declined, consent=False), 403)
    d.send(path + "lookup", declined, 409)
    view, req = start(d, path, wait=30)
    d.send("/journals/cancel", dict(d.plan, preview_id=view["preview_id"]))
    d.send(path + "lookup", req, 409)
    _, pending = start(d, path, wait=10)
    start(d, path, wait=30)
    d.send(path + "lookup", pending, 409)
    d.send("/journals/local", dict(d.plan, name=cr.NAME, wait_seconds=30), 422)
    topic = dict(d.plan, sources=["openalex"], terms=["materials"], wait_seconds=30)
    d.send("/literature/preview", dict(topic, with_favorites=True), 422)
    d.send("/literature/preview", dict(topic, sources=["openalex", "cnjournals"]), 422)
    # Even on the same upstream, a journal lookup must never authorize an article query.
    _, directory = start(d, path, wait=30)
    article = d.send("/literature/preview", topic)
    assert article["wait_seconds"] == 30
    d.send(
        "/literature", dict(topic, consent=True, online=True, preview_id=directory["preview_id"]), 409
    )
    d.send(path + "lookup", dict(directory, preview_id=article["preview_id"]), 409)
    assert not transport.calls


@pytest.mark.parametrize("path", ONLINE)
@pytest.mark.parametrize("code", [301, 401, 403, 429, 503])
def test_long_mode_never_follows_retries_or_issues_a_result_on_error(
    service, transport, path, code, tmp_path
):
    d = Desk(service)
    transport.status = code
    transport.headers = {"Retry-After": "121", "Location": "https://example.invalid/" + FAKE}
    _, body = start(d, path, wait=30, keyed=path == ONLINE[0])
    notice = d.send(path + "lookup", body, 503)
    assert FAKE not in str(notice) and "result_id" not in str(notice)
    if code == 429:
        assert "限流" in str(notice) and "3 分钟" in str(notice) and "UTC" in str(notice)
    d.send(path + "lookup", body, 409)
    assert len(transport.calls) == 1 and not (tmp_path / "journal-favorites.json").exists()


@pytest.mark.parametrize("path", ONLINE)
@pytest.mark.parametrize("seconds", [10, 30])
def test_total_deadline_discards_a_late_eof(service, transport, path, seconds):
    d = Desk(service)
    transport.delay = 8
    transport.tail = seconds - 8
    _, body = start(d, path, wait=seconds)
    assert "超时" in d.send(path + "lookup", body, 503)["error"]
    expected = [30, 29, 21, 21] if seconds == 30 else [8, 8, 1, 1]
    assert transport.timeouts == expected and len(transport.calls) == 1


def test_crossref_slot_is_inside_the_single_budget(service, transport, monkeypatch):
    d = Desk(service)

    def wait(earliest, deadline):
        assert deadline == 530
        transport.now += 12

    monkeypatch.setattr(online, "_wait_until", wait)
    _, body = start(d, ONLINE[1], wait=30)
    d.send(ONLINE[1] + "lookup", body)
    assert transport.timeouts == [18, 17, 17, 17] and len(transport.calls) == 1


def test_extended_mode_keeps_key_gate_and_no_credential_reflection(service, transport, tmp_path):
    d = Desk(service)
    _, cross = start(d, ONLINE[1], wait=30)
    d.send(ONLINE[1] + "lookup", dict(cross, openalex_api_key=FAKE), 422)
    d.send(ONLINE[1] + "lookup", cross, 409)
    _, req = start(d, ONLINE[0], wait=30, keyed=True)
    d.send(ONLINE[0] + "lookup", dict(req, openalex_api_key=None), 422)
    assert not transport.calls
    transport.echo = FAKE
    _, req = start(d, ONLINE[0], wait=30, keyed=True)
    err = d.send(ONLINE[0] + "lookup", req, 503)
    assert FAKE not in str(err) and len(transport.calls) == 1
    assert not any(FAKE.encode() in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())


def test_direct_callers_cannot_redirect_the_option_to_article_routes(transport):
    for url in (
        "https://api.crossref.org/works?rows=5",
        "https://api.openalex.org/works?search=a",
        "https://api.crossref.org/sources?search=a",
        "https://example.invalid/journals/1050-124X",
    ):
        with pytest.raises(ValueError, match="查刊"):
            online._read_json(
                urlsplit(url).netloc, "/" + url.split("/", 3)[3], 530, extended_journal=True
            )
    for caller in (journals.lookup_journals, crossref_journals.lookup_crossref_journals):
        for v in (True, "30", 8, 10.0, 0, 31):
            with pytest.raises(ValueError):
                caller(cr.NAME, wait_seconds=v)
    assert not transport.calls


@pytest.mark.parametrize("path", ONLINE)
def test_while_previous_lookup_is_waiting_local_fallback_wins(service, transport, monkeypatch, path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    d = Desk(service)
    _, body = start(d, path, wait=30)
    entered, finish = Event(), Event()
    original = online._read_json

    def blocked(*args, **kwargs):
        entered.set()
        assert finish.wait(timeout=5)
        return original(*args, **kwargs)

    monkeypatch.setattr(online, "_read_json", blocked)
    scope = "/journals/favorites/"
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(d.send, path + "lookup", body, 409)
        try:
            assert entered.wait(5)
            d.send(path + "lookup", body, 409)
            local = d.send("/journals/local", dict(d.plan, name="1000-3290", with_favorites=True))
            book = d.send(scope + "list", d.plan)
        finally:
            finish.set()
        assert "favorites" not in pending.result(timeout=5)
    saved = d.send(
        scope + "add",
        dict(
            d.plan,
            revision=book["revision"],
            result_id=local["favorites"]["result_id"],
            row_id="1000-3290",
            issn="1000-3290",
        ),
    )
    assert saved["items"][0]["source"] == "local" and len(transport.calls) == 1
