"""Offline 0.8.1 acceptance. Never submit a valid online confirmation."""

import json
from urllib.parse import urlsplit

# Synthetic sentinel only. Never read a key from the host, fixture or project.
MARKER = "TEST-OPENALEX-ONLY-0001"


def check_bytes(data):
    assert MARKER.lower().encode() not in data.lower(), "Synthetic authorization value leaked"


def check_saved(data):
    check_bytes(data)
    assert b"openalex_api_key" not in data and b"use_openalex_key" not in data


def check_files(root, project):
    """Inspect only this test's disposable project, after its service has stopped."""
    home = root / "实验 数据"
    assert (home / project["id"] / "project.json").is_file()
    for project_file in home.glob("*/project.json"):
        check_saved(project_file.read_bytes())
    for log in root.glob("*.log"):
        check_bytes(log.read_bytes())


def check_preview(view, sources, enabled):
    assert view["use_openalex_key"] is enabled
    assert view["sources"] == sources
    assert view["openalex_sources"] == [s for s in sources if s in ("openalex", "cnjournals")]
    assert view["preview_id"] and "openalex_api_key" not in view
    if view["openalex_sources"]:
        warning = " ".join(view["warnings"])
        assert "OpenAlex" in warning and ("密钥" if enabled else "匿名") in warning
    for source, query in zip(sources, view["queries"], strict=True):
        url = urlsplit(query["url"])
        assert url.scheme == "https" and query["source"] == source and not url.username
        eligible = source in ("openalex", "cnjournals")
        assert (query["upstream"] == "openalex") == eligible
        assert (url.netloc == "api.openalex.org") == eligible
        serialized = json.dumps(query).lower()
        assert not any(word in serialized for word in ("api_key", "authorization", "bearer "))


def check_modes(post, route, args, sources):
    preview = route + "/preview"
    for key in (None, MARKER):
        post(preview, dict(args, openalex_api_key=key), 422)
    post(preview, dict(args, use_openalex_key="true"), 422)
    post(preview, {**args, MARKER: "TEST"}, 422)
    post(preview + "?use_openalex_key=true", args, 422)
    legacy = post(preview, args)
    enabled = post(preview, dict(args, use_openalex_key=True))
    anonymous = post(preview, dict(args, use_openalex_key=False))
    for view, flag in ((legacy, False), (enabled, True), (anonymous, False)):
        check_preview(view, sources, flag)
        assert view["queries"] == legacy["queries"]
    assert len({v["preview_id"] for v in (legacy, enabled, anonymous)}) == 3
    submit = dict(args, consent=True)
    if route == "/literature":
        submit.update(online=True, date_from=legacy["date_from"], date_to=legacy["date_to"])
    # Separate preview tickets for the two mismatch directions. Never approve
    # a still-valid preview with matching mode, source, key and consent.
    anon = dict(submit, preview_id=legacy["preview_id"])
    keyed = dict(submit, preview_id=enabled["preview_id"], use_openalex_key=True)
    post(route, dict(anon, consent=False), 403)
    post(route, dict(keyed, openalex_api_key=MARKER, consent=False), 403)
    post(route, dict(anon, openalex_api_key=MARKER), 422)
    post(route, keyed, 422)
    for blank in (None, ""):
        post(route, dict(submit, preview_id="TEST-NOT-A-TICKET", openalex_api_key=blank), 409)
    for bad in (
        None,
        "",
        "TEST",
        " " + MARKER,
        "Bearer " + MARKER,
        MARKER + "\r\nX: test",
        MARKER + "测",
        MARKER + "=" * 3,
        MARKER.ljust(257, "0"),
    ):
        post(route, dict(keyed, openalex_api_key=bad), 422)
    post(
        route,
        dict(submit, preview_id=post(preview, dict(args, use_openalex_key=True))["preview_id"]),
        409,
    )
    changed = dict(
        submit, preview_id=anonymous["preview_id"], use_openalex_key=True, openalex_api_key=MARKER
    )
    post(route, changed, 409)
    # A mismatched confirmation consumes its ticket. Replaying the original
    # anonymous parameters must now also fail locally.
    post(route, dict(submit, preview_id=anonymous["preview_id"]), 409)


def check(client, project, archive_for):
    """Exercise only local previews and refusals under the existing socket audit."""
    if not client.audited:
        raise RuntimeError("Require the audited offline service for credential refusal tests")
    path = "/api/projects/" + project["id"]
    plan = project["selected_plan_id"]
    # Built-in and already corrected references cannot be compared. Import a
    # plainly synthetic candidate into a separate, disposable copy of the example.
    example = next(e for e in client.state["examples"] if e["systems"][0]["text"] == "CCCC")
    fresh = client.request(
        "/api/projects", {k: example[k] for k in ("name", "direction", "solvent", "systems")}
    )
    test_path = "/api/projects/" + fresh["id"]
    client.request(test_path + "/select", {"plan_id": plan})
    test_doi = "10.9999/test-only-offline-081"
    text = (
        "TY  - JOUR\nTI  - Offline TEST ONLY\nAU  - Test, Example\nJF  - Synthetic test journal\n"
        f"PY  - 2025\nDO  - {test_doi}\nER  - \n"
    )
    test_project = client.request(
        test_path + "/literature/import",
        {"plan_id": plan, "text": text, "format": "ris", "source": "import"},
    )
    (candidate,) = [r for r in test_project["literature"] if r.get("doi") == test_doi]
    assert not candidate["verified"]
    mixed = ["cnjournals", "crossref", "openalex", "cn_doaj"]
    search = {"sources": mixed, "terms": ["物理化学学报", "氢键"], "page": 2, "limit": 7}
    doi = {"source": "openalex", "dois": [test_doi]}
    compare = {"reference_id": candidate["id"]}

    def post(route, args, status=200):
        target = test_path if route.startswith("/curation/") else path
        return client.request(target + route, dict(args, plan_id=plan), expected=status, private=True)

    cases = (
        ("/literature", search, mixed),
        ("/literature/doi", doi, ["openalex"]),
        ("/curation/compare", compare, ["crossref", "openalex"]),
    )
    for route, args, sources in cases:
        check_modes(post, route, args, sources)

    # A domestic-only selection still uses the same upstream. Switching
    # to another eligible source requires its own preview.
    domestic = dict(search, sources=["cnjournals"], use_openalex_key=True)
    view = post("/literature/preview", domestic)
    check_preview(view, ["cnjournals"], True)
    post(
        "/literature",
        dict(
            domestic,
            sources=["openalex"],
            preview_id=view["preview_id"],
            openalex_api_key=MARKER,
            online=True,
            consent=True,
        ),
        409,
    )
    wrong = (
        ("/literature", dict(search, sources=["crossref", "cn_crossref", "doaj", "cn_doaj"])),
        ("/literature/doi", dict(doi, source="crossref")),
    )
    for route, args in wrong:
        view = post(route + "/preview", args)
        check_preview(view, args.get("sources", ["crossref"]), False)
        post(route + "/preview", dict(args, use_openalex_key=True), 422)
        bad = dict(
            args,
            preview_id=view["preview_id"],
            use_openalex_key=True,
            openalex_api_key=MARKER,
            consent=True,
        )
        if route == "/literature":
            bad.update(online=True)
        post(route, bad, 422)
    # The same DOI cannot transfer permission between actions or projects.
    request_doi = dict(doi, plan_id=plan, use_openalex_key=True)
    other = client.request(test_path + "/literature/doi/preview", request_doi, private=True)
    cross = post("/curation/compare/preview", dict(compare, use_openalex_key=True))
    for origin, ticket in ((test_path, cross), (path, other)):
        client.request(
            origin + "/literature/doi",
            dict(request_doi, preview_id=ticket["preview_id"], consent=True, openalex_api_key=MARKER),
            expected=409,
            private=True,
        )
    # The legacy two-field Crossref request must never accept a credential.
    client.request(
        path + "/literature",
        {"online": True, "consent": True, "use_openalex_key": True, "openalex_api_key": MARKER},
        expected=422,
        private=True,
    )
    assert client.request(path, private=True) == project
    assert client.request(test_path, private=True) == test_project
    check_saved(json.dumps(client.request("/api/bootstrap", private=True)).encode())
    for item in (project, test_project):
        with archive_for(client, item) as archive:
            for name in archive.namelist():
                check_saved(name.encode())
                check_saved(archive.read(name))
    assert client.request(path, private=True) == project
    assert client.request(test_path, private=True) == test_project
    print(
        "OpenAlex: anonymous and opt-in previews, source binding, invalid inputs, replay and export privacy OK"
    )
