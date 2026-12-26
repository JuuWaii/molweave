"""Publication dates and language belong to the exported record, never an audit snapshot."""

import json

import pytest

from molweave import bibliography, literature

EXPORTS = {
    "bibliography": literature.export_bibliography,
    "candidates": literature.export_candidates,
    "references": literature.export_endnote,
}


def paper(scope, **changes):
    strict = scope == "references"
    return {
        "title": "合成硅晶胞示例",
        "journal": "Offline Example Journal",
        "authors": ["测试甲", "测试乙"],
        "year": 2024,
        "doi": "10.5555/fixture-only",
        "sources": ["crossref"],
        "article_number": "010301",
        "verified": strict,
        "in_window": strict,
        "metadata_verified": strict,
        "method_verified": strict,
        "scie": strict,
        "eligible": {"jcr": strict, "cas": False},
        "source_records": [{"source": "openalex", "date": "2024-08-19", "language": "en"}],
        **changes,
    }


@pytest.mark.parametrize("scope", EXPORTS)
@pytest.mark.parametrize(
    "stamp,language", [("2024-02-29", "en"), ("2024-11", "zh"), ("2024", "unknown"), ("", "other")]
)
def test_all_scopes_keep_only_final_precision_and_language(tmp_path, scope, stamp, language):
    row = paper(scope, date=stamp, language=language)
    files = EXPORTS[scope]([row], tmp_path)["files"]
    assert len(files) == 2
    (item,) = json.loads(literature.export_csl([row], kind=scope))
    assert item["issued"]["date-parts"] == [list(map(int, (stamp or "2024").split("-")))]
    for file in files:
        text = (tmp_path / file["path"]).read_text()
        year, pub, lang, num = (
            ("PY  - ", "DA  - ", "LA  - ", "C7  - ")
            if file["kind"] == "ris"
            else ("%D ", "%8 ", "%G ", "%] ")
        )
        assert year + "2024" in text.splitlines() and num + "010301" in text.splitlines()
        assert [v for v in text.splitlines() if v.startswith(pub)] == (
            [pub + stamp] if len(stamp) > 4 else []
        )
        assert [v for v in text.splitlines() if v.startswith(lang)] == (
            [lang + language] if language in ("zh", "en") else []
        )
        (parsed,) = bibliography.parse(text)["records"]
        assert parsed["date"] == (stamp or "2024") and parsed["language"] == item.get(
            "language", "unknown"
        )
        assert parsed["article_number"] == "010301" and parsed["authors"] == row["authors"]
        assert not parsed.get("verified") and not parsed.get("scie")


@pytest.mark.parametrize(
    "stamp",
    [None, "2024-02-30", "2024-13", "2025-02-01", "2024-01-03\n%Z secret", 20240101, ["2024-11"]],
)
def test_invalid_or_contradictory_details_never_override_year_or_use_other_sources(tmp_path, stamp):
    row = paper("bibliography", date=stamp, language="en\n%Z secret")
    for f in literature.export_bibliography([row], tmp_path)["files"]:
        text = (tmp_path / f["path"]).read_text()
        assert not any(
            line.startswith(("DA  - ", "LA  - ", "%G ", "%8 ")) for line in text.splitlines()
        )
        assert "secret" not in text
        (parsed,) = bibliography.parse(text)["records"]
        assert parsed["date"] == "2024" and parsed["language"] == "unknown"
