"""Real local project views, independent calendar boundaries and an offline source."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from threading import Event

import pytest

from molweave import literature, reference_day, report
from molweave.literature import online
from molweave.storage import Store, encode, public_project
from tests.core import reference_day_oracle, test_instances
from tests.core.reference_day_oracle import snapshot
from tests.core.test_discovery import Desk
from tests.core.test_library import FORM, Books
from tests.core.test_report_check import SNAPSHOT, inspect, original, pack, unpack
from tests.core.test_search_returns import article
from tests.release import native

LEAP = date(2028, 2, 29)
NEXT = date(2028, 3, 1)
HEADER = reference_day.HEADER
DAY = "/api/reference-day"


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_publication_window_is_inclusive_and_does_not_supply_missing_dates(service, monkeypatch):
    d = Desk(service)
    candidate = next(r for r in d.project["literature"] if not r["method_verified"])
    dates = [
        "2026-02-27",
        "2026-02-28",
        "2026-03-01",
        "2028-02-29",
        "2028-03-01",
        "2026",
        "2028-02",
        "",
    ]
    records = [{**candidate, "id": str(i), "date": value} for i, value in enumerate(dates)]
    records[-1].pop("year")
    before = deepcopy(records)
    leap = literature.apply_rankings(records, {}, as_of=LEAP)
    assert records == before
    assert {r["date"] for r in leap if r["in_window"]} == set(dates[1:4])
    assert not any(r["verified"] for r in leap)
    statuses = {r["date"]: r["date_status"] for r in leap}
    assert all("2026-02-28 至 2028-02-29，含两端" in text for text in statuses.values())
    assert "晚于" in statuses["2028-03-01"] and "早于" in statuses["2026-02-27"]
    assert "日期未知" in statuses[""]
    assert all("日期不完整" in statuses[d] for d in dates[5:])
    assert {
        r["date"] for r in literature.apply_rankings(records, {}, as_of=NEXT) if r["in_window"]
    } == set(dates[2:5])
    assert not literature.filter_references(leap, strict=True, as_of=LEAP)
    assert "" not in {r["date"] for r in literature.filter_references(leap, date_to=str(LEAP))}
    with pytest.raises(ValueError):
        literature.apply_rankings([{**candidate, "date": "2026-02-29"}], {}, as_of=LEAP)
    checked = next(r for r in d.project["literature"] if r["verified"])
    rows = [{**checked, "date": day} for day in dates[:5]]
    calls = []
    monkeypatch.setattr(reference_day, "local_day", lambda: calls.append(1) or LEAP)
    assert {r["date"] for r in literature.filter_references(rows, strict=True)} == set(dates[1:4])
    assert calls == [1]


def test_saved_selection_expires_without_rewriting_any_project_files(service, tmp_path, monkeypatch):
    d = Desk(service)
    c = d.client
    chosen = next(r for r in d.project["literature"] if r["eligible"]["jcr"])
    issued = date.fromisoformat(chosen["date"])
    day = issued.replace(year=issued.year + 2)
    monkeypatch.setattr(reference_day, "local_day", lambda: day)
    payload = {"ids": [chosen["id"]]}
    match = {HEADER: str(day)}
    r = c.post(d.base + "/references", json=payload, headers=match)
    assert r.status_code == 200
    saved = r.json()
    assert saved == json.loads(d.read())
    assert saved["reference_window"] == {"as_of": str(day), "window_start": str(issued)}
    selected = next(r for r in saved["literature"] if r["id"] == chosen["id"])
    assert selected["in_window"] and selected["verified"]
    csl = d.read("/references.csl.json")
    archive = d.send("/export", {})
    raw = d.read(archive["url"].removeprefix(d.base))
    full = unpack(raw)
    window = json.loads(full[SNAPSHOT])["reference_window"]
    assert window == saved["reference_window"]
    for path in ("report.md", "report.html"):
        quote = report.md if path == "report.md" else report.html
        assert quote(str(issued)).encode() in full[path]
        assert quote(f"文献核对日 {day}").encode() in full[path]
    folder = tmp_path / saved["id"]
    initial = files(folder)
    assert "reference_window" not in json.loads(initial[Path("project.json")])
    day += timedelta(days=1)
    probe = c.get(DAY)
    assert probe.status_code == 200 and probe.headers["cache-control"] == "no-store"
    current = json.loads(d.read())
    assert current["reference_window"] == probe.json() == reference_day.window(day)
    assert current["updated_at"] == saved["updated_at"] and current["events"] == saved["events"]
    assert current["selected_literature_ids"] == payload["ids"]
    expired = next(r for r in current["literature"] if r["id"] == chosen["id"])
    assert not expired["in_window"] and not expired["verified"]
    for key in ("rankings", "scie", "method_verified", "metadata_verified", "source_records"):
        assert selected[key] == expired[key]
    for path, body in (("/references", {"ids": []}), ("/export", {})):
        blocked = c.post(d.base + path, json=body, headers=match)
        assert blocked.status_code == 409 and "核对日" in blocked.json()["error"]
        d.send(path, payload if path == "/references" else {}, 422)
    assert c.get(d.base + "/references.csl.json", headers=match).status_code == 409
    assert c.get(DAY, headers=[(HEADER, str(day))] * 2).status_code == 409
    assert c.post(d.base + "/references", json=payload, headers={HEADER: "invalid"}).status_code == 409
    assert (
        c.post(
            d.base + "/references", json=payload, headers={"X-MolWeave-Token": "wrong", **match}
        ).status_code
        == 403
    )
    assert c.get(DAY, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert c.get(archive["url"]).content == raw
    assert inspect(c, raw)["counts"]["references"] == 1
    assert files(folder) == initial
    day -= timedelta(days=1)
    assert json.loads(d.read()) == saved
    assert d.read("/references.csl.json") == csl
    assert files(folder) == initial


def test_report_rejects_day_or_printed_window_changed_with_new_checksums(service):
    d = Desk(service)
    raw = original(d.client, d.base)
    data = unpack(raw)
    project = json.loads(data[SNAPSHOT])
    day = project["reference_window"]["as_of"]
    for change in (None, {"as_of": day, "window_start": day}, reference_day.window(LEAP)):
        modified = {**project, "reference_window": change}
        if change is None:
            modified.pop("reference_window")
        inspect(d.client, pack({**data, SNAPSHOT: encode(modified)}), 422)
    for name in ("report.md", "report.html"):
        quote = report.md if name == "report.md" else report.html
        altered = data[name].replace(quote(f"文献核对日 {day}").encode(), b"other")
        assert altered != data[name]
        inspect(d.client, pack({**data, name: altered}), 422)
    assert inspect(d.client, raw)["counts"]["references"] == 0


def test_search_preview_across_midnight_keeps_exact_dates_and_concurrent_request_is_isolated(
    service, monkeypatch, tmp_path
):
    d = Desk(service)
    day = LEAP
    monkeypatch.setattr(reference_day, "local_day", lambda: day)
    started, finish = Event(), Event()
    calls = []

    def retrieve(params):
        calls.append(params)
        started.set()
        assert finish.wait(8)
        item = article()
        item["published"] = {"date-parts": [[2026, 2, 28]]}
        return [item]

    monkeypatch.setattr(online, "_request", retrieve)
    query = d.query(terms=["counterpoise"], sources=["crossref"])
    assert query["date_from"] == "2026-02-28" and query["date_to"] == str(LEAP)
    assert not calls
    with ThreadPoolExecutor(max_workers=1) as pool:
        record = pool.submit(d.send, "/literature", query)
        try:
            assert started.wait(8)
            day = NEXT
            assert d.client.get(DAY).json() == reference_day.window(NEXT)
        finally:
            finish.set()
        saved = record.result()
    assert len(calls) == 1
    assert saved["reference_window"] == reference_day.window(LEAP)
    assert all("至 2028-02-29，含两端" in r["date_status"] for r in saved["literature"])
    assert any(r["date"] == "2026-02-28" and r["in_window"] for r in saved["literature"])
    after = json.loads(d.read())
    assert after["reference_window"] == reference_day.window(NEXT)
    assert not any(r["in_window"] for r in after["literature"] if r["date"] == "2026-02-28")
    assert after["search_history"] == saved["search_history"]
    assert after["search_history"][0]["date_to"] == str(LEAP)
    d.send("/literature", query, 409)
    day = LEAP
    exact = d.query(terms=["oxide"], sources=["crossref"], date_from="1000-01-01")
    day = NEXT
    frozen = d.send("/literature", exact)
    assert len(calls) == 2
    entry = frozen["search_history"][-1]
    assert (entry["date_from"], entry["date_to"]) == ("1000-01-01", str(LEAP))
    assert frozen["reference_window"] == reference_day.window(NEXT)
    assert "不限起始年份" in str(report.history_item(entry))
    assert "未记全" in str(report.history_item({k: v for k, v in entry.items() if k != "date_to"}))
    assert "未记全" in str(report.history_item({k: v for k, v in entry.items() if k != "date_from"}))
    for invalid in ("2027-02-29", "2028-03-02", "2027"):
        assert "范围待核" in str(report.history_item({**entry, "date_from": invalid}))
    previous = files(tmp_path / saved["id"])
    dynamic = d.query(terms=["oxide"], sources=["crossref"])
    dynamic.pop("date_from")
    dynamic.pop("date_to")
    day = NEXT + timedelta(days=1)
    d.send("/literature", dynamic, 409)
    assert len(calls) == 2 and files(tmp_path / saved["id"]) == previous


def test_real_http_process_timezones_and_old_snapshot(service, tmp_path, monkeypatch):
    d = Desk(service)
    folder = tmp_path / d.project["id"]
    manifest = folder / "project.json"
    legacy = json.loads(manifest.read_bytes())
    legacy["version"] = "0.109.0"
    assert "reference_window" not in legacy
    manifest.write_bytes(encode(legacy))
    before = files(folder)
    original_config = test_instances.config
    days = []
    for n, zone in enumerate(("UTC+12", "UTC-14", "UTC+12")):

        def config(home, tz=zone):
            settings = original_config(home)
            settings["env"]["TZ"] = tz
            return settings

        monkeypatch.setattr(test_instances, "config", config)
        expected = (
            subprocess.check_output(
                [sys.executable, "-IB", "-c", "import datetime;print(datetime.date.today())"],
                env=config(tmp_path)["env"],
            )
            .decode()
            .strip()
        )
        with test_instances.server(tmp_path, tmp_path / f"day-{n}.log") as (_, port):
            window = test_instances.request(port, DAY)
            view = test_instances.request(port, d.base)
        after = (
            subprocess.check_output(
                [sys.executable, "-IB", "-c", "import datetime;print(datetime.date.today())"],
                env=config(tmp_path)["env"],
            )
            .decode()
            .strip()
        )
        assert window["as_of"] in (expected, after)
        assert view["reference_window"]["as_of"] in (expected, after)
        day = date.fromisoformat(view["reference_window"]["as_of"])
        assert view == snapshot(tmp_path, legacy["id"], day)["project"]
        assert files(folder) == before
        days.append(day)
    if os.name == "posix":
        assert days[0] < days[1] and days[2] < days[1]


def test_batch_fixture_requires_exact_full_live_response(service, tmp_path, monkeypatch):
    d = Desk(service)
    original_project = Store(tmp_path).load(d.project["id"])
    before = public_project(original_project, as_of=LEAP)
    after = public_project(original_project, as_of=NEXT)
    assert after != before
    enter = tmp_path / "exercise"
    enter.mkdir()
    monkeypatch.setattr(native, "runtime", lambda _: sys.executable)
    monkeypatch.setattr(native, "environment", lambda _: {**os.environ, "MOLWEAVE_HOME": str(tmp_path)})
    execute = subprocess.check_output

    def launch(*args, **kwargs):
        # Exercise the same isolated interpreter command on source layout.
        assert kwargs["cwd"] == enter / "MolWeave"
        return execute(*args, **{**kwargs, "cwd": Path(__file__).resolve().parents[2]})

    monkeypatch.setattr(native.subprocess, "check_output", launch)

    def check(view):
        return native.comparison_view(enter, view, (NEXT, NEXT), LEAP)

    assert check(after) == before
    for path, value in (
        (("reference_window", "as_of"), str(LEAP)),
        (("reference_window", "window_start"), "2026-02-28"),
        (("literature", 0, "evidence"), "altered"),
        (("systems", 0, "multiplicity"), 3),
        (("results",), [{"energy_eh": -1.0}]),
        (("events",), []),
    ):
        forged = deepcopy(after)
        target = forged
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        with pytest.raises(AssertionError):
            check(forged)
    assert native.comparison_view(enter, before, (LEAP, LEAP), LEAP) is before


def test_correction_and_both_selections_return_fresh_views_without_redating_legacy_rows(
    service, tmp_path, monkeypatch
):
    desk = Books(service)
    imported = desk.post(
        "/literature/import",
        {
            "source": "cnki",
            "format": "ris",
            "text": "TY  - JOUR\nTI  - 离线合成题录\nAU  - 测试甲\nJO  - 本机测试刊\nPY  - 2014\nER  - \n",
        },
    )
    original = next(r for r in imported["literature"] if "cnki" in r["sources"])
    payload = {**FORM, "reference_id": original["id"]}
    manifest = tmp_path / desk.id / "project.json"
    stored = json.loads(manifest.read_bytes())
    stored["version"] = "0.92.0"
    manifest.write_bytes(encode(stored))
    initial = desk.project()
    today = date.fromisoformat(initial["reference_window"]["as_of"]) + timedelta(days=1)
    monkeypatch.setattr(reference_day, "local_day", lambda: today)
    live = desk.project()
    assert live["literature"] != initial["literature"]
    assert live["reference_window"] == reference_day.window(today)

    def verify(result):
        assert result == desk.project()
        assert result["literature"] == live["literature"]
        assert result["reference_window"] == live["reference_window"]
        saved = json.loads(manifest.read_bytes())
        assert "reference_window" not in saved
        for key in ("literature", "rankings", "search_history", "review_originals", "version"):
            assert saved[key] == stored[key]

    preview = desk.post("/curation/preview", payload)
    verify(live)
    saved = desk.post(
        "/curation/save", {**payload, "preview_id": preview["preview_id"], "confirmed": True}
    )
    verify(saved)
    assert saved["curated"][0]["curation"]["reference_id"] == original["id"]
    ordinary = saved["curated"][0]["id"]
    checked = desk.post("/bibliography", {"ids": [ordinary], "updated_at": saved["updated_at"]})
    verify(checked)
    assert checked["selected_bibliography_ids"] == [ordinary]
    strict = next(r["id"] for r in checked["literature"] if r["eligible"]["jcr"])
    verify(desk.post("/references", {"ids": [strict]}))
    verify(desk.post("/curation/remove", {"reference_id": ordinary, "confirmed": True}))


def test_restart_checkpoint_compares_every_response_and_original_across_days(
    service, tmp_path, monkeypatch
):
    d = Desk(service)
    observed = LEAP

    class Clock(date):
        @classmethod
        def today(cls):
            return observed

    monkeypatch.setattr(reference_day_oracle, "date", Clock)
    monkeypatch.setattr(reference_day, "local_day", Clock.today)

    def read():
        return json.loads(d.read())

    before, verify = reference_day_oracle.checkpoint(tmp_path, read)
    for observed in (LEAP, NEXT):
        verify(read)
        fake = read()
        fake["literature"][-1]["article_evidence"] = "altered"
        with pytest.raises(AssertionError):
            verify(lambda data=fake: data)
    with pytest.raises(AssertionError):
        verify(lambda: before)
    extra = tmp_path / before["id"] / "unexpected.txt"
    extra.write_bytes(b"change unrelated to the day")
    with pytest.raises(AssertionError):
        verify(read)
