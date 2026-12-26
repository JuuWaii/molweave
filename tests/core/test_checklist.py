"""Offline checks of the saved plan, original literature gates and the two independent downloads."""

import csv
import io
import json
from datetime import date
from functools import partial

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, checklist, literature, workflow
from molweave.attribution import ATTRIBUTION
from molweave.models import RANKS, References
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_csl import approved
from tests.core.test_discovery import Desk
from tests.core.test_library import FORM
from tests.core.test_workbench import reset_plan

SHOW = "/references/checklist"
FILE = SHOW + "/download"
AS_OF = date(2026, 12, 21)


class Clock(date):
    @classmethod
    def today(cls):
        return cls.now


@pytest.fixture
def desk(service, monkeypatch):
    monkeypatch.setattr(Clock, "now", AS_OF, raising=False)
    monkeypatch.setattr(checklist, "date", Clock)
    return Desk(service)


def open_list(d):
    return d.send(SHOW, d.plan)


def file_args(d, view, fmt="json"):
    return dict(d.plan, snapshot_id=view["snapshot_id"], format=fmt)


def attachment(d, view, fmt="json"):
    res = d.client.post(d.base + FILE, json=file_args(d, view, fmt))
    assert res.status_code == 200, res.text[:160]
    assert res.headers["cache-control"] == "no-store"
    assert res.headers["content-disposition"] == f'attachment; filename="MolWeave-checklist.{fmt}"'
    assert res.headers["content-type"] == (
        "text/csv; charset=utf-8" if fmt == "csv" else "application/json"
    )
    assert res.content
    return res.content


def files(d, view, *, forbidden=()):
    data = attachment(d, view)
    csv_raw = attachment(d, view, "csv")
    for raw in (data, csv_raw):
        text = raw.decode("utf-8-sig")
        for key in (d.project["id"], "private-fixture-name", view["snapshot_id"], *forbidden):
            assert key not in text
        for key in (__version__, ATTRIBUTION["source"], "MolWeave contributors", view["as_of"]):
            assert key in text
    assert csv_raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
    assert len(rows) == 1 + len(view["rows"]) and len({len(r) for r in rows}) == 1
    result = json.loads(data)
    assert result["summary"] == view["summary"] and result["saved_filter"] == view["saved_filter"]
    assert len(result["rows"]) == len(view["rows"])
    assert all("id" not in r for r in result["rows"])
    return result, rows


@pytest.mark.parametrize(
    "scheme,ranks",
    [("jcr", ["Q1"]), ("jcr", ["Q2"]), ("cas", ["1"]), ("cas", ["2"]), *RANKS.items()],
)
def test_agrees_with_the_actual_gates_and_archived_citations(desk, tmp_path, scheme, ranks):
    d = desk
    current = workflow.reference_state(Store(tmp_path).load(d.project["id"]))
    rows = current["literature"]
    assert rows and any(r["method_verified"] and len(r["rankings"]["jcr"]) > 1 for r in rows)

    def qualified(r, scheme, ranks):
        try:
            return bool(
                workflow.matching_references(
                    current, References(ids=[r["id"]], scheme=scheme, ranks=ranks)
                )
            )
        except ValueError:
            return False

    eligible = {
        r["id"]: {
            "jcr": qualified(r, "jcr", RANKS["jcr"]),
            "cas": qualified(r, "cas", RANKS["cas"]),
            "saved": qualified(r, scheme, ranks),
        }
        for r in rows
    }
    ids = [k for k, flags in eligible.items() if flags["saved"]][:1]
    selected = d.send("/references", {"scheme": scheme, "ranks": ranks, "ids": ids})
    old = d.archive()
    before = d.read()
    view = open_list(d)
    assert view["as_of"] == AS_OF.isoformat() and view["window_start"] == "2024-12-21"
    assert view["plan"]["id"] == d.plan["plan_id"]
    assert view["saved_filter"] == selected["reference_filter"] == {"scheme": scheme, "ranks": ranks}
    assert {r["id"]: r["eligible"] for r in view["rows"]} == eligible
    assert {r["id"] for r in view["rows"] if r["selected"]} == set(ids)
    s = view["summary"]
    assert s["total"] == len(eligible)
    assert s["selected_valid"] == s["selected"] == len(ids) and not s["selected_invalid"]
    assert s["both"] == sum(r["jcr"] and r["cas"] for r in eligible.values())
    for key in ("jcr", "cas", "saved"):
        assert s[key] == sum(r[key] for r in eligible.values())
    for item in s["issues"]:
        assert item["count"] == sum(
            item["code"] in {i["code"] for i in r["issues"]} for r in view["rows"]
        )
    assert sum(i["count"] for i in s["issues"]) > len(rows)
    result, _ = files(d, view)
    assert d.read() == before
    archive = d.archive()
    expected = {r["doi"] for r in result["rows"] if r["selected"]}
    assert expected == {r["doi"] for r in rows if r["id"] in ids}
    assert not any("checklist" in name for name in archive)
    assert json.loads(archive["manifest.json"])["reference_count"] == len(expected)
    if expected:
        csl = json.loads(archive["references/references.csl.json"])
        assert {r["DOI"] for r in csl} == expected
    for name in (n for n in old if n.startswith(("references/", "candidates/", "bibliography/"))):
        assert archive[name] == old[name]


@pytest.mark.parametrize(
    "bad",
    [
        {"plan_id": True},
        {"plan_id": ""},
        {"plan_id": [1]},
        {"method": "PBE0"},
        {"scheme": "cas"},
        {"ids": []},
        {"terms": ["bad"]},
        {"selected": True},
        {"preview_id": "test"},
        {"format": "json"},
        {"path": "TEST-BODY-EXTRA"},
    ],
)
def test_caller_cannot_override_evidence_or_scope(desk, bad):
    body = desk.send(SHOW, {**desk.plan, **bad}, 422)
    assert "TEST-BODY-EXTRA" not in str(body)


@pytest.mark.parametrize("path", [SHOW, FILE])
def test_local_only_strict_json(desk, path):
    c, url = desk.client, desk.base + path
    assert c.get(url).status_code == 405
    for args, code in [
        ({"headers": {"X-MolWeave-Token": ""}}, 403),
        ({"headers": {"Origin": "null"}}, 403),
        ({"headers": {"Sec-Fetch-Site": "cross-site"}}, 403),
        ({"headers": {"Authorization": "TEST-HEADER"}}, 422),
        ({"headers": {"X-Api-Key": "TEST-HEADER"}}, 422),
        ({"params": {"x": "TEST-QUERY"}}, 422),
        ({"headers": {"Content-Type": "text/plain"}}, 415),
    ]:
        r = c.post(url, json=desk.plan, **args)
        assert r.status_code == code and "TEST-" not in r.text
    for item in (
        b'{"plan_id":"TEST-OTHER","plan_id":"binding-wb97xd"}',
        b"\xff",
        b"[]",
        b"null",
        b"[" * 1600 + b"]" * 1600,
        b'{"plan_id":"\\ud800"}',
    ):
        res = c.post(url, content=item, headers={"Content-Type": "application/json"})
        assert res.status_code == 422 and "TEST-" not in res.text
    assert c.post(url, json={"x": "x" * 4097}).status_code == 413


def test_bound_to_revision_project_service_edition_and_plan(desk, service, tmp_path, monkeypatch):
    d = desk
    other = Desk(service)
    view = open_list(d)
    q = file_args(d, view)
    d.send(SHOW, {"plan_id": "other"}, 409)
    d.send(FILE, dict(q, plan_id="other"), 409)
    for field in [{"format": "html"}, {"format": "JSON"}, {"snapshot_id": "?"}, {"ids": []}]:
        d.send(FILE, {**q, **field}, 422)
    other.send(FILE, q, 409)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as c:
        headers = {"X-MolWeave-Token": c.get("/api/bootstrap").json()["token"]}
        assert c.post(d.base + FILE, headers=headers, json=q).status_code == 409
    assert attachment(d, view)
    chosen = next(r["id"] for r in view["rows"] if r["eligible"]["cas"])
    d.send("/references", {"ids": [chosen], "scheme": "cas", "ranks": ["1", "2"]})
    d.send(FILE, q, 409)
    v = open_list(d)
    reset_plan(
        d.client, d.base, next(x["id"] for x in d.project["plans"] if x["id"] != d.plan["plan_id"])
    )
    d.send(FILE, file_args(d, v), 409)
    d.send(SHOW, d.plan, 409)
    monkeypatch.setattr(checklist.Snapshots, "CAPACITY", 1)
    old = open_list(other)
    new = open_list(other)
    other.send(FILE, file_args(other, old), 409)
    assert attachment(other, new)
    monkeypatch.setattr(checklist.Snapshots, "TTL", 0)
    other.send(FILE, file_args(other, open_list(other)), 409)


def test_recalculate_current_window_without_erasing_saved_ids(desk, monkeypatch, tmp_path):
    d = desk
    ref = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    d.send("/references", {"ids": [ref["id"]]})
    old = open_list(d)
    path = tmp_path / d.project["id"] / "project.json"
    before = path.read_bytes()
    later = date(2100, 1, 1)
    monkeypatch.setattr(Clock, "now", later)
    monkeypatch.setattr(literature, "apply_rankings", partial(literature.apply_rankings, as_of=later))
    d.send(FILE, file_args(d, old), 409)
    new = open_list(d)
    assert new["summary"]["selected"] == new["summary"]["selected_invalid"] == 1
    assert new["summary"]["selected_valid"] == new["summary"]["saved"] == 0
    assert all(not r["in_window"] for r in new["rows"])
    report, _ = files(d, new)
    (selected,) = [r for r in report["rows"] if r["selected"]]
    assert selected["doi"] == ref["doi"] and not selected["eligible"]["saved"]
    assert any(t["code"] == "date_expired" for t in selected["issues"])
    d.send("/export", {}, 422)
    assert path.read_bytes() == before


def test_midnight_or_changed_source_during_download_discards_bytes(desk, tmp_path, monkeypatch):
    d = desk
    view = open_list(d)
    original = literature.export_checklist

    def at_midnight(*a, **k):
        data = original(*a, **k)
        Clock.now = date(2026, 12, 22)
        return data

    monkeypatch.setattr(literature, "export_checklist", at_midnight)
    d.send(FILE, file_args(d, view), 409)
    Clock.now = AS_OF
    path = tmp_path / d.project["id"] / "project.json"

    def changed(*a, **k):
        data = original(*a, **k)
        project = json.loads(path.read_bytes())
        project["literature"][0]["title"] = "Synthetic replacement"
        path.write_text(json.dumps(project), encoding="utf-8")
        return data

    monkeypatch.setattr(literature, "export_checklist", changed)
    d.send(FILE, file_args(d, view), 409)
    d.send(FILE, file_args(d, view), 409)
    assert open_list(d)["rows"][0]["title"] == "Synthetic replacement"


def test_no_records_no_attachment_and_old_missing_optional_fields(desk, tmp_path):
    d = desk
    path = tmp_path / d.project["id"] / "project.json"
    stored = json.loads(path.read_bytes())
    stored["version"] = "0.1.0"
    for name in ("curated", "selected_bibliography_ids", "search_history", "review_originals"):
        stored.pop(name, None)
    for r in stored["literature"]:
        for name in (
            "source_records",
            "sources",
            "language",
            "country",
            "document_type",
            "domestic",
            "bibliography_exportable",
            "candidate_exportable",
        ):
            r.pop(name, None)
    path.write_text(json.dumps(stored), encoding="utf-8")
    raw = path.read_bytes()
    view = open_list(d)
    assert view["summary"]["total"] == len(stored["literature"])
    assert view["summary"]["jcr"] and view["summary"]["cas"]
    files(d, view)
    assert path.read_bytes() == raw
    stored["literature"][0]["plan_id"] = "other"
    stored["literature"] = stored["literature"][:1]
    path.write_text(json.dumps(stored), encoding="utf-8")
    blank = open_list(d)
    assert not blank["rows"] and not blank["summary"]["total"] and not blank["summary"]["issues"]
    for fmt in ("json", "csv"):
        d.send(FILE, file_args(d, blank, fmt), 404)
    d.send(FILE, file_args(d, view), 409)


def _save_ordinary(d, **data):
    params = {**d.plan, **data}
    view = d.send("/curation/preview", params)
    return d.send("/curation/save", dict(params, confirmed=True, preview_id=view["preview_id"]))


def test_ordinary_copy_and_correction_do_not_replace_or_duplicate_originals(desk, tmp_path):
    d = desk
    first = open_list(d)
    p = d.send("/literature/import", approved(d))
    imported = next(r for r in p["literature"] if "import" in r["sources"])
    v = open_list(d)
    assert v["summary"]["total"] == first["summary"]["total"] + 2
    assert v["summary"]["both"] == first["summary"]["both"]
    changed = _save_ordinary(
        d,
        reference_id=imported["id"],
        fields={**FORM["fields"], "title": "校补后的普通题名"},
        basis="TEST-SYNTHETIC-PRIVATE-BASIS",
    )
    d.send(FILE, file_args(d, v), 409)
    one = open_list(d)
    assert one["summary"] == v["summary"]
    assert imported["title"] in str(one) and "校补后的普通题名" not in str(one)
    assert changed["curated"][0]["id"] not in str(one)
    manual = _save_ordinary(d, **FORM)["curated"][-1]
    d.send("/bibliography", dict(d.plan, ids=[manual["id"]]))
    d.send("/references", {"ids": [manual["id"]]}, 404)
    view = open_list(d)
    assert view["summary"]["selected"] == 0 and view["summary"]["total"] == v["summary"]["total"] + 1
    (row,) = [r for r in view["rows"] if r["ordinary_only"]]
    assert row["id"] == manual["id"] and not row["selected"] and not any(row["eligible"].values())
    assert row["date_precision"] == "year" and not row["in_window"]
    assert {"ordinary_only", "missing_doi", "date_incomplete", "date_expired"} <= {
        t["code"] for t in row["issues"]
    }
    files(
        d,
        view,
        forbidden=("TEST-SYNTHETIC-PRIVATE-BASIS", FORM["basis"], manual["id"], "校补后的普通题名"),
    )
    raw = tmp_path / d.project["id"] / "project.json"
    saved = json.loads(raw.read_bytes())
    saved["curated"][-1].update(
        verified=True,
        method_verified=True,
        metadata_verified=True,
        scie=True,
        eligible={"jcr": True, "cas": True},
    )
    raw.write_text(json.dumps(saved), encoding="utf-8")
    current = open_list(d)
    ordinary = next(r for r in current["rows"] if r["id"] == manual["id"])
    assert (
        not any(ordinary["eligible"].values())
        and not ordinary["method_verified"]
        and not ordinary["scie"]
    )


def test_citation_reused_from_a_separate_approved_library_is_not_evidence(desk, tmp_path):
    d = desk
    src = d.client.post(
        "/api/projects", json={"name": "TEST-NOT-A-CITATION", "direction": "铜的配位与自旋面"}
    ).json()
    base = "/api/projects/" + src["id"]
    metal = d.client.post(base + "/select", json={"plan_id": "metal-dft"}).json()
    source_path = tmp_path / src["id"] / "project.json"
    original = source_path.read_bytes()
    scope = {**d.plan, "source_project_id": src["id"]}
    records = d.send("/curation/reuse/list", scope)["records"]
    doi = {r["doi"] for r in metal["literature"] if r["verified"]}
    ref = next(r for r in records if r["doi"] in doi)
    args = dict(scope, ids=[ref["id"]])
    preview = d.send("/curation/reuse/preview", args)
    d.send("/curation/reuse", dict(args, confirmed=True, preview_id=preview["preview_id"]))
    view = open_list(d)
    (row,) = [r for r in view["rows"] if r["doi"] == ref["doi"]]
    assert row["ordinary_only"] and row["evidence_type"] == "unverified"
    assert not any(row["eligible"].values()) and not any(row["rankings"].values())
    assert not row["scie"] and not row["method_verified"]
    files(d, view, forbidden=(src["name"], src["id"], scope["source_project_id"]))
    assert source_path.read_bytes() == original


def test_all_unverified_and_multiple_gaps_can_outnumber_papers(desk, tmp_path):
    d = desk
    d.send("/literature/import", approved(d))
    path = tmp_path / d.project["id"] / "project.json"
    stored = json.loads(path.read_bytes())
    stored["literature"] = [r for r in stored["literature"] if "import" in r["sources"]]
    path.write_text(json.dumps(stored), encoding="utf-8")
    view = open_list(d)
    assert view["summary"]["total"] == 2 and not view["summary"]["saved"]
    assert not any(r["method_verified"] for r in view["rows"])
    data, _ = files(d, view)
    for row in data["rows"]:
        codes = [item["code"] for item in row["issues"]]
        assert {
            "missing_doi",
            "date_incomplete",
            "date_expired",
            "method_unverified",
            "metadata_unverified",
        } <= set(codes)
        assert len(set(codes)) == len(codes)


def test_review_table_and_withdrawal_rebuild_from_originals(desk, monkeypatch):
    d = desk
    doi = "10.5555/mw-checklist-synthetic"
    fixture = {
        "DOI": doi,
        "title": ["Synthetic carbonyl test record"],
        "type": "journal-article",
        "volume": "9",
        "page": "1-2",
        "container-title": ["Checklist Test Journal"],
        "author": [{"family": "Fixture"}],
        "published": {"date-parts": [[2026, 2, 1]]},
    }
    monkeypatch.setattr(literature.online, "_request", lambda params: [fixture])
    params = d.query(terms=["TEST-QUERY-ONLY"], sources=["crossref"])
    p = d.send("/literature", params)
    r = next(r for r in p["literature"] if r["doi"] == doi)

    def current(v):
        return next(a for a in v["rows"] if a["doi"] == doi)

    old = open_list(d)
    assert not current(old)["method_verified"]
    identity = dict(d.plan, reference_id=r["id"])
    review = dict(
        identity,
        doi=doi,
        source_url="https://example.org/TEST-USER-URL",
        locator="TEST-USER-LOCATION 2.1",
        method="wB97XD",
        basis="6-31++G(d,p)",
        relevance="TEST-UNPUBLISHED-NOTE for this synthetic test",
        confirmed=True,
    )
    d.send("/review", review)
    d.send(FILE, file_args(d, old), 409)
    item = current(open_list(d))
    assert item["method_verified"] and item["evidence_type"] == "user" and not item["eligible"]["saved"]
    header = "journal,issn,year,category,rank,source,index,index_source,jif\n"

    def add(scheme, content):
        return d.send("/rankings", {"scheme": scheme, "trusted": True, "text": header + content})

    add(
        "jcr",
        "Checklist Test Journal,,2024,Synthetic old,Q1,TEST-PRIVATE-TABLE,SCIE,Test index,\n"
        "Checklist Test Journal,,2025,Synthetic A,Q2,TEST-PRIVATE-TABLE,SCIE,Test index,\n"
        "Checklist Test Journal,,2025,Synthetic B,Q3,TEST-PRIVATE-TABLE,SCIE,Test index,\n"
        "Unrelated Test Journal,,2025,Synthetic C,Q1,TEST-UNUSED-ENTRY,SCIE,Test index,\n",
    )
    cas = "Checklist Test Journal,,2023,Test class,1,Test edition,{},Test index,\n"
    add("cas", cas.format("ESCI"))
    conflicted = current(open_list(d))
    assert not conflicted["scie"] and not any(conflicted["eligible"].values())
    assert "scie_conflict" in {x["code"] for x in conflicted["issues"]}
    add("cas", cas.format("SCIE"))
    d.send("/references", {"ids": [], "scheme": "jcr", "ranks": ["Q1"]})
    filtered = current(open_list(d))
    assert filtered["eligible"] == {"jcr": True, "cas": True, "saved": False}
    assert "saved_rank" in {x["code"] for x in filtered["issues"]}
    d.send("/references", {"ids": [r["id"]], "scheme": "jcr", "ranks": ["Q2"]})
    v = open_list(d)
    item = current(v)
    assert item["selected"] and all(item["eligible"].values())
    for check in (
        v,
        files(
            d,
            v,
            forbidden=(
                r["id"],
                "TEST-USER-URL",
                "TEST-USER-LOCATION",
                "TEST-UNPUBLISHED-NOTE",
                "TEST-PRIVATE-TABLE",
                "TEST-UNUSED-ENTRY",
                "TEST-QUERY-ONLY",
            ),
        )[0],
    ):
        groups = current(check)["rankings"]
        assert sorted((g["year"], g["rank"]) for g in groups["jcr"]) == [(2025, "Q2"), (2025, "Q3")]
        assert [(g["year"], g["rank"]) for g in groups["cas"]] == [(2023, "1")]
    d.send("/unreview", identity)
    d.send(FILE, file_args(d, v), 409)
    after = current(open_list(d))
    assert (
        not after["selected"] and not after["method_verified"] and not any(after["eligible"].values())
    )


def test_checklist_covers_more_than_the_saved_selection_cap_and_protects_csv(desk):
    d = desk
    paper = json.loads(d.state["csl_example"])[0]
    items = [
        {
            **paper,
            "title": f"离线合成题名 {k}",
            "id": f"synthetic-{k}",
            "issued": {"date-parts": [[2025, 6]]},
        }
        for k in range(311)
    ]
    items[0]["title"] = "=1+2"
    items[-1]["title"] = "＠合成末条"
    project = d.send("/literature/import", approved(d, text=json.dumps(items, ensure_ascii=False)))
    v = open_list(d)
    assert (
        v["summary"]["total"] == len(project["literature"]) == len(d.project["literature"]) + len(items)
    )
    assert len({r["id"] for r in v["rows"]}) == v["summary"]["total"]
    result, table = files(d, v)
    imported = [r for r in result["rows"] if "import" in r["sources"]]
    assert len(imported) == 311 and not any(r["in_window"] for r in imported)
    assert all(r["date"] == "2025-06" and r["date_precision"] == "month" for r in imported)
    assert {r["title"] for r in imported} == {r["title"] for r in items}
    titles = {r[table[0].index("题名")] for r in table[1:]}
    assert {"'=1+2", "'＠合成末条"} <= titles
    assert all(not any(r["eligible"].values()) for r in imported)


def test_lithium_recheck_cannot_borrow_a_method_example(desk):
    from tests.core.test_lithium import REQUEST, choose

    base, project = choose(desk.client)
    res = desk.client.post(base + SHOW, json=REQUEST)
    assert res.status_code == 200
    view = res.json()
    assert view["plan"]["id"] == REQUEST["plan_id"]
    assert view["rows"] and len(view["rows"]) == len(project["literature"])
    assert not any(r["eligible"]["saved"] for r in view["rows"])
    assert all("plan_gate" in {issue["code"] for issue in r["issues"]} for r in view["rows"])
    assert all(not any(r["eligible"].values()) for r in view["rows"])


def test_selection_must_match_a_unique_current_reference(desk, tmp_path):
    path = tmp_path / desk.project["id"] / "project.json"
    p = json.loads(path.read_bytes())
    p["literature"].append(p["literature"][0])
    path.write_text(json.dumps(p), encoding="utf-8")
    desk.send(SHOW, desk.plan, 409)
    p["literature"].pop()
    p["selected_literature_ids"] = ["absent"]
    path.write_text(json.dumps(p), encoding="utf-8")
    desk.send(SHOW, desk.plan, 409)
