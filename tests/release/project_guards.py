"""v0.5 checks for non-destructive plan selection and local-only source previews."""

import base64
import hashlib
from urllib.parse import parse_qs, unquote, urlsplit


def check_examples(client):
    names = [ex["name"] for ex in client.state["examples"]]
    assert names[:13] == [
        "水二聚体",
        "乙醇",
        "丙酮",
        "丁烷",
        "丙酮的酮烯醇互变",
        "晶体硅",
        "水分子",
        "聚乙烯薄膜",
        "甲基自由基",
        "铁配合物",
        "二甘醇二甲醚与锂离子",
        "四水合锂离子",
        "线性二氧化碳",
    ]


def check_molfile(client, sdf):
    """Use the actual RDKit report SDF in this package. No external engines."""
    payload = {"kind": "sdf", "data_base64": base64.b64encode(sdf).decode("ascii")}
    view = client.request("/api/molfile/preview", payload)
    assert view["file_sha256"] == hashlib.sha256(sdf).hexdigest()
    assert view["record_count"] == view["valid_count"] == sdf.count(b"$$$$") >= 2
    row = view["records"][1]
    assert row["position"] == 2 and row["formula"] == "C4H10" and row["atom_count"] == 14
    selected = client.request(
        "/api/molfile/select",
        dict(
            payload,
            preview_id=view["preview_id"],
            file_sha256=view["file_sha256"],
            position=2,
            record_sha256=row["record_sha256"],
            xyz_sha256=row["xyz_sha256"],
        ),
    )
    xyz = selected["xyz"].encode("ascii")
    assert selected["receipt"]["record"] == row and row["xyz_sha256"] == hashlib.sha256(xyz).hexdigest()
    assert len(xyz.splitlines()) == 16 and b"Relative_kcal_mol" not in xyz
    print("MOL/SDF local reader, real second RDKit conformer and XYZ digest OK")


def check_sdf_group(client, sdf, *, frame=False):
    """Use the original ranks in reverse. Keep the historical RDKit project untouched."""
    post = client.request
    raw = {"kind": "sdf", "data_base64": base64.b64encode(sdf).decode("ascii")}
    v = post("/api/molfile/preview", raw)
    args = dict(raw, file_sha256=v["file_sha256"], positions=[2, 1])
    group = post("/api/molfile/group", dict(args, preview_id=v["preview_id"]))
    receipt = group["receipt"]
    assert [r["position"] for r in receipt["frames"]] == [2, 1]
    assert [r["record_sha256"] for r in receipt["frames"]] == [
        v["records"][i]["record_sha256"] for i in (1, 0)
    ]
    xyz = "".join(f["xyz"] for f in group["frames"]).encode()
    assert hashlib.sha256(xyz).hexdigest() == receipt["xyz_sha256"]
    entry = dict(
        args,
        group_id=group["group_id"],
        xyz_sha256=receipt["xyz_sha256"],
        confirmed=True,
        name="丁烷构型",
        direction="GFN2-xTB 气相固定几何单点能",
        charge=0,
        multiplicity=1,
    )
    p = post("/api/molfile/project", entry)
    post("/api/molfile/project", entry, expected=409)
    assert not p["selected_plan_id"] and not p["results"]
    url = "/api/projects/" + p["id"]
    plan = {"plan_id": "xtb-gfn2"}
    p = post(url + "/select", plan)
    stats = dict(
        plan,
        group_sha256=p["sdf_group"]["group_sha256"],
        system_id="s1",
        updated_at=p["updated_at"],
        confirmed=True,
        measurements=[{"atoms": [1, 2, 3, 4]}],
    )
    done = post(url + "/trajectory/sdf", stats)
    assert post(url) == done
    (row,) = done["results"]
    assert row["sdf_positions"] == [2, 1] and row["measurements"][0]["valid_count"] == 2
    preview = post(
        url + "/xtb/preview",
        dict(plan, source="trajectory", source_run_id=row["run_id"], indices=[2, 1]),
    )
    assert preview["sdf_positions"] == [1, 2] and preview["source_sha256"] == receipt["xyz_sha256"]
    assert post(url) == done
    if frame:
        for source, spec in (
            ("sdf", {"group_sha256": done["sdf_group"]["group_sha256"]}),
            ("trajectory", {"source_run_id": row["run_id"]}),
        ):
            source_args = dict(
                plan, source=source, system_id="s1", updated_at=done["updated_at"], frame=2, **spec
            )
            v = post(url + "/frame/preview", source_args)
            origin = v["origin"]
            assert origin["sdf"]["position"] == 1 and origin["sdf"]["group_frame"] == 2
            assert v["xyz"] == group["frames"][1]["xyz"]
            assert origin["sdf"]["record_sha256"] == receipt["frames"][1]["record_sha256"]
            child = post(
                url + "/frame/project",
                dict(
                    source_args,
                    name="丁烷原条一",
                    direction=entry["direction"],
                    charge=0,
                    multiplicity=1,
                    confirmed=True,
                    preview_id=v["preview_id"],
                    xyz_sha256=origin["xyz_sha256"],
                ),
            )
            assert child["frame_origin"]["sdf"] == origin["sdf"] and "sdf_group" not in child
            assert post("/api/projects/" + child["id"]) == child and post(url) == done
    print("SDF group from original RDKit report, independent project, trajectory and xTB preview OK")


def check_plan(client, original):
    """Check saved work, then try another plan in a fresh project without transferring evidence."""
    request = client.request
    path = "/api/projects/" + original["id"]
    current = original["selected_plan_id"]
    target = next(p["id"] for p in original["plans"] if p["ready"] and p["id"] != current)
    args = {"plan_id": target}
    assert request(path + "/select", {"plan_id": current}) == original
    view = request(path + "/select/preview", args)
    assert view["requires_confirmation"] and view["warnings"] and view["preview_id"]
    assert view["plan_id"] == target and view["current_plan_id"] == current
    assert view["counts"]["files"] == sum(f["scope"] != "structure" for f in original["files"])
    for field, key in (
        ("results", "results"),
        ("curated", "curated"),
        ("searches", "search_history"),
        ("selected_bibliography", "selected_bibliography_ids"),
        ("selected_literature", "selected_literature_ids"),
    ):
        assert view["counts"][field] == len(original.get(key, []))
    request(path + "/select", args, expected=409)
    request(path + "/select", dict(args, preview_id=view["preview_id"], confirmed=False), expected=403)
    assert request(path) == original
    draft = request(path + "/fork", args)
    assert draft["plan_id"] == target and draft["warnings"]
    project = draft["project"]
    assert set(project) == {"name", "direction", "solvent", "systems"}
    assert project["name"].startswith(original["name"])
    for key in ("direction", "solvent"):
        assert project[key] == original[key]
    for system, source in zip(project["systems"], original["systems"], strict=True):
        assert system == {k: v for k, v in source.items() if k != "id"}
    assert request(path) == original
    copy = request("/api/projects", project)
    assert copy["id"] != original["id"] and not copy["selected_plan_id"]
    assert not copy["results"] and not copy["literature"] and not copy["curated"]
    selected = request("/api/projects/" + copy["id"] + "/select", args)
    assert selected["selected_plan_id"] == target
    assert all(
        not selected.get(k)
        for k in (
            "results",
            "curated",
            "search_history",
            "selected_literature_ids",
            "selected_bibliography_ids",
        )
    )
    assert all(item["plan_id"] == target for item in selected["literature"])
    assert request(path) == original
    print(f"{current}: blocked unconfirmed overwrite, new project with input only OK")


def check_sources(client, original):
    request = client.request
    path = "/api/projects/" + original["id"]
    plan = original["selected_plan_id"]
    endpoint = path + "/literature"
    args = {"plan_id": plan, "terms": ["物理化学学报", "氢键"]}
    default = request(endpoint + "/preview", args)
    assert not {"doaj", "cn_doaj"}.intersection(default["sources"])
    sources = ["doaj", "cn_doaj"]
    preview = request(endpoint + "/preview", dict(args, sources=sources))
    assert preview["sources"] == sources
    for query, source in zip(preview["queries"], sources, strict=True):
        assert query["source"] == source and query["upstream"] == "doaj" and query["query"]
        url = urlsplit(query["url"])
        assert (
            url.scheme == "https"
            and url.netloc == "doaj.org"
            and url.path.startswith("/api/search/articles/")
        )
        if source == "cn_doaj":
            assert "1000-6818" in query["query"]
    fields = ("preview_id", "terms", "sources", "date_from", "date_to", "limit")
    payload = {k: preview[k] for k in fields}
    request(endpoint, dict(payload, plan_id=plan, online=True, consent=False), expected=403)
    assert request(path) == original
    print("DOAJ / domestic ISSN previews gated, original source history and selections intact")


def check_pages(client, original):
    """Check per-provider request URLs under the service's offline socket guard."""
    path = "/api/projects/" + original["id"]
    endpoint = path + "/literature"
    preview = endpoint + "/preview"
    sources = ["crossref", "openalex", "doaj", "cnjournals", "cn_crossref", "cn_doaj"]
    args = {
        "plan_id": original["selected_plan_id"],
        "terms": ["物理化学学报", "氢键"],
        "sources": sources,
        "limit": 7,
    }
    request = client.request
    first = request(preview, args)
    assert first["page"] == 1 and first["sources"] == sources
    for page in (0, 11):
        request(preview, dict(args, page=page), expected=422)
    request(preview, dict(args, sources=["crossref", "europe_pmc"], page=2), expected=422)
    view = request(preview, dict(args, page=10))
    assert view["page"] == 10 and view["limit"] == 7 and view["preview_id"] != first["preview_id"]
    assert view["sources"] == sources
    for source, query in zip(sources, view["queries"], strict=True):
        assert query["source"] == source
        check_page_url(query, page=10, limit=7)
    fields = ("preview_id", "terms", "sources", "date_from", "date_to", "limit", "page")
    payload = {k: view[k] for k in fields}
    request(endpoint, dict(payload, plan_id=args["plan_id"], online=True, consent=False), expected=403)
    assert request(path) == original
    print("Literature pages: default, explicit page, offsets, limits, Europe PMC and no consent OK")


def check_domestic_dates(client, original):
    """Keep local date policy bound to the preview, even on a shared upstream."""
    path = "/api/projects/" + original["id"]
    endpoint = path + "/literature"
    preview = endpoint + "/preview"
    args = {
        "plan_id": original["selected_plan_id"],
        "terms": ["氢键", "物理化学学报"],
        "date_from": "2024-02-29",
        "date_to": "2024-03-15",
        "sources": ["crossref", "cn_crossref", "cnjournals", "cn_doaj"],
        "page": 2,
    }
    request = client.request
    normal = request(preview, args)
    wide = dict(args, include_partial_dates=True)
    view = request(preview, wide)
    assert normal["include_partial_dates"] is False and view["include_partial_dates"] is True
    assert normal["queries"] == view["queries"] and len(view["queries"]) == len(args["sources"])
    request(preview, dict(wide, sources=["crossref"]), expected=422)
    request(preview, dict(wide, include_partial_dates=1), expected=422)
    request(preview, dict(wide, date_from="2023-02-29"), expected=422)
    payload = dict(wide, preview_id=view["preview_id"], online=True)
    request(endpoint, dict(payload, consent=False), expected=403)
    request(endpoint, dict(payload, consent=True, include_partial_dates=False), expected=409)
    request(endpoint, dict(payload, consent=True), expected=409)
    assert request(path) == original
    print("Domestic date previews, unchanged queries, strict booleans and replay guard OK")


def check_page_url(query, page, limit):
    url = urlsplit(query["url"])
    params = parse_qs(url.query)
    assert url.scheme == "https"
    key, page_key, expected = {
        "crossref": ("rows", "offset", (page - 1) * limit),
        "openalex": ("per_page", "page", page),
        "doaj": ("pageSize", "page", page),
    }[query["upstream"]]
    for name, value in ((key, limit), (page_key, expected)):
        assert params[name] == [str(value)] and query["params"][name] == value


def check_issn(client, original):
    """Preview a single journal under the offline socket guard. Never approve a search."""
    path = "/api/projects/" + original["id"]
    endpoint = path + "/literature"
    request = client.request
    name = {"plan_id": original["selected_plan_id"], "name": "Acta Physica Sinica"}
    local = request(path + "/journals/local", name)
    assert local["source"] == "local"
    assert any(
        row["display_name"] == "物理学报" and "1000-3290" in row["issns"] for row in local["rows"]
    )
    find = request(path + "/journals/preview", name)
    (outbound,) = find["queries"]
    assert not find["use_openalex_key"] and find["sources"] == ["openalex"]
    assert outbound["endpoint"] == "https://api.openalex.org/sources"
    assert set(outbound["params"]) == {"filter", "search", "per_page", "select"}
    assert outbound["params"]["search"] == name["name"]
    assert outbound["params"]["filter"] == "type:journal"
    request(
        path + "/journals/lookup",
        dict(name, preview_id=find["preview_id"], consent=False),
        expected=403,
    )
    crossref = path + "/journals/crossref/"
    by_name = request(crossref + "preview", name)
    (outbound,) = by_name["queries"]
    assert by_name["sources"] == ["crossref"] and "use_openalex_key" not in by_name
    assert outbound["endpoint"] == "https://api.crossref.org/journals"
    assert outbound["params"] == {"query": name["name"], "rows": 8}
    assert "1000-3290" in by_name["local_suggestion"]["issns"]
    request(
        crossref + "lookup", dict(name, preview_id=by_name["preview_id"], consent=False), expected=403
    )
    by_code = request(crossref + "preview", dict(name, name="10003290"))
    (outbound,) = by_code["queries"]
    assert outbound["url"] == outbound["endpoint"] == "https://api.crossref.org/journals/1000-3290"
    assert not outbound["params"]
    withdrawal = {"plan_id": name["plan_id"], "preview_id": by_code["preview_id"]}
    assert request(path + "/journals/cancel", withdrawal) == {"cancelled": True}
    request(path + "/journals/cancel", withdrawal, expected=409)
    sources = ["crossref", "doaj", "openalex"]
    args = {
        "plan_id": original["selected_plan_id"],
        "sources": sources,
        "terms": ["hydrogen bonding"],
        "page": 2,
        "limit": 5,
    }
    catalog = {number for journal in client.state["cnjournals"] for number in journal["issns"]}
    domestic = next(s for s in ("0253-3820", "1000-0593", "1000-0569") if s not in catalog)
    assert "2041-1723" not in catalog
    preview = endpoint + "/preview"
    for number in ("", "0000-0000", "2041-1724", "2041-1723,0253-3820"):
        request(preview, dict(args, journal_issn=number), expected=422)
    for mixed in ("cn_crossref", "cn_doaj", "cnjournals"):
        request(preview, dict(args, journal_issn=domestic, sources=["crossref", mixed]), expected=422)
    unfiltered = request(preview, args)
    assert not unfiltered.get("journal_issn")
    assert "primary_location.source." not in unfiltered["queries"][-1]["params"]["filter"]
    only = request(preview, dict(args, openalex_journals_only=True))
    alex = only["queries"][-1]
    assert alex["source"] == "openalex" and alex["openalex_journals_only"]
    assert alex["params"]["filter"].endswith(
        ",primary_location.source.type:journal,type:article|review"
    )
    assert all("openalex_journals_only" not in q for q in only["queries"][:-1])
    tickets = {unfiltered["preview_id"]}
    for number in (domestic, "2041-1723", "1000-324X"):
        entered = number.replace("-", "").lower()
        view = request(preview, dict(args, journal_issn=entered))
        assert view["journal_issn"] == number and view["terms"] == args["terms"]
        assert view["sources"] == sources and view["preview_id"] not in tickets
        tickets.add(view["preview_id"])
        for source, query in zip(sources, view["queries"], strict=True):
            assert source == query["source"] and query["journal_issn"] == number
            check_page_url(query, page=2, limit=5)
            check_journal_url(query, number)
        fields = (
            "terms",
            "sources",
            "date_from",
            "date_to",
            "limit",
            "page",
            "journal_issn",
            "preview_id",
        )
        payload = {k: view[k] for k in fields}
        request(
            endpoint, dict(payload, plan_id=args["plan_id"], online=True, consent=False), expected=403
        )
    assert request(path) == original
    print(
        f"Offline journal names, OpenAlex /sources, /works and exact ISSN {domestic}, 2041-1723 and X normalization: local filters and no-consent gates OK"
    )


def check_article_wait(client, original):
    request = client.request
    path = "/api/projects/" + original["id"]
    before = request(path)
    route = path + "/literature"
    args = {
        "plan_id": before["selected_plan_id"],
        "terms": ["water dimer"],
        "sources": ["crossref"],
        "page": 2,
    }
    short = request(route + "/preview", args)
    long = request(route + "/preview", dict(args, wait_seconds=30))
    assert short["wait_seconds"] == 10 and long["wait_seconds"] == 30
    assert short["queries"] == long["queries"] and len(long["queries"]) == 1
    assert "wait_seconds" not in str(long["queries"])
    request(route + "/preview", dict(args, wait_seconds=30, sources=["crossref", "doaj"]), expected=422)
    request(
        route,
        dict(args, wait_seconds=30, preview_id=long["preview_id"], online=True, consent=False),
        expected=403,
    )
    assert request(path) == before
    print("Single article source: same page, separate budget, no network or project change OK")


def check_favorites(client, original, previous=None):
    """Save one directory record in an isolated QA home, then reopen in a different project."""
    path = "/api/projects/" + original["id"]
    base = path + "/journals/"
    request = client.request
    plan = {"plan_id": original["selected_plan_id"]}
    shelf = base + "favorites/"
    book = request(shelf + "list", plan)
    code = "1000-3290"
    if previous is not None:
        assert book["items"] == previous["items"] and book["revision"] != previous["revision"]
        remove = dict(plan, issn=code, revision=book["revision"])
        request(shelf + "remove", dict(remove, revision=previous["revision"]), expected=409)
        assert not request(shelf + "remove", remove)["items"]
        assert request(path) == original
        print("Offline journal shortcut restored in a second project, stale write rejected, removed")
        return None

    assert not book["items"] and book["limit"] == 24
    args = dict(plan, name=code, with_favorites=True)
    view = request(base + "crossref/preview", dict(args, wait_seconds=30))
    assert view["wait_seconds"] == 30 and view["with_favorites"] is True
    assert view["queries"][0]["url"] == "https://api.crossref.org/journals/" + code
    request(
        base + "crossref/lookup",
        dict(args, wait_seconds=30, preview_id=view["preview_id"], consent=False),
        expected=403,
    )
    offer = request(base + "local", args)["favorites"]
    assert {"row_id": code, "issn": code, "reason": ""} in offer["options"]
    assert request(shelf + "list", plan) == book
    add = dict(plan, revision=book["revision"], result_id=offer["result_id"], row_id=code, issn=code)
    saved = request(shelf + "add", add)
    (row,) = saved["items"]
    assert row["issn"] == code and row["source"] == "local" and row["display_name"] == "物理学报"
    assert row["version"] == client.state["version"] and not row["editions"]
    request(shelf + "add", add, expected=409)
    assert request(path) == original
    return saved


def check_journal_url(query, number):
    url = urlsplit(query["url"])
    assert url.scheme == "https"
    if query["source"] == "openalex":
        assert url.netloc == "api.openalex.org" and url.path == "/works"
        filters = query["params"]["filter"]
        assert parse_qs(url.query)["filter"] == [filters]
        assert filters.endswith(
            ",primary_location.source.type:journal,type:article|review,primary_location.source.issn:"
            + number
        )
        assert filters.count("source.issn") == 1
    elif query["source"] == "crossref":
        assert url.netloc == "api.crossref.org"
        filters = query["params"]["filter"]
        assert parse_qs(url.query)["filter"] == [filters]
        assert [f for f in filters.split(",") if f.startswith("issn:")] == [f"issn:{number}"]
    else:
        assert query["source"] == "doaj" and url.netloc == "doaj.org"
        expression = query["params"]["expression"]
        assert expression.startswith(f'bibjson.journal.issns:"{number}" AND ')
        assert unquote(url.path) == "/api/search/articles/" + expression


def check_rank_preview(client):
    """Verify the installed impact preview against synthetic local rows, even after papers age."""
    request = client.request
    example = next(ex for ex in client.state["examples"] if ex["name"] == "水二聚体")
    p = request("/api/projects", {k: v for k, v in example.items() if k != "description"})
    url = "/api/projects/" + p["id"]
    plan_id = "binding-wb97xd"
    original = request(url + "/select", {"plan_id": plan_id})
    args = {
        "plan_id": plan_id,
        "updated_at": original["updated_at"],
        "scheme": "jcr",
        "action": "replace",
        "text": "journal,issn,year,category,rank,source\nSynthetic,,2023,A,Q3,private-label",
    }
    view = request(url + "/rankings/preview", args)
    assert view["after"]["unused"] == 1 and not view["summary"]["changed"]
    ticket = dict(args, preview_id=view["preview_id"])
    report = request(url + "/rankings/download", ticket, filename="MolWeave-ranking-impact.json")
    assert report["summary"] == view["summary"] and "private-label" not in str(report)
    assert "unused" not in report and "preview_id" not in report
    confirm = dict(ticket, trusted=True, keep_selected=False)
    request(url + "/rankings/apply", dict(confirm, text=args["text"] + "\n"), expected=409)
    assert request(url) == original
    view = request(url + "/rankings/preview", args)
    confirm["preview_id"] = view["preview_id"]
    saved = request(url + "/rankings/apply", confirm)
    assert saved["ranking_counts"] == {"jcr": 1, "cas": 0}
    request(url + "/rankings/apply", confirm, expected=409)
    assert request(url) == saved


def check_research_doc(client):
    """Check the installed archive, static numbering and fresh binding without Office."""
    import io
    import json
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    request = client.request
    example = next(ex for ex in client.state["examples"] if ex["name"] == "水二聚体")
    p = request("/api/projects", {k: v for k, v in example.items() if k != "description"})
    url = "/api/projects/" + p["id"]
    options = {"plan_id": "binding-wb97xd"}
    selected = request(url + "/select", options)
    args = dict(
        options,
        title="水二聚体 & 频移",
        include_results=True,
        include_references=True,
        include_bibliography=False,
    )
    view = request(url + "/research-doc/preview", args)
    assert view["counts"] == {"systems": 1, "results": 0, "references": 0, "bibliography": 0}
    payload = dict(args, preview_id=view["preview_id"])
    request(url + "/research-doc/download", dict(payload, include_results=False), expected=409)
    raw = request(url + "/research-doc/download", payload, filename="MolWeave-research-doc.zip")
    with ZipFile(io.BytesIO(raw)) as files:
        assert sorted(files.namelist()) == view["files"] and files.testzip() is None
        assert not json.loads(files.read("index.json"))["references"]
        assert "references.ris" not in view["files"] and "bibliography.enw" not in view["files"]
        for line in files.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            assert hashlib.sha256(files.read(name)).hexdigest() == digest
        with ZipFile(io.BytesIO(files.read("research-plan.docx"))) as doc:
            text = "".join(ET.fromstring(doc.read("word/document.xml")).itertext())
            assert args["title"] in text and "wB97XD" in text and "未见" in text
            assert p["id"] not in text
    assert request(url) == selected


def check_frontier(client):
    """No PySCF required on native runners. A preview is never an orbital result."""
    import io
    import json
    from zipfile import ZipFile

    example = next(e for e in client.state["examples"] if e["name"] == "水分子")
    request = client.request
    for plan, basis in (("hf-sto3g", "STO-3G"), ("pbe0-svp", "def2-SVP")):
        p = request("/api/projects", {k: v for k, v in example.items() if k != "description"})
        url = "/api/projects/" + p["id"]
        args = {"plan_id": plan}
        selected = request(url + "/select", args)
        v = request(url + "/frontier/preview", args)
        assert not v["available"] and v["electrons"] == 10 and v["basis"] == basis
        assert v["grid"]["size"] == 49 and v["pyscf_version"] == "2.15.0"
        args["preview_id"] = v["preview_id"]
        raw = request(url + "/frontier/inputs", args, filename="MolWeave-frontier-inputs.zip")
        with ZipFile(io.BytesIO(raw)) as z:
            job = z.read("job.json")
            assert hashlib.sha256(job).hexdigest() == v["input_sha256"]
            assert json.loads(job)["basis"] == basis
            assert hashlib.sha256(z.read("geometry.xyz")).hexdigest() == v["geometry_sha256"]
            assert not any(k.endswith(".cube") for k in z.namelist())
        request(url + "/frontier/run", {**args, "consent": True}, expected=409)
        assert request(url) == selected and not selected.get("frontier_runs")


def check_xrd(client):
    """Exercise the physical input, geometric archive and one-shot save without Gemmi."""
    import io
    import json
    from zipfile import ZipFile

    request = client.request
    ex = next(e for e in client.state["examples"] if e["name"] == "晶体硅")
    p = request("/api/projects", {k: v for k, v in ex.items() if k != "description"})
    url = "/api/projects/" + p["id"]
    base = url + "/xrd/"
    ctx = {"plan_id": None, "system_id": "s1", "updated_at": p["updated_at"]}
    q = {**ctx, "wavelength": 1.540598, "two_theta_min": 10, "two_theta_max": 90}
    v = request(base + "preview", q)
    assert not v["available"] and request(url) == p
    assert v["reflection_count"] == 484 and v["cancelled_count"] == 386 and v["peak_count"] == 21
    assert all(r["f0"] is None for r in v["reflections"])
    payload = {**q, "consent": True, "preview_id": v["preview_id"], "mode": "it92"}
    request(base + "save", payload, expected=409)
    assert request(url) == p
    payload.update(mode="geometry", preview_id=request(base + "preview", q)["preview_id"])
    saved = request(base + "save", payload)
    request(base + "save", payload, expected=409)
    ctx.update(updated_at=saved["project"]["updated_at"])
    rid = saved["view"]["run_id"]
    result = request(base + "result", {**ctx, "run_id": rid})
    assert result["reflections"] == v["reflections"]
    raw = request(
        base + "download",
        {**q, **ctx, "run_id": rid, "mode": "geometry", "preview_id": result["preview_id"]},
        filename="MolWeave-xrd.zip",
    )
    with ZipFile(io.BytesIO(raw)) as z:
        assert "factors.json" not in z.namelist()
        assert hashlib.sha256(z.read("input.json")).hexdigest() == v["input_sha256"]
        assert json.loads(z.read("pattern.json"))["peaks"] == v["peaks"]
        assert len(z.read("reflections.csv").splitlines()) == 485


def check_method_reader(client):
    """This service never needs the excerpt, even for a citation-bound note."""
    ex = next(e for e in client.state["examples"] if e["name"] == "水二聚体")
    request = client.request
    p = request("/api/projects", {k: v for k, v in ex.items() if k != "description"})
    url = "/api/projects/" + p["id"]
    selected = request(url + "/select", {"plan_id": "pbe0-svp"})
    route = url + "/method-reader/context"
    payload = {"plan_id": "pbe0-svp", "updated_at": selected["updated_at"], "reference_id": None}
    view = request(route, payload)
    assert view["method"] == "PBE0" and view["basis"] == "def2-SVP"
    assert {"kind": "step", "label": "反平衡校正"} in view["targets"]
    other = request(route, dict(payload, reference_id=selected["literature"][0]["id"]))
    assert view["binding"] != other["binding"]
    request(route, dict(payload, text="synthetic-canary"), expected=422)
    assert request(url) == selected


def check_esp(client):
    """No PySCF required on native runners. A preview is never an ESP result."""
    import io
    import json
    from zipfile import ZipFile

    example = next(e for e in client.state["examples"] if e["name"] == "水分子")
    request = client.request
    for plan, basis in (("hf-sto3g", "STO-3G"), ("pbe0-svp", "def2-SVP")):
        p = request("/api/projects", {k: v for k, v in example.items() if k != "description"})
        url = "/api/projects/" + p["id"]
        args = {"plan_id": plan}
        selected = request(url + "/select", args)
        v = request(url + "/esp/preview", args)
        assert not v["available"] and v["electrons"] == 10 and v["basis"] == basis
        assert v["grid"]["size"] == 49 and v["pyscf_version"] == "2.15.0"
        assert v["isovalue"] == 0.001 and v["grid"]["margin_bohr"] == 5.5 and v["task"] == "esp"
        args["preview_id"] = v["preview_id"]
        raw = request(url + "/esp/inputs", args, filename="MolWeave-esp-inputs.zip")
        with ZipFile(io.BytesIO(raw)) as z:
            job = z.read("job.json")
            assert hashlib.sha256(job).hexdigest() == v["input_sha256"]
            assert json.loads(job)["basis"] == basis and json.loads(job)["schema"] == "molweave.esp.v1"
            assert hashlib.sha256(z.read("geometry.xyz")).hexdigest() == v["geometry_sha256"]
            assert not any(k.endswith(".cube") for k in z.namelist())
        request(url + "/esp/run", {**args, "consent": True}, expected=409)
        assert request(url) == selected and not selected.get("esp_runs")


def check_lithium(client, archive_for, *, cp=False, basis=False):
    """Run unconditionally in isolated release checks. No PySCF installation required."""
    import hashlib
    import json

    example = next(p for p in client.state["examples"] if p["name"] == "二甘醇二甲醚与锂离子")
    request = client.request
    p = request("/api/projects", {k: v for k, v in example.items() if k != "description"})
    args = {"plan_id": "li-pbe0-svp"}
    assert [x["id"] for x in p["plans"]] == [
        "xtb-gfn2",
        "cluster-wb97xd",
        "ion-shell-md",
        *(["li-cp-pbe0-svp"] if cp else []),
        args["plan_id"],
    ]
    path = "/api/projects/" + p["id"]
    selected = request(path + "/select", args)
    assert not any(r["verified"] or r["method_verified"] for r in selected["literature"])
    view = request(path + "/pyscf/li/preview", args)
    assert view["ready"] is False and view["atom_count"] == 24 and view["electrons"] == 76
    assert view["grid_level"] == 3 and view["timeout"] == 300
    request(path + "/run", dict(args, engine="pyscf", consent=True), expected=409)
    launch = dict(args, preview_id=view["preview_id"])
    request(path + "/pyscf/li/run", dict(launch, consent=False), expected=403)
    request(path + "/pyscf/li/run", dict(launch, consent=True, grid_level=4), expected=422)
    request(path + "/pyscf/li/run", dict(launch, consent=True), expected=409)
    assert request(path) == selected and not selected["results"]
    with archive_for(client, selected) as archive:
        data = archive.read("inputs/li-pbe0-svp/s1-pyscf-job.json")
        assert view["input_sha256"] == hashlib.sha256(data).hexdigest()
        job = json.loads(data)
        assert job["reference"] == "RKS" and job["charge"] == job["multiplicity"] == 1
        assert job["source_sha256"] == hashlib.sha256(archive.read("source/s1.xyz")).hexdigest()
        assert "10.1063/1.478522" in archive.read("report.md").decode()
        assert json.loads(archive.read("metadata/evidence.json")) == []
    print("Gas-phase single-Li RKS input, no PySCF, single-use consent and archive OK")
    if not cp:
        return
    args = {"plan_id": "li-cp-pbe0-svp"}
    current = request(path + "/select", args)
    assert not any(r["verified"] or r["method_verified"] for r in current["literature"])
    view = request(path + "/pyscf/li-cp/preview", args)
    assert view["ready"] is False and view["scf_count"] == 5 and view["timeout"] == 600
    assert view["cp_fragments"] == [
        {"label": "Li⁺", "atoms": [24], "charge": 1, "multiplicity": 1, "electrons": 2},
        {
            "label": "其余全部",
            "atoms": list(range(1, 24)),
            "charge": 0,
            "multiplicity": 1,
            "electrons": 74,
        },
    ]
    launch = dict(args, preview_id=view["preview_id"], consent=True)
    request(path + "/run", dict(args, engine="pyscf", consent=True), expected=409)
    request(path + "/pyscf/li/run", launch, expected=409)
    request(path + "/pyscf/li-cp/run", launch, expected=422)
    request(path + "/pyscf/li-cp/run", dict(launch, confirm_fragments=False), expected=403)
    request(path + "/pyscf/li-cp/run", dict(launch, confirm_fragments=True), expected=409)
    assert request(path) == current and not current["results"]
    with archive_for(client, current) as z:
        raw = z.read("inputs/li-cp-pbe0-svp/s1-pyscf-job.json")
        assert hashlib.sha256(raw).hexdigest() == view["input_sha256"]
        task = json.loads(raw)
        assert task["cp_fragments"] == view["cp_fragments"] and task["timeout"] == 600
        assert "10.1080/00268977000101561" in z.read("report.md").decode()
        assert json.loads(z.read("metadata/evidence.json")) == []
    print("Li+ | neutral set five-step CP job, two explicit confirmations, no PySCF and archive OK")
    if basis:
        import io
        from zipfile import ZipFile

        url = path + "/li_basis/"
        study = request(url + "preview", args)
        assert not study["available"] and study["scf_count"] == 10
        assert study["cp_fragments"] == view["cp_fragments"]
        assert study["parent_input_sha256"] == view["input_sha256"] != study["input_sha256"]
        assert study["bases"] == ["def2-SVP", "def2-TZVP"]
        q = dict(args, preview_id=study["preview_id"])
        packet = request(url + "inputs", q, filename="MolWeave-li_basis-inputs.zip")
        with ZipFile(io.BytesIO(packet)) as z:
            assert hashlib.sha256(z.read("job.json")).hexdigest() == study["input_sha256"]
            assert hashlib.sha256(z.read("geometry.xyz")).hexdigest() == view["geometry_sha256"]
            assert "done.json" not in z.namelist()
        request(url + "run", dict(q, confirm_fragments=True, consent=True), expected=409)
        assert request(path) == current and not current.get("li_basis_runs")
        print("Li+ two-basis ten-SCF input verified offline, independent of existing CP")


def check_terms(client, original):
    """Use the packaged vocabulary, then verify an ordinary, unexecuted search request."""
    request = client.request
    terms = ["有机化学", "羰基 氧化加成"]
    endpoint = "/api/terms/suggest"
    catalog = request("/api/terms")
    assert any(e["en"] == "diglyme" and e["zh"] == "二甘醇二甲醚" for e in catalog["entries"])
    for extra in ({"online": True}, {"use_openalex_key": True}, {"project_id": original["id"]}):
        request(endpoint, {"terms": terms, **extra}, expected=422)
    request(endpoint, {"terms": terms}, origin="null", expected=403)
    hints = request(endpoint, {"terms": terms + ["CO", "Co", "氢键", "0253-2786"]})
    assert set(hints) == {"version", "rows", "warnings"} and hints["version"] == catalog["version"]
    rows = hints["rows"]
    assert [r["index"] for r in rows] == list(range(6))
    assert all(not rows[i]["suggestions"] and rows[i]["reason"] for i in (0, 2, 3, 5))
    assert {x["kind"] for x in rows[4]["suggestions"]} == {"equivalent", "related"}
    first = next(x["text"] for x in rows[1]["suggestions"] if x["kind"] == "equivalent")
    assert first == "carbonyl oxidative addition"

    path = "/api/projects/" + original["id"]
    search = path + "/literature"
    args = {
        "plan_id": original["selected_plan_id"],
        "terms": terms,
        "sources": ["cn_crossref"],
        "page": 2,
        "limit": 6,
        "date_from": "2025-01-01",
        "date_to": "2026-12-24",
        "include_partial_dates": True,
    }
    old = request(search + "/preview", args)
    edited = dict(args, terms=[terms[0], first])
    fresh = request(search + "/preview", edited)
    assert fresh["terms"] == edited["terms"]
    assert old["preview_id"] != fresh["preview_id"] and len(fresh["queries"]) == 1
    before = old["queries"][0]["params"]
    params = fresh["queries"][0]["params"]
    assert params == {**before, "query.title": first}
    assert "issn:0253-2786" in params["filter"] and int(params["offset"]) == 6
    payload = dict(edited, online=True, consent=True, preview_id=old["preview_id"])
    request(search, payload, expected=409)
    request(search, dict(payload, consent=False, preview_id=fresh["preview_id"]), expected=403)
    assert request(path) == original
    print("Local bilingual terms, original journal, no implicit search or inherited consent OK")


def check_questions(client):
    """Check an independent child and a read-only, offline brief in the installed package."""
    import io
    import json
    from zipfile import ZipFile

    request = client.request
    example = next(e for e in client.state["examples"] if e["name"] == "水二聚体")
    source = request("/api/projects", {k: v for k, v in example.items() if k != "description"})
    path = "/api/projects/" + source["id"]
    query = {"questions": ["氢键相互作用能", "振动光谱与红外频率"]}
    preview = request(path + "/questions/preview", query)
    assert [row["plans"][0]["id"] for row in preview["rows"]] == ["binding-wb97xd", "vibration-b3lyp"]
    query["preview_id"] = preview["preview_id"]
    binary = request(path + "/questions/download", query, filename="MolWeave-research-plan.zip")
    with ZipFile(io.BytesIO(binary)) as archive:
        assert archive.testzip() is None
        plan = json.loads(archive.read("plan.json"))
        assert plan["version"] == client.state["version"]
        assert [r["direction"] for r in plan["rows"]] == query["questions"]
        assert all(q in archive.read("index.html").decode() for q in query["questions"])
        for row, live in zip(plan["rows"], preview["rows"], strict=True):
            assert row["search_guides"] == live["search_guides"]
            assert [g["plan_id"] for g in row["search_guides"]] == [p["id"] for p in row["plans"]]
    guide = preview["rows"][1]["search_guides"][0]
    choice = {"guide_id": guide["guide_id"], "focus_id": "goal"}
    create = dict(
        query, question_id="q2", plan_id="vibration-b3lyp", confirmed=True, search_choice=choice
    )
    child = request(path + "/questions/create", create)
    draft = child.pop("search_draft")
    assert draft["terms"] == ["B3LYP", "infrared spectroscopy"]
    assert draft["guide_id"] == guide["guide_id"] and draft["project_id"] == child["id"]
    assert child["id"] != source["id"] and child["direction"] == query["questions"][1]
    assert (
        child["plans"] == preview["rows"][1]["plans"] and child["selected_plan_id"] == "vibration-b3lyp"
    )
    assert (
        child["systems"] == source["systems"] and not child["results"] and not child["search_history"]
    )
    assert any(f["scope"] == "plan" and f["kind"] == "gjf" for f in child["files"])
    request(path + "/questions/create", create, expected=409)
    child_path = "/api/projects/" + child["id"]
    current = {"updated_at": child["updated_at"], "plan_id": child["selected_plan_id"]}
    assert request(child_path + "/literature/guide", current)["guide"] == guide
    article = dict(current, terms=draft["terms"], sources=["cn_crossref", "crossref"])
    lookup = request(child_path + "/literature/preview", article)
    assert lookup["terms"] == draft["terms"] and len(lookup["queries"]) == 2
    # The proposal and the unconfirmed search have no page receipt.
    returns = child_path + "/literature/returns"
    request(returns, dict(current, return_ids=["0" * 32]), expected=409)
    request(returns, dict(current, return_ids=["0" * 32] * 2), expected=422)
    assert request(child_path) == child
    assert request(path) == source
    print(
        "Independent questions, plan-specific terms, editable preview, offline brief and replay protection OK"
    )
    return source, child


def check_geometry(client, original, wait_job, archive_for):
    """Render an explicit original result, never the input or an implicit latest task."""
    import hashlib
    import json

    request = client.request
    path = "/api/projects/" + original["id"]
    (result,) = [r for r in original["results"] if r["engine"] == "rdkit"]
    options = {
        "plan_id": "rdkit-conformers",
        "source": "rdkit",
        "source_run_id": result["run_id"],
        "rank": 2,
        "renderer": "local",
    }
    (multiframe,) = [f for f in original["files"] if f["path"].endswith("/s1-conformers.xyz")]
    frames = request(multiframe["url"]).splitlines(keepends=True)
    stride = int(frames[0]) + 2
    preview = request(path + "/geometry/preview", options)
    assert preview["ready"] and preview["geometry"]["rank"] == 2
    xyz = b"".join(frames[stride : 2 * stride])
    assert xyz == preview["xyz"].encode() and xyz != original["structures"][0]["xyz"].encode()
    assert request(path) == original
    confirm = {**options, "consent": True, "preview_id": preview["preview_id"]}
    request(path + "/geometry/run", dict(confirm, rank=1), expected=409)
    confirm["preview_id"] = request(path + "/geometry/preview", options)["preview_id"]
    job = request(path + "/geometry/run", confirm)
    saved = wait_job(client, original, "geometry", job)
    assert saved["results"] == original["results"]
    (record,) = saved["geometry_views"]
    assert record["run_id"] == job["geometry_id"] and record["geometry"] == preview["geometry"]
    assert record["geometry"]["xyz_sha256"] == hashlib.sha256(xyz).hexdigest()
    request(path + "/geometry/run", confirm, expected=409)
    with archive_for(client, saved) as z:
        prefix = f"results/{record['run_id']}/geometry/"
        assert z.read(prefix + "geometry.xyz") == xyz
        assert xyz.hex().encode() in z.read(prefix + "view.tcl")
        assert b"angstrom" in z.read(prefix + "measurements.csv")
        assert json.loads(z.read(prefix + "evidence.json"))["record"]["geometry"] == record["geometry"]
        for pic in ("geometry-a.png", "geometry-b.png"):
            assert z.read(prefix + pic).startswith(b"\x89PNG\r\n\x1a\n")
            assert (prefix + pic).encode() in z.read("report.html")
        assert json.loads(z.read("manifest.json"))["geometry_view_count"] == 1
    print("Saved RDKit #2 XYZ, VMD script, measurements, offline images and source evidence OK")
    return saved


def check_conformer_inputs(client, original):
    """Compare the exact stored butane coordinates to a 2,1 ordered input archive without a solver."""
    import hashlib
    import io
    import json
    from zipfile import ZipFile

    request = client.request
    root = "/api/projects/" + original["id"]
    path = root + "/conformer-pbe0/"
    (record,) = [r for r in original["results"] if r["engine"] == "rdkit"]
    (multi,) = [f for f in original["files"] if f["path"].endswith("/s1-conformers.xyz")]
    lines = request(multi["url"]).splitlines(keepends=True)
    stride = int(lines[0]) + 2
    options = {"plan_id": "rdkit-conformers", "source_run_id": record["run_id"], "ranks": [2, 1]}
    preview = request(path + "preview", options)
    assert not preview["available"] and preview["electrons"] == 34 and preview["timeout_seconds"] == 600
    query = dict(options, preview_id=preview["preview_id"])
    with ZipFile(io.BytesIO(request(path + "inputs", query))) as z:
        assert not z.testzip() and "result.json" not in z.namelist()
        for pos, rank in enumerate(query["ranks"], 1):
            prefix = f"frames/{pos:02}/"
            xyz = b"".join(lines[(rank - 1) * stride : rank * stride])
            assert z.read(prefix + "geometry.xyz") == xyz == preview["frames"][pos - 1]["xyz"].encode()
            msg = json.loads(z.read(prefix + "input.json"))
            assert msg["rank"] == rank and msg["position"] == pos
            assert msg["xyz_sha256"] == hashlib.sha256(xyz).hexdigest()
            assert msg["method"] == "PBE0" and msg["basis"] == "def2-SVP"
        assert sorted(z.read("SHA256SUMS").decode().splitlines()) == sorted(
            f"{hashlib.sha256(z.read(n)).hexdigest()}  {n}" for n in z.namelist() if n != "SHA256SUMS"
        )
    request(path + "run", dict(query, consent=False), expected=403)
    request(path + "inputs", query, expected=409)
    assert request(root) == original
    print("Butane RDKit ranks 2,1, exact PBE0 inputs and single-use consent without PySCF OK")


def check_gaussian_exchange(client, original):
    """Native no-engine archive check using the actual saved RDKit representatives."""
    import csv
    import hashlib
    import io
    import json
    from zipfile import ZipFile

    request = client.request
    root = "/api/projects/" + original["id"]
    path = root + "/conformer-g09/"
    (r,) = [item for item in original["results"] if item["engine"] == "rdkit"]
    (f,) = [f for f in original["files"] if f["path"].endswith("/s1-conformers.xyz")]
    lines = request(f["url"]).splitlines(keepends=True)
    n = int(lines[0]) + 2
    q = {"plan_id": "rdkit-conformers", "source_run_id": r["run_id"], "ranks": [2, 1]}
    v = request(path + "preview", q)
    route = "#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D"
    assert v["route"] == route and v["charge"] == 0 and v["multiplicity"] == 1
    with ZipFile(io.BytesIO(request(path + "inputs", dict(q, preview_id=v["preview_id"])))) as z:
        assert not z.testzip() and not {"result.json", "comparison.svg"} & set(z.namelist())
        assert json.loads(z.read("manifest.json"))["kind"] == "conformer-g09-inputs"
        rows = list(csv.DictReader(io.StringIO(z.read("index.csv").decode("utf-8-sig"))))
        frames = []
        for i, rank in enumerate(q["ranks"]):
            data = b"".join(lines[n * (rank - 1) : n * rank])
            frames.append(data)
            prefix = f"frames/{i + 1:02}/"
            assert z.read(prefix + "geometry.xyz") == data
            title = rows[i]["title"]
            assert int(rows[i]["rank"]) == rank and int(rows[i]["vmd_frame"]) == i
            assert v["batch_id"] in title and hashlib.sha256(data).hexdigest()[:20] in title
            assert (
                z.read(prefix + "single.gjf")
                == f"{route}\n\n{title}\n\n0 1\n".encode("ascii") + data.split(b"\n", 2)[2] + b"\n"
            )
        assert z.read("representatives.xyz") == b"".join(frames)
        assert b"representatives.xyz" in z.read("view.tcl") and b"<svg" in z.read("structures.svg")
        assert set(z.read("SHA256SUMS").decode().splitlines()) == {
            hashlib.sha256(z.read(name)).hexdigest() + "  " + name
            for name in z.namelist()
            if name != "SHA256SUMS"
        }
    request(path + "check", dict(q, preview_id=v["preview_id"], logs=["eA==", "eQ=="]), expected=422)
    assert request(root) == original
    print("Butane Gaussian 09 SP handoff, VMD XYZ order, invalid log rejection and read-only state OK")


def check_torsion_inputs(client, original, configured):
    """Check the native pack's butane graph, ordered series and one-use consent without running it."""
    import hashlib
    import io
    import json
    from zipfile import ZipFile

    request = client.request
    root = "/api/projects/" + original["id"]
    path = root + "/torsion/"
    (record,) = [r for r in original["results"] if r["engine"] == "rdkit"]
    (multi,) = [f for f in original["files"] if f["path"].endswith("/s1-conformers.xyz")]
    lines = request(multi["url"]).splitlines(keepends=True)
    stride = int(lines[0]) + 2
    q = {"plan_id": "rdkit-conformers", "source_run_id": record["run_id"], "rank": 1}
    options = request(path + "options", q)
    (axis,) = options["axes"]
    assert axis["atoms"] == [1, 2, 3, 4] and options["atom_count"] == 14
    assert sorted(axis["fixed_atoms"] + axis["rotating_atoms"]) == list(range(1, 15))
    q.update(atoms=axis["atoms"])
    v = request(path + "preview", q)
    assert v["available"] is configured and v["timeout_seconds"] == 300
    points = v["frames"]
    assert [f["target_deg"] for f in points] == list(range(-180, 180, 30))
    query = dict(q, preview_id=v["preview_id"])
    with ZipFile(io.BytesIO(request(path + "inputs", query))) as z:
        assert not z.testzip() and not {"scan.svg", "result.json"}.intersection(z.namelist())
        assert z.read("representative.xyz") == b"".join(lines[:stride])
        assert z.read("scan.xyz") == b"".join(f["xyz"].encode() for f in points)
        for i, f in enumerate(points, 1):
            stem = f"frames/{i:02}/"
            inp = json.loads(z.read(stem + "input.json"))
            xyz = z.read(stem + "geometry.xyz")
            assert inp["torsion_position"] == i and inp["source_run_id"] == record["run_id"]
            assert hashlib.sha256(xyz).hexdigest() == f["xyz_sha256"] == inp["xyz_sha256"]
            assert inp["method"] == "GFN2-xTB" and inp["atoms"] == axis["atoms"]
            assert abs((f["actual_deg"] - f["target_deg"] + 180) % 360 - 180) < 1e-6
    request(path + "run", dict(query, consent=False), expected=403)
    request(path + "inputs", query, expected=409)
    # An inputs preview and a representative ID cannot stand in for a computed batch.
    request(
        path + "point/preview",
        {
            "plan_id": q["plan_id"],
            "run_id": record["run_id"],
            "position": 3,
            "result_preview_id": v["preview_id"],
        },
        expected=409,
    )
    assert request(root) == original
    print("Butane RDKit representative to 12 rigid torsion points, inputs and revoked consent OK")


def check_g09_opt(client):
    """Two invented jobs, no commercial executable or third-party file."""
    import io
    import json
    from zipfile import ZipFile

    root = "/api/gaussian/optimization/"
    for name in ("converged", "exhausted"):
        view = client.request(root + "view", {"example": name})
        assert view["status"] == name and view["example"] and view["synthetic"]
        assert len(view["steps"]) == 3 and view["trailing_orientation_line"]
        assert view["steps"][-1]["criteria"][2]["flag"] == ("YES" if name == "converged" else "NO")
        q = {
            "example": name,
            "preview_id": view["preview_id"],
            "source_sha256": view["source_sha256"],
            "step_index": 2,
            "confirm_coordinates": True,
        }
        client.request(root + "download", dict(q, confirm_coordinates=False), expected=422)
        raw = client.request(root + "download", q, filename="MolWeave-G09-optimization.zip")
        with ZipFile(io.BytesIO(raw)) as z:
            assert z.testzip() is None
            assert json.loads(z.read("optimization.json"))["steps"] == view["steps"]
            assert z.read("selected.xyz").decode() == view["steps"][1]["xyz"]
            assert z.read("trajectory.xyz").decode() == "".join(s["xyz"] for s in view["steps"])
            checked = set()
            for row in z.read("SHA256SUMS").decode().splitlines():
                digest, file = row.split("  ")
                assert digest == hashlib.sha256(z.read(file)).hexdigest()
                checked.add(file)
            assert checked == set(z.namelist()) - {"SHA256SUMS"}
    return q


def check_g09_pair(client):
    """Only the built-in, invented example pair. Exercise the portable server."""
    import io
    import json
    from zipfile import ZipFile

    root = "/api/gaussian/pair/"
    for name in ("different", "rotated"):
        v = client.request(root + "view", {"example": name})
        assert v["synthetic"] and v["example"] == name and not v["can_prepare"]
        q = {
            "example": name,
            "preview_id": v["preview_id"],
            "opt_sha256": v["opt"]["source_sha256"],
            "freq_sha256": v["freq"]["source_sha256"],
            "confirm_coordinates": True,
        }
        if name == "different":
            assert v["status"] == "mismatch" and not v["can_download"] and v["vibrations"] is None
            client.request(root + "download", q, expected=422)
            continue
        assert v["status"] == "matched" and v["can_download"]
        assert v["geometry"]["raw_rmsd_a"] > 0.5 and v["geometry"]["rmsd_a"] < 1e-10
        assert v["vibrations"]["negative_count"] == v["vibrations"]["low_count"] == 1
        client.request(root + "download", dict(q, confirm_coordinates=False), expected=422)
        raw = client.request(root + "download", q, filename="MolWeave-G09-pair.zip")
        with ZipFile(io.BytesIO(raw)) as z:
            assert z.testzip() is None
            doc = json.loads(z.read("pair.json"))
            assert doc["vibrations"] == v["vibrations"] and "preview_id" not in doc
            assert {"atoms.csv", "modes.csv", "original.xyz", "aligned.xyz", "pair.svg"} <= set(
                z.namelist()
            )
            checked = set()
            for line in z.read("SHA256SUMS").decode().splitlines():
                digest, file = line.split("  ")
                assert digest == hashlib.sha256(z.read(file)).hexdigest()
                checked.add(file)
            assert checked == set(z.namelist()) - {"SHA256SUMS"}
    return q


def check_g09_thermo(client):
    """Portable reader and coordinate-free audit of invented data only."""
    import io
    import json
    from zipfile import ZipFile

    root = "/api/gaussian/thermo/"
    client.request(root + "view", {"example": "conflict"}, expected=422)
    v = client.request(root + "view", {"example": "lesson"})
    assert v["synthetic"] and v["low_count"] == 1 and len(v["modes"]) == 3
    assert v["terms"][-1]["total"]["printed"] == "-74.005137"
    assert {x["key"] for x in v["checks"]} >= {"total_rt", "total_ts", "thermal_energy", "sum_cv"}
    q = {
        "example": "lesson",
        "preview_id": v["preview_id"],
        "source_sha256": v["source_sha256"],
        "confirm_export": True,
    }
    client.request(root + "download", dict(q, confirm_export=False), expected=422)
    raw = client.request(root + "download", q, filename="MolWeave-G09-thermochemistry.zip")
    with ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None
        doc = json.loads(z.read("thermochemistry.json"))
        assert {"preview_id", "xyz", "coordinates", "content_base64"}.isdisjoint(doc)
        for key in ("source_sha256", "terms", "checks", "components", "modes"):
            assert doc[key] == v[key]
        assert {"terms.csv", "components.csv", "checks.csv", "modes.csv", "thermochemistry.svg"} <= set(
            z.namelist()
        )
        checked = set()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, file = line.split("  ")
            assert digest == hashlib.sha256(z.read(file)).hexdigest()
            checked.add(file)
        assert checked == set(z.namelist()) - {"SHA256SUMS"}
    return q


def check_lammps_msd(client):
    """Verify two time-origin definitions without LAMMPS or a project."""
    import csv
    import io
    import json
    from zipfile import ZipFile

    root = "/api/lammps-msd/"
    source = {"editor": "73" * 16, "example": "walk"}
    client.request(root + "inspect", dict(source, example="wrapped"), expected=422)
    info = client.request(root + "inspect", source)
    assert info["steps"] == [100, 110, 120, 130] and info["coordinates"] == "x+image"
    q = dict(
        source,
        inspect_id=info["inspect_id"],
        source_sha256=info["source_sha256"],
        first=1,
        last=4,
        atom_type=4,
        units="metal",
        timestep="0.002",
        confirmed=True,
    )
    client.request(root + "view", dict(q, confirmed=False), expected=422)
    v = client.request(root + "view", q)
    assert v["example"] and v["frame_ps"] == 0.02 and v["selected_atoms"] == 1
    row = v["rows"][1]
    assert row["origins"] == 3 and row["single"]["total"] == 1
    assert abs(row["window"]["x"] - 14 / 3) < 1e-12 and v["rows"][-1]["window"]["total"] == 36
    q.update(preview_id=v["preview_id"], confirm_export=True)
    client.request(root + "download", dict(q, confirm_export=False), expected=422)
    client.request(root + "download", dict(q, atom_type=None), expected=409)
    raw = client.request(root + "download", q, filename="MolWeave-LAMMPS-MSD.zip")
    with ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None and {"msd.svg", "msd.csv", "README.txt"} <= set(z.namelist())
        doc = json.loads(z.read("msd.json"))
        assert {"preview_id", "editor", "inspect_id", "text", "origin"}.isdisjoint(doc)
        assert doc["source_sha256"] == q["source_sha256"] and doc["rows"] == v["rows"]
        last = list(csv.DictReader(z.read("msd.csv").decode("utf-8-sig").splitlines()))[-1]
        assert float(last["single_total_a2"]) == 36 and int(last["step"]) == 130
        checked = set()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, file = line.split("  ")
            assert digest == hashlib.sha256(z.read(file)).hexdigest()
            checked.add(file)
        assert checked == set(z.namelist()) - {"SHA256SUMS"}
    return q


def check_g09_combined(client):
    """Check the one-log bridge and coordinate consent without a Gaussian installation."""
    import io
    import json
    from zipfile import ZipFile

    root = "/api/gaussian/combined/"
    client.request(root + "view", {"example": "conflict"}, expected=422)
    v = client.request(root + "view", {"example": "matched"})
    o, f = v["opt"], v["freq"]
    assert v["synthetic"] and o["step_count"] == 3 and f["mode_count"] == 3
    assert o["end_line"] < v["link_line"] < f["frequency_line"] < f["stationary_check"]["step_line"]
    assert o["source_sha256"] == f["source_sha256"] == v["source_sha256"]
    assert v["checks"]["energy_delta_eh"] == 0 and v["thermo"]["gibbs_eh"] == -74.005137
    q = {
        "example": "matched",
        "preview_id": v["preview_id"],
        "source_sha256": v["source_sha256"],
        "mode_index": 2,
        "confirm_coordinates": True,
    }
    client.request(root + "download", dict(q, confirm_coordinates=False), expected=422)
    raw = client.request(root + "download", q, filename="MolWeave-G09-combined.zip")
    with ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None
        doc = json.loads(z.read("combined.json"))
        assert doc["mode_index"] == 2 and doc["freq"]["modes"] == f["modes"]
        assert doc["opt"]["steps"] == o["steps"] and doc["source_sha256"] == v["source_sha256"]
        assert z.read("optimization.xyz").decode() == "".join(s["xyz"] for s in o["steps"])
        assert len(z.read("mode.xyz").splitlines()) == 24 * 5
        assert {
            "steps.csv",
            "modes.csv",
            "displacements.csv",
            "optimization.svg",
            "spectrum.svg",
        } <= set(z.namelist())
        checked = set()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, file = line.split("  ")
            data = z.read(file)
            assert digest == hashlib.sha256(data).hexdigest()
            assert v["preview_id"].encode() not in data and b"Entering Gaussian System" not in data
            checked.add(file)
        assert checked == set(z.namelist()) - {"SHA256SUMS"}
    return q


def check_g09_input(client):
    """No project and no Gaussian installation. Confirm draft and coordinates separately."""
    import io
    import json
    from zipfile import ZipFile

    root = "/api/gaussian/input/"
    client.request(root + "view", {"example": "checkpoint"}, expected=422)
    v = client.request(root + "view", {"example": "water"})
    assert v["example"] and v["synthetic"] and v["formula"] == "H2O"
    assert (v["charge"], v["multiplicity"], v["electrons"]) == (0, 1, 10)
    assert v["first_atom_line"] == v["charge_line"] + 1 == v["atoms"][0]["line"]
    assert [a["element"] for a in v["atoms"]] == ["O", "H", "H"]
    q = {k: v[k] for k in ("preview_id", "source_sha256", "xyz_sha256")}
    q["example"] = "water"
    for action, consent in [("select", "confirm_state"), ("download", "confirm_coordinates")]:
        client.request(root + action, q | {consent: False}, expected=422)
    draft = client.request(root + "select", dict(q, confirm_state=True))
    assert draft == {k: v[k] for k in ("source_sha256", "xyz_sha256", "xyz", "charge", "multiplicity")}
    q["confirm_coordinates"] = True
    payload = client.request(root + "download", q, filename="MolWeave-G09-input.zip")
    with ZipFile(io.BytesIO(payload)) as z:
        assert z.testzip() is None
        receipt = json.loads(z.read("source.json"))
        assert receipt["atoms"] == v["atoms"] and receipt["source_sha256"] == v["source_sha256"]
        assert z.read("structure.xyz") == draft["xyz"].encode("ascii")
        # The example uses only fixed decimals, so this second encoding must be identical.
        assert z.read("decimal.xyz") == z.read("structure.xyz")
        assert json.loads(z.read("manifest.json"))["decimal_xyz_sha256"] == v["xyz_sha256"]
        assert hashlib.sha256(z.read("structure.xyz")).hexdigest() == v["xyz_sha256"]
        checked = set()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ")
            data = z.read(name)
            assert hashlib.sha256(data).hexdigest() == digest
            assert v["preview_id"].encode() not in data and b"#P HF/STO-3G" not in data
            checked.add(name)
        assert checked == set(z.namelist()) - {"SHA256SUMS"}
    return q
