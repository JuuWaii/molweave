"""Native, offline CSL-JSON interoperability and isolation checks for 0.11+."""

import json


def exercise(client):
    request = client.request
    demo = next(x for x in client.state["examples"] if x["name"] == "水二聚体")
    payload = {k: demo[k] for k in ("name", "direction", "solvent", "systems")}
    # The public article descriptions themselves can legitimately mention water dimers.
    payload["name"] = "QA-PRIVATE-CHECKLIST-NAME"
    path = "/api/projects/" + request("/api/projects", payload)["id"]
    plan = {"plan_id": "binding-wb97xd"}
    before = request(path + "/select", plan)
    for kind in ("references", "bibliography"):
        request(path + "/" + kind + ".csl.json", expected=404)
    text = client.state["csl_example"]
    body = dict(plan, format="csl-json", text=text, source="import")
    url = path + "/literature/import"
    request(url + "/preview", dict(body, text='[{"id":1,"id":2}]'), expected=422)
    request(url, body, expected=403)
    view = request(url + "/preview", body)
    assert view["accepted"] == view["total"] == view["added"] == 2
    command = dict(body, consent=True, preview_id=view["preview_id"])
    request(url, dict(command, text=text + " "), expected=409)
    request(url, command, expected=409)
    assert request(path) == before
    command["preview_id"] = request(url + "/preview", body)["preview_id"]
    project = request(url, command)
    request(url, command, expected=409)
    rows = [r for r in project["literature"] if r.get("import_format") == "csl-json"]
    assert len(rows) == 2 and not project["selected_bibliography_ids"]
    assert all(not r["doi"] and not r["verified"] for r in rows)
    request(path + "/references", {"ids": [rows[0]["id"]]}, expected=422)
    eligible = next((r for r in before["literature"] if r["eligible"]["jcr"]), None)
    if eligible:
        request(path + "/references", {"ids": [eligible["id"]]})
    project = request(path + "/bibliography", dict(plan, ids=[r["id"] for r in rows]))
    snapshot = request(path + "/export", {})
    names = {"bibliography", "candidates"}
    if eligible:
        names.add("references")
    assert {f["kind"] for f in snapshot["csl_files"]} == names
    saved = {}
    for f in snapshot["csl_files"]:
        name = f["kind"] + ".csl.json"
        assert f["path"] == f["kind"] + "/" + name and f["url"] == snapshot["url"] + "/" + name
        data = request(path + "/" + name, filename=name)
        assert request(f["url"], filename=name) == data
        items = json.loads(data)
        assert items and len({item["id"] for item in items}) == len(items)
        if f["kind"] == "references":
            assert len(items) == 1 and items[0]["DOI"] == eligible["doi"]
        elif f["kind"] == "bibliography":
            expected = {r["title"]: r for r in json.loads(text)}
            assert len(items) == 2
            for r in items:
                assert "DOI" not in r and "URL" not in r
                for k, v in expected[r["title"]].items():
                    if k != "id":
                        assert r[k] == v
            copy = request(url + "/preview", dict(body, text=data.decode()))
            assert copy["added"] == 0 and copy["accepted"] == 2
        else:
            assert all("待核实" in item["note"] for item in items)
        saved[f["path"]] = data
    return project, snapshot, saved


def journal_text(client):
    """Exercise the bundled, entirely local journal demo and preserve its snapshot."""
    request = client.request
    demo = next(x for x in client.state["examples"] if x["name"] == "水二聚体")
    payload = {k: demo[k] for k in ("name", "direction", "solvent", "systems")}
    path = "/api/projects/" + request("/api/projects", payload)["id"]
    plan = {"plan_id": "binding-wb97xd"}
    before = request(path + "/select", plan)
    url = path + "/literature/import"
    body = dict(plan, source="auto", format="auto", text=client.state["journal_example"])
    request(url, body, expected=403)
    view = request(url + "/preview", body)
    assert view["format"] == "gb-journal"
    assert [view[k] for k in ("total", "accepted", "skipped", "added", "exportable")] == [4, 3, 1, 3, 2]
    assert [x["number"] for x in view["items"]] == ["2", "5", "8", "9"]
    assert request(path) == before
    command = dict(body, consent=True, preview_id=view["preview_id"])
    project = request(url, command)
    request(url, command, expected=409)
    rows = [r for r in project["literature"] if r.get("import_format") == "gb-journal"]
    assert len(rows) == 3 and not project["selected_bibliography_ids"]
    assert not any(r["verified"] or r["method_verified"] or any(r["eligible"].values()) for r in rows)
    request(path + "/bibliography", dict(plan, ids=[r["id"] for r in rows]), expected=409)
    ids = [r["id"] for r in rows if not r["metadata_incomplete"]]
    assert len(ids) == 2
    project = request(path + "/bibliography", dict(plan, ids=ids))
    snapshot = request(path + "/export", {})
    saved = {f["path"]: request(f["url"]) for f in snapshot["csl_files"]}
    items = json.loads(saved["bibliography/bibliography.csl.json"])
    assert len(items) == 2 and all("DOI" not in item for item in items)
    assert {item["title"] for item in items} == {r["title"] for r in rows if r["id"] in ids}
    print("Local journal text preview, consent, incomplete byline and saved selection OK")
    return project, snapshot, saved


def restored(client, state, archive_for):
    project, snapshot, saved = state
    path = "/api/projects/" + project["id"]
    assert client.request(path) == project
    with archive_for(client, project) as archive:
        counts = json.loads(archive.read("manifest.json"))["csl_counts"]
        for f in snapshot["csl_files"]:
            data = saved[f["path"]]
            assert archive.read(f["path"]) == client.request(f["url"]) == data
            assert len(json.loads(data)) == counts[f["kind"]]
            for report in ("report.html", "report.md"):
                assert f["path"].encode() in archive.read(report)
        for ext in ("ris", "enw"):
            name = "bibliography." + ext
            assert archive.read("bibliography/" + name) == client.request(path + "/" + name)
    print("Local CSL import, selection, snapshots, replay and restart OK", counts)


def checklist(client, state, expired=None):
    """0.18+. Compare both downloads to the actual saved selection on the same CSL fixture."""
    import csv
    import io

    project, _, saved = state
    path = "/api/projects/" + project["id"]
    route = path + "/references/checklist"
    ask = {"plan_id": project["selected_plan_id"]}
    request = client.request
    if expired:
        request(route + "/download", expired, expected=409)
    request(route, dict(ask, ids=[]), expected=422)
    view = request(route, ask)
    where = view["saved_filter"]
    assert where == project["reference_filter"]
    saved_ids = set(project["selected_literature_ids"])
    summary = view["summary"]
    assert summary["total"] == len(project["literature"]) == len(view["rows"])
    assert {r["id"] for r in view["rows"] if r["selected"]} == saved_ids
    assert summary["selected"] == summary["selected_valid"] == len(saved_ids)
    assert not summary["selected_invalid"]
    for scheme in ("jcr", "cas"):
        assert summary[scheme] == sum(r["eligible"][scheme] for r in project["literature"])
    assert summary["both"] == sum(all(r["eligible"].values()) for r in project["literature"])
    assert summary["saved"] == summary["jcr"]
    ordinary = [r for r in view["rows"] if "import" in r["sources"]]
    assert len(ordinary) == 2 and {r["date_precision"] for r in ordinary} == {"year", "month"}
    for r in ordinary:
        assert not r["selected"] and not any(r["eligible"].values())
        assert {"missing_doi", "date_incomplete", "method_unverified"} <= {
            issue["code"] for issue in r["issues"]
        }
    q = dict(ask, snapshot_id=view["snapshot_id"], format="json")
    data = request(route + "/download", q, filename="MolWeave-checklist.json")
    raw = request(route + "/download", dict(q, format="csv"), filename="MolWeave-checklist.csv")
    assert raw.startswith(b"\xef\xbb\xbf")
    table = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert len(table) == len(data["rows"]) == summary["total"]
    assert data["summary"] == summary and data["saved_filter"] == where
    assert data["software"]["version"] == client.state["version"] and data["as_of"] == view["as_of"]
    assert all("id" not in r for r in data["rows"])
    csl = json.loads(saved.get("references/references.csl.json", b"[]"))
    expected = {r["DOI"] for r in csl}
    assert expected == {r["doi"] for r in data["rows"] if r["selected"]}
    assert expected == {r["DOI"] for r in table if r["严格已勾选"] == "是"}
    for hidden in (project["id"], project["name"], q["snapshot_id"], client.state["token"]):
        assert hidden not in json.dumps(data, ensure_ascii=False) and hidden.encode() not in raw
    assert request(path) == project
    print("Read-only evidence checklist, JCR/CAS, dated choices and both downloads OK")
    return q


def trace_preview(client, state, expired=None):
    """0.21+. Offline previews only. Never submit a valid confirmed request to any source."""
    project, _, _ = state
    request = client.request
    path = "/api/projects/" + project["id"]
    route = path + "/literature/trace"
    query = {"plan_id": project["selected_plan_id"], "doi": "10.5555/local-only"}
    if expired:
        request(route, dict(query, consent=True, preview_id=expired), expected=409)
    view = request(route + "/preview", dict(query, doi="https://doi.org/10.5555/LOCAL-ONLY"))
    assert view["kind"] == "trace" and view["source"] == "crossref" and view["doi"] == query["doi"]
    assert view["query"]["url"] == "https://api.crossref.org/works/10.5555/local-only"
    assert not view["query"]["params"] and project["name"] not in json.dumps(view)
    request(route + "/preview", dict(query, source="openalex"), expected=422)
    request(route, dict(query, preview_id=view["preview_id"], consent=False), expected=403)
    assert request(path) == project
    print("Offline outbound reference preview, no implicit fetch or project update OK")
    return view["preview_id"]


def citing_preview(client, state, expired=None):
    """0.30+. Exercise both offline stages. Even a stale ticket has no usable credential."""
    project, _, _ = state
    request = client.request
    path = "/api/projects/" + project["id"]
    route = path + "/literature/citing"
    plan = {"plan_id": project["selected_plan_id"]}
    query = dict(
        plan,
        doi="10.5555/synthetic-only",
        date_from="2024-01-01",
        date_to="2025-12-31",
        work_type="article",
        limit=5,
        page=1,
        use_openalex_key=True,
    )
    if expired:
        request(route, dict(query, consent=True, preview_id=expired), expected=409)
    demo = request(route + "/example", plan)
    assert demo["demo"] is True and demo["kind"] == "citing-works"
    assert demo["counts"]["verified"] and not demo["selected_dois"]
    assert all(not item["doi"].startswith("10.") for item in demo["items"])
    request(route + "/restore", dict(plan, text=json.dumps(demo)), expected=422)
    view = request(route + "/preview", query)
    assert view["kind"] == "citing" and view["use_openalex_key"] is True
    assert project["name"] not in json.dumps(view)
    first, second = view["queries"]
    assert first["url"].split("?")[0] == "https://api.openalex.org/works/doi:" + query["doi"]
    assert second["url"].startswith("https://api.openalex.org/works?")
    assert (
        "cites:" in second["params"]["filter"] and second["params"]["sort"] == "publication_date:desc"
    )
    request(route, dict(query, consent=False, preview_id=view["preview_id"]), expected=403)
    request(route, dict(query, consent=True, preview_id=view["preview_id"]), expected=409)
    assert request(path) == project
    print("Offline incoming citations, demo isolation and no implicit project update OK")
    return request(route + "/preview", query)["preview_id"]


def stored_preview(client, prior=None):
    """Exercise the installed, read-only origin comparison with local synthetic metadata."""
    request = client.request
    plan = {"plan_id": "binding-wb97xd"}
    if prior is None:
        demo = next(x for x in client.state["examples"] if x["name"] == "水二聚体")
        payload = {k: demo[k] for k in ("name", "direction", "solvent", "systems")}
        path = "/api/projects/" + request("/api/projects", payload)["id"]
        request(path + "/select", plan)
        sample = json.loads(client.state["csl_example"])[0]
        sample["DOI"] = "10.5555/synthetic-local-test"
        body = dict(plan, format="csl-json", source="import", text=json.dumps([sample]))
        ticket = request(path + "/literature/import/preview", body)
        project = request(
            path + "/literature/import", dict(body, consent=True, preview_id=ticket["preview_id"])
        )
    else:
        project, previous = prior
        path = "/api/projects/" + project["id"]
    ref = next(r for r in project["literature"] if r["doi"] == "10.5555/synthetic-local-test")
    key = dict(plan, reference_id=ref["id"])
    local = request(path + "/curation/stored", key)
    (option,) = local["options"]
    assert option["fields"]["doi"] == ref["doi"] and not option["usable"] and option["warnings"]
    assert not ref["verified"] and not project["selected_bibliography_ids"]
    args = dict(key, source_index=option["index"], fields=option["fields"], basis="离线自测")
    request(path + "/curation/preview", dict(args, snapshot_id=local["snapshot_id"]), expected=422)
    if prior:
        assert local["snapshot_id"] != previous
        request(path + "/curation/preview", dict(args, snapshot_id=previous), expected=409)
    assert request(path) == project
    print("Stored metadata view, imported-only restriction and project isolation OK")
    return project, local["snapshot_id"]


def reading_screen(client, project, old=None):
    """Check local matching and source isolation on a portable app, without a model."""
    root = "/api/projects/" + project["id"]
    route = root + "/reading"
    args = {"plan_id": project["selected_plan_id"]}
    ref = next(r for r in project["literature"] if r["doi"] == "10.5555/synthetic-local-test")
    pair = dict(args, reference_ids=["ref-" + "a" * 20, "ref-" + "b" * 20])
    if old:
        client.request(route + "/preview", dict(pair, snapshot_id=old), expected=409)
    defaults = client.request(route, args)
    assert defaults["terms"] == defaults["suggestions"] and defaults["terms"]
    term = ref["title"]
    assert len(term) <= 64
    view = client.request(route, dict(args, terms=[term]))
    assert view["snapshot_id"] != defaults["snapshot_id"] and view["terms"] == [term]
    row = next(row for row in view["rows"] if row["reference_id"] == ref["id"])
    assert row["status"] == "matched" and row["hits"] == [term]
    assert not row["ai_eligible"] and row["ai_reason"]
    client.request(route + "/preview", dict(pair, snapshot_id=view["snapshot_id"]), expected=422)
    assert client.request(root) == project
    print("Title screening, import privacy, stale snapshot and unchanged selection OK")
    return view["snapshot_id"]


def import_subset(client):
    """Use a real portable service to preview, change and merge an offline selection."""
    request = client.request
    demo = next(x for x in client.state["examples"] if x["name"] == "水二聚体")
    payload = {k: demo[k] for k in ("name", "direction", "solvent", "systems")}
    path = "/api/projects/" + request("/api/projects", payload)["id"]
    plan = {"plan_id": "binding-wb97xd"}
    before = request(path + "/select", plan)
    url = path + "/literature/import"
    text = (
        "TY  - JOUR\nTI  - UNSELECTED-TEST\nAU  - Test\nJO  - Synthetic\nPY  - 1999\nER  -\n"
        "TY  - JOUR\nTI  - 虚构题录\nAU  - 宁 魏\nJO  - 教学测试\nPY  - 1998\n"
        "DA  - 1998/08/12/\nC7  - 010301\nLA  - zh\nER  -\n"
        "TY  - JOUR\nTI  - SKIPPED-TEST\nPY  - 1997\nER  -\n"
    )
    body = dict(plan, review_items=True, text=text)
    all_items = request(url + "/preview", body)
    assert all_items["selected_indices"] == [1, 2] and all_items["skipped"] == 1
    selection = dict(body, selected_indices=[2])
    view = request(url + "/preview", selection)
    assert view["added"] == view["accepted"] == 1 and view["items"][1]["authors"] == ["宁 魏"]
    assert request(path) == before
    request(
        url,
        dict(body, selected_indices=[1, 2], consent=True, preview_id=all_items["preview_id"]),
        expected=409,
    )
    command = dict(selection, consent=True, preview_id=view["preview_id"])
    project = request(url, command)
    request(url, command, expected=409)
    (ref,) = [r for r in project["literature"] if r.get("import_format") == "ris"]
    assert not ref["verified"] and not project["selected_bibliography_ids"]
    return request(path + "/bibliography", dict(plan, ids=[ref["id"]]))


def restored_subset(client, project, archive_for):
    path = "/api/projects/" + project["id"]
    assert client.request(path) == project
    with archive_for(client, project) as archive:
        (record,) = json.loads(archive.read("metadata/searches.json"))
        assert record["review_items"] and record["returned"] == 1 and record["merged"] == 0
        for name in archive.namelist():
            data = archive.read(name)
            assert b"UNSELECTED-TEST" not in data and b"SKIPPED-TEST" not in data
        for ext in ("ris", "enw", "csl.json"):
            name = "bibliography." + ext
            data = archive.read("bibliography/" + name)
            assert data == client.request(path + "/" + name)
            body = {
                "plan_id": project["selected_plan_id"],
                "review_items": True,
                "text": data.decode("utf-8-sig"),
            }
            view = client.request(path + "/literature/import/preview", body)
            (row,) = view["items"]
            assert row["authors"] == ["宁 魏"] and row["article_number"] == "010301"
            assert row["date"] == "1998-08-12" and row["language"] == "zh"
            assert view["added"] == 0 and view["merged"] == 1 and row["existing"]
    print("Local import selection, restart, private exclusions and three library readbacks OK")


def merged_library(client, citations, journal, expired=None):
    """Check two saved ordinary selections, portable bytes, privacy and restart."""
    import hashlib
    import io
    import zipfile

    projects = [citations[0], journal[0]]
    request = client.request
    route = "/api/projects/" + projects[0]["id"] + "/merged-library"
    q = {
        "projects": [
            {"id": p["id"], "plan_id": p["selected_plan_id"], "updated_at": p["updated_at"]}
            for p in projects
        ]
    }
    if expired:
        request(route + "/download", expired, expected=409)
    view = request(route + "/preview", q)
    assert view["counts"]["input"] == view["counts"]["groups"] == 4
    assert [r["count"] for r in view["projects"]] == [2, 2]
    rows = [g["variants"][0] for g in view["groups"]]
    # Omit the last record. Changing the order of clicks must not change the output order.
    selected = rows[:3]
    payload = dict(q, preview_id=view["preview_id"], variant_ids=[v["id"] for v in selected[::-1]])
    raw = request(route + "/download", payload, filename="MolWeave-merged-library.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
        checks = files.pop("SHA256SUMS").decode().splitlines()
        assert checks == [
            f"{hashlib.sha256(files[name]).hexdigest()}  {name}" for name in sorted(files)
        ]
        merged = b"".join(files.values())
        for text in [
            projects[0]["name"],
            *(p["id"] for p in projects),
            rows[-1]["record"]["title"],
            payload["preview_id"],
        ]:
            assert text.encode() not in merged
        manifest = json.loads(files["manifest.json"])
        assert manifest["kind"] == "merged-library" and manifest["count"] == 3
        assert [item["origins"] for item in manifest["items"]] == [v["origins"] for v in selected]
        items = json.loads(files["bibliography.csl.json"])
        assert [item["id"] for item in items] == [row["csl_id"] for row in manifest["items"]]
        titles = [v["record"]["title"] for v in selected]
        assert [item["title"] for item in items] == titles
        for ext, tag in [("ris", "TI  - "), ("enw", "%T ")]:
            lines = files["bibliography." + ext].decode().splitlines()
            assert [line[len(tag) :] for line in lines if line.startswith(tag)] == titles
        assert all(title.encode() in files["review.html"] for title in titles)
    for project in projects:
        assert request("/api/projects/" + project["id"]) == project
    print(
        "Merged library ZIP verified, two ordinary selections unchanged, old receipt rejected"
        if expired
        else "Merged library ZIP verified, two ordinary selections unchanged"
    )
    return payload


def evidence_matrix(client, citations, journal, expired=None):
    """Use the installed reader with both test libraries, including after restart."""
    import hashlib
    import io
    import zipfile

    projects = [citations[0], journal[0]]
    route = "/api/projects/" + projects[0]["id"] + "/references/compare"
    q = {
        "projects": [
            {"id": p["id"], "plan_id": p["selected_plan_id"], "updated_at": p["updated_at"]}
            for p in projects
        ]
    }
    if expired:
        client.request(route + "/download", expired, expected=409)
    view = client.request(route, q)
    counts = view["counts"]
    assert counts["records"] == sum(len(p["literature"]) for p in projects)
    assert counts["no_doi"] >= 5 and all(len(g["records"]) == 1 for g in view["groups"] if not g["doi"])
    payload = dict(q, preview_id=view["preview_id"], confirmed=True)
    data = client.request(route + "/download", payload, filename="MolWeave-evidence-compare.zip")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        files = {name: z.read(name) for name in z.namelist()}
        checks = files.pop("SHA256SUMS").decode().splitlines()
        assert checks == [f"{hashlib.sha256(files[k]).hexdigest()}  {k}" for k in sorted(files)]
        report = json.loads(files["evidence.json"])
        assert report["groups"] == view["groups"] and report["counts"] == counts
        assert files["evidence.csv"].startswith(b"\xef\xbb\xbf") and files["index.html"]
        assert json.loads(files["manifest.json"])["kind"] == "evidence-compare"
        contents = b"".join(files.values())
        assert not any(p["id"].encode() in contents for p in projects)
        assert payload["preview_id"].encode() not in contents
    for p in projects:
        assert client.request("/api/projects/" + p["id"]) == p
    return payload


def wos_subset(client):
    """Synthetic local text only. Exercise record IDs across a skipped book."""
    request = client.request
    demo = next(x for x in client.state["examples"] if x["name"] == "水二聚体")
    payload = {k: demo[k] for k in ("name", "direction", "solvent", "systems")}
    path = "/api/projects/" + request("/api/projects", payload)["id"]
    plan = {"plan_id": "binding-wb97xd"}
    before = request(path + "/select", plan)
    url = path + "/literature/import"
    text = (
        "FN Clarivate Web of Science\nVR 1.0\n"
        "PT J\nTI UNCHECKED-WOS\nAU Example, A\nSO Synthetic\nDT Review\nPY 1996\nER\n"
        "PT B\nTI BOOK-WOS\nER\n"
        "PT J\nAU 赵, 甲\n   Müller, A\nAF 赵, 甲\n   Müller, Anna\n"
        "TI 虚构教学用\n   材料题录\nSO 虚构教学刊\nDT Article\nPY 1997\nLA Chinese\n"
        "AR 010301\nSN 1234-5679\nEI 2049-3630\nCR OMIT-WOS, 1999\nEM OMIT-WOS\nER\nEF\n"
    )
    body = dict(plan, text=text, review_items=True)
    request(url, dict(plan, text=text), expected=403)
    full = request(url + "/preview", body)
    assert full["selected_indices"] == [1, 3] and full["skipped"] == 1 and full["format"] == "wos"
    subset = dict(body, format="wos", selected_indices=[3])
    view = request(url + "/preview", subset)
    assert view["added"] == view["accepted"] == 1 and view["source"] == "import"
    assert request(path) == before
    cmd = dict(subset, preview_id=view["preview_id"], consent=True)
    project = request(url, cmd)
    request(url, cmd, expected=409)
    (ref,) = [r for r in project["literature"] if r.get("import_format") == "wos"]
    assert not ref["verified"] and not ref["scie"] and not project["selected_bibliography_ids"]
    assert ref["print_issn"] == "1234-5679" and ref["electronic_issn"] == "2049-3630"
    project = request(path + "/bibliography", dict(plan, ids=[ref["id"]]))
    pending = request(url + "/preview", subset)
    assert pending["selected_indices"] == [3] and pending["merged"] == 1
    return project, dict(subset, consent=True, preview_id=pending["preview_id"])


def restored_wos(client, state, archive_for):
    project, stale = state
    path = "/api/projects/" + project["id"]
    url = path + "/literature/import"
    client.request(url, stale, expected=409)
    assert client.request(path) == project
    with archive_for(client, project) as archive:
        (event,) = json.loads(archive.read("metadata/searches.json"))
        assert event["format"] == "wos" and event["returned"] == event["added"] == 1
        for name in archive.namelist():
            data = archive.read(name)
            assert all(mark not in data for mark in (b"OMIT-WOS", b"BOOK-WOS", b"UNCHECKED-WOS"))
        for ext in ("ris", "enw", "csl.json"):
            name = "bibliography." + ext
            data = archive.read("bibliography/" + name)
            assert data == client.request(path + "/" + name)
            assert b"1234-5679" in data and b"2049-3630" in data
            body = {
                "plan_id": project["selected_plan_id"],
                "review_items": True,
                "text": data.decode("utf-8-sig"),
            }
            view = client.request(url + "/preview", body)
            (row,) = view["items"]
            assert row["title"] == "虚构教学用材料题录" and row["authors"] == ["赵, 甲", "Müller, Anna"]
            assert row["date"] == "1997" and row["article_number"] == "010301"
            assert view["added"] == 0 and view["merged"] == 1
    print("Synthetic WoS selection, offline restart, privacy and three bibliography formats OK")
