"""Read-only loopback handoff, including expiry and a different app instance."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from fastapi.testclient import TestClient

from molweave import __version__, bib_files
from molweave.bib_files import CHECK, EXAMPLE, HTML, SUMMARY
from molweave.server import create_app

from .test_bib_return import FORM, save, snapshot
from .test_library import Books

SECRET = "HiddenOnlyZB9"
FMT = ("endnote", "ris", "csl-json")


def payload(samples, left="endnote", right="csl-json", *, clean=False):
    return {
        "confirmed": True,
        "baseline": {"format": "auto", "text": samples["baseline"][left]},
        "received": {"format": "auto", "text": samples["baseline" if clean else "received"][right]},
    }


def ticket(client, body):
    response = client.post(CHECK, json=body)
    assert response.status_code == 200
    data = response.json()
    return {**body, "fingerprint": data["fingerprint"], "expires_at": data["expires_at"]}


class Offline(HTMLParser):
    def __init__(self):
        super().__init__()
        self.count = 0
        self.csp = None

    def handle_starttag(self, tag, attrs):
        assert tag in {
            "html",
            "head",
            "meta",
            "style",
            "title",
            "body",
            "header",
            "small",
            "h1",
            "strong",
            "p",
            "table",
            "thead",
            "tbody",
            "tr",
            "th",
            "td",
            "ul",
            "li",
            "footer",
        }
        assert all(k in {"lang", "charset", "name", "content", "http-equiv", "scope"} for k, _ in attrs)
        if tag == "tr":
            self.count += 1
        if dict(attrs).get("http-equiv") == "Content-Security-Policy":
            self.csp = dict(attrs)["content"]


def test_no_project_nine_pairs_and_both_minimal_receipts(service, tmp_path):
    client, _ = service
    before = snapshot(tmp_path)
    demo = client.get(EXAMPLE)
    assert demo.status_code == 200 and demo.headers["cache-control"] == "no-store"
    samples = demo.json()
    assert set(samples) == {"baseline", "received"}
    for left in FMT:
        for right in FMT:
            response = client.post(CHECK, json=payload(samples, left, right, clean=True))
            assert response.status_code == 200 and response.json()["counts"]["matched"] == 5
            raw = payload(samples, left, right)
            checked = client.post(CHECK, json=raw)
            assert checked.status_code == 200 and checked.headers["cache-control"] == "no-store"
            data = checked.json()
            assert data["counts"]["changed"] == 2 and data["order"] == {"paired": 3, "changed": True}
            assert data["baseline_format"] == left and data["format"] == right
            request = {**raw, **{k: data[k] for k in ("expires_at", "fingerprint")}}
            response = client.post(SUMMARY, json=request)
            assert response.status_code == 200
            doc = response.json()
            assert set(doc) == {
                "version",
                "baseline_format",
                "format",
                "order",
                "counts",
                "warnings",
                "rows",
            }
            assert doc["version"] == __version__
            for key in ("baseline_format", "format", "order", "counts", "warnings"):
                assert data[key] == doc[key]
            assert doc["rows"] == [
                {
                    "changes": r["changes"],
                    "status": r["status"],
                    **{
                        side: [entry["index"] for entry in r[side]] for side in ("baseline", "received")
                    },
                }
                for r in data["rows"]
            ]
            response = client.post(HTML, json=request)
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            page = response.json()["html"]
            out = Offline()
            out.feed(page)
            out.close()
            assert out.count == len(data["rows"]) + 1 and "default-src 'none'" in out.csp
            assert page.startswith("<!doctype html>") and "@media print" in page
            assert "4、5" in page and "相对次序有变化" in page and "文章号" in page
            for hidden in (
                "http://",
                "https://",
                "url(",
                "<script",
                "10.5555",
                "虚构",
                "000502",
                "Example, B.",
                "2012",
                "1234-5679",
                "示例甲",
                "502",
                "120-128",
                data["fingerprint"],
                str(data["expires_at"]),
            ):
                assert hidden not in page and hidden not in str(doc)
    assert snapshot(tmp_path) == before


def test_builtin_exercise_and_posts_require_exact_inputs(service, tmp_path, caplog, monkeypatch):
    client, _ = service
    before = snapshot(tmp_path)
    body = payload(bib_files.exercise())
    headers = {"content-type": "application/json"}
    for bad in ({"authorization": "x"}, {"x-api-key": "x"}, {"transfer-encoding": "chunked"}):
        assert client.get(EXAMPLE, headers=bad).status_code == 422
    assert client.get(EXAMPLE + "?id=1").status_code == 422
    assert client.get(CHECK).status_code == 405
    for action in (CHECK, SUMMARY, HTML):
        data = body if action == CHECK else ticket(client, body)
        for extra, code in (
            ({"confirmed": False}, 403),
            ({"confirmed": 1}, 422),
            ({"pid": SECRET}, 422),
            ({"path": SECRET}, 422),
        ):
            r = client.post(action, json={**data, **extra})
            assert r.status_code == code and SECRET not in r.text
        for h, code in (
            ({"x-api-key": SECRET}, 422),
            ({"authorization": SECRET}, 422),
            ({"Origin": "https://example.invalid"}, 403),
            ({"x-molweave-extra": SECRET}, 422),
            ({"content-disposition": "attachment"}, 422),
            ({"content-type": "text/plain"}, 415),
            ({"content-length": str(bib_files.MAX_BYTES + 1)}, 413),
            ({"x-molweave-token": "expired"}, 403),
            ({"content-encoding": "gzip"}, 400),
        ):
            r = client.post(action, json=data, headers=h)
            assert r.status_code == code and SECRET not in r.text
        assert client.post(action + "?scope=x", json=data).status_code == 422
        assert (
            client.post(
                action, content=json.dumps(data)[:-1] + ',"confirmed":true}', headers=headers
            ).status_code
            == 422
        )
    for content in (
        b'{"received":"bad',
        b'{"baseline":[{}]}',
        b"\xff",
        b'{"confirmed":true,' + b'"a":true,' * 30 + b'"ok":true}',
    ):
        assert client.post(CHECK, content=content, headers=headers).status_code == 422
    for side, word in (("baseline", "基准"), ("received", "副本")):
        for change in (
            {"format": "bibtex"},
            {"text": ""},
            {"text": "x" * 2_000_001},
            {"text": f"[{ {'unknown': SECRET} }]"},
            {"text": "html" + SECRET},
            {"text": "\x00" + SECRET},
            {"text": "\ufffd" + SECRET},
            {"name": SECRET},
        ):
            r = client.post(CHECK, json={**body, side: {**body[side], **change}})
            assert r.status_code == 422 and word in r.text and SECRET not in r.text
    assert client.post(HTML, json=body).status_code == 422
    monkeypatch.setattr(bib_files, "MAX_RESPONSE", 32)
    assert client.post(CHECK, json=body).status_code == 413
    assert all(SECRET not in record.message for record in caplog.records)
    assert snapshot(tmp_path) == before


def test_private_fields_never_return_and_inert_html(service, tmp_path, caplog):
    client, _ = service
    before = snapshot(tmp_path)
    raw = payload(bib_files.exercise(), "ris", "csl-json")
    raw["baseline"]["text"] = raw["baseline"]["text"].replace(
        "ER  -", f"AB  - {SECRET}\nN1  - {SECRET}\nAD  - {SECRET}\nL1  - ../{SECRET}\nER  -"
    )
    rows = json.loads(raw["received"]["text"])
    for r in rows:
        r.update(
            {
                "abstract": SECRET,
                "note": SECRET,
                "URL": "file:///" + SECRET,
                "attachment": SECRET,
                "id": SECRET,
            }
        )
    for s in ("<img src=x onerror=" + SECRET + ">", "API_KEY=" + SECRET, "/root/" + SECRET):
        rows.append(dict(rows[0], title=s))
    raw["received"]["text"] = json.dumps(rows)
    response = client.post(CHECK, json=raw)
    assert response.status_code == 200 and SECRET not in response.text
    assert response.json()["counts"]["skipped"] == 3
    for action in (SUMMARY, HTML):
        receipt = client.post(action, json=ticket(client, raw))
        assert receipt.status_code == 200 and SECRET not in receipt.text
    assert all(SECRET not in record.message for record in caplog.records)
    assert snapshot(tmp_path) == before


def test_receipt_binding_even_after_invisible_edits_restart_and_expiry(service, tmp_path, monkeypatch):
    c, _ = service
    now = 1_800_000_000
    monkeypatch.setattr(bib_files, "_now", lambda: now)
    raw = payload(bib_files.exercise())
    stamp = ticket(c, raw)
    assert stamp["expires_at"] == now + 600
    other = {**raw, "baseline": raw["received"], "received": raw["baseline"]}
    for action in (SUMMARY, HTML):
        for mutation in (
            {"expires_at": now + 599},
            {"fingerprint": "a" * 64},
            other,
            {"baseline": {**raw["baseline"], "format": "endnote"}},
            {"received": {**raw["received"], "text": raw["received"]["text"] + "\n"}},
            {
                "baseline": {
                    **raw["baseline"],
                    "text": raw["baseline"]["text"].replace("%T ", f"%Z {SECRET}\n%T ", 1),
                }
            },
        ):
            assert c.post(action, json={**stamp, **mutation}).status_code == 409
        assert c.post(action, json=stamp).status_code == 200
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        assert fresh.post(SUMMARY, json=stamp).status_code == 409
        assert fresh.post(HTML, json=ticket(fresh, raw)).status_code == 200
    now += 599
    assert c.post(SUMMARY, json=stamp).status_code == 200
    now += 1
    assert c.post(SUMMARY, json=stamp).status_code == 409
    assert c.post(HTML, json=ticket(c, raw)).status_code == 200


def test_unchanged_preview_rebuilt_both_sides_and_expiry_during_read(service, monkeypatch):
    c, _ = service
    now = 1_800_000_000
    monkeypatch.setattr(bib_files, "_now", lambda: now)
    raw = payload(bib_files.exercise())
    auth = ticket(c, raw)
    calls = []
    real = bib_files.delivery.read

    def delay(text, fmt):
        nonlocal now
        result = real(text, fmt)
        calls.append(fmt)
        if len(calls) == 2:
            now += 600
        return result

    monkeypatch.setattr(bib_files.delivery, "read", delay)
    assert c.post(HTML, json=auth).status_code == 409
    assert calls == ["auto", "auto"]
    assert c.post(SUMMARY, json=auth).status_code == 409 and len(calls) == 2
    assert c.post(SUMMARY, json=ticket(c, raw)).status_code == 200 and len(calls) == 6


def test_two_windows_distinct_directions_and_confirmations(service):
    c, _ = service
    raw = payload(bib_files.exercise())
    swapped = {**raw, "baseline": raw["received"], "received": raw["baseline"]}
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda body: ticket(c, body), (raw, swapped))
    assert a["fingerprint"] != b["fingerprint"]
    assert c.post(HTML, json={**a, "fingerprint": b["fingerprint"]}).status_code == 409
    for auth, n in ((a, 5), (b, 7)):
        assert c.post(SUMMARY, json=auth).json()["counts"]["baseline"] == n


def test_original_export_survives_later_project_selection_changes(service, tmp_path):
    books = Books(service)
    team = ["测试材料小组"] + [f"示例署名{i}" for i in range(1, 49)]
    first = save(books, {**FORM, "authors": team, "article_number": "007062", "pages": ""})
    second = save(
        books,
        {
            **FORM,
            "title": "示例材料的两个晶面",
            "doi": "10.5555/mw-test-other",
            "article_number": "",
            "pages": "278-311",
        },
    )
    books.post("/bibliography", {"ids": [first, second]})
    files = {}
    for fmt, ext in zip(FMT, ("enw", "ris", "csl.json"), strict=True):
        response = books.client.get(books.path + "/bibliography." + ext)
        assert response.status_code == 200
        files[fmt] = response.content.decode()
    books.post("/bibliography", {"ids": [second]})
    after = books.project()
    original = snapshot(tmp_path)
    samples = {"baseline": files, "received": files}
    for left in FMT:
        for right in FMT:
            response = books.client.post(CHECK, json=payload(samples, left, right))
            assert response.status_code == 200
            result = response.json()
            assert result["counts"]["matched"] == 2
            assert result["rows"][0]["baseline"][0]["fields"]["authors"] == team
            assert result["rows"][0]["received"][0]["fields"]["article_number"] == "007062"
            assert result["rows"][1]["received"][0]["fields"]["pages"] == "278-311"
    damaged = payload(samples)
    items = json.loads(damaged["received"]["text"])
    items[0]["author"].pop()
    items[0]["number"] = 7062
    damaged["received"]["text"] = json.dumps(items)
    result = books.client.post(CHECK, json=damaged).json()
    assert result["rows"][0]["changes"] == ["authors", "article_number"]
    assert "前导零" in str(result["rows"][0]["notes"])
    assert result["counts"]["matched"] == 1
    assert snapshot(tmp_path) == original and books.project() == after
