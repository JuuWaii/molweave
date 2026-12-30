"""Synthetic citations only. A local comparison never authorizes import, access or a write."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import format_datetime
from hashlib import sha256
from http.client import HTTPConnection
from threading import Event

import pytest

from molweave import bibliography, doi_finder
from molweave.consent import Previews
from molweave.curation._fields import project_fields
from molweave.literature import doi_file, online
from tests.core import test_doi_finder as net
from tests.core.test_byline_review import get_bytes
from tests.core.test_instances import request, server
from tests.core.test_library import PLAN, Books
from tests.core.test_report_check import inspect, original, unpack

PREVIEW = "/doi-finder/file-preview"
APPLY = "/doi-finder/file-apply"
DOI = "10.5555/mw-synthetic-100"
EXTRA = "10.5555/other-translation"
PRIVATE = "LOCAL-ATTACHMENT-DO-NOT-RETAIN"
ISSN = "0378-5955"
OTHER = "1050-124X"
EN = "IR model for CO on the oxide"
TITLE = net.TITLE


def ris(
    title=TITLE,
    *,
    doi=DOI,
    journal=net.LOCAL["journal"],
    pages="52",
    extra="",
    authors="AU  - 合成甲\nAU  - 合成乙",
):
    return f"""TY  - JOUR
TI  - {title}
JF  - {journal}
{authors}
PY  - 2025
VL  - 83
IS  - 3
SP  - {pages}
DO  - {doi}
N1  - {PRIVATE}
L1  - file:///tmp/{PRIVATE}
AB  - {PRIVATE}
{extra}
ER  -
"""


TAGGED = f"""%0 Journal Article
%A 合成甲
%A 合成乙
%T {TITLE}
%J 教学材料刊
%D 2025
%V 83
%N 3
%P 52–61
%R https://doi.org/{DOI.upper()}
%Z {PRIVATE}
"""
BIB = f"""@article{{{PRIVATE},
   title = {{{{CO}} 在氧化物上的吸附模型}}, author={{合成甲 and 合成乙}},
   journal = "教学材料刊", year=2025, volume=83, number=3,
   pages = {{52--61}}, doi = {{{DOI}}}, file = {{/tmp/{PRIVATE}}}
}}
"""
SKIP = "TY  - JOUR\nTI  - 没有年份和期刊\nER  -\n"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(online, "HTTPSConnection", lambda *a, **k: pytest.fail("unexpected network"))


def context(d, ref):
    return {"updated_at": d.project()["updated_at"], "plan_id": PLAN, "reference_id": ref["id"]}


def preview(d, base, text, fmt="auto"):
    return d.post(PREVIEW, dict(base, format=fmt, text=text))


def choice(base, v, pos=1, *, identifier=DOI, translated=False):
    return dict(
        base,
        format=v["format"],
        source_sha256=v["source_sha256"],
        result_id=v["result_id"],
        position=pos,
        doi=identifier,
        reviewed=True,
        translation_reviewed=translated,
    )


def compare(text, **changes):
    ref = dict(net.LOCAL, id="demo")
    ref.update(changes)
    return doi_file.results(text, "auto", ref, project_fields(ref), set())


def first(text, **changes):
    return compare(text, **changes)["items"][0]


def test_mixed_positions_count_original_lines_identity_and_ignored_text(service, tmp_path, caplog):
    d = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    source = tmp_path / d.id / "project.json"
    before = source.read_bytes()
    text = (
        SKIP
        + ris(doi="")
        + ris(doi="DOI: " + DOI.upper())
        + ris(pages="52-61")
        + ris(doi=EXTRA).replace("PY  - 2025", "PY  - 2024")
    )
    raw = "\ufeff" + text.replace("\n", "\r\n")
    v = preview(d, base, raw)
    assert v["format"] == "ris" and v["provider"] == "local"
    assert v["reference_id"] == ref["id"] and v["source_sha256"] == sha256(raw.encode()).hexdigest()
    assert v["returned"] == 5 and [s["position"] for s in v["skipped"]] == [1, 2]
    assert "年份" in v["skipped"][0]["reason"] and "DOI" in v["skipped"][1]["reason"]
    assert [r["position"] for r in v["items"]] == [3, 4, 5]
    a, b, c = v["items"]
    assert a["can_apply"] and b["can_apply"] and not c["can_apply"]
    assert not a["requires_translation"] and a["doi"] == b["doi"] == DOI
    assert a["url"] == "https://doi.org/" + DOI
    assert a["start_line"] == len((SKIP + ris(doi="")).splitlines()) + 1
    assert a["end_line"] == a["start_line"] + len(ris().splitlines()) - 1
    assert "同一 DOI" in str(a["warnings"]) and "多个 DOI" in str(b["warnings"])
    assert "年份" in c["blocked_reason"]
    assert len(a["checks"]) == 10 and a["checks"][8]["original"] == "合成甲 / 合成乙"
    assert a["checks"][6]["status"] == "partial" and b["checks"][6]["status"] == "same"
    assert a["checks"][-1]["candidate"] == DOI and not a["checks"][-1]["original"]
    assert PRIVATE not in str(v) + caplog.text and "/tmp" not in str(v)
    picked = choice(base, v, 4)
    assert d.post(APPLY, picked) == {"reference_id": ref["id"], "position": 4, "doi": DOI}
    d.post(APPLY, picked, 409)
    assert source.read_bytes() == before


@pytest.mark.parametrize(("kind", "text"), [("ris", ris()), ("endnote", TAGGED), ("bibtex", BIB)])
def test_explicit_and_detected_formats_remain_read_only(service, text, kind):
    d = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    old = d.project()
    for fmt in ("auto", kind):
        data = bibliography.decode_text(text.encode("gb18030"))
        v = preview(d, base, data, fmt)
        assert v["format"] == kind and v["returned"] == 1 and not v["skipped"]
        assert v["items"][0]["can_apply"] and PRIVATE not in str(v)
        assert d.post(APPLY, choice(base, v))["doi"] == DOI
    assert d.project() == old


def test_language_requires_additional_confirmation_without_proving_equivalence(service):
    d = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    text = ris(EN, authors="AU  - Jia, H\nAU  - Yi, H")
    v = preview(d, base, text)
    (item,) = v["items"]
    assert item["can_apply"] and item["requires_translation"]
    assert item["checks"][0]["status"] == "different" and item["checks"][8]["status"] == "different"
    assert item["checks"][2]["status"] == "missing" and "核对" in item["checks"][0]["note"]
    wrong = choice(base, v)
    d.post(APPLY, wrong, 403)
    d.post(APPLY, dict(wrong, translation_reviewed=True), 409)
    v = preview(d, base, text)
    assert d.post(APPLY, choice(base, v, translated=True))["doi"] == DOI
    assert not d.project()["curated"]
    # A trusted catalogue alias links the two journal names, not the article titles.
    alias = first(ris(EN, journal="Acta Physica Sinica"), journal="物理学报")
    assert alias["requires_translation"] and "目录" in alias["checks"][1]["note"]
    reverse = first(ris(), title=EN)
    assert reverse["can_apply"] and reverse["requires_translation"]
    cross = ris(EN, journal="Teaching Journal", extra="SN  - " + ISSN)
    assert first(cross, issn=ISSN)["requires_translation"]
    assert not first(cross)["can_apply"] and not first(cross, issn=OTHER)["can_apply"]


@pytest.mark.parametrize(
    ("text", "original", "reason"),
    [
        (ris(TITLE.replace("CO", "Co")), {}, "题名"),
        (ris("CO₃ 在氧化物上的吸附模型"), {}, "题名"),
        (ris("Co(III) 配合物"), {"title": "Co(II) 配合物"}, "题名"),
        (ris("Co on a surface"), {"title": "ＣＯ 在表面的相互作用"}, "标记"),
        (ris("Co(Ⅲ) in a model oxide"), {"title": "Co（Ⅱ）配合物"}, "标记"),
        (ris("Cl on an oxide"), {"title": "Cl- 表面模型"}, "标记"),
        (ris("Co(I) in a model oxide"), {"title": "Co(II) 表面示例"}, "标记"),
        (ris("CO on a model for case 3"), {"title": "CO 表面示例 2"}, "编号"),
        (ris(EN.replace("CO", "Co")), {}, "化学式"),
        (ris(EN.replace("CO", "CO2")), {}, "化学式"),
        (ris("CO samples 2"), {"title": "CO samples 1"}, "题名"),
        (ris(journal="材料教学刊"), {}, "刊名"),
        (ris(extra="SN  - " + ISSN), {"issn": OTHER}, "ISSN"),
        (ris(extra="SN  - 0378-5956"), {}, "冲突"),
        (ris(extra="SN  - 0378-5955\nSN  - 1234"), {}, "冲突"),
        (ris(extra="A1  - 另一署名"), {}, "冲突"),
        (ris(extra="T2  - 另一刊物"), {}, "冲突"),
        (ris().replace("VL  - 83", "VL  - 38"), {}, "卷号"),
        (ris(extra="VL  - 39"), {}, "冲突"),
        (ris(extra="IS  - 4"), {}, "冲突"),
        (ris(extra="SP  - 42"), {}, "冲突"),
        (ris(extra="DA  - 2021/09/11"), {}, "冲突"),
        (ris().replace("PY  - 2025", "PY  - 2024"), {}, "年份"),
        (ris().replace("IS  - 3", "IS  - 1"), {}, "期号"),
        (ris().replace("VL  - 83", ""), {}, "卷号"),
        (ris(authors="AU  - 合成乙\nAU  - 合成甲"), {}, "作者"),
        (ris(authors="AU  - 合成甲 / 合成乙"), {}, "作者"),
        (ris(pages="52-60"), {}, "范围"),
        (ris(pages="53"), {}, "首页"),
        (ris(pages="", extra="C7  - 52"), {}, "文章号"),
        (ris(extra="C7  - a9"), {"article_number": "a8"}, "文章号"),
        (ris(EN, pages=""), {}, "缺少"),
    ],
)
def test_explicit_conflicts_and_insufficient_evidence(text, original, reason):
    row = first(text, **original)
    assert reason in row["blocked_reason"] and not row["can_apply"] and not row["requires_translation"]


def test_duplicate_and_competing_identifiers_do_not_pick_a_winner(service):
    d = Books(service)
    base = context(d, net.imported(d))
    for second in (ris(doi=EXTRA), ris(EN, doi=EXTRA), ris(pages="51-61"), ris(extra="SP  - 123")):
        v = preview(d, base, ris() + second)
        assert v["returned"] == 2
        assert all(not r["can_apply"] and "DOI" in r["blocked_reason"] for r in v["items"])
        d.post(APPLY, choice(base, v), 409)
    d.save({"fields": dict(net.LOCAL, title="另一条教学记录", doi=DOI), "basis": "虚构课堂练习"})
    base = dict(base, updated_at=d.project()["updated_at"])
    v = preview(d, base, ris())
    assert "已有" in v["items"][0]["blocked_reason"]
    d.post(APPLY, choice(base, v), 409)


def test_article_number_as_its_own_field_and_first_page_in_either_direction():
    original = {"article_number": "e002", "pages": ""}
    for text in (
        ris(pages="", extra="C7  - e002"),
        TAGGED.replace("%P 52–61", "%] e002"),
        *(
            BIB.replace("pages = {52--61}", key + "={e002}")
            for key in ("eid", "articlenumber", "article-number", "article_number")
        ),
    ):
        r = first(text, **original)
        assert r["article_number"] == "e002" and not r["pages"] and r["can_apply"]
        assert r["checks"][7]["status"] == "same" and r["issue"] == "3"
    assert not first(BIB.replace("pages = {52--61}", "eid={e002}, article-number={e003}"), **original)[
        "can_apply"
    ]
    t = first(TAGGED, pages="52")
    assert t["can_apply"] and t["checks"][6]["status"] == "partial"
    assert first(ris(extra="EP  - 61"))["can_apply"]
    assert (
        first(ris(authors=""))["can_apply"]
        and first(ris(authors=""))["checks"][8]["status"] == "missing"
    )


@pytest.mark.parametrize("corrected", [False, True])
def test_manual_and_corrected_copy_keep_selections_and_input(service, corrected):
    d = Books(service)
    form = {"fields": net.LOCAL, "basis": "线下合成题录原刊页码练习"}
    if corrected:
        original_ref = net.imported(d)
        form.update(reference_id=original_ref["id"])
    (book,) = d.save(form)["curated"]
    d.post("/bibliography", {"ids": [book["id"]]})
    before = d.project()
    base = context(d, book)
    got = d.post(APPLY, choice(base, preview(d, base, TAGGED)))
    assert got["doi"] == DOI and d.project() == before
    if corrected:
        d.post(PREVIEW, dict(context(d, original_ref), text=ris(), format="auto"), 409)
    form = {"fields": dict(net.LOCAL, doi=DOI), "reference_id": book["id"], "basis": "人工复核示范"}
    saved = d.save(form)
    updated = saved["curated"][-1]
    assert updated["curation"]["original"]["doi"] == "" and updated["pages"] == "52-61"
    assert book == saved["curated"][0] and not saved["selected_bibliography_ids"]
    d.post(PREVIEW, dict(context(d, updated), text=ris(), format="auto"), 422)


def test_local_choices_are_atomic_bounded_and_mode_specific(service, monkeypatch, tmp_path):
    d = Books(service)
    other = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    elsewhere = context(other, net.imported(other))
    before = d.project()

    def latest():
        return choice(base, preview(d, base, SKIP + ris()), 2)

    def revoke(ticket):
        return d.client.post(d.path + net.REVOKE, json={"preview_id": ticket}).status_code

    good = latest()
    other.post(APPLY, good | elsewhere, 409)
    assert d.post(APPLY, good)["doi"] == DOI
    good = latest()
    assert revoke(good["result_id"]) == 200
    d.post(APPLY, good, 409)
    with monkeypatch.context() as mp:
        mp.setattr(Previews, "TTL", 0)
        expired = latest()
    d.post(APPLY, expired, 409)
    for change, status in [
        ({"reviewed": False}, 403),
        ({"translation_reviewed": True}, 409),
        ({"position": 1}, 409),
        ({"position": 501}, 422),
        ({"position": True}, 422),
        ({"doi": EXTRA}, 409),
        ({"format": "endnote"}, 409),
        ({"source_sha256": "0" * 64}, 409),
        ({"updated_at": "yesterday"}, 409),
        ({"plan_id": "elsewhere"}, 409),
        ({"text": ris()}, 422),
        ({"source_sha256": "bad"}, 422),
    ]:
        good = latest()
        d.post(APPLY, good | change, status)
        d.post(APPLY, good, 409)
    good = latest()
    newer = latest()
    d.post(APPLY, good, 409)
    assert revoke(good["result_id"]) == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(
            pool.map(lambda _: d.client.post(d.path + APPLY, json=newer).status_code, range(2))
        )
        assert sorted(replies) == [200, 409]
    good = latest()
    online_preview = net.confirm(d, net.target(d, ref))
    d.post(APPLY, good, 409)
    good = latest()
    d.post(net.SEARCH, online_preview, 409)
    d.post(net.APPLY, net.pick(net.target(d, ref), good, 2, DOI), 409)
    d.post(APPLY, good, 409)
    good = latest()
    assert d.project() == before
    d.post("/bibliography", {"ids": [ref["id"]]})
    d.post(APPLY, good, 409)
    base = context(d, ref)
    good = latest()
    root = tmp_path / d.id / "project.json"
    project = json.loads(root.read_bytes())
    next(row for row in project["literature"] if row["id"] == ref["id"])["pages"] = "52-68"
    root.write_text(json.dumps(project), encoding="utf-8")
    d.post(APPLY, good, 409)


def test_old_network_response_cannot_supplant_local_preview(service, monkeypatch):
    d = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    started = Event()
    release = Event()

    def slow(*_args):
        started.set()
        assert release.wait(10)
        return net.response(net.deposit())

    monkeypatch.setattr(online, "_json_request", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = net.confirm(d, net.target(d, ref))
        result = pool.submit(d.client.post, d.path + net.SEARCH, json=old)
        try:
            assert started.wait(10)
            view = preview(d, base, BIB)
        finally:
            release.set()
        reply = result.result(timeout=10)
        assert reply.status_code == 409 and net.DOI not in reply.text
    assert d.post(APPLY, choice(base, view))["doi"] == DOI


def test_invalid_files_limits_sensitive_fields_and_no_fallback(service, caplog):
    d = Books(service)
    base = context(d, net.imported(d))
    form = dict(base, format="auto", text=ris())
    for invalid in (
        {"text": "\0" + ris()},
        {"text": "PK\x03\x04" + ris()},
        {"text": '{"title":"example"}'},
        {"text": "@preamble{bad}" + BIB},
        {"text": ris() + TAGGED},
        {"text": ris() * 501},
        {"text": "s" * 2_000_001},
        {"format": "bibtex"},
        {"text": ""},
        {"text": PRIVATE},
        {"text": "\ud800"},
        {"text": "\ufeff\n  "},
        {"format": "wos"},
        {"plan_id": False},
        {"url": "https://example.invalid/" + PRIVATE},
        {"name": PRIVATE},
    ):
        # Serialize escapes directly, including deliberately broken Unicode.
        response = d.client.post(
            d.path + PREVIEW,
            content=json.dumps(form | invalid),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422 and PRIVATE not in response.text
    c = d.client
    for suffix, headers, status in [
        ("?filename=bad", {}, 422),
        ("", {"Authorization": "Bearer " + PRIVATE}, 422),
        ("", {"X-MolWeave-Token": "bad"}, 403),
        ("", {"Content-Disposition": "attachment"}, 422),
        ("", {"X-MolWeave-Path": PRIVATE}, 422),
        ("", {"Content-Length": str(doi_finder.FILE_LIMIT + 1)}, 413),
    ]:
        assert c.post(d.path + PREVIEW + suffix, json=form, headers=headers).status_code == status
    repeated = json.dumps(form)[:-1] + ', "format": "auto"}'
    assert (
        c.post(
            d.path + PREVIEW, content=repeated, headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    for bad in (
        ris(doi="10.5555/../" + PRIVATE),
        ris(doi="10.5555/tmp/" + PRIVATE),
        ris(doi="10.5555/secret.pdf"),
        ris(extra="DO  - " + EXTRA),
        ris("https://example.invalid/" + PRIVATE),
        ris("file:///tmp/" + PRIVATE),
        ris("<script>" + PRIVATE + "</script>"),
        ris("password=" + PRIVATE),
        ris().replace("JOUR", "BOOK"),
        ris(authors=("AU  - 署名甲\n" * 101)),
    ):
        v = preview(d, base, bad)
        assert v["returned"] == len(v["skipped"]) == 1 and not v["items"] and PRIVATE not in str(v)
        d.post(APPLY, choice(base, v), 409)
    full = preview(d, base, SKIP * 499 + ris())
    assert len(full["skipped"]) == 499 and full["items"][0]["position"] == 500
    assert d.post(APPLY, choice(base, full, 500))["doi"] == DOI
    assert PRIVATE not in caplog.text and PRIVATE not in str(d.project())


def test_loopback_apply_only_doi_restart_and_existing_export(service, tmp_path):
    d = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    stored = tmp_path / d.id / "project.json"
    prior = stored.read_bytes()
    text = SKIP + ris(EN)
    with server(tmp_path, tmp_path / "server.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        view = request(port, d.path + PREVIEW, {**base, "text": text, "format": "auto"}, token)
        stale = choice(base, view, 2, translated=True)
    with server(tmp_path, tmp_path / "next.log") as (_, port):
        token = request(port, "/api/bootstrap")["token"]
        peer = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            peer.request(
                "POST",
                d.path + APPLY,
                json.dumps(stale).encode(),
                {"Content-Type": "application/json", "X-MolWeave-Token": token},
            )
            assert peer.getresponse().status == 409
        finally:
            peer.close()
        view = request(port, d.path + PREVIEW, {**base, "text": text, "format": "auto"}, token)
        assert view["result_id"] != stale["result_id"]
        picked = request(port, d.path + APPLY, choice(base, view, 2, translated=True), token)
        assert picked == {"reference_id": ref["id"], "position": 2, "doi": DOI}
        assert stored.read_bytes() == prior
    form = {
        "reference_id": ref["id"],
        "fields": dict(net.LOCAL, doi=picked["doi"]),
        "basis": "按教学原刊示例核对题名和完整页码",
    }
    plan = d.post("/curation/preview", form)
    d.post("/curation/save", dict(form, preview_id=plan["preview_id"], confirmed=False), 403)
    assert prior == stored.read_bytes()
    p = d.save(form)
    (book,) = p["curated"]
    assert not any(book[k] for k in ("verified", "method_verified", "scie"))
    assert book["rankings"] == {"jcr": [], "cas": []} and not p["selected_bibliography_ids"]
    assert json.loads(stored.read_bytes())["literature"] == json.loads(prior)["literature"]
    d.post("/bibliography", {"ids": [book["id"]]})
    package = original(d.client, d.path)
    assert inspect(d.client, package)["counts"]["bibliography"] == 1
    files = unpack(package)
    for secret in (PRIVATE, EN, view["result_id"], view["source_sha256"]):
        assert secret not in stored.read_text("utf-8") and all(
            secret.encode() not in b for b in files.values()
        )
    with server(tmp_path, tmp_path / "exports.log") as (_, port):
        assert request(port, d.path)["curated"] == [book]
        for ext in ("ris", "enw", "csl.json"):
            binary = get_bytes(port, d.path + "/bibliography." + ext)
            assert files["bibliography/bibliography." + ext] == binary
            if ext == "csl.json":
                (row,) = json.loads(binary)
                assert (row["DOI"], row["page"], row["title"]) == (DOI, "52-61", TITLE)
            else:
                (row,) = bibliography.parse(binary.decode())["records"]
                assert row["doi"] == DOI and all(row[k] == v for k, v in net.LOCAL.items())
    for log in tmp_path.glob("*.log"):
        assert PRIVATE.encode() not in log.read_bytes()


def test_timeout_rate_limit_local_time_and_no_retry(service, monkeypatch):
    d = Books(service)
    ref = net.imported(d)
    base = context(d, ref)
    body = net.target(d, ref)
    headers = {}
    calls = []
    status = 429

    class Connection:
        sock = None

        def __init__(self, host, timeout):
            assert host == "api.crossref.org" and timeout <= 10

        def request(self, *args, **kwargs):
            calls.append(args)

        def getresponse(self):
            if isinstance(status, Exception):
                raise status
            return self

        def read1(self, *args):
            pytest.fail("remote error body must not be read")

        def close(self):
            pass

    Connection.headers = headers
    Connection.status = property(lambda self: status)
    monkeypatch.setattr(online, "HTTPSConnection", Connection)

    def fail():
        count = len(calls)
        req = net.confirm(d, body)
        result = d.post(net.SEARCH, req, 502)
        d.post(net.SEARCH, req, 409)
        assert (
            PRIVATE not in str(result) and "自动重试" in result["error"] and "本机" in result["error"]
        )
        assert len(calls) == count + 1
        return result

    for value in (
        None,
        PRIVATE,
        "-1",
        "9999999",
        "0",
        "121",
        format_datetime(datetime.now(UTC) + timedelta(seconds=120), usegmt=True),
    ):
        headers.clear()
        if value is not None:
            headers["Retry-After"] = value
        response = fail()
        assert "限流" in response["error"]
        if value in (None, PRIVATE, "-1", "9999999"):
            assert set(response) == {"error"} and "本机时间" not in response["error"]
        else:
            wait = response["retry_after_seconds"]
            assert wait == int(value) if value.isnumeric() else 0 < wait <= 120
            at = datetime.fromisoformat(response["retry_at"]).astimezone()
            assert (
                f"{wait} 秒" in response["error"] and f"{at:%Y-%m-%d %H:%M:%S %z}" in response["error"]
            )
    Connection.headers = Message()
    Connection.headers["Retry-After"] = "11"
    Connection.headers["Retry-After"] = "22"
    assert set(fail()) == {"error"}
    for status in (408, 504, TimeoutError(PRIVATE)):
        assert "超时" in fail()["error"]
    # File comparison is still available after failure, with no extra dispatch.
    count = len(calls)
    assert preview(d, base, ris())["items"][0]["can_apply"] and len(calls) == count
