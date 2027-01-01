"""Header rejections must be readable without ever treating the rejected bytes as an archive."""

import asyncio
import json

import pytest

from molweave import end_replay, path_g09, path_match, path_pbe0, server

ROUTES = (*end_replay.ROUTES, path_pbe0.PREPARE, *path_g09.UPLOADS, *path_match.UPLOADS)


def reject(service, path, status, *, mode="unread", remove=(), extra=()):
    client, boot = service
    headers = {
        "host": "127.0.0.1:8765",
        "connection": "close",
        "content-type": "text/plain",
        "content-length": "900000",
        "x-molweave-token": boot["token"],
        "x-molweave-check": "confirm",
        "x-molweave-sha256": "a" * 64,
    }
    if path == path_pbe0.PREPARE:
        headers["x-molweave-prepare"] = "confirm"
    elif path == end_replay.EXCHANGE:
        headers["x-molweave-export"] = "confirm"
    if path in path_match.UPLOADS:
        headers["x-molweave-sizes"] = "600000,100000,200000"
        if path == path_match.DOWNLOAD:
            headers["x-molweave-preview"] = "m" * 32
            headers["x-molweave-export"] = "confirm"
    if path in path_g09.UPLOADS:
        headers["x-molweave-sizes"] = "600000,100000,100000,100000"
        if path == path_g09.DOWNLOAD:
            headers["x-molweave-export"] = "confirm"
            headers["x-molweave-preview"] = "p" * 32
    pairs = [(k.encode(), v.encode()) for k, v in headers.items() if k not in remove]
    pairs.extend((k.encode(), v.encode()) for k, v in extra)
    scope = {
        "type": "http",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "query_string": b"",
        "headers": pairs,
        "client": ("127.0.0.1", 4040),
        "server": ("127.0.0.1", 8765),
        "http_version": "1.1",
    }
    reads = []
    sent = []

    async def receive():
        if mode == "unread":
            pytest.fail("unauthorized, indeterminate, oversized or unrelated body was read")
        reads.append(1)
        if mode == "stall":
            await asyncio.sleep(4)
            pytest.fail("missing fixed deadline")
        if mode == "disconnect":
            return {"type": "http.disconnect"}
        assert len(reads) <= 3
        return {"type": "http.request", "body": b"x" * 300000, "more_body": len(reads) < 3}

    async def send(message):
        sent.append(message)

    async def attempt():
        await asyncio.wait_for(client.app(scope, receive, send), timeout=2)

    asyncio.run(attempt())
    assert len(reads) == {"unread": 0, "complete": 3, "disconnect": 1, "stall": 1}[mode]
    assert sent[0]["status"] == status and dict(sent[0]["headers"])[b"cache-control"] == b"no-store"
    assert set(json.loads(sent[1]["body"])) == {"error"}


@pytest.mark.parametrize("path", ROUTES)
def test_declared_local_request_discarded_before_sending_header_rejection(service, path, monkeypatch):
    def never(*args):
        pytest.fail("early rejection must not parse or grant")

    monkeypatch.setattr(end_replay, "check", never)
    reject(service, path, 415, mode="complete")
    reject(
        service,
        path,
        422,
        mode="complete",
        remove=("content-type", "x-molweave-check"),
        extra=(
            (
                "content-type",
                "application/octet-stream"
                if path in (*path_g09.UPLOADS, *path_match.UPLOADS)
                else "application/zip",
            ),
        ),
    )
    reject(service, path, 415, mode="disconnect")
    monkeypatch.setattr(server, "_DISCARD_SECONDS", 0.01)
    reject(service, path, 415, mode="stall")


def test_before_auth_and_outside_boundaries_not_even_one_read(service):
    path = path_pbe0.PREPARE
    reject(service, path, 403, remove=("x-molweave-token",))
    reject(service, path, 415, remove=("content-length",))
    reject(service, path, 422, mode="complete", remove=("x-molweave-prepare",))
    for length in ("?", "-1", "0", "99999999999", str(end_replay.MAX_UPLOAD + 1)):
        reject(service, path, 415, remove=("content-length",), extra=(("content-length", length),))
    for key in (
        "transfer-encoding",
        "content-encoding",
        "expect",
        "authorization",
        "x-api-key",
        "content-length",
        "x-molweave-token",
    ):
        reject(service, path, 415, extra=((key, "invalid"),))
    reject(service, path, 403, extra=(("origin", "https://example.org"),))
    reject(service, path, 403, extra=(("sec-fetch-site", "cross-site"),))
    reject(service, "/api/path-replay/check", 415)
    reject(service, "/api/path-pbe0/start", 415)


@pytest.mark.parametrize("path", path_g09.UPLOADS)
def test_incomplete_g09_framing_never_drains(service, path):
    field = "x-molweave-sizes"
    reject(service, path, 403, remove=("x-molweave-token",))
    reject(service, path, 415, remove=("content-length",))
    reject(service, path, 415, remove=(field,))
    for sizes in ("600000,100000,100000", "1,1,1,1", "50331649,1,1,1", "1,1,1,2097153", "20,20,21,0"):
        reject(service, path, 415, remove=(field,), extra=((field, sizes),))


@pytest.mark.parametrize("path", path_match.UPLOADS)
def test_result_pair_never_drains_unbounded_or_unapproved_bytes(service, path):
    field = "x-molweave-sizes"
    reject(service, path, 403, remove=("x-molweave-token",))
    reject(service, path, 415, remove=("content-length",))
    reject(service, path, 415, remove=(field,))
    for sizes in ("900000", "600000,100000,100000,100000", "1,1", "1,0", "1,2097153", "50331649,1"):
        reject(service, path, 415, remove=(field,), extra=((field, sizes),))
