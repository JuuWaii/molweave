"""Exercise separate reading-list and strict evidence paths entirely offline."""

import json
import re


def check_reading_only(record):
    assert re.fullmatch("bib-[0-9a-f]{20}", record["id"])
    assert record["bibliography_exportable"] and record["coverage"] == "candidate"
    for field in ("verified", "method_verified", "metadata_verified", "scie"):
        assert record[field] is False
    assert record["eligible"] == {"jcr": False, "cas": False}
    assert record["rankings"] == {"jcr": [], "cas": []}


def exercise(client, catalog, archive_for):
    # Drop the rest of a real author list, then restore it from the local catalog.
    # The underlying candidate and strict evidence must never change.
    paper = next(r for r in json.loads(catalog.read_bytes()) if r["doi"] == "10.3390/molecules30234525")
    authors = paper["authors"]
    assert len(authors) > 1
    request = client.request
    ex = next(e for e in client.state["examples"] if e["systems"][0]["text"] == "CCCC")
    project = request("/api/projects", {k: ex[k] for k in ("name", "direction", "solvent", "systems")})
    path = "/api/projects/" + project["id"]
    plan = {"plan_id": "rdkit-conformers"}
    request(path + "/select", plan)
    text = (
        f"TY  - JOUR\nTI  - {paper['title']}\nAU  - {authors[0]}\nJF  - {paper['journal']}\n"
        f"PY  - {paper['date'][:4]}\nDO  - {paper['doi']}\nER  - \n"
    )
    original = request(
        path + "/literature/import", dict(plan, text=text, format="ris", source="import")
    )
    (ref,) = [r for r in original["literature"] if r.get("doi") == paper["doi"]]
    assert not ref["verified"] and ref["authors"] == authors[:1]
    key = dict(plan, reference_id=ref["id"])
    compare = request(path + "/curation/compare/preview", key)
    assert compare["doi"] == paper["doi"] and compare["sources"] == ["crossref", "openalex"]
    request(
        path + "/curation/compare",
        dict(key, preview_id=compare["preview_id"], consent=False),
        expected=403,
    )
    fields = {
        k: paper[k]
        for k in (
            "title",
            "authors",
            "journal",
            "date",
            "doi",
            "volume",
            "issue",
            "article_number",
            "issn",
        )
    }
    change = dict(key, fields=fields, basis="按本机内置目录核对作者人数、顺序和卷期")
    preview = request(path + "/curation/preview", change)
    check_reading_only(preview["record"])
    save = dict(change, preview_id=preview["preview_id"])
    request(path + "/curation/save", dict(save, confirmed=False), expected=403)
    changed = dict(fields, authors=authors[::-1])
    request(path + "/curation/save", dict(save, fields=changed, confirmed=True), expected=409)
    assert request(path) == original
    save["preview_id"] = request(path + "/curation/preview", change)["preview_id"]
    saved = request(path + "/curation/save", dict(save, confirmed=True))
    assert saved["literature"] == original["literature"]
    assert not saved["selected_literature_ids"] and not saved["selected_bibliography_ids"]
    (record,) = saved["curated"]
    check_reading_only(record)
    assert record["authors"] == authors and record["doi"] == ref["doi"]
    assert record["curation"]["reference_id"] == ref["id"]
    assert record["curation"]["kind"] == "corrected"
    assert record["curation"]["original"]["authors"] == authors[:1]
    with archive_for(client, saved) as archive:
        assert not any(n.startswith("bibliography/") for n in archive.namelist())
        assert not json.loads(archive.read("metadata/project.json")).get("curated")
    request(path + "/bibliography", dict(plan, ids=[ref["id"]]), expected=409)
    for scheme, ranks in (("jcr", ["Q1", "Q2"]), ("cas", ["1", "2"])):
        strict = {"scheme": scheme, "ranks": ranks}
        request(path + "/references", dict(strict, ids=[ref["id"]]), expected=422)
        request(path + "/references", dict(strict, ids=[record["id"]]), expected=404)
    assert request(path) == saved
    chosen = request(path + "/bibliography", dict(plan, ids=[record["id"]]))
    assert chosen["selected_bibliography_ids"] == [record["id"]]
    assert not chosen["selected_literature_ids"] and chosen["literature"] == original["literature"]
    return chosen


def restored(client, project, archive_for):
    path = "/api/projects/" + project["id"]
    assert client.request(path) == project
    (record,) = project["curated"]
    with archive_for(client, project) as archive:
        assert json.loads(archive.read("manifest.json"))["bibliography_count"] == 1
        assert json.loads(archive.read("metadata/evidence.json")) == []
        assert not json.loads(archive.read("metadata/project.json"))["literature"]
        (item,) = json.loads(archive.read("bibliography/records.json"))
        assert item == record
        originals = json.loads(archive.read("candidates/candidates.json"))
        (ref,) = [r for r in originals if r["id"] == record["curation"]["reference_id"]]
        assert ref["authors"] == record["authors"][:1] and not ref["verified"]
        for ext, tag in (("ris", "AU  - "), ("enw", "%A ")):
            name = "bibliography." + ext
            data = client.request(path + "/" + name)
            assert data == archive.read("bibliography/" + name)
            text = data.decode("utf-8-sig")
            assert [s.removeprefix(tag) for s in text.splitlines() if s.startswith(tag)] == record[
                "authors"
            ]
            assert "普通书目" in text and record["doi"] in text
        for name in ("report.html", "report.md"):
            assert "普通书目" in archive.read(name).decode()
    print(
        "Corrected author order restored in reading-list RIS/ENW only; original and strict evidence intact"
    )
    for scheme, ranks in (("jcr", ["Q1", "Q2"]), ("cas", ["1", "2"])):
        # The live date window can expire. Never manufacture a ranking to make this test run.
        eligible = [r for r in project["literature"] if r["verified"] and r["eligible"][scheme]]
        if not eligible:
            print(f"SKIP: no currently eligible built-in strict record for {scheme}")
            continue
        ref = eligible[0]
        selected = client.request(
            path + "/references", {"scheme": scheme, "ranks": ranks, "ids": [ref["id"]]}
        )
        assert selected["selected_literature_ids"] == [ref["id"]]
        assert selected["selected_bibliography_ids"] == [record["id"]]
        with archive_for(client, selected) as archive:
            (evidence,) = json.loads(archive.read("metadata/evidence.json"))
            assert evidence["id"] == ref["id"] and evidence["eligible"][scheme]
            for ext in ("ris", "enw"):
                strict = archive.read("references/references." + ext).decode()
                ordinary = archive.read("bibliography/bibliography." + ext).decode()
                assert ref["doi"] in strict and record["doi"] not in strict
                assert record["doi"] in ordinary and ref["doi"] not in ordinary
        print(f"{scheme}: strict and ordinary RIS/ENW independently selected and exported OK")
    before = client.request(path)
    removed = client.request(
        path + "/curation/remove",
        {"plan_id": project["selected_plan_id"], "reference_id": record["id"], "confirmed": True},
    )
    assert not removed["curated"] and not removed["selected_bibliography_ids"]
    assert removed["literature"] == before["literature"]
    assert removed["selected_literature_ids"] == before["selected_literature_ids"]
    with archive_for(client, removed) as archive:
        assert not any(name.startswith("bibliography/") for name in archive.namelist())
