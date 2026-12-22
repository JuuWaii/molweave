"""Ordinary correction, consent and reuse tests. All upstream payloads are synthetic."""

import io
import json
from zipfile import ZipFile

import pytest

from molweave.literature import doi

DOI = "10.5555/fictional-2014"
CITATION = {
    "title": "离线合成题录",
    "authors": ["测试甲", "测试乙"],
    "journal": "本机测试刊",
    "date": "2014",
    "keywords": ["离子配位", "物理化学"],
    "classifications": ["O64"],
}
FORM = {"fields": CITATION, "basis": "示例核对依据"}
PLAN = "binding-wb97xd"


class Books:
    def __init__(self, service, name="当前本机用例"):
        self.client, state = service
        ex = next(e for e in state["examples"] if e["systems"][0]["format"] == "xyz")
        self.path = "/api/projects"
        created = self.post("", {**{k: v for k, v in ex.items() if k != "description"}, "name": name})
        self.id = created["id"]
        self.path += "/" + self.id
        self.post("/select")
        self.before = self.project()

    def project(self):
        return self.client.get(self.path).json()

    def post(self, route, data=None, status=200):
        if route not in ("", "/references", "/export"):
            data = {"plan_id": PLAN, **(data or {})}
        res = self.client.post(self.path + route, json=data or {})
        assert res.status_code == status, (route, res.text[:260])
        return res.json()

    def archive(self):
        url = self.post("/export")["url"]
        with ZipFile(io.BytesIO(self.client.get(url).content)) as z:
            assert not z.testzip()
            return {name: z.read(name) for name in z.namelist()}

    def save(self, payload):
        view = self.post("/curation/preview", payload)
        return self.post(
            "/curation/save", {**payload, "confirmed": True, "preview_id": view["preview_id"]}
        )


@pytest.fixture
def sources(monkeypatch):
    calls = []

    def crossref(identifier, _deadline):
        calls.append(("crossref", identifier))
        return {
            "status": "ok",
            "message": {
                "DOI": identifier,
                "title": [CITATION["title"]],
                "type": "journal-article",
                "container-title": [CITATION["journal"]],
                "published-print": {"date-parts": [[2014, 3]]},
                "author": [{}, {}],
                "volume": "13",
                "page": "10-18",
            },
        }

    def openalex(identifier, _deadline):
        calls.append(("openalex", identifier))
        return {
            "id": "https://openalex.org/W123456",
            "title": CITATION["title"],
            "type": "article",
            "doi": "https://doi.org/" + identifier,
            "publication_year": 2014,
            "publication_date": "2014-01-01",
            "primary_location": {"source": {"display_name": CITATION["journal"], "type": "journal"}},
            "authorships": [{"raw_author_name": "甲 测试"}, {"raw_author_name": "乙 测试"}],
            "biblio": {"volume": "13", "first_page": "10", "last_page": "18"},
        }

    monkeypatch.setattr(doi, "_request_doi", crossref)
    monkeypatch.setattr(doi, "_request_openalex_doi", openalex)
    return calls


def lookup(desk, source):
    args = {"dois": [DOI], "source": source}
    view = desk.post("/literature/doi/preview", args)
    return desk.post("/literature/doi", {**args, "consent": True, "preview_id": view["preview_id"]})


def test_compare_authorless_doi_without_changing_original_or_strict_evidence(
    service, sources, tmp_path
):
    d = Books(service)
    selected = next(r["id"] for r in d.before["literature"] if r["eligible"]["jcr"])
    d.post("/references", {"ids": [selected]})
    project = lookup(d, "crossref")
    ref = next(r for r in project["literature"] if r["doi"] == DOI)
    assert not ref["authors"] and not ref["bibliography_exportable"]
    key = {"reference_id": ref["id"]}
    view = d.post("/curation/compare/preview", key)
    assert view["doi"] == DOI and view["sources"] == ["crossref", "openalex"]
    assert len(view["queries"]) == 2 and "当前本机用例" not in str(view)
    args = {**key, "preview_id": view["preview_id"]}
    d.post("/curation/compare", {**args, "consent": False}, 403)
    assert sources == [("crossref", DOI)]
    compared = d.post("/curation/compare", {**args, "consent": True})
    d.post("/curation/compare", {**args, "consent": True}, 409)
    assert sources == [("crossref", DOI), ("crossref", DOI), ("openalex", DOI)]
    assert "authors" in compared["differences"]
    assert compared["options"][1]["record"]["authors"] == ["甲 测试", "乙 测试"]
    assert d.project() == project
    payload = {
        **FORM,
        **key,
        "comparison_id": compared["comparison_id"],
        "fields": {**CITATION, "doi": DOI},
    }
    d.post("/curation/preview", {**payload, "options": compared["options"]}, 422)
    d.post("/curation/preview", {**payload, "comparison_id": "wrong"}, 409)
    d.post("/curation/preview", {**payload, "fields": {**CITATION, "doi": "10.5555/mismatch"}}, 422)
    changed = d.save(payload)
    (row,) = changed["curated"]
    assert row["authors"] == CITATION["authors"]
    assert (
        row["curation"]["options"] == compared["options"] and not row["curation"]["original"]["authors"]
    )
    assert changed["literature"] == project["literature"]
    assert not changed["selected_bibliography_ids"] and changed["selected_literature_ids"] == [selected]
    assert not row["verified"] and not row["scie"] and not any(row["eligible"].values())
    assert compared["comparison_id"] not in (tmp_path / d.id / "project.json").read_text()
    assert FORM["basis"].encode() not in b"".join(d.archive().values())
    d.post("/references", {"ids": [row["id"]]}, 404)
    d.post("/bibliography", {"ids": [row["id"]]})
    exported = d.archive()
    assert json.loads(exported["bibliography/records.json"]) == [row]
    assert [r["id"] for r in json.loads(exported["metadata/evidence.json"])] == [selected]
    for extension in ["ris", "enw"]:
        data = exported["bibliography/bibliography." + extension].decode()
        assert data.index("测试甲") < data.index("测试乙") and DOI in data
        assert DOI.encode() not in exported["references/references." + extension]
    assert FORM["basis"] in exported["report.html"].decode()
    d.post("/curation/remove", {"reference_id": row["id"], "confirmed": False}, 403)
    original = d.post("/curation/remove", {"reference_id": row["id"], "confirmed": True})
    assert not original["curated"] and original["literature"] == project["literature"]
    assert not original["selected_bibliography_ids"] and original["selected_literature_ids"] == [
        selected
    ]


def test_source_choice_and_unavailable_source_do_not_overwrite_or_switch(service, sources, monkeypatch):
    d = Books(service)
    key = {"dois": [DOI]}
    token = d.post("/literature/doi/preview", key)["preview_id"]
    d.post("/literature/doi", {**key, "source": "openalex", "consent": True, "preview_id": token}, 409)
    d.post("/literature/doi/preview", {**key, "source": "other"}, 422)
    assert not sources
    first = lookup(d, "openalex")
    ref = next(r for r in first["literature"] if r["doi"] == DOI)
    assert ref["authors"] == ["甲 测试", "乙 测试"] and not ref["verified"]
    assert first["search_history"][-1]["sources"] == ["openalex"]
    assert sources == [("openalex", DOI)]

    def offline(*_):
        raise TimeoutError

    monkeypatch.setattr(doi, "_request_openalex_doi", offline)
    payload = {"reference_id": ref["id"]}
    view = d.post("/curation/compare/preview", payload)
    info = d.post("/curation/compare", {**payload, "preview_id": view["preview_id"], "consent": True})
    assert not info["options"][1]["record"] and info["options"][0]["record"]["doi"] == DOI
    assert any("超时" in w for w in info["warnings"])
    assert d.project() == first


def test_offline_book_is_disjoint_and_authorized_per_revision(service):
    d = Books(service)
    protected = next(r["id"] for r in d.before["literature"] if r["verified"])
    d.post("/curation/compare/preview", {"reference_id": protected}, 422)
    d.post("/curation/preview", {**FORM, "reference_id": protected}, 422)
    d.post("/curation/preview", {**FORM, "fields": {**CITATION, "verified": True}}, 422)
    d.post("/curation/preview", {**FORM, "basis": "test\nAU  - injected"}, 422)
    view = d.post("/curation/preview", FORM)
    change = {**FORM, "preview_id": view["preview_id"]}
    d.post("/curation/save", {**change, "confirmed": False}, 403)
    d.post("/curation/save", {**change, "confirmed": True, "basis": "另一个依据"}, 409)
    assert d.project() == d.before
    saved = d.save(FORM)
    (book,) = saved["curated"]
    d.post("/curation/preview", FORM, 409)
    d.post("/curation/preview", {**FORM, "fields": {**CITATION, "doi": DOI}}, 409)
    d.post("/bibliography", {"ids": [book["id"]]})
    renewed = d.post(
        "/literature/import",
        {
            "source": "import",
            "format": "ris",
            "text": "TY  - JOUR\nTI  - 另一合成样本\nAU  - 测试乙\nJO  - 合成期刊\nPY  - 2005\nER  - \n",
        },
    )
    assert renewed["selected_bibliography_ids"] == [book["id"]]
    assert not renewed["selected_literature_ids"]
    assert "测试甲" in d.client.get(d.path + "/bibliography.ris").text


def test_reuse_has_no_source_project_identifiers_or_ranking_evidence(service, tmp_path):
    source = Books(service, "私有项目占位名称")
    saved = source.save(FORM)
    (original,) = saved["curated"]
    disk = (tmp_path / source.id / "project.json").read_bytes()
    target = Books(service)
    key = {"source_project_id": source.id}
    target.post("/curation/reuse/list", {"source_project_id": target.id}, 409)
    target.post("/curation/reuse/list", {"source_project_id": "../project.json"}, 422)
    view = target.post("/curation/reuse/list", key)
    (row,) = view["records"]
    assert row["id"] == original["id"] and row["curation"] == {"kind": "reused"}
    assert not any(tag in str(view) for tag in (source.id, FORM["basis"], "私有项目占位名称"))
    for field in ("authors", "classifications", "keywords", "date"):
        assert row[field] == CITATION[field]
    selection = {**key, "ids": [row["id"]]}
    target.post("/curation/reuse/preview", {**key, "ids": [row["id"]] * 2}, 422)
    ticket = target.post("/curation/reuse/preview", selection)
    action = {**selection, "preview_id": ticket["preview_id"]}
    target.post("/curation/reuse", {**action, "confirmed": False}, 403)
    assert target.project() == target.before
    ready = target.post("/curation/reuse", {**action, "confirmed": True})
    assert not ready["selected_bibliography_ids"]
    target.post("/curation/reuse", {**action, "confirmed": True}, 409)
    assert ready["literature"] == target.before["literature"]
    target.post("/bibliography", {"ids": [row["id"]]})
    files = target.archive()
    assert not json.loads(files["metadata/evidence.json"])
    copied = json.loads(files["bibliography/records.json"])[0]
    assert copied["sources"] == ["manual", "reuse"]
    assert copied["rankings"] == {"jcr": [], "cas": []} and not copied["scie"]
    for private in (source.id, FORM["basis"], "私有项目占位名称"):
        assert (
            private.encode()
            not in b"".join(files.values()) + (tmp_path / target.id / "project.json").read_bytes()
        )
    assert (tmp_path / source.id / "project.json").read_bytes() == disk


def test_switching_plan_keeps_only_its_own_unselected_manual_copies(service):
    d = Books(service)
    original = d.save(FORM)
    (record,) = original["curated"]
    d.post("/bibliography", {"ids": [record["id"]]})
    second = next(p["id"] for p in original["plans"] if p["id"] != PLAN)
    d.post("/select", {"plan_id": second}, status=409)
    view = d.post("/select/preview", {"plan_id": second})
    assert view["requires_confirmation"]
    assert view["counts"]["selected_bibliography"] == view["counts"]["curated"] == 1
    other = d.post("/select", {"plan_id": second, "preview_id": view["preview_id"], "confirmed": True})
    assert not other["curated"] and not other["selected_bibliography_ids"]
    assert "saved_bibliographies" not in other
    assert FORM["basis"].encode() not in b"".join(d.archive().values())
    restored = d.post("/select")
    assert restored["curated"] == [record] and not restored["selected_bibliography_ids"]


def test_reuse_legacy_fields_as_plain_bibliography_only(service, tmp_path):
    d = Books(service)
    c = d.client
    source = c.post("/api/projects", json={"name": "铜配合物", "direction": "铜的配位与自旋面"}).json()
    path = "/api/projects/" + source["id"]
    old = c.post(path + "/select", json={"plan_id": "metal-dft"}).json()
    assert any(r["verified"] for r in old["literature"])
    file = tmp_path / old["id"] / "project.json"
    saved = json.loads(file.read_bytes())
    saved["version"] = "0.1.0"
    for key in ("selected_bibliography_ids", "search_history", "curated"):
        saved.pop(key)
    for ref in saved["literature"]:
        for k in (
            "sources",
            "source_records",
            "bibliography_exportable",
            "candidate_exportable",
            "document_type",
            "language",
            "country",
            "domestic",
        ):
            ref.pop(k, None)
    file.write_text(json.dumps(saved), encoding="utf-8")
    original = file.read_bytes()
    key = {"source_project_id": source["id"]}
    rows = d.post("/curation/reuse/list", key)["records"]
    approved = {r["doi"] for r in old["literature"] if r["verified"]}
    row = next(r for r in rows if r["doi"] in approved)
    assert "builtin" in row["sources"] and not row["verified"]
    assert not row["method_verified"] and not row["scie"]
    assert row["rankings"] == {"jcr": [], "cas": []}
    args = {**key, "ids": [row["id"]]}
    ticket = d.post("/curation/reuse/preview", args)
    result = d.post("/curation/reuse", {**args, "confirmed": True, "preview_id": ticket["preview_id"]})
    (item,) = result["curated"]
    assert item["title"] == row["title"] and item["sources"] == ["builtin", "reuse"]
    assert not item["evidence"] and not any(item["eligible"].values())
    assert file.read_bytes() == original
