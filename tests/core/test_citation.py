"""The software citation is independent of the user's papers and study."""

import json
from pathlib import Path

import pytest

from molweave import __version__
from molweave.attribution import AUTHOR, LICENSE_URL, NAME, SOURCE
from tests.core.test_workbench import archive, start, submit

ROOT = Path(__file__).resolve().parents[2]
NAMES = {"bib": "MolWeave.bib", "cff": "CITATION.cff", "ris": "MolWeave.ris", "enw": "MolWeave.enw"}


def test_root_cff_describes_running_software():
    # Check the exact simple CFF structure without adding a YAML parser to the app.
    rows = (ROOT / "CITATION.cff").read_text("utf-8").splitlines()
    assert len(rows) == 10 and sum(s.startswith("message: ") for s in rows) == 1
    assert {
        "cff-version: 1.2.0",
        "type: software",
        f'title: "{NAME}"',
        "authors:",
        f'  - name: "{AUTHOR}"',
        f'version: "{__version__}"',
        f'repository-code: "{SOURCE}"',
        f'url: "{SOURCE}"',
        f'license-url: "{LICENSE_URL}"',
    } < set(rows)
    assert all(term in " ".join(rows) for term in ("下载", "使用", "修改", "分发", "书面许可"))


def test_software_downloads_before_projects_and_paper_isolation(service):
    c, boot = service
    assert boot["projects"] == []
    citation = boot["software_citation"]
    assert citation["version"] == __version__ and citation["license_url"] == LICENSE_URL
    assert citation["downloads"] == {ext: f"/api/software/{ext}" for ext in NAMES}
    files = {}
    for ext, url in citation["downloads"].items():
        response = c.get(url)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"] == f'attachment; filename="{NAMES[ext]}"'
        assert all(value in response.content.decode() for value in (SOURCE, AUTHOR, NAME, __version__))
        files["software/" + NAMES[ext]] = response.content
    assert files["software/CITATION.cff"] == (ROOT / "CITATION.cff").read_bytes()
    _, base, p = start(service, "xyz", "binding-wb97xd")
    r = next(r for r in p["literature"] if r["eligible"]["jcr"])
    for with_papers in (False, True):
        if with_papers:
            submit(c, base + "/references", ids=[r["id"]])
        data = archive(c, base)
        manifest = json.loads(data["manifest.json"])
        assert manifest["reference_count"] == int(with_papers)
        assert manifest["bibliography_count"] == 0
        assert not any(
            AUTHOR.encode() in content
            for k, content in data.items()
            if k.startswith(("references/", "bibliography/", "candidates/"))
        )
        assert manifest["software_citation_files"] == sorted([*files, "software/ATTRIBUTION.txt"])
        for name, content in files.items():
            assert data[name] == content and r["doi"].encode() not in content
            for fmt in ("html", "md"):
                assert name.encode() in data[f"report.{fmt}"]
        for lang in ("zh", "en"):
            line = citation[lang]
            assert all(word in line for word in (SOURCE, AUTHOR, __version__))
            assert line in data["software/ATTRIBUTION.txt"].decode()
            assert line in data["report.html"].decode()
        for name in ("NOTICE", "LICENSE"):
            assert data[name] == (ROOT / name).read_bytes()
    assert c.get("/api/bootstrap").json()["software_citation"] == citation


@pytest.mark.parametrize("ext", ["json", "LICENSE", "CITATION.cff", "..%2FREADME.md", "ris%00"])
def test_software_downloads_closed_set_and_same_origin(service, ext):
    c, _ = service
    assert c.get("/api/software/" + ext).status_code == 404
    assert c.get("/api/software/cff", headers={"Origin": "null"}).status_code == 403
    assert c.get("/api/software/ris", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
