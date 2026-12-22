"""Offline mutation checks on release assertions, without installing an engine or making requests."""

import runpy
from pathlib import Path

import pytest

HERE = Path(__file__).parent


def test_precision_profile(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    check = runpy.run_path(str(HERE / "xtb_refine.py"))["profile"]
    old = {"force_threshold_eh_bohr": 0.0005, "max_steps": 80, "max_evaluations": 161}
    check(old, "standard", legacy=True)
    standard = {**old, "precision": "standard", "accuracy": 0.1}
    tight = {
        "precision": "tight",
        "accuracy": 0.0001,
        "force_threshold_eh_bohr": 0.00001,
        "max_steps": 200,
        "max_evaluations": 401,
    }
    check(standard, "standard")
    check(tight, "tight")
    for key, value in tight.items():
        with pytest.raises(AssertionError):
            check({**tight, key: standard[key]}, "tight")
        with pytest.raises(AssertionError):
            check({**standard, key: value}, "standard")
    for field in ("precision", "accuracy"):
        with pytest.raises(AssertionError):
            check({**old, field: standard[field]}, "standard", legacy=True)


@pytest.mark.parametrize(
    "upstream,size,selector,position",
    [
        ("crossref", "rows", "offset", 63),
        ("openalex", "per_page", "page", 10),
        ("doaj", "pageSize", "page", 10),
    ],
)
def test_page_url(upstream, size, selector, position):
    check = runpy.run_path(str(HERE / "project_guards.py"))["check_page_url"]
    params = {size: 7, selector: position}
    url = f"https://example.invalid/?{size}=7&{selector}={position}"
    query = {"upstream": upstream, "url": url, "params": params}
    check(query, 10, 7)
    for wrong in (
        {"url": url + f"&{selector}=1"},
        {"url": url.replace(f"{size}=7", f"{size}=8")},
        {"url": url.replace("https:", "http:")},
        {"params": {**params, selector: 1}},
    ):
        with pytest.raises(AssertionError):
            check({**query, **wrong}, 10, 7)
