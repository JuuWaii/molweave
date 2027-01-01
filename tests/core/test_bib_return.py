"""Read a copy back through the loopback API. Only artificial offline citations."""

import json

import pytest

from molweave import __version__, bib_return
from tests.core.test_library import CITATION, DOI, PLAN, Books

FORM = {
    **CITATION,
    "title": "CO 与 Co · 光谱对照",
    "authors": ["梁甲", "Müller, B.", "Materials and Light Group"],
    "journal": "合成材料例刊",
    "date": "2016-02-29",
    "article_number": "024109",
    "pages": "3297-3305",
    "volume": "18",
    "issue": "02",
    "issn": "2041-1723",
    "doi": DOI,
}
CHECK = bib_return.CHECK
SUMMARY = bib_return.SUMMARY


def save(d, fields):
    project = d.save({"fields": fields, "basis": "合成数据，仅供离线测试"})
    return next(r["id"] for r in project["curated"] if r["title"] == fields["title"])


def query(p, text, kind="bibliography"):
    formal = kind == "references"
    return {
        "plan_id": p["selected_plan_id"],
        "updated_at": p["updated_at"],
        "selected_ids": p["selected_literature_ids" if formal else "selected_bibliography_ids"],
        "reference_filter": p["reference_filter"] if formal else None,
        "as_of": p["reference_window"]["as_of"],
        "kind": kind,
        "format": "auto",
        "text": text,
        "confirmed": True,
    }


def snapshot(tmp):
    return {p.relative_to(tmp): p.read_bytes() for p in tmp.rglob("*") if p.is_file()}


def test_both_saved_groups_all_writers_keep_order_and_private_fields_out(service, tmp_path):
    d = Books(service)
    first = save(d, FORM)
    many = ["署名" + str(i) for i in range(1, 50)]
    second = save(
        d, {**FORM, "title": "含 49 人的合成光谱题录", "authors": many, "doi": "10.5555/synthetic-b"}
    )
    approved = next(r["id"] for r in d.before["literature"] if r["eligible"]["jcr"])
    d.post("/references", {"ids": [approved]})
    d.post("/bibliography", {"ids": [second, first]})
    p = d.project()
    archive = d.archive()
    original = snapshot(tmp_path)
    for kind, count in (("bibliography", 2), ("references", 1)):
        for ext, fmt in [("ris", "ris"), ("enw", "endnote"), ("csl.json", "csl-json")]:
            path = f"{kind}/{kind}.{ext}"
            text = archive[path].decode()
            if kind == "bibliography" or fmt == "csl-json":
                assert d.client.get(d.path + f"/{kind}.{ext}").content == text.encode()
            request = query(p, text, kind)
            data = d.post(CHECK, request)
            assert data["format"] == fmt and data["counts"]["matched"] == count
            assert len(data["rows"]) == count
            assert all(r["changes"] == [] for r in data["rows"])
            if kind == "bibliography":
                assert data["rows"][0]["received"][0]["fields"]["authors"] == many
                item = data["rows"][1]["baseline"][0]
                assert item["index"] == 2 and item["start_line"] is None
                assert item["fields"] == {k: FORM[k] for k in item["fields"]}
            digest = d.post(SUMMARY, {**request, "fingerprint": data["fingerprint"]})
            assert digest["version"] == __version__ and digest["counts"] == data["counts"]
            assert digest["rows"][0] == {
                "baseline": [1],
                "received": [1],
                "changes": [],
                "status": "matched",
            }
            assert not any(
                v in str(digest)
                for v in (d.id, PLAN, first, second, DOI, "梁甲", data["fingerprint"], "10.")
            )
    assert snapshot(tmp_path) == original and d.project() == p


@pytest.fixture
def library(service):
    d = Books(service)
    rid = save(d, FORM)
    p = d.post("/bibliography", {"ids": [rid]})
    text = d.client.get(d.path + "/bibliography.ris").text
    return d, query(p, text)


def test_changed_fields_before_after_and_filtered_summary_without_metadata(library, tmp_path):
    d, req = library
    copy = (
        req["text"]
        .replace("AU  - Müller, B.\r\n", "")
        .replace("C7  - 024109", "C7  - 24109")
        .replace("EP  - 3305\r\n", "")
        .replace("DA  - 2016-02-29\r\n", "")
    )
    inp = {**req, "text": copy}
    before = snapshot(tmp_path)
    result = d.post(CHECK, inp)
    (row,) = result["rows"]
    assert row["status"] == "changed" and result["counts"]["changed"] == 1
    assert row["changes"] == ["authors", "date", "pages", "article_number"]
    old = row["baseline"][0]["fields"]
    new = row["received"][0]["fields"]
    assert old["authors"] == FORM["authors"] and new["authors"] == FORM["authors"][::2]
    assert (new["date"], new["pages"], new["article_number"]) == ("2016", "3297", "24109")
    assert (old["date"], old["pages"], old["article_number"]) == ("2016-02-29", "3297-3305", "024109")
    digest = d.post(SUMMARY, {**inp, "fingerprint": result["fingerprint"]})
    assert digest["rows"] == [
        {"status": "changed", "baseline": [1], "received": [1], "changes": row["changes"]}
    ]
    assert set(digest) == {"version", "format", "kind", "as_of", "warnings", "counts", "rows"}
    assert snapshot(tmp_path) == before


def test_ordinary_without_doi_cannot_join_on_identical_title_or_url(service):
    d = Books(service)
    no_doi = save(d, CITATION)
    p = d.post("/bibliography", {"ids": [no_doi]})
    for ext in ("ris", "enw", "csl.json"):
        req = query(p, d.client.get(d.path + "/bibliography." + ext).text)
        result = d.post(CHECK, req)
        assert [r["status"] for r in result["rows"]] == ["unresolved", "unresolved"]
        assert [len(r["baseline"]) for r in result["rows"]] == [1, 0]
        assert result["counts"]["matched"] == 0


def test_unselected_stale_or_unqualified_formal_are_not_empty_matches(service, monkeypatch):
    from datetime import date

    from molweave import reference_day

    d = Books(service)
    for kind in ("bibliography", "references"):
        empty = d.post(CHECK, query(d.before, "unread", kind), 409)
        assert "尚未勾选" in str(empty)
    rid = next(r["id"] for r in d.before["literature"] if r["eligible"]["jcr"])
    p = d.post("/references", {"ids": [rid]})
    text = d.client.get(d.path + "/references.csl.json").text
    payload = query(p, text, "references")
    assert d.post(CHECK, payload)["counts"]["matched"] == 1
    for change in (
        {"kind": "bibliography"},
        {"reference_filter": {"scheme": "cas", "ranks": ["1", "2"]}},
        {"reference_filter": {"scheme": "jcr", "ranks": ["Q2"]}},
        {"selected_ids": []},
    ):
        d.post(CHECK, {**payload, **change}, 409)
    monkeypatch.setattr(reference_day, "local_day", lambda: date(2031, 1, 1))
    d.post(CHECK, payload, 409)
    expired = d.post(CHECK, {**payload, "as_of": "2031-01-01"}, 409)
    assert "失效" in str(expired)


def test_authorization_unknown_or_extra_fields_never_echo_content(library, tmp_path, caplog):
    d, req = library
    before = snapshot(tmp_path)
    secret = "sentinel-personal-private"
    path = d.path + CHECK
    for data in (
        {"confirmed": False},
        {"confirmed": 0},
        {"confirmed": None},
        {"confirmed": "yes"},
        {"kind": "candidates"},
        {"format": "bibtex"},
        {secret: True},
        {"text": "\x00" + secret},
        {"text": "<html>" + secret},
        {"text": "not-a-library"},
        {"text": "x" * 2_000_001},
    ):
        error = d.post(CHECK, {**req, **data}, 403 if data.get("confirmed") is False else 422)
        assert secret not in str(error)
    for headers in (
        {"authorization": secret},
        {"x-api-key": secret},
        {"content-disposition": secret},
        {"x-molweave-private": secret},
    ):
        res = d.client.post(path, json=req, headers=headers)
        assert res.status_code == 422 and secret not in res.text
    assert d.client.post(path, json=req, headers={"x-molweave-token": "wrong"}).status_code == 403
    assert d.client.post(path + "?secret=" + secret, json=req).status_code == 422
    assert (
        d.client.post(
            path, json=req, headers={"content-length": str(bib_return.MAX_BYTES + 1)}
        ).status_code
        == 413
    )
    double = json.dumps(req)[:-1] + ',"kind":"references"}'
    assert (
        d.client.post(path, content=double, headers={"content-type": "application/json"}).status_code
        == 422
    )
    text = req["text"].replace(
        "ER  -", f"AB  - {secret}\nAD  - {secret}\nN1  - {secret}\nL1  - {secret}\nER  -"
    )
    result = d.post(CHECK, {**req, "text": text})
    assert result["counts"]["matched"] == 1 and secret not in str(result)
    assert all(secret not in rec.message for rec in caplog.records if rec.name != "httpx")
    assert snapshot(tmp_path) == before


def test_digest_rechecks_order_text_and_silent_field_change(library, tmp_path):
    d, req = library
    result = d.post(CHECK, req)
    body = {**req, "fingerprint": result["fingerprint"]}
    for change in (
        {"updated_at": req["updated_at"] + "1"},
        {"selected_ids": ["made-up"]},
        {"as_of": "2010-07-10"},
        {"plan_id": "different"},
        {"text": req["text"] + "\n"},
        {"format": "ris"},
        {"fingerprint": "0" * 64},
    ):
        d.post(SUMMARY, {**body, **change}, 409)
    d.post(SUMMARY, {**body, "confirmed": False}, 403)
    d.post(SUMMARY, req, 422)
    d.post(CHECK, body, 422)
    other = Books((d.client, d.client.get("/api/bootstrap").json()))
    other.post(SUMMARY, body, 409)
    path = tmp_path / d.id / "project.json"
    raw = json.loads(path.read_bytes())
    raw["curated"][0]["article_number"] = "9999"
    path.write_text(json.dumps(raw), encoding="utf-8")
    d.post(SUMMARY, body, 409)
    assert d.post(CHECK, req)["rows"][0]["changes"] == ["article_number"]
    raw["curated"][0]["bibliography_exportable"] = False
    path.write_text(json.dumps(raw), encoding="utf-8")
    d.post(CHECK, req, 409)


def test_real_resave_invalidates_results_and_order_even_when_titles_are_similar(library):
    d, req = library
    fingerprint = d.post(CHECK, req)["fingerprint"]
    second = save(d, {**FORM, "doi": "10.5555/synthetic-c", "title": FORM["title"] + " II"})
    selected = [second, *req["selected_ids"]]
    p = d.post("/bibliography", {"ids": selected})
    d.post(SUMMARY, {**req, "fingerprint": fingerprint}, 409)
    d.post(CHECK, req, 409)
    latest = query(p, req["text"])
    d.post(CHECK, {**latest, "selected_ids": selected[::-1]}, 409)
    rows = d.post(CHECK, latest)["rows"]
    assert [r["status"] for r in rows] == ["missing", "matched"]
    assert [r["baseline"][0]["index"] for r in rows] == [1, 2]
    assert rows[1]["received"][0]["index"] == 1


def test_project_modified_during_read_and_unchanged_retry(library, monkeypatch):
    d, req = library
    original = bib_return.compare

    def during(*args):
        d.post("/bibliography", {"ids": []})
        return original(*args)

    with monkeypatch.context() as patch:
        patch.setattr(bib_return, "compare", during)
        d.post(CHECK, req, 409)
    current = d.post("/bibliography", {"ids": req["selected_ids"]})
    assert d.post(CHECK, query(current, req["text"]))["counts"]["matched"] == 1
