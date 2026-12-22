"""Public API boundary tests with synthetic provider data. No third-party requests."""

from __future__ import annotations

import io
import json
from zipfile import ZipFile

import pytest

from molweave import assistant
from molweave.consent import Previews
from molweave.storage import Conflict


class Desk:
    def __init__(self, service):
        self.client, self.state = service
        item = next(i for i in self.state["examples"] if i["systems"][0]["format"] == "xyz")
        project = {k: v for k, v in item.items() if k != "description"}
        project["name"] = "private-fixture-name"
        self.base = "/api/projects"
        self.base += "/" + self.send("", project)["id"]
        self.plan = {"plan_id": "binding-wb97xd"}
        self.project = self.send("/select", self.plan)

    def send(self, route, payload, status=200):
        response = self.client.post(self.base + route, json=payload)
        assert response.status_code == status, response.text[:200]
        return response.json()

    def read(self, route="", status=200):
        response = self.client.get(self.base + route)
        assert response.status_code == status, route
        return response.content

    def archive(self):
        path = self.send("/export", {})["url"]
        with ZipFile(io.BytesIO(self.client.get(path).content)) as z:
            assert not z.testzip()
            return {name: z.read(name) for name in z.namelist()}

    def query(self, **settings):
        view = self.send("/literature/preview", {**self.plan, **settings})
        params = {
            k: view[k] for k in ("terms", "sources", "date_from", "date_to", "limit", "preview_id")
        }
        return {**params, **self.plan, "consent": True, "online": True}


@pytest.fixture
def desk(service):
    return Desk(service)


def test_expiry_capacity_and_project_isolation(monkeypatch):
    now = 2
    store = Previews()
    monkeypatch.setattr("molweave.consent.time.monotonic", lambda: now)
    store.CAPACITY = 1
    p = {"id": "p1", "selected_plan_id": "plan-a", "updated_at": "first"}
    view = {"terms": ["water"]}

    def ticket():
        return store.issue("literature", p, view)["preview_id"]

    first, second = ticket(), ticket()
    with pytest.raises(Conflict):
        store.consume("literature", p, view, first)
    now += store.TTL
    with pytest.raises(Conflict):
        store.consume("literature", p, view, second)
    for altered in ({"id": "p2"}, {"selected_plan_id": "plan-b"}, {"updated_at": "second"}):
        with pytest.raises(Conflict):
            store.consume("literature", {**p, **altered}, view, ticket())
    with pytest.raises(Conflict):
        store.consume("assistant", p, view, ticket())


def test_official_preview_is_inert_and_one_use(desk, monkeypatch, tmp_path):
    calls = []
    secret = "fixture-session-only"

    def transport(target, payload, key, timeout):
        calls.append((target.endpoint, json.loads(payload)))
        assert key == secret and timeout <= 45
        result = {
            "explanation": "检查复合物和单体的几何。",
            "terms": ["water dimer", "hydrogen bond"],
            "warnings": [],
        }
        return json.dumps({"choices": [{"message": {"content": json.dumps(result)}}]}).encode()

    monkeypatch.setattr(assistant._transport, "send", transport)
    cap = desk.state["assistant"]
    assert cap["available"] and not cap["local"] and not cap["has_key"]
    assert cap["provider"] == "deepseek" and cap["model"] == "deepseek-flash"
    view = desk.send("/assistant/preview", desk.plan)
    assert view["endpoint"].startswith("https://api.deepseek.com/") and view["provider"] == "deepseek"
    assert not calls
    prompt = json.loads(view["messages"][1]["content"])
    assert set(prompt) == {"plan", "evidence"}
    assert "private-fixture-name" not in json.dumps(view)
    assert set(view["evidence_ids"]) <= {r["id"] for r in desk.project["literature"] if r["verified"]}
    payload = {**desk.plan, "preview_id": view["preview_id"], "api_key": secret, "consent": True}
    for edits, status in [
        ({"consent": False}, 403),
        ({"endpoint": "https://example.org"}, 422),
        ({"api_key": [secret]}, 422),
        ({"messages": []}, 422),
    ]:
        assert secret not in str(desk.send("/assistant", {**payload, **edits}, status))
    assert not calls
    answer = desk.send("/assistant", payload)
    assert secret not in str(answer) and "water dimer" in answer["terms"]
    assert calls == [
        (view["endpoint"], {"model": view["model"], "messages": view["messages"], **view["options"]})
    ]
    desk.send("/assistant", payload, 409)
    assert len(calls) == 1
    assert json.loads(desk.read()) == desk.project
    archived = desk.archive()
    for data in [*archived.values(), *(path.read_bytes() for path in tmp_path.rglob("project.json"))]:
        assert secret.encode() not in data
        assert answer["explanation"].encode() not in data


def test_ai_consent_bound_to_endpoint_and_content(desk, monkeypatch):
    calls = []

    def transport(*args):
        calls.append(1)
        return b'{"choices":[{"message":{"tool_calls":[{"name":"run"}]}}]}'

    monkeypatch.setattr(assistant._transport, "send", transport)

    def request():
        preview = desk.send("/assistant/preview", desk.plan)
        return {**desk.plan, "preview_id": preview["preview_id"], "consent": True}

    stale = request()
    monkeypatch.setenv("MOLWEAVE_AI_BASE_URL", "http://127.0.0.1:12121/v1")
    monkeypatch.setenv("MOLWEAVE_AI_MODEL", "local-demo")
    desk.send("/assistant", stale, 409)
    desk.send("/assistant", {**request(), "include_system": True}, 409)
    custom = desk.send("/assistant/preview", {**desk.plan, "include_system": True})
    assert custom["local"] and custom["provider"] == "custom"
    prompt = json.loads(custom["messages"][1]["content"])
    assert "system" in prompt
    assert desk.project["systems"][0]["text"] not in str(prompt)
    assert not calls
    before = desk.read()
    desk.send("/assistant", request(), 503)
    assert calls == [1] and desk.read() == before


def test_search_requires_own_exact_preview(desk, monkeypatch):
    monkeypatch.setattr(
        "molweave.literature.search.retrieve", lambda *a: pytest.fail("unexpected request")
    )
    body = desk.query()
    assert set(body["sources"]) == {"crossref", "europe_pmc"}
    assert "private-fixture-name" not in str(body["terms"])
    invalids = [
        ({"consent": False}, 403),
        ({"online": False}, 403),
        ({"plan_id": "other"}, 409),
        ({"preview_id": None}, 403),
        ({"sources": ["http://localhost"]}, 422),
        ({"terms": ["water"] * 13}, 422),
    ]
    for edits, status in invalids:
        desk.send("/literature", {**body, **edits}, status)
    for values in (
        {"terms": ["unseen"]},
        {"sources": ["crossref"]},
        {"limit": 3},
        {"date_from": "2001-01-01"},
    ):
        desk.send("/literature", {**desk.query(), **values}, 409)
    ticket = desk.send("/assistant/preview", desk.plan)["preview_id"]
    desk.send("/literature", {**body, "preview_id": ticket}, 409)
    desk.send("/references", {"ids": []})
    desk.send("/literature", body, 409)


def test_visible_source_and_terms_follow_exports(desk):
    credit = desk.state["attribution"]
    assert credit["license"] == "LicenseRef-MolWeave-NC-Attribution-1.0"
    assert credit["source"] == "https://github.com/JuuWaii/molweave"
    files = desk.archive()
    assert json.loads(files["manifest.json"])["attribution"] == credit
    for name in ("LICENSE", "NOTICE"):
        response = desk.client.get("/" + name.lower())
        assert response.content == files[name] and response.headers["content-type"].startswith(
            "text/plain"
        )
        assert credit["license"] in response.text
    for name in ("report.html", "report.md", "LICENSE", "NOTICE"):
        content = files[name].decode()
        assert credit["source"] in content and "MolWeave contributors" in content


def test_four_source_preview_merge_replay_and_independent_downloads(monkeypatch, desk):
    from molweave import cnjournals
    from molweave.literature import online

    calls = []
    doi = "10.0000/synthetic.fixture"
    title = "水模型的合成测试题录"
    raw = {
        "DOI": doi,
        "title": [title],
        "type": "journal-article",
        "volume": "7",
        "page": "1-4",
        "container-title": ["合成测试刊"],
        "author": [{"family": "测试甲"}],
        "published": {"date-parts": [[2008, 3, 12]]},
    }
    cn = {
        "title": title,
        "journal": "合成测试刊",
        "doi": doi.upper(),
        "volume": "7",
        "pages": "1-4",
        "authors": ["测试甲"],
        "year": 2008,
        "date": "2008-03-12",
        "language": "zh",
        "domestic": True,
        "country": "CN",
    }

    def fail(params):
        calls.append("openalex")
        raise TimeoutError("private-failure-notice")

    def execute(terms, start, end, limit):
        assert terms == ["水模型"] and start == "1000-01-01" and end == "2026-12-21" and limit == 8
        calls.append("cnjournals")
        return [cn, {**cn, "doi": "", "title": "同刊另一测试记录"}]

    monkeypatch.setattr(online, "_request", lambda params: calls.append("crossref") or [raw])
    monkeypatch.setattr(online, "_request_europe_pmc", lambda params: calls.append("europe_pmc") or [])
    monkeypatch.setattr(online, "_request_openalex", fail)
    monkeypatch.setattr(cnjournals, "search", execute)
    verified = next(r for r in desk.project["literature"] if r["eligible"]["jcr"])
    desk.send("/references", {"ids": [verified["id"]]})
    sources = ["crossref", "cnjournals", "europe_pmc", "openalex"]
    options = {"date_from": "1000-01-01", "sources": sources, "terms": ["水模型"], "limit": 8}
    payload = desk.query(**options)
    assert desk.state["cnjournals"] and not calls
    p = desk.send("/literature", payload)
    assert set(calls) == set(sources) and len(calls) == 4 and "private-failure-notice" not in str(p)
    assert p["selected_literature_ids"] == [verified["id"]]
    desk.send("/literature", payload, 409)
    assert len(calls) == 4
    info = p["search_history"][-1]
    assert info["added"] == 2 and len(info["providers"]) == 4 and info["warnings"]
    (ref,) = [r for r in p["literature"] if r.get("doi") == doi]
    assert set(ref["sources"]) == {"cnjournals", "crossref"}
    assert ref["domestic"] and ref["language"] == "zh" and not ref["verified"] and not ref["in_window"]
    desk.send("/references", {"ids": [ref["id"]]}, 422)
    choice = {**desk.plan, "ids": [ref["id"]]}
    desk.send("/bibliography", choice)
    p = desk.send("/literature", desk.query(**options))
    assert p["search_history"][-1]["added"] == 0
    assert p["selected_bibliography_ids"] == choice["ids"]
    data = desk.archive()
    assert len(json.loads(data["metadata/searches.json"])) == 2
    assert "全部年份" in data["report.html"].decode()
    assert (
        f'href="https://doi.org/{doi}" target="_blank" rel="noreferrer noopener"'
        in data["report.html"].decode()
    )
    assert json.loads(data["manifest.json"])["bibliography_count"] == 1
    assert not any(path.endswith(("candidates.enw", "candidates.ris")) for path in data)
    assert data["candidates/candidates.csv"] == desk.read("/candidates.csv")
    for ext in ("ris", "enw"):
        temporary = desk.read("/candidates." + ext).decode()
        regular = desk.read("/bibliography." + ext).decode()
        assert "待核实候选" in temporary and title in temporary and "同刊另一测试记录" in temporary
        assert "普通书目" in regular and title in regular and "同刊另一测试记录" not in regular
        assert data["bibliography/bibliography." + ext].decode() == regular
        formal = data["references/references." + ext].decode()
        assert title not in formal and verified["doi"] in formal
        assert verified["doi"] not in temporary and verified["doi"] not in regular


def test_local_import_without_doi_has_own_selection_and_origin(desk):
    title = "中文题录导入测试"
    text = f"""TY  - JOUR
AU  - 测试乙
TI  - {title}
JO  - 离线测试期刊
PY  - 1996
LA  - zh
UR  - https://example.invalid/untrusted
N1  - private-draft-do-not-store
ER  -
"""
    params = {**desk.plan, "text": text, "source": "cnki"}
    for extension in ("ris", "enw", "html"):
        desk.read("/bibliography." + extension, 404)
    desk.send("/literature/import", {**params, "plan_id": "unexpected"}, 409)
    desk.send("/literature/import", {**params, "path": "file.ris"}, 422)
    p = desk.send("/literature/import", params)
    history = p["search_history"][-1]
    assert history["kind"] == "import" and history["format"] == "ris" and history["added"] == 1
    (ref,) = [r for r in p["literature"] if r["title"] == title]
    assert ref["sources"] == ["cnki"] and not ref["doi"] and not ref["verified"]
    assert ref["bibliography_exportable"] and not p["selected_bibliography_ids"]
    assert "private-draft-do-not-store" not in str(p)
    choice = {**desk.plan, "ids": [ref["id"]]}
    desk.send("/bibliography", {**choice, "ids": [ref["id"]] * 2}, 422)
    desk.send("/bibliography", {**choice, "ids": ["not-present"]}, 409)
    desk.send("/bibliography", choice)
    other = desk.send("/literature/import", {**params, "source": "wanfang"})
    assert other["search_history"][-1]["added"] == 0
    (row,) = [r for r in other["literature"] if r["title"] == title]
    assert set(row["sources"]) == {"cnki", "wanfang"}
    table = "journal,issn,year,category,rank,source,index,index_source,jif\n离线测试期刊,,2025,测试学科,Q4,本地测试版本,ESCI,本地测试索引,\n"
    current = desk.send("/rankings", {"scheme": "jcr", "text": table, "trusted": True})
    row = next(r for r in current["literature"] if r["id"] == ref["id"])
    assert row["rankings"]["jcr"][0]["rank"] == "Q4" and not row["eligible"]["jcr"]
    assert current["selected_bibliography_ids"] == choice["ids"]
    data = desk.archive()
    assert b"https://example.invalid" not in data["report.html"]
    assert "本地导入" in data["report.md"].decode()
    assert not any(path.startswith("references/") and path.endswith((".ris", ".enw")) for path in data)
    assert json.loads(data["metadata/evidence.json"]) == []
    assert all(title in data["bibliography/bibliography." + ext].decode() for ext in ("ris", "enw"))
    assert not any(b"private-draft-do-not-store" in body for body in data.values())
    desk.send("/bibliography", {**desk.plan, "ids": []})
    desk.read("/bibliography.ris", 404)
    assert "bibliography/records.json" not in desk.archive()
    desk.send("/bibliography", choice)
    switched = desk.send("/select", {"plan_id": "pbe0-svp"})
    assert not switched["selected_bibliography_ids"] and not switched["search_history"]
    desk.send("/bibliography", choice, 409)


def test_legacy_project_can_be_opened_without_migrating_in_place(desk, tmp_path):
    project = desk.project
    path = tmp_path / project["id"] / "project.json"
    previous = json.loads(path.read_bytes())
    previous.pop("selected_bibliography_ids")
    previous.pop("search_history")
    previous["version"] = "0.1.0"
    for row in previous["literature"]:
        for key in (
            "sources",
            "source_records",
            "candidate_exportable",
            "bibliography_exportable",
            "document_type",
            "language",
            "country",
            "domestic",
        ):
            row.pop(key, None)
    body = json.dumps(previous, ensure_ascii=False).encode()
    path.write_bytes(body)
    current = json.loads(desk.read())
    assert current["version"] == "0.1.0"
    assert current["files"] == project["files"] and current["results"] == project["results"]
    rows = {r["id"]: r for r in current["literature"]}
    assert all(r["sources"] == ["builtin"] for r in rows.values())
    desk.query()
    desk.send("/assistant/preview", desk.plan)
    desk.archive()
    assert path.read_bytes() == body
    rid = next(i for i, r in rows.items() if r["bibliography_exportable"])
    desk.send("/bibliography", {**desk.plan, "ids": [rid]})
    assert rows[rid]["doi"] in desk.read("/bibliography.enw").decode()


def test_unsafe_candidates_are_exported_as_text_and_never_run(desk):
    import csv

    from molweave.records import candidate_csv

    fields = {
        "authors": [" +test "],
        "title": "\ufeff =1+1",
        "journal": "@fixture",
        "date": "2000",
        "relevance": "-1+2",
    }
    _, row = csv.reader(io.StringIO(candidate_csv([fields]).decode("utf-8-sig")))
    for index in (1, 2, 3, 9):
        assert row[index].startswith("'")
    desk.send(
        "/literature/import",
        {**desk.plan, "text": "TY  - JOUR\nTI  - Test\nPY  - 1997\nJO  - Demo\nER  -\n"},
    )
    p = json.loads(desk.read())
    record = next(r for r in p["literature"] if r["title"] == "Test")
    assert not record["bibliography_exportable"] and not record["candidate_exportable"]
    desk.send("/bibliography", {**desk.plan, "ids": [record["id"]]}, 409)
    assert "Test" in desk.read("/candidates.csv").decode()
    desk.read("/candidates.html", 404)


def test_five_entries_preview_and_separate_doi_tickets(desk, monkeypatch):
    from molweave.literature import doi

    portal = "/literature/doi"
    target = "10.5555/test-fixture"
    other = "10.5555/no-match"
    args = {**desk.plan, "dois": [target, other]}
    calls = []

    def request(identifier, deadline):
        calls.append(identifier)
        # The second envelope deliberately returns a different DOI.
        return {
            "status": "ok",
            "message-type": "work",
            "message": {
                "DOI": target,
                "title": ["离线测试题录"],
                "type": "journal-article",
                "author": [{"family": "测试甲"}],
                "container-title": ["合成测试刊"],
                "published-online": {"date-parts": [[2007, 7, 24]]},
                "volume": "13",
                "page": "20-23",
            },
        }

    monkeypatch.setattr(doi, "_request_doi", request)
    sources = ["crossref", "europe_pmc", "openalex", "cnjournals", "cn_crossref"]
    search = desk.query(sources=sources, terms=["物理化学学报", "氢键"])
    assert search["sources"] == sources
    desk.send(portal + "/preview", {**args, "dois": ["https://example.invalid/" + target]}, 422)
    desk.send(portal + "/preview", {**args, "dois": [target] * 9}, 422)
    desk.send(portal + "/preview", {**args, "plan_id": "other"}, 409)

    def approval():
        raw = {**args, "dois": ["https://doi.org/" + target.upper(), target, other]}
        view = desk.send(portal + "/preview", raw)
        assert view["dois"] == args["dois"] and view["sources"] == ["crossref"]
        assert "private-fixture-name" not in json.dumps(view)
        assert [q["url"] for q in view["queries"]] == [
            "https://api.crossref.org/works/" + k for k in args["dois"]
        ]
        return {**args, "preview_id": view["preview_id"], "consent": True}

    desk.send(portal, {**approval(), "consent": False}, 403)
    desk.send(portal, {**approval(), "preview_id": search["preview_id"]}, 409)
    desk.send(portal, {**approval(), "dois": [target]}, 409)
    desk.send("/literature", {**search, "preview_id": approval()["preview_id"]}, 409)
    approved = approval()
    assert not calls
    p = desk.send(portal, approved)
    desk.send(portal, approved, 409)
    assert calls == [target, other]
    (record,) = p["search_history"]
    assert record["kind"] == "doi" and record["terms"] == [] and record["dois"] == args["dois"]
    assert record["added"] == 1 and record["returned"] == 1
    assert [x["status"] for x in record["providers"]] == ["ok", "mismatch"]
    (ref,) = [r for r in p["literature"] if r["doi"] == target]
    assert not ref["verified"] and not ref["in_window"] and ref["bibliography_exportable"]
    desk.send("/references", {"ids": [ref["id"]]}, 422)
    desk.send("/bibliography", {**desk.plan, "ids": [ref["id"]]})
    files = desk.archive()
    assert not json.loads(files["metadata/evidence.json"])
    assert json.loads(files["metadata/searches.json"]) == [record]
    assert "DOI 精确补录" in files["report.html"].decode() and target in files["report.html"].decode()
    for ext in ("ris", "enw"):
        assert any(
            k.startswith("bibliography/") and k.endswith("." + ext) and target.encode() in body
            for k, body in files.items()
        )
