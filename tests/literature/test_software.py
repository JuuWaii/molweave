"""Software credit is independent of article export, users and project snapshots."""

from inspect import signature
from pathlib import Path

import pytest

from molweave import __version__, bibliography
from molweave.attribution import AUTHOR, CREDIT, LICENSE_URL, NAME, SOURCE
from molweave.literature import export_bibliography, export_candidates, export_endnote, software


def test_module_examples_follow_the_software_being_distributed():
    readme = Path(software.__file__).with_name("README.md").read_text(encoding="utf-8")
    assert all(f"> {line}" in readme for line in software.credit_lines().values())
    root = Path(__file__).resolve().parents[2]
    for name in ("README.md", "README_AI.md", "MANUAL.md", "AI_MANUAL.md"):
        assert __version__ in (root / name).read_text(encoding="utf-8")
    manual = (root / "MANUAL.md").read_text(encoding="utf-8")
    assert all(f"> {line}" in manual for line in software.credit_lines().values())


def test_credits_are_fixed_public_text_and_require_no_input(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("USER", "private-fixture")
    for fn in (software.credit_lines, software.citation_files):
        assert not signature(fn).parameters
        first = fn()
        first["zh"] = "private-fixture"
        assert fn() == fn() and "private-fixture" not in str(fn())
    credits = software.credit_lines()
    assert set(credits) == {"zh", "en"} and credits["zh"] != credits["en"]
    for line in credits.values():
        assert len(line.splitlines()) == 1
        assert all(item in line for item in (NAME, AUTHOR, __version__, SOURCE))
    assert not list(tmp_path.iterdir())


def test_software_records_never_become_journal_entries(tmp_path):
    files = software.citation_files()
    assert list(files) == ["MolWeave.ris", "MolWeave.enw", "MolWeave.bib"]
    for raw in files.values():
        assert isinstance(raw, bytes) and not raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8")
        assert all(word in text for word in (NAME, AUTHOR, SOURCE, __version__, CREDIT, LICENSE_URL))
        assert all(word not in text for word in ("SCIE", "JCR", "中科院", "doi.org/", "LicenseRef-"))
        with pytest.raises(ValueError, match="没有有效题录"):
            bibliography.parse(text)
    for writer in (export_candidates, export_bibliography, export_endnote):
        assert not writer([], tmp_path)["files"]
    assert not list(tmp_path.iterdir())


def test_tagged_formats_keep_one_collective_author_without_a_release_date():
    files = software.citation_files()
    ris, enw = (files["MolWeave." + ext].decode("utf-8") for ext in ("ris", "enw"))
    assert ris.endswith("ER  - \r\n") and enw.endswith("\r\n\r\n")
    fields = [line.split("  - ", 1) for line in ris.splitlines()]
    assert [k for k, v in fields] == ["TY", "AU", "TI", "ET", "UR", "N1", "ER"]
    row = dict(fields)
    assert (row["TY"], row["AU"], row["TI"], row["ET"], row["UR"]) == (
        "COMP",
        AUTHOR + ",",
        NAME,
        __version__,
        SOURCE,
    )
    assert enw.splitlines() == [
        "%0 Computer Program",
        "%A " + AUTHOR + ",",
        "%T " + NAME,
        "%7 " + __version__,
        "%U " + SOURCE,
        "%Z " + row["N1"],
        "",
    ]


def test_bibtex_software_type_and_protected_collective_name():
    bib = software.citation_files()["MolWeave.bib"].decode("utf-8")
    assert bib.startswith("@software{MolWeave_" + __version__.replace(".", "_") + ",\n")
    assert bib.count("@") == 1 and bib.endswith("\n}\n")
    fields = dict(line.strip().rstrip(",").split(" = ", 1) for line in bib.splitlines()[1:-1])
    assert set(fields) == {"author", "title", "version", "url", "note"}
    assert fields["author"] == "{{" + AUTHOR + "}}"
    assert fields["title"] == "{{" + NAME + "}}"
    assert fields["version"] == "{" + __version__ + "}" and fields["url"] == "{" + SOURCE + "}"
