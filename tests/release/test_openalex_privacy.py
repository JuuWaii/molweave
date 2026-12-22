"""Offline negative controls for the portable privacy checks, with synthetic values only."""

import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def privacy():
    return runpy.run_path(str(Path(__file__).with_name("openalex_privacy.py")))


def test_requires_offline_guard(privacy):
    with pytest.raises(RuntimeError, match="audited"):
        privacy["check"](SimpleNamespace(audited=False), {}, None)


def test_preview_binding(privacy):
    sources = ["cnjournals", "crossref", "openalex"]
    view = {
        "preview_id": "TEST-PREVIEW-ONLY",
        "use_openalex_key": True,
        "sources": sources,
        "openalex_sources": ["cnjournals", "openalex"],
        "warnings": ["仅向 OpenAlex 发送本次密钥"],
        "queries": [
            {"source": s, "upstream": u, "url": f"https://api.{u}.org/works", "params": {}}
            for s, u in zip(sources, ["openalex", "crossref", "openalex"], strict=True)
        ],
    }
    check = privacy["check_preview"]
    check(view, sources, True)
    for change in (
        {"openalex_sources": ["openalex"]},
        {"openalex_sources": sources},
        {"use_openalex_key": False},
        {"openalex_api_key": None},
        {"warnings": []},
    ):
        with pytest.raises(AssertionError):
            check(dict(view, **change), sources, True)
    for change in (
        {"params": {"api_key": "TEST"}},
        {"url": "https://wrong.invalid/"},
        {"upstream": "other"},
    ):
        queries = [dict(view["queries"][0], **change), *view["queries"][1:]]
        with pytest.raises(AssertionError):
            check(dict(view, queries=queries), sources, True)


def test_saved_state_and_logs(privacy, tmp_path):
    folder = tmp_path / "实验 数据" / "TEST"
    folder.mkdir(parents=True)
    data = folder / "project.json"
    log = tmp_path / "restart.log"
    project = {"id": "TEST"}
    check = privacy["check_files"]
    marker = privacy["MARKER"].encode()
    data.write_bytes(b'{"sources":["openalex"]}')
    log.write_bytes(b"QA_SOCKET_AUDIT_ACTIVE")
    check(tmp_path, project)
    for leak in (b'{"use_openalex_key":true}', b'{"openalex_api_key":null}', marker.lower()):
        data.write_bytes(leak)
        with pytest.raises(AssertionError):
            check(tmp_path, project)
    data.write_bytes(b"{}")
    log.write_bytes(b"Authorization: Bearer " + marker)
    with pytest.raises(AssertionError):
        check(tmp_path, project)
