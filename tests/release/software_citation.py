"""v0.8 offline citations for the running software, independent of the paper collection."""

import json
import re

SOURCE = "https://github.com/JuuWaii/molweave"
AUTHOR = "MolWeave contributors"
LICENSE_URL = SOURCE + "/blob/main/LICENSE"
FORMATS = {"ris": "MolWeave.ris", "enw": "MolWeave.enw", "bib": "MolWeave.bib", "cff": "CITATION.cff"}


def check_format(ext, data, version):
    text = data.decode("utf-8")
    assert not text.startswith("\ufeff")
    assert all(s in text for s in (SOURCE, AUTHOR, version))
    lines = text.splitlines()
    if ext == "cff":
        assert "cff-version: 1.2.0" in lines and "type: software" in lines
        assert f'version: "{version}"' in lines and f'license-url: "{LICENSE_URL}"' in lines
        assert f'repository-code: "{SOURCE}"' in lines and f'url: "{SOURCE}"' in lines
        assert 'title: "MolWeave 机理谱"' in lines and f'  - name: "{AUTHOR}"' in lines
        assert not any(line.startswith(("doi:", "license:", "date-released:")) for line in lines)
    elif ext == "ris":
        assert [s for s in lines if s.startswith("TY  -")] == ["TY  - COMP"]
        assert [s for s in lines if s.startswith("AU  -")] == [f"AU  - {AUTHOR},"]
        assert any(s.startswith("ET  - ") and version in s for s in lines)
        assert lines[-1].rstrip() == "ER  -"
        assert not any(s.startswith(("JO  -", "JF  -", "DO  -", "PY  -")) for s in lines)
    elif ext == "enw":
        assert [s for s in lines if s.startswith("%0 ")] == ["%0 Computer Program"]
        assert [s for s in lines if s.startswith("%A ")] == [f"%A {AUTHOR},"]
        assert any(s.startswith("%7 ") and version in s for s in lines)
        assert not any(s.startswith(("%J ", "%R ", "%D ")) for s in lines)
    else:
        assert ext == "bib" and text.lower().startswith("@software{")
        assert "{{" + AUTHOR + "}}" in text and "version" in text
        assert not re.search(r"(?im)^\s*(journal|doi|year)\s*=", text)


def download(client, app):
    info = client.state["software_citation"]
    version = client.state["version"]
    assert info["version"] == version and info["license_url"] == LICENSE_URL
    assert info["zh"] != info["en"]
    for line in (info["zh"], info["en"]):
        assert all(s in line for s in (SOURCE, AUTHOR, version))
    assert info["downloads"] == {ext: f"/api/software/{ext}" for ext in FORMATS}
    client.request("/api/software/pdf", expected=404)
    files = {}
    for ext, name in FORMATS.items():
        data = client.request(info["downloads"][ext], filename=name)
        check_format(ext, data, version)
        files["software/" + name] = data
    assert files["software/CITATION.cff"] == (app / "CITATION.cff").read_bytes()
    for name in ("NOTICE", "LICENSE"):
        files[name] = (app / name).read_bytes()
        assert SOURCE in files[name].decode() and AUTHOR in files[name].decode()
    return info, files


def check_archive(credits, archive, project):
    info, files = credits
    names = archive.namelist()
    assert {n for n in names if n.startswith("software/")} == {
        "software/ATTRIBUTION.txt",
        *("software/" + name for name in FORMATS.values()),
    }
    for name, data in files.items():
        assert archive.read(name) == data, name
    terms = archive.read("software/ATTRIBUTION.txt").decode()
    assert info["zh"] in terms and info["en"] in terms
    assert all(s in terms for s in ("下载", "使用", "修改", "分发", "非商业", "书面"))
    manifest = json.loads(archive.read("manifest.json"))
    snapshot = json.loads(archive.read("metadata/project.json"))
    assert manifest["software_citation_files"] == sorted(n for n in names if n.startswith("software/"))
    for report in ("report.md", "report.html"):
        text = archive.read(report).decode()
        assert all(name in text for name in manifest["software_citation_files"])
    assert manifest["version"] == snapshot["exported_by_version"] == info["version"]
    assert snapshot["version"] == project["version"]
    for folder, base, ids, records, count in (
        (
            "references",
            "references",
            "selected_literature_ids",
            "metadata/evidence.json",
            "reference_count",
        ),
        (
            "bibliography",
            "bibliography",
            "selected_bibliography_ids",
            "bibliography/records.json",
            "bibliography_count",
        ),
    ):
        expected = project[ids]
        assert manifest[count] == len(expected)
        saved = json.loads(archive.read(records)) if records in names else []
        assert sorted(row["id"] for row in saved) == sorted(expected)
        for ext, tag in (("ris", "TY  - "), ("enw", "%0 ")):
            path = f"{folder}/{base}.{ext}"
            assert (path in names) == bool(expected)
            if expected:
                text = archive.read(path).decode("utf-8-sig")
                assert sum(s.startswith(tag) for s in text.splitlines()) == len(expected)
                assert (
                    AUTHOR not in text
                    and "TY  - COMP" not in text
                    and "%0 Computer Program" not in text
                )
    assert snapshot["literature"] == json.loads(archive.read("metadata/evidence.json"))
    candidates = "candidates/candidates.json"
    unverified = json.loads(archive.read(candidates)) if candidates in names else []
    assert manifest["candidate_count"] == len(unverified)
    assert snapshot["retrieved_count"] == len(project["literature"])
    assert all(r["id"] in {p["id"] for p in project["literature"]} for r in unverified)
