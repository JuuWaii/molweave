"""A portable single-page citation trail. No project data, credentials or outgoing lookups."""

from __future__ import annotations

import json
from datetime import datetime
from hashlib import sha256

from . import __version__, schema_versions
from .attribution import AUTHOR, LICENSE, NAME, SOURCE
from .literature import citing

KIND = "citing-works"
FILE_LIMIT = 128 * 1024
BAD_FILE = (
    "请打开 0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 “谁引用了它”下载的单页 JSON 原件（最多 128 KiB）。"
    "请勿混用合成示例、参考文献追溯、题录文件或经改写的清单。"
)
# The page is immutable. Only the reader's selection may change after the query.
CONDITIONS = ("doi", "date_from", "date_to", "page", "limit", "work_type")
_FIELDS = set(CONDITIONS) | {"work_id", "total", "provided", "counts", "items", "warnings"}
_HEADER = {
    "kind": KIND,
    "source": "openalex",
    "schema_version": 1,
}
# Schema 1 reports follow the producing version, even after reopening and downloading.
_VERSIONS = schema_versions(30)
_SOFTWARE = {
    "name": NAME,
    "authors": AUTHOR,
    "license": LICENSE,
    "url": SOURCE,
}


def _digest(page):
    # Detect accidental edits. This public checksum is not a signature or proof of origin.
    data = json.dumps(page, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(data.encode("utf-8")).hexdigest()


def _report(data, when, *, demo=False, selected=(), version=__version__):
    page = {
        **_HEADER,
        "software": {**_SOFTWARE, "version": version},
        "demo": demo,
        "queried_at": when,
        **data,
    }
    return {**page, "snapshot_sha256": _digest(page), "selected_dois": list(selected)}


def checked(data, when, *, expected=None, selected=(), version=__version__):
    if type(data) is not dict or set(data) != _FIELDS:
        raise ValueError
    if expected is not None and any(data[k] != expected[k] for k in CONDITIONS):
        raise ValueError
    # Both fresh and reopened reports use exactly the same relationship and metadata checks.
    verified = citing.validate_result(data)
    transferable = {row["doi"] for row in verified["items"] if row["status"] == "verified"}
    if (
        len(selected) > 8
        or not all(isinstance(item, str) and item in transferable for item in selected)
        or len(set(selected)) != len(selected)
    ):
        raise ValueError
    return _report(verified, when, selected=selected, version=version)


def unique(pairs):
    """Discard ambiguous JSON objects before any model, selection or checksum checks."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def restore(text):
    try:
        if len(text.encode("utf-8")) > FILE_LIMIT:
            raise ValueError
        data = json.loads(text, object_pairs_hook=unique)
        if (
            not isinstance(data, dict)
            or set(data)
            != _FIELDS
            | _HEADER.keys()
            | {"software", "demo", "queried_at", "snapshot_sha256", "selected_dois"}
            or type(data["schema_version"]) is not int
            or not isinstance(data["software"], dict)
            or data["software"].get("version") not in _VERSIONS
            or data["software"] != {**_SOFTWARE, "version": data["software"]["version"]}
            or any(data[k] != value for k, value in _HEADER.items())
            or data["demo"] is not False
        ):
            raise ValueError
        selected = data.pop("selected_dois")
        checksum = data.pop("snapshot_sha256")
        when = data["queried_at"]
        if (
            not isinstance(selected, list)
            or not isinstance(when, str)
            or len(when) != 29
            or not when.endswith("+00:00")
            or datetime.fromisoformat(when).isoformat(timespec="milliseconds") != when
            or checksum != _digest(data)
        ):
            raise ValueError
        # An offline reopen preserves the version and checksum of the original query.
        return checked(
            {k: v for k, v in data.items() if k in _FIELDS},
            when,
            selected=selected,
            version=data["software"]["version"],
        )
    except (ValueError, TypeError, OverflowError, RecursionError, KeyError):
        raise ValueError(BAD_FILE) from None


def example(when):
    """Intentionally invalid identifiers cannot enter the real DOI or pagination routes."""
    rows = [
        ("A", "2025-09-12", "水二聚体的结构分析练习", "verified", "合成索引列有示例源，练习选择。"),
        (
            "B",
            "2025-08-16",
            "Sample crystal calculations",
            "verified",
            "合成索引列有示例源，练习选择。",
        ),
        ("C", "2025-05-07", "醚分子构象练习", "pending", "合成索引列有示例源，但未提供 DOI。"),
        ("D", "2025-04-23", "Model geometry exercise", "pending", "合成参考列表缺项，关系待核。"),
        ("E", "2024-10-11", "示例撤稿记录", "skipped", "合成撤稿记录，不采用。"),
    ]
    items = [
        {
            "index": i,
            "work_id": "SAMPLE-" + tag,
            "doi": "" if tag == "C" else "DEMO-" + tag,
            "date": day,
            "title": title,
            "journal": "示例学刊",
            "work_type": "article",
            "status": status,
            "reason": reason,
        }
        for i, (tag, day, title, status, reason) in enumerate(rows, 1)
    ]
    return _report(
        {
            "doi": "DEMO-SOURCE",
            "work_id": "SAMPLE-SOURCE",
            "date_from": "2024-01-01",
            "date_to": "2025-12-31",
            "page": 1,
            "limit": 5,
            "work_type": "article",
            "total": 5,
            "provided": len(items),
            "items": items,
            "counts": {"verified": 2, "pending": 2, "skipped": 1},
            "warnings": [
                "离线合成演示。题名、编号和数量均为虚构，时间是演示生成时刻，未查询 OpenAlex。",
                "可练习选取和下载。示例不能补录、作为真实清单重开或用于引用。",
            ],
        },
        when,
        demo=True,
    )
