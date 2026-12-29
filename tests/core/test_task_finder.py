"""The finder is served as a local asset. Searches and project values stay in memory."""

from hashlib import sha256

from molweave import __version__
from molweave.attribution import CREDIT, SOURCE, TERMS
from molweave.server import STUDY_ROUTES, TASK_FINDER, WEB


def test_task_finder_serves_code_only(service, tmp_path):
    client, _ = service

    def files():
        return {
            f.relative_to(tmp_path): sha256(f.read_bytes()).digest()
            for f in tmp_path.rglob("*")
            if f.is_file()
        }

    before = files()
    for url, path in [
        ("/assets/task-finder.mjs", TASK_FINDER),
        ("/assets/study-routes.mjs", STUDY_ROUTES),
        ("/assets/finder.js", WEB / "assets" / "finder.js"),
        ("/assets/study-routes.js", WEB / "assets" / "study-routes.js"),
    ]:
        response = client.get(url)
        assert response.status_code == 200 and response.content == path.read_bytes()
        assert "javascript" in response.headers["content-type"]
        assert "no-store" in response.headers["cache-control"]
        for forbidden in (
            "fetch(",
            "XMLHttpRequest",
            "sessionStorage",
            "localStorage",
            "indexedDB",
            "URLSearchParams",
            "location.",
            "history.",
            "console.",
            "eval(",
            "WebSocket",
            "sendBeacon",
            "postMessage",
            ".click(",
        ):
            assert forbidden not in response.text
    assert files() == before


def test_finder_index_has_no_dom_or_runtime_hooks():
    index = TASK_FINDER.read_text(encoding="utf-8")
    for entry in ("document.", "window.", "import(", "globalThis.", "process."):
        assert entry not in index
    ui = (WEB / "assets" / "finder.js").read_text(encoding="utf-8")
    assert "import('/assets/task-finder.mjs')" in ui


def test_offline_routes_require_no_browser_and_credit_the_current_release():
    module = STUDY_ROUTES.read_text(encoding="utf-8")
    for fixed in (f"export const version = '{__version__}'", SOURCE, CREDIT, TERMS):
        assert fixed in module
    for entry in (
        "document.",
        "window.",
        "globalThis.",
        "import(",
        "import ",
        "process.",
        "navigator.",
        "/api/",
        "innerHTML",
    ):
        assert entry not in module
    assert module.count("https://") == 1  # attribution only
