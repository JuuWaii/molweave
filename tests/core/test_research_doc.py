"""Offline manuscript exchange. Exercise the service, OOXML and the actual tagged-text readers."""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from threading import Event
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, bibliography, reference_day, research_doc
from molweave.consent import Previews
from molweave.server import create_app
from tests.core.test_alpb import PairDesk
from tests.core.test_library import PLAN, Books
from tests.core.test_merged_library import BASIS, disk, manual, select
from tests.core.test_workbench import start, submit

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ROUTE = "/research-doc/"
QUERY = {
    "plan_id": PLAN,
    "title": "",
    "include_results": True,
    "include_references": True,
    "include_bibliography": True,
}


class Clock(date):
    day = date(2026, 12, 21)

    @classmethod
    def today(cls):
        return cls.day


@pytest.fixture(autouse=True)
def freeze(monkeypatch, literature_clock):
    monkeypatch.setattr(reference_day, "local_day", Clock.today)


def preview(c, url, **changes):
    return submit(c, url + ROUTE + "preview", **(QUERY | changes))


def download(c, url, v, code=200, **changes):
    q = QUERY | {"preview_id": v["preview_id"]} | changes
    response = c.post(url + ROUTE + "download", json=q)
    assert response.status_code == code, response.content[:160]
    assert response.headers["cache-control"] == "no-store"
    if code != 200:
        assert response.headers["content-type"].startswith("application/json")
        return None
    assert response.headers["content-disposition"] == 'attachment; filename="MolWeave-research-doc.zip"'
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None and sorted(z.namelist()) == v["files"]
        files = {name: z.read(name) for name in z.namelist()}
    assert {
        "NOTICE",
        "LICENSE",
        "README.txt",
        "software/MolWeave.ris",
        "software/MolWeave.enw",
    } <= files.keys()
    assert files["SHA256SUMS"].decode().splitlines() == [
        f"{sha256(files[key]).hexdigest()}  {key}" for key in sorted(files) if key != "SHA256SUMS"
    ]
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "research-doc" and manifest["files"] == sorted(files)
    assert manifest["version"] == __version__ and manifest["counts"] == v["counts"]
    return files


def parts(files):
    with ZipFile(io.BytesIO(files["research-plan.docx"])) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {
            "[Content_Types].xml",
            "_rels/.rels",
            "word/document.xml",
            "word/numbering.xml",
            "word/styles.xml",
            "word/footer.xml",
            "word/_rels/document.xml.rels",
        }
        return {name: ET.fromstring(z.read(name)) for name in z.namelist()}


def manuscript(files):
    return "".join(parts(files)["word/document.xml"].itertext())


def test_mixed_writing_static_markers_source_index_and_round_trip(service, tmp_path):
    book = Books(service, "PRIVATE_PROJECT")
    c = book.client
    refs = [r for r in book.before["literature"] if r["eligible"]["jcr"]][:2][::-1]
    assert len(refs) == 2
    book.post("/references", {"ids": [r["id"] for r in refs]})
    a = manual(book, title="离线 < 3 & O₂ > α　合成测试", doi="10.5555/" + "a" * 133)
    b = manual(
        book,
        title="A & B　多语言示例",
        date="2023-06",
        article_number="",
        pages="100-120",
        language="en",
    )
    manual(book, title="UNSELECTED_ONLY")
    p = select(book, b, a)
    before = disk(tmp_path)
    title = "水二聚体 X < Y & ΔE > 0"
    v = preview(c, book.path, title=title)
    assert v["counts"] == {"systems": 1, "references": 2, "bibliography": 2, "results": 0}
    assert v["expires_in"] == 600
    files = download(c, book.path, v, title=title)
    assert download(c, book.path, v, title=title) == files
    assert disk(tmp_path) == before
    text = manuscript(files)
    index = json.loads(files["index.json"])
    assert title in text and "已生成方案输入" in text and "未见" in text and index["title"] == title
    assert index["scope"]["scheme"] == "jcr" and index["scope"]["as_of"] == "2026-12-21"
    for group, code, expected in (("references", "R", refs), ("bibliography", "B", [b, a])):
        assert len(index[group]) == 2
        for i, row in enumerate(expected, 1):
            item = index[group][i - 1]
            mark = f"[{code}{i}]"
            assert item["marker"] == mark and item["position"] == i and item["group"] == group
            assert mark in text and item["record"]["title"] in text
            assert item["record"]["authors"] == row["authors"] and item["sources"]
            if group == "references":
                assert item["kind"] == "严格文献"
                evidence = item["evidence"]
                assert evidence["scie"] and evidence["in_window"] and evidence["locator"]
                for scheme in ("jcr", "cas"):
                    assert [r["rank"] for r in evidence["rankings"][scheme]] == [
                        r["rank"] for r in row["rankings"][scheme]
                    ]
                    for r in evidence["rankings"][scheme]:
                        assert str(r["year"]) in text and r["category"] in text and r["source"]
            else:
                assert "evidence" not in item
        for ext in ("enw", "ris"):
            raw = files[group + "." + ext].decode()
            assert " ·  · " not in raw
            assert raw.index(f"[{code}1]") < raw.index(f"[{code}2]")
            saved = bibliography.parse(raw)["records"]
            assert [r["title"] for r in saved] == [row["record"]["title"] for row in index[group]]
            assert [r["doi"] for r in saved] == [r["doi"] for r in expected]
            if group == "bibliography":
                assert saved[1]["article_number"] == "010301" and saved[1]["authors"] == a["authors"]
                assert saved[0]["date"] == "2023-06" and saved[1]["date"] == "2024-02-29"
                assert saved[0]["pages"] == "100-120" and saved[0]["language"] == "en"
    content = (
        text
        + str(v["sections"])
        + "".join(val.decode() for key, val in files.items() if not key.endswith(".docx"))
    )
    for hidden in (
        p["id"],
        "PRIVATE_PROJECT",
        "UNSELECTED_ONLY",
        p["systems"][0]["text"],
        BASIS,
        "不转出的研究标签",
        v["preview_id"],
    ):
        assert hidden not in content
    changes = {"include_references": False, "include_bibliography": False, "include_results": False}
    files = download(c, book.path, preview(c, book.path, **changes), **changes)
    assert "references.ris" not in files and "bibliography.enw" not in files
    assert "[R1]" not in manuscript(files) and "[B1]" not in manuscript(files)
    assert "本稿未附项目记录" in manuscript(files)
    assert not json.loads(files["index.json"])["scope"]["included"]["references"]


def test_alpb_shared_limits_appear_once_in_preview_and_document(service):
    desk = PairDesk(service)
    plan = next(p for p in desk.original["plans"] if p["id"] == desk.plan)
    shared = set(plan["tradeoffs"]) & set(plan["warnings"])
    assert len(shared) == 4
    view = preview(desk.c, desk.url, plan_id=desk.plan)
    sections = {s["heading"]: s["paragraphs"] for s in view["sections"]}
    text = manuscript(download(desk.c, desk.url, view, plan_id=desk.plan))
    assert "适用条件与限制" not in sections and "适用条件与限制" not in text
    for line in shared:
        assert sections["方法选择与取舍"].count(line) == text.count(line) == 1


def test_distinct_blockers_and_similar_warnings_survive_in_order(service):
    desk = PairDesk(service)
    plan = next(p for p in desk.original["plans"] if p["id"] == desk.plan)
    same = plan["tradeoffs"][0]
    unique = "请先提供完整坐标。"
    similar = same + "请另行核对离子参照。"
    variant = dict(plan, blockers=[same, unique], warnings=[unique, similar, same])
    sections = research_doc._design(desk.original, variant)
    assert sections[-1].heading == "适用条件与限制"
    assert sections[-1].paragraphs == [unique, similar]


def test_native_ooxml_no_code_links_templates_or_hidden_payload(service):
    c, url, p = start(service, "poscar", "cp2k-pbe")
    opts = {"plan_id": p["selected_plan_id"], "title": "硅 & ΔE < 5 meV　A > B"}
    view = preview(c, url, **opts)
    result = download(c, url, view, **opts)
    nodes = parts(result)
    for name, root in nodes.items():
        if name.endswith(".rels"):
            for child in root:
                assert not child.get("TargetMode")
                target = child.get("Target")
                assert target in {"word/document.xml", "styles.xml", "numbering.xml", "footer.xml"}
        if name != "word/footer.xml":
            assert not root.findall(".//" + W + "instrText")
    doc = nodes["word/document.xml"]
    assert "CP2K" in manuscript(result)
    assert nodes["word/footer.xml"].findtext(".//" + W + "instrText") == "PAGE"
    page = doc.find(".//" + W + "pgSz")
    assert [page.get(W + axis) for axis in ("w", "h")] == ["12240", "15840"]
    margin = doc.find(".//" + W + "pgMar")
    assert {margin.get(W + axis) for axis in ("top", "bottom", "left", "right")} == {"1440"}
    assert (
        doc.findall(".//" + W + "numPr")
        and nodes["word/numbering.xml"].find(".//" + W + "lvl") is not None
    )
    headers = doc.findall(".//" + W + "tblHeader")
    assert len(headers) == len(doc.findall(".//" + W + "tbl")) >= 1
    styles = nodes["word/styles.xml"]
    for key, size in (("Title", "36"), ("Heading1", "30"), ("Normal", "24")):
        style = styles.find(W + f"style[@{W}styleId='{key}']")
        assert style.find(".//" + W + "sz").get(W + "val") == size
        fonts = style.find(".//" + W + "rFonts")
        assert fonts.get(W + "ascii") == "Times New Roman" and fonts.get(W + "eastAsia") in (
            "宋体",
            "黑体",
        )
        assert style.find(".//" + W + "color").get(W + "val") == "000000"
    credit = doc.findall(f".//{W}pPr/{W}pStyle[@{W}val='Credit']/..")
    assert len(credit) == 3 and all(x.find(W + "keepLines") is not None for x in credit)
    assert all(x.find(W + "keepNext") is not None for x in credit[:-1])
    assert credit[-1].find(W + "keepNext") is None


def test_legacy_planning_only_and_skipped_groups(service, tmp_path):
    c, url, p = start(service, "description")
    path = tmp_path / p["id"] / "project.json"
    old = json.loads(path.read_bytes())
    old["version"] = "0.12.0"
    for key in ("curated", "selected_bibliography_ids", "search_history", "review_originals"):
        old.pop(key, None)
    path.write_text(json.dumps(old))
    before = disk(tmp_path)
    opts = {"plan_id": p["selected_plan_id"]}
    v = preview(c, url, **opts)
    assert v["ready"] is False and not v["counts"]["results"]
    files = download(c, url, v, **opts)
    assert "仅供规划" in manuscript(files)
    assert "已生成方案输入" not in manuscript(files)
    assert not any(
        "." in name and not name.startswith("software/") and name.endswith((".ris", ".enw"))
        for name in files
    )
    assert disk(tmp_path) == before


def test_trajectory_external_failure_and_no_local_claim(service, tmp_path):
    c, url, p = start(service, "xyz", PLAN)
    e = service[1]["trajectory_example"]
    submit(c, url + "/trajectory", text=e["text"], system_id=e["system_id"])
    p = submit(
        c, url + "/import", system_id="s1", text="PRIVATE_LOG\nError termination of Gaussian 09\n"
    )
    v = preview(c, url)
    assert v["counts"]["results"] == 2
    text = manuscript(download(c, url, v))
    assert "结构统计" in text and "外部导入" in text and "失败" in text
    assert "PRIVATE_LOG" not in text and "手工位移" not in text and "本机 Gaussian" not in text
    path = tmp_path / p["id"] / "project.json"
    changed = json.loads(path.read_bytes())
    changed["results"][-1]["status"] = "success"
    path.write_text(json.dumps(changed))
    assert c.post(url + ROUTE + "preview", json=QUERY).status_code == 409
    opts = {"include_results": False}
    assert "外部导入" not in manuscript(download(c, url, preview(c, url, **opts), **opts))


def test_saved_filter_independent_and_expiration(service, monkeypatch):
    book = Books(service)
    selected = next(r for r in book.before["literature"] if r["eligible"]["cas"])
    book.post("/references", {"ids": [selected["id"]], "scheme": "cas", "ranks": ["1", "2"]})
    v = preview(book.client, book.path)
    data = download(book.client, book.path, v)
    assert json.loads(data["index.json"])["scope"]["scheme"] == "cas"
    assert "按 中科院大类" in manuscript(data)
    monkeypatch.setattr(Clock, "day", date(2031, 1, 2))
    download(book.client, book.path, v, 409)
    assert book.client.post(book.path + ROUTE + "preview", json=QUERY).status_code == 409
    assert preview(book.client, book.path, include_references=False)["counts"]["references"] == 0


def test_scope_races_file_changes_and_session(service, tmp_path, monkeypatch):
    a, b = Books(service), Books(service)
    c = a.client
    v = preview(c, a.path)
    download(c, b.path, v, 409)
    for change in (
        {"title": "其他标题"},
        {"include_results": False},
        {"include_bibliography": False},
        {"include_references": False},
    ):
        download(c, a.path, v, 409, **change)
    newer = preview(c, a.path)
    download(c, a.path, v, 409)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4368)
    ) as another:
        another.headers["X-MolWeave-Token"] = another.get("/api/bootstrap").json()["token"]
        download(another, a.path, newer, 409)
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", -1)
        expired = preview(c, a.path)
        download(c, a.path, expired, 409)
    fresh = preview(c, a.path)
    data = tmp_path / a.id / "project.json"
    raw = data.read_bytes()
    obj = json.loads(raw)
    obj["name"] = "改名但不动时间戳"
    data.write_text(json.dumps(obj))
    download(c, a.path, fresh, 409)
    data.write_bytes(raw)
    deck = next(item for item in obj["files"] if item["kind"] == "gjf")
    file = tmp_path / a.id / "files" / deck["bundle"] / deck["path"]
    original = file.read_bytes()
    file.write_bytes(original[:-1] + b"*")
    download(c, a.path, fresh, 409)
    file.unlink()
    download(c, a.path, fresh, 409)
    file.write_bytes(original)
    submit(c, a.path + "/select", plan_id="hf-sto3g")
    download(c, a.path, fresh, 409)


def test_hold_project_claim_and_detect_out_of_band_edits(service, monkeypatch, tmp_path):
    a, b = Books(service), Books(service)
    c = a.client
    v = preview(c, a.path)
    enter, stop = Event(), Event()
    real = research_doc.document

    def paused(*args):
        enter.set()
        assert stop.wait(10)
        return real(*args)

    with ThreadPoolExecutor(max_workers=1) as pool, monkeypatch.context() as mp:
        mp.setattr(research_doc, "document", paused)
        f = pool.submit(download, c, a.path, v, 409)
        assert enter.wait(10)
        try:
            a.post("/bibliography", {"ids": []}, 409)
            b.post("/bibliography", {"ids": []})
            data = tmp_path / a.id / "project.json"
            data.write_bytes(data.read_bytes() + b"\n")
        finally:
            stop.set()
        f.result(timeout=10)
    assert preview(c, a.path)["title"] == "研究方案"


def test_permissions_types_and_no_disclosure(service, tmp_path):
    a = Books(service)
    c = a.client
    path = a.path + ROUTE + "preview"
    assert c.post(path, json=QUERY, headers={"X-MolWeave-Token": "bad"}).status_code == 403
    for extra in ({"Authorization": "bad"}, {"X-API-Key": "bad"}):
        assert c.post(path, json=QUERY, headers=extra).status_code == 422
    assert c.post(path + "?file=x", json=QUERY).status_code == 422
    for values in (
        {"title": "/private/tmp/PRIVATE"},
        {"title": "file:///PRIVATE"},
        {"title": "https://example.invalid"},
        {"title": "API_KEY=PRIVATE"},
        {"title": "C:\\PRIVATE"},
        {"title": "X\nY"},
        {"title": "\uffff"},
        {"title": "x" * 81},
        {"title": 3},
        {"include_results": 1},
        {"include_references": "true"},
        {"path": "PRIVATE"},
        {"include_bibliography": None},
        {"plan_id": "none", "url": "PRIVATE"},
    ):
        response = c.post(path, json=QUERY | values)
        assert response.status_code == 422 and "PRIVATE" not in response.text
    body = json.dumps(QUERY)
    for value, code in [(body[:-1] + ',"title":"dup"}', 422), (body + " " * 2048, 413)]:
        assert (
            c.post(path, content=value, headers={"Content-Type": "application/json"}).status_code
            == code
        )
    data = tmp_path / a.id / "project.json"
    saved = json.loads(data.read_bytes())
    saved["direction"] = "O 0.000 -1.0 2.22\nH 1 2 3"
    data.write_text(json.dumps(saved))
    assert c.post(path, json=QUERY).status_code == 409


def test_large_library_explicit_limit_no_silent_truncation(service):
    book = Books(service)
    body = {
        "source": "import",
        "format": "ris",
        "review_items": True,
        "text": "".join(
            f"TY  - JOUR\nAU  - Chen, A\nTI  - Synthetic structure {j}\nPY  - 2005\nJF  - Synthetic journal\nDO  - 10.5555/sample-{j}\nER  - \n\n"
            for j in range(201)
        ),
    }
    v = book.post("/literature/import/preview", body)
    rows = book.post(
        "/literature/import",
        {
            **body,
            "selected_indices": v["selected_indices"],
            "preview_id": v["preview_id"],
            "consent": True,
        },
    )["literature"]
    items = [r for r in rows if r["title"].startswith("Synthetic structure")]
    assert len(items) == 201
    select(book, *items)
    assert "200" in book.post(ROUTE + "preview", QUERY, 409)["error"]
    select(book, *items[1:])
    v = preview(book.client, book.path)
    assert v["counts"]["bibliography"] == 200
    files = download(book.client, book.path, v)
    assert "[B200]" in manuscript(files)
    assert len(bibliography.parse(files["bibliography.enw"].decode())["records"]) == 200


def test_synthetic_two_rankings_private_attestation_and_search_do_not_travel(service, monkeypatch):
    from molweave import literature
    from tests.core.test_discovery import Desk

    d = Desk(service)
    doi = "10.5555/fixture-research-doc"
    # A local substitute for a public source, not a scientific citation or real ranking.
    item = {
        "DOI": doi,
        "title": ["Synthetic carbonyl fixture"],
        "type": "journal-article",
        "container-title": ["Fixture Journal"],
        "author": [{"family": "Fixture"}],
        "published": {"date-parts": [[2026, 2, 1]]},
        "volume": "7",
        "page": "2-3",
    }
    monkeypatch.setattr(literature.online, "_request", lambda params: [item])
    p = d.send("/literature", d.query(terms=["PRIVATE-QUERY"], sources=["crossref"]))
    row = next(r for r in p["literature"] if r["doi"] == doi)
    chosen = {"ids": [row["id"]], "scheme": "jcr", "ranks": ["Q2"]}
    d.send("/references", chosen, 422)
    d.send(
        "/review",
        dict(
            d.plan,
            reference_id=row["id"],
            doi=doi,
            source_url="https://example.org/PRIVATE-NOTE",
            locator="PRIVATE-LOCATOR",
            method="wB97XD",
            basis="6-31++G(d,p)",
            relevance="PRIVATE-COMMENT",
            confirmed=True,
        ),
    )
    header = "journal,issn,year,category,rank,source,index,index_source,jif\n"
    for scheme, fields in (("jcr", "2025,Synthetic A,Q2"), ("cas", "2023,Synthetic B,1")):
        d.send(
            "/rankings",
            {
                "scheme": scheme,
                "trusted": True,
                "text": header + f"Fixture Journal,,{fields},PRIVATE-TABLE,SCIE,PRIVATE-INDEX,\n",
            },
        )
    d.send("/references", chosen)
    v = preview(d.client, d.base)
    files = download(d.client, d.base, v)
    index = json.loads(files["index.json"])
    method = index["references"][0]["evidence"]
    assert method["evidence_type"] == "user" and method["locator"] == "仅本机显示"
    assert {k: [r["year"] for r in ranks] for k, ranks in method["rankings"].items()} == {
        "jcr": [2025],
        "cas": [2023],
    }
    assert method["rankings"]["jcr"][0]["saved_match"] is True
    assert method["rankings"]["cas"][0]["saved_match"] is False
    text = manuscript(files)
    assert "用户核对原文" in text and "用户受信表" in text
    assert "PRIVATE" not in (
        str(v) + text + "".join(value.decode() for k, value in files.items() if not k.endswith(".docx"))
    )
    d.send("/references", {**chosen, "ids": []})
    download(d.client, d.base, v, 409)


def test_frontier_receipt_is_replayed_on_download_and_can_be_excluded(service, tmp_path, monkeypatch):
    import sys

    from molweave.compute import _frontier
    from tests.compute.test_frontier import replay
    from tests.core import test_frontier

    monkeypatch.setenv(test_frontier.ENV, sys.executable)
    monkeypatch.setattr(_frontier, "execute", replay)
    c, path = test_frontier.setup_case(service, test_frontier.HF)
    run = test_frontier.replay_job(c, path)
    monkeypatch.delenv(test_frontier.ENV)
    url = path.removesuffix("/frontier/")
    q = {"plan_id": test_frontier.HF}
    v = preview(c, url, **q)
    assert v["counts"]["results"] == 1
    files = download(c, url, v, **q)
    text = manuscript(files)
    assert "前线轨道" in text and "eV" in text and run["run_id"][:12] in text
    assert not any(n.endswith(".cube") for n in files)
    path = next(tmp_path.rglob("lumo.cube"))
    path.write_bytes(b"not a scientific source")
    download(c, url, v, 409, **q)
    q["include_results"] = False
    v = preview(c, url, **q)
    assert v["counts"]["results"] == 0
    assert "LUMO" not in manuscript(download(c, url, v, **q))


def test_invalid_structure_or_deceptive_project_does_not_produce_a_document(service, tmp_path):
    book = Books(service)
    c = book.client
    path = tmp_path / book.id / "project.json"
    original = json.loads(path.read_bytes())
    v = preview(c, book.path)
    for field, value in [
        ("schema_version", True),
        ("version", "0.999.0"),
        ("id", "0" * 32),
        ("direction", "file:///private/path"),
        ("direction", "水分子 \ufffe"),
        ("plans", original["plans"] * 2),
    ]:
        path.write_text(json.dumps({**original, field: value}))
        assert c.post(book.path + ROUTE + "preview", json=QUERY).status_code == 409
        download(c, book.path, v, 409)
    path.write_text(json.dumps(original)[:-1] + ',"direction":"changed"}')
    download(c, book.path, v, 409)
