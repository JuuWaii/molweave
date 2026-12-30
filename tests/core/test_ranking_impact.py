"""Loopback only. Institutional rows are deliberately synthetic, never journal claims."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

import pytest
from fastapi.testclient import TestClient

from molweave import ranking_impact, reference_day, storage
from molweave.consent import Previews
from molweave.server import create_app
from tests.core.test_workbench import archive, reset_plan, start, submit

HEADER = "journal,issn,year,category,rank,source"
EXTRA = ",index,index_source,jif"
PLAN = "binding-wb97xd"
BASE = "/rankings/"
TABLE = HEADER + "\n,1420-3049,2025,A,Q4,synthetic\n"
DAY = date(2026, 12, 21)


class Clock(date):
    day = DAY

    @classmethod
    def today(cls):
        return cls.day


@pytest.fixture(autouse=True)
def freeze(monkeypatch, literature_clock):
    monkeypatch.setattr(reference_day, "local_day", Clock.today)
    monkeypatch.setattr(Clock, "day", DAY)


def query(p, text=TABLE, scheme="jcr"):
    return {
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "scheme": scheme,
        "action": "replace" if text else "clear",
        "text": text,
    }


def inspect(c, url, p, text=TABLE, scheme="jcr"):
    q = query(p, text, scheme)
    view = submit(c, url + BASE + "preview", **q)
    assert view["expires_in"] == Previews.TTL and view["as_of"] == Clock.day.isoformat()
    assert view["saved_filter"] == p["reference_filter"]
    assert view["before"]["count"] == p["ranking_counts"][scheme]
    return view, dict(q, preview_id=view["preview_id"])


def approve(q, keep=False):
    return dict(q, trusted=True, keep_selected=keep)


def select(service):
    c, url, p = start(service, "xyz", PLAN)
    chosen = [r["id"] for r in reversed(p["literature"]) if r["eligible"]["jcr"]]
    assert len(chosen) == 3
    p = submit(c, url + "/references", ids=chosen)
    p = submit(c, url + "/bibliography", plan_id=PLAN, ids=chosen[:2])
    return c, url, p


def test_impact_matches_real_filters_selection_and_reports(service, tmp_path):
    c, url, p = select(service)
    manifest = tmp_path / p["id"] / "project.json"
    original = manifest.read_bytes()
    first = p["selected_literature_ids"][0]
    table = (
        HEADER
        + "\n"
        + ',14203049,2024,Old,Q1,synthetic\n,1420-3049,2025,"A, Test",Q3,synthetic\nMolecules,,2025,B,Q4,synthetic\nSynthetic Unused,,2025,Other,Q2,synthetic'
    )
    v, q = inspect(c, url, p, table)
    assert v["after"] == {
        "count": 4,
        "used": 2,
        "unused": 2,
        "years": [2025, 2024],
        "categories": 4,
        "journals": 3,
        "matched_references": sum(r["journal"] == "Molecules" for r in p["literature"]),
        "matched_journals": 1,
    }
    assert [row["number"] for row in v["unused"]] == [1, 4]
    assert "旧年" in v["unused"][0]["reason"] and "没有匹配" in v["unused"][1]["reason"]
    s = v["summary"]
    assert s["selected"] == 3 and s["retainable"] == 1 and s["selected_lost"] == 2
    assert s["bibliography"] == 2 and s["scie_changed"] == 0
    assert s["saved"] == s["jcr"] == {"before": 3, "after": 1, "gained": 0, "lost": 2}
    assert s["cas"] == {"before": 1, "after": 1, "gained": 0, "lost": 0}
    assert [r["id"] for r in v["rows"] if r["retainable"]] == [first]
    for row in v["rows"]:
        if row["journal"] == "Molecules":
            assert row["changed"]
            assert [r["rank"] for r in row["after"]["rankings"]["jcr"]] == ["Q3", "Q4"]
            assert not row["after"]["eligible"]["jcr"]
        else:
            assert not row["changed"]
    assert submit(c, url + BASE + "download", **q)["summary"] == s
    assert manifest.read_bytes() == original
    saved = submit(c, url + BASE + "apply", **approve(q, True))
    assert saved["selected_literature_ids"] == [first]
    assert saved == c.get(url).json()
    for k in ("selected_bibliography_ids", "reference_filter", "results", "files", "figures", "plans"):
        assert saved[k] == p[k]
    assert c.post(url + BASE + "apply", json=approve(q, True)).status_code == 409
    assert c.post(url + BASE + "download", json=q).status_code == 409
    files = archive(c, url)
    assert [r["id"] for r in json.loads(files["metadata/evidence.json"])] == [first]
    assert len(json.loads(files["bibliography/bibliography.csl.json"])) == 2
    v, q = inspect(c, url, saved, "")
    assert v["summary"]["saved"]["gained"] == 2
    assert v["after"]["count"] == 0
    assert any(
        any(k["origin"] == "public" for k in r["after"]["rankings"]["jcr"])
        for r in v["rows"]
        if r["journal"] == "Molecules"
    )
    p = submit(c, url + BASE + "apply", **approve(q, True))
    assert p["selected_literature_ids"] == [first]  # No automatic restoration of newly eligible items.
    _, q = inspect(c, url, p)
    cleared = submit(c, url + BASE + "apply", **approve(q))
    assert cleared["selected_literature_ids"] == []
    assert cleared["selected_bibliography_ids"] == p["selected_bibliography_ids"]


def test_saved_rank_is_not_best_rank_and_retention_preserves_order(service):
    c, url, p = select(service)
    ids = p["selected_literature_ids"][1:]
    p = submit(c, url + "/references", ids=ids, scheme="jcr", ranks=["Q2"])
    v, q = inspect(c, url, p, TABLE.replace("Q4", "Q1"))
    assert v["summary"]["jcr"]["lost"] == 0
    assert v["summary"]["saved"]["lost"] == len(ids)
    assert v["summary"]["retainable"] == 0
    assert all(
        "saved_rank" in {i["code"] for i in r["after"]["issues"]} for r in v["rows"] if r["selected"]
    )
    mixed = TABLE.replace("Q4", "Q1") + ",1420-3049,2025,B,Q2,synthetic\n"
    v, q = inspect(c, url, p, mixed)
    assert v["summary"]["retainable"] == len(ids)
    assert all(r["changed"] and not r["scie_changed"] for r in v["rows"] if r["selected"])
    updated = submit(c, url + BASE + "apply", **approve(q, True))
    assert updated["selected_literature_ids"] == ids
    amendment = mixed.replace("synthetic", "synthetic 2")
    v, q = inspect(c, url, updated, amendment)
    assert v["summary"]["saved"]["lost"] == 0
    assert all(r["changed"] and r["source_changed"] for r in v["rows"] if r["selected"])
    v, q = inspect(c, url, updated, "\n".join([HEADER, *reversed(mixed.splitlines()[1:])]))
    assert v["summary"]["changed"] == 0


def test_index_change_can_affect_both_without_replacing_other_table(service, tmp_path):
    c, url, p = select(service)
    selected = p["selected_literature_ids"][:1]
    p = submit(c, url + "/references", ids=selected, scheme="cas", ranks=["1"])
    p = submit(
        c,
        url + "/rankings",
        trusted=True,
        scheme="cas",
        text=HEADER + EXTRA + "\n,2041-1723,2025,模拟大类,1,synthetic,SCIE,local test,",
    )
    assert not p["selected_literature_ids"]
    p = submit(c, url + "/references", ids=selected, scheme="cas", ranks=["1"])
    original = json.loads((tmp_path / p["id"] / "project.json").read_bytes())["rankings"]["cas"]
    table = HEADER + EXTRA + "\n,2041-1723,2025,A,Q1,synthetic,ESCI,test index,"
    v, q = inspect(c, url, p, table)
    s = v["summary"]
    assert s["scie_changed"] > 1 and s["saved"]["lost"] == s["jcr"]["lost"] == s["cas"]["lost"] == 1
    row = next(r for r in v["rows"] if r["selected"])
    assert row["scie_changed"] and not row["after"]["scie"]
    assert row["before"]["rankings"]["cas"] == row["after"]["rankings"]["cas"]
    assert "scie_conflict" in {i["code"] for i in row["after"]["issues"]}
    new = submit(c, url + BASE + "apply", **approve(q, True))
    assert not new["selected_literature_ids"] and new["reference_filter"] == p["reference_filter"]
    assert json.loads((tmp_path / p["id"] / "project.json").read_bytes())["rankings"]["cas"] == original
    v, q = inspect(c, url, new, "", "cas")
    assert v["summary"]["scie_changed"] and not v["summary"]["saved"]["gained"]
    assert any("scie_other" in {i["code"] for i in r["after"]["issues"]} for r in v["rows"])


def test_private_labels_and_unauthorised_fields_do_not_travel(service, tmp_path):
    c, url, p = select(service)
    file = tmp_path / p["id"] / "project.json"
    data = json.loads(file.read_bytes())
    for r, k in zip(
        data["literature"],
        [
            "=FORMULA",
            "/Users/path-private",
            "authorization: secret",
            "token=synthetic-secret",
            "＋hidden",
        ],
        strict=False,
    ):
        r["title"] = k
    file.write_bytes(storage.encode(data))
    table = (
        HEADER
        + EXTRA
        + "\n,1420-3049,2025,=SIMULATED-LABEL,Q2,private-source,SCIE,local-index-note,042.13\nunmatched-name,,2025,private-subject,Q3,private-source,SCIE,local-index-note,"
    )
    v, q = inspect(c, url, p, table)
    assert "=SIMULATED-LABEL" in str(v) and "local-index-note" not in str(v)
    response = c.post(url + BASE + "download", json=q)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert (
        response.headers["content-disposition"] == 'attachment; filename="MolWeave-ranking-impact.json"'
    )
    body = response.text
    for forbidden in (
        "SIMULATED-LABEL",
        "private-subject",
        "private-source",
        "local-index-note",
        "042.13",
        "unmatched-name",
        "FORMULA",
        "path-private",
        "authorization:",
        "synthetic-secret",
        "hidden",
        p["id"],
        q["preview_id"],
        p["name"],
        p["selected_literature_ids"][0],
    ):
        assert forbidden not in body
    shared = response.json()
    assert shared["summary"] == v["summary"] and len(shared["rows"]) == v["summary"]["total"]
    assert "2026-12-29" in shared["public_snapshot"] and shared["software"]["license"]
    assert all("id" not in r for r in shared["rows"])
    assert response.content == c.post(url + BASE + "download", json=q).content
    assert "private-source" not in file.read_text()


def test_old_project_snapshot_refresh_without_rewriting_originals(service, tmp_path):
    c, url, p = select(service)
    manifest = tmp_path / p["id"] / "project.json"
    stored = json.loads(manifest.read_bytes())
    stored["version"] = "0.56.0"
    # Old serialized rankings and human-readable evidence. Same file layout.
    raw = storage.encode(stored).decode()
    for current, previous in [("9/141", "8/140"), ("17/141", "17/140"), ("21/141", "21/140")]:
        raw = raw.replace(current, previous)
    raw = raw.replace("昆明医科大学机构库 · 2026-12-29 复核 ", "")
    assert "8/140" in raw
    manifest.write_text(raw)
    ids = p["selected_literature_ids"]
    loaded = c.get(url).json()
    assert loaded["selected_literature_ids"] == ids and "9/141" in str(loaded["literature"])
    v, q = inspect(c, url, loaded, "")
    assert v["summary"]["changed"] == 0 and v["summary"]["retainable"] == len(ids)
    assert "9/141" in str(v) and "8/140" not in str(v)
    assert submit(c, url + BASE + "download", **q)["summary"] == v["summary"]
    assert manifest.read_text() == raw
    evidence = json.loads(archive(c, url)["metadata/evidence.json"])
    assert "9/141" in str(evidence) and "8/140" not in str(evidence)


def test_replacement_cannot_rescue_an_already_invalid_selection_or_missing_method(service, tmp_path):
    c, url, p = select(service)
    manifest = tmp_path / p["id"] / "project.json"
    raw = json.loads(manifest.read_bytes())
    raw["reference_filter"]["ranks"] = ["Q1"]
    manifest.write_bytes(storage.encode(raw))
    loaded = c.get(url).json()
    v, q = inspect(c, url, loaded, TABLE.replace("Q4", "Q1"))
    assert v["summary"]["saved"]["gained"] == 2 and v["summary"]["retainable"] == 1
    absent = [r["after"] for r in v["rows"] if not r["after"]["method_verified"]]
    assert absent and all(not r["eligible"]["saved"] for r in absent)
    assert any("method_unverified" in {i["code"] for i in r["issues"]} for r in absent)
    saved = submit(c, url + BASE + "apply", **approve(q, True))
    assert saved["selected_literature_ids"] == p["selected_literature_ids"][:1]


def test_expired_citations_and_empty_or_unmatched_inputs(service, tmp_path, monkeypatch):
    c, url, p = select(service)
    monkeypatch.setattr(Clock, "day", date(2030, 1, 1))
    v, q = inspect(c, url, p)
    assert v["summary"]["selected_lost"] == 3 and not v["summary"]["retainable"]
    assert all("date_expired" in {i["code"] for i in r["after"]["issues"]} for r in v["rows"])
    p = submit(c, url + BASE + "apply", **approve(q, True))
    assert not p["selected_literature_ids"]
    c, url, p = start(service, "xyz", PLAN)
    manifest = tmp_path / p["id"] / "project.json"
    empty = json.loads(manifest.read_bytes())
    empty["literature"] = []
    empty.pop("selected_bibliography_ids", None)
    manifest.write_bytes(storage.encode(empty))
    body = HEADER + "\n" + "\n".join(f"Unused {i},,2025,A,Q2,test" for i in range(105))
    v, q = inspect(c, url, p, body)
    assert len(v["unused"]) == 100 and v["after"]["unused"] == 105
    assert v["rows"] == [] and not any(
        v["summary"][k] for k in ("total", "changed", "selected", "bibliography")
    )
    assert "Unused" not in c.post(url + BASE + "download", json=q).text
    saved = submit(c, url + BASE + "apply", **approve(q))
    assert saved["ranking_counts"]["jcr"] == 105 and not saved["literature"]


def test_no_implicit_clear_or_apply_and_sanitised_errors(service, tmp_path):
    c, url, p = select(service)
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    q = query(p)
    peek = url + BASE + "preview"
    for fields in (
        {"scheme": "SJR"},
        {"action": "reset"},
        {"action": "clear"},
        {"text": " \n"},
        {"text": HEADER},
        {"text": TABLE + TABLE.split("\n")[1]},
        {"text": TABLE + "Molecules,,2025,A,Q2,private-message"},
        {"scheme": "cas", "text": HEADER + "\n,1420-3049,2026,A,2,private-message"},
        {"text": None},
        {"text": "private-message\u0000"},
        {"trusted": True},
        {"keep_selected": True},
        {"text": "private-message,extra"},
        {"new_ranks": ["Q1"]},
        {"updated_at": False},
    ):
        res = c.post(peek, json=q | fields)
        assert res.status_code == 422, (fields, res.text)
        assert "private-message" not in res.text
    raw_query = json.dumps(q).replace("{", '{"text":"private-message",', 1)
    assert (
        c.post(peek, content=raw_query, headers={"Content-Type": "application/json"}).status_code == 422
    )
    assert c.post(peek + "?query=private-message", json=q).status_code == 422
    assert c.post(peek, headers={"Authorization": "NOT-A-KEY"}, json=q).status_code == 422
    assert c.post(peek, headers={"X-MolWeave-Token": "WRONG-LOCAL-TEST"}, json=q).status_code == 403
    _v, q = inspect(c, url, p)
    apply = url + BASE + "apply"
    for fields in (
        {},
        {"keep_selected": False},
        {"trusted": True},
        {"trusted": "true", "keep_selected": False},
        {"trusted": True, "keep_selected": 1},
        {"trusted": True, "keep_selected": False, "ids": []},
    ):
        assert c.post(apply, json=q | fields).status_code == 422
    assert c.post(apply, json=approve(q) | {"trusted": False}).status_code == 403
    assert c.post(apply, json=approve(q)).status_code == 409
    assert path.read_bytes() == raw


def test_project_plan_text_filters_and_day_are_bound(service, tmp_path, monkeypatch):
    c, url, p = select(service)
    path = tmp_path / p["id"] / "project.json"
    before = path.read_bytes()
    peek = url + BASE + "preview"
    down = url + BASE + "download"
    save = url + BASE + "apply"
    _, q = inspect(c, url, p)
    for diff in ({"plan_id": "old"}, {"updated_at": "old"}):
        assert c.post(peek, json=query(p) | diff).status_code == 409
    for diff in (
        {"text": TABLE + "\n"},
        {"action": "clear", "text": ""},
        {"scheme": "cas", "text": TABLE.replace("Q4", "1")},
    ):
        assert c.post(down, json=q | diff).status_code == 409
    _, other, b = start(service, "xyz", PLAN)
    assert c.post(other + BASE + "download", json=q | query(b)).status_code == 409
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4071)
    ) as second:
        second.headers["X-MolWeave-Token"] = second.get("/api/bootstrap").json()["token"]
        assert second.post(save, json=approve(q)).status_code == 409
    _, new = inspect(c, url, p)
    assert c.post(save, json=approve(q)).status_code == 409
    assert c.post(save, json=approve(new) | {"text": TABLE.replace("Q4", "Q1")}).status_code == 409
    assert c.post(save, json=approve(new)).status_code == 409
    _, q = inspect(c, url, p)
    with monkeypatch.context() as mp:
        mp.setattr(Clock, "day", date(2026, 12, 22))
        assert c.post(down, json=q).status_code == 409
        assert c.post(save, json=approve(q)).status_code == 409
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", 0)
        v = submit(c, peek, **query(p))
        assert c.post(save, json=approve(dict(query(p), preview_id=v["preview_id"]))).status_code == 409
    assert path.read_bytes() == before
    for change in (
        {"reference_filter": {"scheme": "jcr", "ranks": ["Q2"]}},
        {"selected_literature_ids": []},
        {"selected_bibliography_ids": []},
        {"warnings": ["changed"]},
    ):
        _, q = inspect(c, url, p)
        edited = storage.encode(json.loads(before) | change)
        path.write_bytes(edited)
        assert c.post(down, json=q).status_code == 409
        assert c.post(save, json=approve(q, True)).status_code == 409
        assert path.read_bytes() == edited
        path.write_bytes(before)
    _, q = inspect(c, url, p)
    reset_plan(c, url, "hf-sto3g")
    assert c.post(save, json=approve(q)).status_code == 409


def test_atomic_save_failure_and_exclusive_approval(service, tmp_path, monkeypatch):
    c, url, p = select(service)
    path = tmp_path / p["id"] / "project.json"
    raw = path.read_bytes()
    endpoint = url + BASE + "apply"

    def fail(*args):
        raise OSError("test-private-failure")

    _, q = inspect(c, url, p)
    with monkeypatch.context() as mp:
        mp.setattr(storage.os, "replace", fail)
        res = c.post(endpoint, json=approve(q))
        assert res.status_code == 409 and "test-private" not in res.text
    assert not list(path.parent.glob("*.tmp")) and path.read_bytes() == raw
    assert c.post(endpoint, json=approve(q)).status_code == 409
    simulate = ranking_impact._simulate
    entered, resume = Event(), Event()

    def pause(*args):
        result = simulate(*args)
        entered.set()
        assert resume.wait(10)
        return result

    for external in (True, False):
        entered.clear()
        resume.clear()
        _, q = inspect(c, url, p)
        with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as mp:
            mp.setattr(ranking_impact, "_simulate", pause)
            future = pool.submit(c.post, endpoint, json=approve(q, True))
            assert entered.wait(10)
            try:
                assert c.post(endpoint, json=approve(q)).status_code == 409
                assert c.post(url + "/references", json={"ids": []}).status_code == 409
                if external:
                    path.write_bytes(raw + b"\n")
            finally:
                resume.set()
            response = future.result(timeout=10)
        if external:
            assert response.status_code == 409 and path.read_bytes() == raw + b"\n"
            path.write_bytes(raw)
        else:
            assert (
                response.status_code == 200
                and response.json()["selected_literature_ids"] == p["selected_literature_ids"][:1]
            )
            assert sum(e["action"] == "rankings" for e in response.json()["events"]) == 1
        assert c.post(endpoint, json=approve(q)).status_code == 409


def test_invalid_new_preview_retires_old_only_for_this_project(service):
    c, url, p = select(service)
    _, other, b = select(service)
    _, first = inspect(c, url, p)
    _, second = inspect(c, other, b)
    # Deliberately present another editor's valid ID against this project's current request.
    wrong = dict(first, preview_id=second["preview_id"])
    assert c.post(url + BASE + "apply", json=approve(wrong)).status_code == 409
    assert c.post(url + BASE + "preview", json=dict(query(p), text=HEADER)).status_code == 422
    assert c.post(url + BASE + "apply", json=approve(first)).status_code == 409
    report = submit(c, other + BASE + "download", **second)
    assert report["window_start"] == "2024-12-21"
    assert (
        submit(c, other + BASE + "apply", **approve(second, True))["selected_literature_ids"]
        == b["selected_literature_ids"][:1]
    )
