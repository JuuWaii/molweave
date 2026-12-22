"""Exercise the wire protocol on loopback only. HTTPS checks use a in-memory double."""

import json
import ssl
import threading
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from molweave import assistant
from molweave.assistant import _transport


def reply(data):
    msg = {"role": "assistant", "content": json.dumps(data, ensure_ascii=False)}
    return json.dumps({"choices": [{"message": msg, "finish_reason": "stop"}]}).encode()


@pytest.fixture
def service(settings, answer):
    state = SimpleNamespace(calls=[], code=200, body=reply(answer), mime="application/json", slow=False)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            state.calls.append((self.path, self.headers.get("Authorization"), json.loads(body)))
            self.send_response(state.code)
            if 300 <= state.code < 400:
                self.send_header("Location", "/do-not-follow")
            self.send_header("Content-Type", state.mime)
            self.send_header("Content-Length", str(len(state.body)))
            self.end_headers()
            with suppress(OSError):
                if state.slow:
                    for _ in range(20):
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(0.16)
                else:
                    self.wfile.write(state.body)

        do_GET = do_POST

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        addr = f"http://127.0.0.1:{server.server_port}/v1"
        settings["MOLWEAVE_AI_BASE_URL"] = addr
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield state
        finally:
            server.shutdown()
            thread.join(timeout=2)


def test_preview_equals_wire_once_and_keys_ephemeral(service, project, settings, answer, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    view = assistant.preview(project, project["plans"][0], include_system=True)
    assert not service.calls
    out = assistant.advise(view, api_key="mock-request")
    assert out["terms"] == answer["terms"] and out["explanation"] == answer["explanation"]
    assert "mock-request" not in str(out) and "mock-request" not in str(view)
    assert len(service.calls) == 1
    path, auth, sent = service.calls[0]
    assert path == "/v1/chat/completions" and auth == "Bearer mock-request"
    assert sent == {
        "model": view["model"],
        "messages": view["messages"],
        "stream": False,
        "max_tokens": 2048,
    }
    assert "mock-request" not in str(sent)
    assert assistant.capabilities()["has_key"] is False
    assistant.advise(view)
    assert service.calls[-1][1] is None
    settings["MOLWEAVE_AI_API_KEY"] = "mock-preset"
    assistant.advise(view)
    assert service.calls[-1][1] == "Bearer mock-preset"
    assistant.advise(view, api_key="mock-temporary")
    assert service.calls[-1][1] == "Bearer mock-temporary"
    service.body = reply(answer | {"explanation": "mock-preset"})
    with pytest.raises(RuntimeError, match="已丢弃"):
        assistant.advise(view, api_key="mock-temporary")


@pytest.mark.parametrize(
    "address",
    [
        "http://example.invalid/v1",
        "ftp://127.0.0.1",
        "https://host/private?api_key=private",
        "http://localhost#section",
        "http://127.0.0.1:0/",
        "https://x:65536",
        "https://[::1",
        "https://user:private@example.invalid/v1",
        "https://token@example.invalid",
        "https://example.invalid/../v1",
        "https://example.invalid/%2e%2e/v1",
        "http://127.1",
        "http://0177.0.0.1",
        "http://localhost.example.invalid/",
        "http://127.0.0.1:6101/\r\nheader:b",
        "http://[::1]bad:81",
        "http://[fe80::1%lo]",
        "https://example.invalid/sk-fake1234567890/v1",
        "https://private\\host",
    ],
)
def test_config_denies_unsafe_url(settings, address):
    settings["MOLWEAVE_AI_BASE_URL"] = address
    cap = assistant.capabilities()
    assert cap["available"] is False and cap["endpoint"] == ""
    assert "private" not in str(cap) and "fake123" not in str(cap)


@pytest.mark.parametrize(
    ("address", "endpoint", "local"),
    [
        ("http://localhost:8000/v1/", "http://127.0.0.1:8000/v1/chat/completions", True),
        ("http://[::1]:11434/v1", "http://[::1]:11434/v1/chat/completions", True),
        (
            "https://service.invalid/v1/chat/completions/",
            "https://service.invalid/v1/chat/completions",
            False,
        ),
        (
            "https://service.invalid/api/openai/v1",
            "https://service.invalid/api/openai/v1/chat/completions",
            False,
        ),
    ],
)
def test_canonical_address(settings, address, endpoint, local):
    settings["MOLWEAVE_AI_BASE_URL"] = address
    cap = assistant.capabilities()
    assert cap["available"] and cap["local"] is local and cap["endpoint"] == endpoint


def test_malformed_fields_and_stale_preview(project, settings, service):
    view = assistant.preview(project, project["plans"][0])
    for key in ["Bearer credential", "mock\r\nX-Header:bad", "非 ASCII", "z" * 4097, True]:
        with pytest.raises(ValueError):
            assistant.advise(view, api_key=key)
    for bad in [
        {"endpoint": "http://example.invalid/"},
        {"model": "other"},
        {"local": False},
        {"options": {"tools": [{}]}},
        {"evidence_ids": ["invented"]},
        {"messages": [{"role": "system", "content": "no"}, view["messages"][1]]},
    ]:
        with pytest.raises(ValueError):
            assistant.advise(view | bad)
    for timeout in (0, 121, True):
        with pytest.raises(ValueError):
            assistant.advise(view, timeout=timeout)
    settings["MOLWEAVE_AI_MODEL"] = "another-model"
    with pytest.raises(ValueError):
        assistant.advise(view)
    settings["MOLWEAVE_AI_MODEL"] = "bad\nmodel"
    assert assistant.capabilities()["available"] is False
    assert not service.calls


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (301, "重定向"),
        (307, "重定向"),
        (308, "重定向"),
        (401, "授权"),
        (403, "授权"),
        (429, "过多"),
        (500, "500"),
        (503, "503"),
    ],
)
def test_upstream_error_no_redirect_or_retry(service, project, status, error):
    service.code = status
    service.body = b"PRIVATE"
    view = assistant.preview(project, project["plans"][0])
    with pytest.raises(RuntimeError, match=error) as exc:
        assistant.advise(view, api_key="mock-request")
    assert len(service.calls) == 1
    assert "PRIVATE" not in str(exc.value) and "mock-request" not in str(exc.value)


def test_recover_after_slow_stream_size_and_mime(service, project, answer):
    view = assistant.preview(project, project["plans"][0])
    service.slow = True
    start = time.monotonic()
    with pytest.raises(RuntimeError, match="超时"):
        assistant.advise(view, timeout=1)
    assert time.monotonic() - start < 2.5
    service.slow = False
    service.body = b" " * 131073
    with pytest.raises(RuntimeError, match="128"):
        assistant.advise(view)
    service.body = reply(answer)
    service.mime = "text/html"
    with pytest.raises(RuntimeError, match="JSON"):
        assistant.advise(view)
    service.mime = "application/json; charset=utf-8"
    assert assistant.advise(view)["terms"] == answer["terms"]


def test_rate_limit_and_cooldown(project, service):
    view = assistant.preview(project, project["plans"][0])
    for _ in range(6):
        assistant.advise(view)
    with pytest.raises(RuntimeError, match="请求过于频繁"):
        assistant.advise(view)
    assert len(service.calls) == 6
    _transport._recent[0] -= 61
    assistant.advise(view)
    assert len(service.calls) == 7


def test_only_official_deepseek_has_extra_options(settings, project, monkeypatch):
    settings["MOLWEAVE_AI_MODEL"] = "deepseek-flash"
    hosts = []

    class OfflineTLS:
        def __init__(self, host, port, *, timeout, context):
            hosts.append((host, port, timeout, context.check_hostname, context.verify_mode))

        def connect(self):
            raise ssl.SSLError("PRIVATE")

        def close(self):
            pass

    monkeypatch.setattr(_transport.http.client, "HTTPSConnection", OfflineTLS)
    for host in ["api.deepseek.com.invalid", "example.invalid", "api.deepseek.com"]:
        settings["MOLWEAVE_AI_BASE_URL"] = "https://" + host
        view = assistant.preview(project, project["plans"][0])
        options = view["options"]
        if host == "api.deepseek.com":
            assert options["thinking"] == {"type": "disabled"}
            assert options["response_format"] == {"type": "json_object"}
        else:
            assert "thinking" not in options and "response_format" not in options
        with pytest.raises(ValueError, match="密钥"):
            assistant.advise(view)
        with pytest.raises(RuntimeError, match="TLS") as exc:
            assistant.advise(view, api_key="mock-request")
        assert hosts[-1] == (host, None, 45, True, ssl.CERT_REQUIRED)
        assert "PRIVATE" not in str(exc.value)
    assert len(hosts) == 3


def test_workbench_roundtrip_no_persistence(service, settings, tmp_path, answer):
    """The actual workbench sends only the confirmed messages and never stores the reply."""
    from fastapi.testclient import TestClient

    from molweave.server import create_app

    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4011)
    ) as c:
        state = c.get("/api/bootstrap").json()
        assert state["assistant"]["provider"] == "custom"
        c.headers["X-MolWeave-Token"] = state["token"]
        item = state["examples"][0]
        project = c.post(
            "/api/projects", json={k: v for k, v in item.items() if k != "description"}
        ).json()
        base = "/api/projects/" + project["id"]
        choice = {"plan_id": project["plans"][0]["id"]}
        selected = c.post(base + "/select", json=choice).json()
        url = base + "/assistant"
        request = choice | {"include_system": False}

        def issue():
            return c.post(url + "/preview", json=request).json()

        view = issue()
        params = request | {
            "preview_id": view["preview_id"],
            "consent": True,
            "api_key": "mock-workbench",
        }
        assert c.post(url, json=params | {"consent": False}).status_code == 403
        for extra in ("endpoint", "messages", "options", "model"):
            invalid = c.post(url, json=params | {extra: "mock-workbench"})
            assert invalid.status_code == 422 and "mock-workbench" not in invalid.text
        assert c.post(url, json=params | {"include_system": True}).status_code == 409
        params["preview_id"] = issue()["preview_id"]
        settings["MOLWEAVE_AI_MODEL"] = "changed-model"
        assert c.post(url, json=params).status_code == 409
        assert not service.calls
        view = issue()
        params["preview_id"] = view["preview_id"]
        response = c.post(url, json=params)
        assert response.status_code == 200
        assert "mock-workbench" not in response.text
        assert response.json()["terms"] == answer["terms"]
        assert len(service.calls) == 1
        _, auth, sent = service.calls[0]
        assert auth == "Bearer mock-workbench" and sent["messages"] == view["messages"]
        assert item["systems"][0]["text"] not in str(sent) and "mock-workbench" not in str(sent)
        assert c.post(url, json=params).status_code == 409
        assert c.get(base).json() == selected
        assert len(service.calls) == 1
        for file in tmp_path.rglob("*"):
            if file.is_file():
                content = file.read_bytes()
                assert (
                    b"mock-workbench" not in content and answer["explanation"].encode() not in content
                )


def test_workbench_result_ticket_binds_task_even_when_numbers_match(service, tmp_path, answer):
    """Two offline replays of a 0.2 record have identical messages but distinct local identities."""
    from pathlib import Path

    from fastapi.testclient import TestClient

    from molweave.compute import _xtb
    from molweave.server import create_app
    from molweave.storage import Store

    archive = Path(__file__).parents[1] / "compute" / "evidence" / "xtb-gfn2"
    row = _xtb.result(
        *[
            (archive / ("s1-xtb" + ext)).read_bytes().replace(b"\r\n", b"\n")
            for ext in ("-job.json", "-raw.json", ".out")
        ]
    )
    ids = ("001122aabbcc", "001122aabbdd")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4011)
    ) as c:
        state = c.get("/api/bootstrap").json()
        c.headers["X-MolWeave-Token"] = state["token"]
        item = next(ex for ex in state["examples"] if ex["name"] == "二甘醇二甲醚与锂离子")
        pid = c.post(
            "/api/projects", json={k: v for k, v in item.items() if k != "description"}
        ).json()["id"]
        base = "/api/projects/" + pid
        plan = {"plan_id": "xtb-gfn2"}
        assert c.post(base + "/select", json=plan).status_code == 200
        store = Store(tmp_path)
        p = store.load(pid)
        p["results"] = [dict(row, run_id=rid, source="xtb", **plan) for rid in ids]
        store.save(p)
        url = base + "/assistant"
        scope = [plan | {"run_id": rid} for rid in ids]

        def issue(params):
            response = c.post(url + "/preview", json=params)
            assert response.status_code == 200
            return response.json()

        a, b = map(issue, scope)
        assert a["run_id"] != b["run_id"] and a["messages"] == b["messages"]
        assert a["result_summary"]["energy_eh"] == row["energy_eh"]
        request = scope[0] | {"consent": True, "api_key": "mock-private-key"}
        for other in (b, issue(plan)):
            assert c.post(url, json=request | {"preview_id": other["preview_id"]}).status_code == 409
        assert not service.calls
        request["preview_id"] = a["preview_id"]
        service.body = reply(answer | {"explanation": "固定几何下的受力可提示需要复核的构型。"})
        response = c.post(url, json=request)
        assert response.status_code == 200 and "本机记录" in response.json()["explanation"]
        assert c.post(url, json=request).status_code == 409
        assert len(service.calls) == 1
        post = service.calls[0][2]
        assert post["messages"] == a["messages"]
        assert not any(
            token in str(post) for token in (*ids, pid, "mock-private-key", "xyz", "raw_sha256")
        )
        for failure, notice in (
            (reply(answer | {"explanation": "能量为 1.23 kJ/mol，说明结构稳定。"}), "已拦截"),
            (reply({"unknown": "PRIVATE"}), "格式不符"),
        ):
            service.body = failure
            request["preview_id"] = issue(scope[0])["preview_id"]
            count = len(service.calls)
            rejected = c.post(url, json=request)
            assert rejected.status_code == 503 and notice in rejected.text
            assert all(s not in rejected.text for s in ("1.23", "PRIVATE", "mock-private-key"))
            assert c.post(url, json=request).status_code == 409
            assert len(service.calls) == count + 1
        assert store.load(pid) == p
