"""Synthetic PUG REST documents. No sockets to PubChem and no third-party structures."""

import hashlib
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from typing import ClassVar
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import consent
from molweave import pubchem as pc
from molweave import pubchem_http as http
from molweave.server import create_app
from tests.core.test_workbench import submit

# A hand-written, deliberately out-of-plane water. This is not a returned PubChem conformer.
SDF = b"""962
  MolWeave          3D

  3  2  0  0  0  0  0  0  0  0999 V2000
    0.9567   -0.0000    0.0000 H   0  0
    0.0000    0.0000    0.0000 O   0  0
   -0.2345    0.9200    0.1200 H   0  0
  2  1  1  0
  3  2  1  0
M  END
> <PUBCHEM_COMPOUND_CID>
962

> <PUBCHEM_HEAVY_ATOM_COUNT>
1

> <PUBCHEM_COMPONENT_COUNT>
1

> <PUBCHEM_COORDINATE_TYPE>
2
5
10

$$$$
"""
WATER = {
    "CID": 962,
    "Charge": 0,
    "MolecularFormula": "H2O",
    "IUPACName": "oxidane",
    "InChIKey": "XLYOFNOQVPJJNP-UHFFFAOYSA-N",
    "SMILES": "O",
    "ConnectivitySMILES": "O",
}
NAME = {"mode": "name", "query": "water"}
CID = {"mode": "cid", "query": "962"}
SECRET = "NEVER-RELAY-TEST-KEY"


def ids(*values):
    return json.dumps({"IdentifierList": {"CID": values}}).encode()


def props(*rows):
    return json.dumps({"PropertyTable": {"Properties": rows}}).encode()


def sha(content):
    return hashlib.sha256(content).hexdigest()


def post(client, path, body, code=200):
    r = client.post(pc.ROOT + path, json=body)
    assert r.status_code == code, r.text[:200]
    assert r.headers["cache-control"] == "no-store"
    if code != 200:
        assert SECRET not in r.text and set(r.json()) == {"error"}
        return r.json()["error"]
    return r.json()


class Offline:
    def __init__(self):
        self.calls = []
        self.cids = ids(962)
        self.properties = props(WATER)
        self.model = SDF

    def __call__(self, url, *, cancel):
        cancel.check()
        self.calls.append(url)
        assert url.startswith(http.BASE)
        reply = self.cids if "/name/" in url else self.model if "SDF?" in url else self.properties
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def offline(monkeypatch):
    stub = Offline()
    monkeypatch.setattr(pc, "_fetch", stub)
    monkeypatch.setattr(pc, "_INTERVAL", 0)
    monkeypatch.setattr(http, "HTTPSConnection", lambda *_a, **_kw: pytest.fail("network"))
    return stub


def lookup(c, query=CID, code=200):
    preview = post(c, "preview", query)
    assert preview["requests"] == http.identity_requests(query["mode"], query["query"])
    return post(c, "lookup", {**query, "consent": True, "preview_id": preview["preview_id"]}, code)


def pick(c, result, cid=962):
    q = {"lookup_id": result["lookup_id"], "cid": cid}
    p = post(c, "structure-preview", q)
    assert p["requests"] == [http.structure_url(cid)]
    return {**q, "preview_id": p["preview_id"], "consent": True}


def transfer(v):
    return {k: v[k] for k in ("structure_id", "cid", "sdf_sha256", "xyz_sha256")} | {"confirmed": True}


def test_identity_to_draft_keeps_bytes_and_order_without_transmitting_project(
    service, offline, tmp_path, monkeypatch, capfd
):
    c, _ = service
    monkeypatch.setenv("MOLWEAVE_AI_API_KEY", SECRET)
    before = list(tmp_path.rglob("*"))
    q = {"mode": "name", "query": "水"}
    p = post(c, "preview", q)
    assert offline.calls == [] and p["requests"] == [
        http.BASE + "name/%E6%B0%B4/cids/JSON",
        http.properties(["{CIDS}"]),
    ]
    ask = {**q, "preview_id": p["preview_id"], "consent": True}
    result = post(c, "lookup", ask)
    post(c, "lookup", ask, 409)
    assert offline.calls == result["requests"] == [p["requests"][0], http.properties([962])]
    assert result["rows"][0]["available"] and result["rows"][0]["charge"] == 0
    selected = pick(c, result)
    assert len(offline.calls) == 2
    offline.model = SDF.replace(b"\n", b"\r\n")
    v = post(c, "structure", selected)
    post(c, "structure", selected, 409)
    assert offline.calls[-1] == v["source_url"] == http.BASE + "cid/962/SDF?record_type=3d"
    xyz = v["xyz"]
    assert xyz.splitlines() == [
        "3",
        f"PubChem CID 962 | 3D model | Angstrom | SDF SHA-256={sha(offline.model)}",
        "H 0.9567 -0.0000 0.0000",
        "O 0.0000 0.0000 0.0000",
        "H -0.2345 0.9200 0.1200",
    ]
    assert v["sdf_sha256"] == sha(offline.model) and v["xyz_sha256"] == v["record"][
        "xyz_sha256"
    ] == sha(xyz.encode())
    t = transfer(v)
    post(c, "download", t | {"confirmed": False}, 403)
    r = c.post(pc.ROOT + "download", json=t)
    assert (
        r.status_code == 200
        and r.headers["Content-Disposition"] == 'attachment; filename="MolWeave-pubchem.zip"'
    )
    with ZipFile(io.BytesIO(r.content)) as z:
        assert z.testzip() is None and z.read("structure.sdf") == offline.model
        assert z.read("structure.xyz") == xyz.encode("ascii")
        src = json.loads(z.read("source.json"))
        assert src["identity"] == result["rows"][0] and src["sdf_sha256"] == sha(offline.model)
        assert src["record"] == v["record"] and src["source_url"] == http.structure_url(962)
        assert not {"query", "preview_id", "lookup_id", "structure_id", "project"} & src.keys()
        checks = z.read("SHA256SUMS").decode().splitlines()
        assert len(checks) == len(z.namelist()) - 1
        for line in checks:
            digest, key = line.split("  ")
            assert sha(z.read(key)) == digest
            assert all(
                val.encode() not in z.read(key)
                for val in (v["structure_id"], p["preview_id"], result["lookup_id"], SECRET)
            )
    post(c, "apply", t | {"target": 1, "confirmed": False}, 403)
    for invalid in (True, 0, 9, "1", 1.5):
        post(c, "apply", t | {"target": invalid}, 422)
    t["target"] = 2
    value = post(c, "apply", t)
    assert value["xyz"] == xyz and value["target"] == 2 and value["cid"] == 962
    post(c, "apply", t, 409)
    post(c, "download", transfer(v), 409)
    assert before == list(tmp_path.rglob("*")) and len(offline.calls) == 3
    assert SECRET not in "".join(capfd.readouterr())
    project = submit(
        c,
        "/api/projects",
        name="气相水",
        direction="气相固定几何单点",
        systems=[{"name": "PubChem CID 962", "format": "xyz", "text": xyz}],
    )
    assert project["systems"][0]["charge"] is project["systems"][0]["multiplicity"] is None
    assert project["structures"][0]["original"] == xyz
    assert not project["results"] and not project["selected_plan_id"] and project["plans"]
    assert "InChIKey" not in json.dumps(project) and len(offline.calls) == 3


def test_no_match_or_multiple_records_never_guess_or_translate(service, offline):
    c, _ = service
    for empty in (ids(), http.NotFound()):
        offline.cids = empty
        result = lookup(c, NAME)
        assert not result["rows"] and result["warnings"] and len(result["requests"]) == 1
    offline.cids = ids(111, 962, 222)
    offline.properties = props(WATER, dict(WATER, CID=222, Charge=None), {"CID": 111})
    result = lookup(c, NAME)
    assert [row["cid"] for row in result["rows"]] == [111, 962, 222]
    assert [row["available"] for row in result["rows"]] == [False, True, False]
    assert result["requests"][1] == http.properties([111, 962, 222])
    for bad in (111, 222, 1):
        post(c, "structure-preview", {"cid": bad, "lookup_id": result["lookup_id"]}, 409)
    assert len(offline.calls) == 4
    offline.model = http.NotFound()
    assert "三维" in post(c, "structure", pick(c, result), 422)
    assert offline.calls[-1] == http.structure_url(962) and len(offline.calls) == 5
    offline.properties = http.NotFound()
    assert not lookup(c)["rows"]
    lookup(c, NAME, 422)
    offline.cids = ids(*range(1, 10))
    assert "8" in lookup(c, NAME, 422)
    assert len(offline.calls) == 9


def test_credential_scope_strict_transport_and_body(service, offline):
    c, _ = service
    path = pc.ROOT + "preview"
    for bad in (
        "",
        " x",
        "api-key " + SECRET,
        "中文\n水",
        "sk-test0123456789012345",
        "a@host",
        "abc.xyz",
        "C 0 2 3",
        "../work",
        "http://test.invalid",
        "A?b=1",
        "foo;bar",
        "water,ethanol",
        "a" * 81,
        "化学武器",
        "蛋白质",
        "SMILES CCO",
        "CCO",
        "c1ccccc1",
        "C(C)O",
        "C2H6O",
        WATER["InChIKey"],
        "123",
        "...",
    ):
        post(c, "preview", dict(NAME, query=bad), 422)
    # Not all uppercase words or abbreviations are atomic notation.
    for valid in ("ETHANOL", "DMSO", "THF", "1,2-dimethoxyethane", "乙醇"):
        assert post(c, "preview", dict(NAME, query=valid))["query"] == valid
    for bad in (True, 1, 0.1, None, "0", "01", "1/2", "-1", "１", "1e5", "1000000000"):
        post(c, "preview", dict(CID, query=bad), 422)
    for extra in (
        {"file": SECRET},
        {"project_id": "123"},
        {"url": "https://example.invalid"},
        {"consent": True},
    ):
        post(c, "preview", NAME | extra, 422)
    for h, code in (
        ({"Authorization": SECRET}, 422),
        ({"x-api-key": SECRET}, 422),
        ({"x-molweave-key": SECRET}, 422),
        ({"x-molweave-token": "wrong"}, 403),
        ({"origin": "https://example.invalid"}, 403),
        ({"content-type": "text/plain"}, 415),
        ({"content-encoding": "gzip"}, 400),
    ):
        assert c.post(path, json=NAME, headers=h).status_code == code
    assert c.post(path + "?q=secret", json=NAME).status_code == 422
    for raw, code in (
        (b"x" * (pc.MAX_REQUEST + 1), 413),
        (b'{"query":"a","query":"b","mode":"name"}', 422),
        (b"\xff", 422),
    ):
        assert (
            c.post(path, content=raw, headers={"content-type": "application/json"}).status_code == code
        )
    assert post(c, "preview", dict(NAME, query="2-(2-methoxyethoxy) ethanol"))["requests"][0].endswith(
        "2-%282-methoxyethoxy%29%20ethanol/cids/JSON"
    )
    assert not offline.calls


def test_malformed_or_conflicting_fields_cannot_choose_a_cid(service, offline):
    c, _ = service
    for invalid in (
        ids(True),
        ids("962"),
        ids(0),
        ids(962, 962),
        b"[]",
        b"{}",
        b'{"IdentifierList":{"CID":[962],"CID":[]}}',
        b"x" * (http.MAX_JSON + 1),
    ):
        offline.cids = invalid
        lookup(c, NAME, 502)
    for invalid in (
        props(),
        props(WATER, WATER),
        props(dict(WATER, CID=123)),
        props(dict(WATER, Charge=True)),
        props(dict(WATER, MolecularFormula="H2O+")),
        props(dict(WATER, IUPACName=f"<a>{SECRET}")),
        props(dict(WATER, IUPACName="http://localhost")),
        props(dict(WATER, InChIKey="bad")),
        props(dict(WATER, SMILES="/tmp/xyz?" + SECRET)),
        props(dict(WATER, SMILES="/tmp/local")),
        b'{"PropertyTable":{"Properties":[null]}}',
        b"<html>" + SECRET.encode(),
        OSError(SECRET),
    ):
        offline.properties = invalid
        lookup(c, CID, 502)
    offline.properties = props(dict(WATER, IUPACName=None))
    assert lookup(c)["rows"][0]["warnings"]
    offline.properties = props(dict(WATER, SMILES="O.O"))
    assert not lookup(c)["rows"][0]["available"]
    assert all("SDF?" not in url for url in offline.calls)


def test_require_real_record_boundary_cid_3d_state_and_graph(service, offline):
    c, _ = service
    result = lookup(c)
    for wrong in (
        SDF.replace(b"962", b"963", 1),
        SDF.replace(b">\n962\n", b">\n963\n"),
        SDF.replace(b"3D", b"2D"),
        SDF.replace(b"3D", b"  "),
        SDF.replace(b"2\n5\n10", b"1\n5\n10"),
        SDF.replace(b"0.9567", b"0.0000"),
        SDF.replace(b"0.9567", b"7.0000"),
        SDF.replace(b" O ", b" N "),
        SDF.replace(b" O   0  0", b" O   0  3"),
        SDF + SDF,
        SDF.replace(b"$$$$", b"> <PUBCHEM_NOTE>\n\x00\n\n$$$$"),
        SDF.replace(b"$$$$", b"> <PUBCHEM_NOTE>\napi-key=" + SECRET.encode() + b"\n\n$$$$"),
        SDF[:-3],
        SDF + SECRET.encode(),
        SDF.replace(b"$$$$", b"> <PUBCHEM_COMPOUND_CID>\n962\n\n$$$$"),
        SDF.replace(b"$$$$", b"> <PUBCHEM_NOTE>\n<script>\n\n$$$$"),
        b"<html>Wrong</html>",
    ):
        offline.model = wrong
        post(c, "structure", pick(c, result), 422)
    offline.model = b"x" * (http.MAX_SDF + 1)
    post(c, "structure", pick(c, result), 502)
    offline.model = SDF
    for field, val in (
        ("InChIKey", "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"),
        ("SMILES", "C"),
        ("ConnectivitySMILES", "C"),
    ):
        offline.properties = props(dict(WATER, **{field: val}))
        post(c, "structure", pick(c, lookup(c)), 422)
    assert post(c, "structure", pick(c, result))["cid"] == 962


def test_replace_cancel_replay_and_cross_session(service, offline, tmp_path, monkeypatch):
    c, _ = service
    p = post(c, "preview", NAME)
    consented = NAME | {"preview_id": p["preview_id"], "consent": True}
    post(c, "lookup", consented | {"query": "ethanol"}, 409)
    post(c, "lookup", consented, 409)
    p = post(c, "preview", CID)
    request = CID | {"preview_id": p["preview_id"], "consent": True}
    post(c, "lookup", request | {"consent": False}, 403)
    post(c, "lookup", request, 409)
    assert not offline.calls
    result = lookup(c)
    first = pick(c, result)
    next_request = pick(c, result)
    post(c, "structure", first, 409)
    post(c, "structure", next_request | {"cid": 100}, 409)
    post(c, "structure", next_request, 409)
    first = pick(c, result)
    post(c, "structure", first | {"consent": False}, 403)
    post(c, "structure", first, 409)
    assert len(offline.calls) == 1
    v = post(c, "structure", pick(c, result))
    s = transfer(v)
    with TestClient(
        create_app(tmp_path / "restart"), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4200)
    ) as other:
        other.headers["x-molweave-token"] = other.get("/api/bootstrap").json()["token"]
        post(other, "download", s, 409)
        post(other, "structure-preview", {"lookup_id": result["lookup_id"], "cid": 962}, 409)
    post(c, "download", s | {"xyz_sha256": "0" * 64}, 409)
    post(c, "apply", s | {"target": 1}, 409)
    again = post(c, "structure", pick(c, result))
    pick(c, result)
    post(c, "download", transfer(again), 409)
    post(c, "discard", {"id": result["lookup_id"]})
    post(c, "structure", first, 409)
    result = lookup(c)
    r = pick(c, result)
    monkeypatch.setattr(pc, "monotonic", lambda: 10**15)
    post(c, "structure", r, 409)
    token = post(c, "preview", NAME)["preview_id"]
    monkeypatch.setattr(consent, "time", type("Clock", (), {"monotonic": lambda: 10**15}))
    post(c, "lookup", {**NAME, "consent": True, "preview_id": token}, 409)


def test_double_click_cancel_before_second_request_and_delayed_reply(service, monkeypatch, offline):
    c, _ = service
    entered = threading.Event()
    resume = threading.Event()
    calls = []

    def slow(url, *, cancel):
        calls.append(url)
        entered.set()
        assert resume.wait(4)
        return ids(962)

    monkeypatch.setattr(pc, "_fetch", slow)
    with ThreadPoolExecutor(1) as pool:
        for revoke in (True, False):
            entered.clear()
            resume.clear()
            ask = NAME | {"preview_id": post(c, "preview", NAME)["preview_id"], "consent": True}
            future = pool.submit(post, c, "lookup", ask, 409 if revoke else 200)
            try:
                assert entered.wait(3)
                post(c, "lookup", ask, 409)
                if revoke:
                    post(c, "discard", {"id": ask["preview_id"]})
                else:
                    monkeypatch.setattr(pc, "_fetch", offline)
            finally:
                resume.set()
            future.result(timeout=4)
    assert len(calls) == 2 and offline.calls == [http.properties([962])]
    result = lookup(c)
    selected = pick(c, result)

    def late(url, *, cancel):
        entered.set()
        assert cancel.wait(4)
        return SDF

    entered.clear()
    monkeypatch.setattr(pc, "_fetch", late)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(post, c, "structure", selected, 409)
        assert entered.wait(3)
        post(c, "discard", {"id": selected["preview_id"]})
        future.result(timeout=4)


def test_throttle_error_and_timeout_are_not_retried(service, offline):
    c, _ = service
    offline.properties = TimeoutError(SECRET)
    lookup(c, CID, 504)
    offline.properties = pc.RateLimited("50")
    lookup(c, CID, 429)
    lookup(c, CID, 429)
    assert offline.calls == [http.properties([962])] * 2


class FakeResponse:
    """Use the real reader, with no DNS, TLS or external endpoint in the tests."""

    def __init__(self, body=b"{}", media="application/json", status=200, **headers):
        self.headers = Message()
        self.headers["Content-Type"] = media
        for k, v in headers.items():
            self.headers[k.replace("_", "-")] = v
        self.status = status
        self.stream = io.BytesIO(body)
        self.reads = 0

    def read1(self, n):
        assert 0 < n <= 65536
        self.reads += 1
        return self.stream.read(n)


@pytest.fixture
def transport(monkeypatch):
    class Socket:
        def __init__(self):
            self.timeouts = []
            self.stopped = False

        def settimeout(self, t):
            self.timeouts.append(t)

        def shutdown(self, _):
            self.stopped = True

    class Connection:
        instances: ClassVar[list] = []
        incoming = None

        def __init__(self, host, *, timeout):
            assert host == "pubchem.ncbi.nlm.nih.gov" and 0 < timeout <= 8
            self.sent = []
            self.closed = False
            self.instances.append(self)

        def set_debuglevel(self, n):
            assert n == 0

        def connect(self):
            self.sock = Socket()

        def request(self, method, path, *, headers):
            self.sent.append((method, path, headers))

        def getresponse(self):
            return self.incoming

        def close(self):
            self.closed = True

    monkeypatch.setattr(http, "HTTPSConnection", Connection)
    return Connection


def test_pinned_https_only_strict_limits_no_redirects_or_retry(transport, monkeypatch):
    url = http.properties([962])
    for wrong in (
        "http://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/962/SDF?record_type=3d",
        url.replace("gov/", "gov.evil/"),
        url.replace("/962/", "/0/"),
        url + "?key=x",
        url.replace("962", "1/2"),
        url.replace("Charge", "Unknown"),
        http.BASE + "name/../cids/JSON",
        http.BASE + "name/%2F/cids/JSON",
        http.BASE + "name/a%00b/cids/JSON",
        http.BASE + "name/%2E%2E/cids/JSON",
        http.BASE + "name/%FF/cids/JSON",
        http.structure_url(962).replace("3d", "2d"),
    ):
        with pytest.raises(http.BadReply):
            http.fetch(wrong, cancel=http.Cancellation())
    assert not transport.instances
    monkeypatch.setenv("https_proxy", "https://example.invalid")
    monkeypatch.setenv("MOLWEAVE_OPENALEX_API_KEY", SECRET)
    for request, body, media in (
        (url, props(WATER), "application/json"),
        (http.structure_url(962), SDF, "chemical/x-mdl-sdfile"),
    ):
        transport.incoming = FakeResponse(
            body, media + "; charset=UTF-8", Content_Length=str(len(body))
        )
        assert http.fetch(request, cancel=http.Cancellation()) == body
        instance = transport.instances[-1]
        assert instance.closed and len(instance.sent) == 1
        method, path, headers = instance.sent[0]
        assert method == "GET" and path == request.removeprefix("https://" + http.HOST)
        assert headers.keys() == {"Accept", "Accept-Encoding", "User-Agent"}
        assert SECRET not in str(instance.sent) and all(0 < t <= 8 for t in instance.sock.timeouts)
    duplicate = FakeResponse(Content_Length="2")
    duplicate.headers["Content-Length"] = "2"
    for bad in (
        duplicate,
        FakeResponse(status=302, Location="https://example.invalid"),
        FakeResponse(status=401),
        FakeResponse(media="text/html"),
        FakeResponse(Content_Encoding="gzip"),
        FakeResponse(Content_Length="200000"),
        FakeResponse(Transfer_Encoding="chunked", Content_Length="2"),
        FakeResponse(Content_Length="3"),
        FakeResponse(body=b""),
        FakeResponse(body=b"x" * (http.MAX_JSON + 1)),
    ):
        transport.incoming = bad
        before = len(transport.instances)
        with pytest.raises(http.BadReply):
            http.fetch(url, cancel=http.Cancellation())
        assert transport.instances[-1].closed and len(transport.instances) == before + 1
    for status, error in ((404, http.NotFound), (429, pc.RateLimited), (503, pc.RateLimited)):
        transport.incoming = FakeResponse(status=status, Retry_After="20")
        with pytest.raises(error):
            http.fetch(url, cancel=http.Cancellation())
        assert transport.incoming.reads == 0 and transport.instances[-1].closed


def test_deadline_covers_last_read_and_eof_and_cancel_interrupts_socket(transport, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(http, "monotonic", lambda: clock[0])
    for final in (1, 2):

        class Slow(FakeResponse):
            def read1(self, n, trigger=final):
                part = super().read1(n)
                if self.reads == trigger:
                    clock[0] += http.TIMEOUT
                return part

        transport.incoming = Slow()
        with pytest.raises(TimeoutError):
            http.fetch(http.properties([962]), cancel=http.Cancellation())
        assert transport.instances[-1].closed and transport.incoming.reads == final

    cancel = http.Cancellation()

    class Stop(FakeResponse):
        def read1(self, n):
            cancel.set()
            return super().read1(n)

    transport.incoming = Stop()
    with pytest.raises(pc.Conflict):
        http.fetch(http.properties([962]), cancel=cancel)
    assert transport.instances[-1].sock.stopped and transport.instances[-1].closed


def test_rate_spacing_capacity_and_cached_original_cleanup(service, offline, monkeypatch):
    c, _ = service
    waits = []
    monkeypatch.setattr(pc, "_INTERVAL", 0.4)
    monkeypatch.setattr(pc, "monotonic", lambda: 1)
    monkeypatch.setattr(http.Cancellation, "wait", lambda self, n: waits.append(n))
    data = lookup(c, NAME)
    first = pick(c, data)
    for _ in range(16):
        lookup(c)
    assert waits == pytest.approx([0.4] * 17)
    post(c, "structure", first, 409)
    assert not any("SDF?" in url for url in offline.calls)


def test_malformed_attempt_never_preserves_prior_approval(service, offline):
    c, _ = service
    for bad in ({"query": "../wrong"}, {"consent": 1}, {"token": SECRET}, {"mode": "unsupported"}):
        body = NAME | {"preview_id": post(c, "preview", NAME)["preview_id"], "consent": True}
        post(c, "lookup", body | bad, 422)
        post(c, "lookup", body, 409)
    assert not offline.calls


def test_revoked_export_cannot_return_previous_preview(service, offline, monkeypatch):
    c, _ = service
    v = post(c, "structure", pick(c, lookup(c)))
    original = pc.data.archive
    entered = threading.Event()
    done = threading.Event()

    def slow(*args):
        result = original(*args)
        entered.set()
        assert done.wait(4)
        return result

    monkeypatch.setattr(pc.data, "archive", slow)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(post, c, "download", transfer(v), 409)
        try:
            assert entered.wait(3)
            post(c, "discard", {"id": v["structure_id"]})
        finally:
            done.set()
        future.result(timeout=4)
    post(c, "apply", transfer(v) | {"target": 1}, 409)


def _synthetic_model(elements, coords, edges, heavy, charge=""):
    # Test-only identifier. Atom order, coordinates and graph are constructed here.
    lines = [
        "123",
        "  MolWeave          3D",
        "",
        f"{len(elements):3}{len(edges):3}  0  0  0  0  0  0  0  0999 V2000",
        *(
            f"{x:10.4f}{y:10.4f}{z:10.4f} {e:3} 0  0"
            for e, (x, y, z) in zip(elements, coords, strict=True)
        ),
        *(f"{a:3}{b:3}  1  0" for a, b in edges),
        *([charge] if charge else []),
        "M  END",
        "> <PUBCHEM_COMPOUND_CID>",
        "123",
        "",
        "> <PUBCHEM_HEAVY_ATOM_COUNT>",
        str(heavy),
        "",
        "> <PUBCHEM_COORDINATE_TYPE>",
        "2",
        "",
        "$$$$",
        "",
    ]
    return "\r\n".join(lines).encode()


def test_charged_record_requires_actual_ctab_charges_and_does_not_assign_spin(service, offline):
    c, _ = service
    offline.properties = props(
        {
            "CID": 123,
            "MolecularFormula": "H4N+",
            "Charge": 1,
            "SMILES": "[NH4+]",
            "ConnectivitySMILES": "[NH4+]",
            "InChIKey": "QGZKDVFQNNGYKY-UHFFFAOYSA-O",
        }
    )
    result = lookup(c, {"mode": "cid", "query": "123"})
    offline.model = _synthetic_model(
        "NHHHH",
        [(0, 0, 0), (0.6, 0.6, 0.6), (-0.6, -0.6, 0.6), (-0.6, 0.6, -0.6), (0.6, -0.6, -0.6)],
        [(1, i) for i in range(2, 6)],
        1,
        "M  CHG  1   1   1",
    )
    view = post(c, "structure", pick(c, result, 123))
    assert view["record"]["formal_charge"] == 1
    assert view["sdf_sha256"] == sha(offline.model)
    sent = post(c, "apply", transfer(view) | {"target": 2})
    assert "charge" not in sent and "multiplicity" not in sent
    offline.model = offline.model.replace(b"M  CHG  1   1   1\r\n", b"")
    post(c, "structure", pick(c, result, 123), 422)


def test_stereochemistry_uses_the_returned_geometry_not_just_the_element_count(service, offline):
    # Hand-built tetrahedra for butan-2-ol and its mirror. No file from the provider.
    c, _ = service
    coords = [
        (-0.9, -0.9, -0.9),
        (0, 0, 0),
        (-0.8, 0.8, 0.8),
        (0.9, -0.9, 0.9),
        (1.8, -1.8, 0),
        (-0.3, -1.5, -1.5),
        (-1.5, -0.3, -1.5),
        (-1.5, -1.5, -0.3),
        (0.6, 0.6, -0.6),
        (-1.35, 1.35, 0.25),
        (1.5, -0.3, 1.5),
        (0.3, -1.5, 1.5),
        (2.4, -1.2, -0.6),
        (2.4, -2.4, 0.6),
        (1.2, -2.4, -0.6),
    ]
    edges = [
        (1, 2),
        (2, 3),
        (2, 4),
        (4, 5),
        *[(i, j) for j, i in enumerate((1, 1, 1, 2, 3, 4, 4, 5, 5, 5), 6)],
    ]
    offline.properties = props(
        {
            "CID": 123,
            "MolecularFormula": "C4H10O",
            "Charge": 0,
            "SMILES": "C[C@@H](O)CC",
            "ConnectivitySMILES": "CCC(C)O",
            "InChIKey": "BTANRVKWQNVYAZ-SCSAIBSYSA-N",
        }
    )
    result = lookup(c, {"mode": "cid", "query": "123"})
    offline.model = _synthetic_model("CCOCC" + "H" * 10, coords, edges, 5)
    assert post(c, "structure", pick(c, result, 123))["record"]["atom_count"] == 15
    offline.model = _synthetic_model("CCOCC" + "H" * 10, [(-x, y, z) for x, y, z in coords], edges, 5)
    post(c, "structure", pick(c, result, 123), 422)
