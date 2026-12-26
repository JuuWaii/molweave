"""Seal drawings in a result bundle and replay their origin offline, including after restart."""

from __future__ import annotations

import re
from hashlib import sha256

import numpy as np
from PIL import Image

from . import __version__
from .geometry_source import fingerprint, recover
from .storage import Conflict, Missing, check_id, digest, encode, safe_path
from .visual import selected, vmd
from .visual.geometry import coordinates

_INVALID = "构型图、来源或配套文件与保存记录不符，无法确认本次出图。请核对原运行和文件。"
_OUTPUT = re.compile(r"results/([0-9a-f]{12})/geometry/([^/]+)")
_EXTRA = {"local": set(), "pymol": {"pymol-a.png", "pymol-b.png"}, "vmd": {"vmd.png"}}
_FILES = {"geometry.xyz", "view.tcl", "measurements.csv", "geometry-a.png", "geometry-b.png"}
_RECEIPT = {
    "path": "evidence.json",
    "system_id": "s1",
    "kind": "json",
    "label": "出图来源、所选构型和文件摘要",
}


def _require(valid):
    if not valid:
        raise Conflict(_INVALID)


def _payload(pid, frame, record, files, figures):
    return encode(
        {
            "kind": "molweave-geometry-view",
            "project_id": pid,
            "source_digest": frame.fingerprint,
            "record": record,
            "files": files,
            "figures": figures,
        }
    )


def _names(renderer):
    return _FILES | _EXTRA[renderer]


def _check_names(renderer, files, figures):
    names = _names(renderer)
    images = {name for name in names if name.endswith(".png")}
    for items, expected in [(files, names), (figures, images)]:
        _require(
            len(items) == len(expected)
            and {x["path"] for x in items} == expected
            and all(x["system_id"] == "s1" for x in items)
        )
    _require(all(x["kind"] == x["path"].split(".")[-1] for x in files))


def seal(folder, pid, frame, record, data):
    """Admit only the documented flat outputs. Never expose workers' scratch files."""
    renderer = record["renderer"]
    _check_names(renderer, data["files"], data["figures"])
    _require({f.name for f in folder.iterdir()} == _names(renderer))
    xyz = frame.xyz.encode()
    structure = selected._structure(frame.xyz, frame.geometry)
    # Regenerate measurements and the script from the approved frame. A valid filename
    # alone cannot establish that the renderer returned the correct geometry.
    _, table, observation, _ = selected._measure(structure, np.array(coordinates(structure)))
    _, heading, _, origin, limit = selected._source(frame.geometry)
    _require(safe_path(folder, "measurements.csv").read_bytes() == table)
    _require(data["analysis"] == origin + observation + limit)
    script = f"# {heading}    /    Run {frame.geometry['source_run_id']}\n" + vmd._script(
        structure, xyz
    )
    _require(safe_path(folder, "view.tcl").read_bytes() == script.encode("ascii"))
    _require(safe_path(folder, "geometry.xyz").read_bytes() == xyz)
    files = []
    for f in data["files"]:
        name = f["path"]
        path = safe_path(folder, name)
        _require(0 < path.stat().st_size <= 16 * 1024**2)
        files.append({**f, "sha256": digest(path)})
    for fig in data["figures"]:
        with Image.open(safe_path(folder, fig["path"])) as image:
            _require(
                image.format == "PNG"
                and image.info.get("XYZ SHA256") == frame.geometry["xyz_sha256"]
                and image.info.get("Title") == fig["title"]
                and image.info.get("Description") == fig["analysis"] == data["analysis"]
            )
            image.verify()
    warnings = list(dict.fromkeys([*frame.warnings, *data["warnings"]]))
    record.update(version=__version__, analysis=data["analysis"], warnings=warnings)
    evidence = _payload(pid, frame, record, files, data["figures"])
    with (folder / "evidence.json").open("xb") as out:
        out.write(evidence)
    record["evidence_sha256"] = sha256(evidence).hexdigest()
    return {"files": [*data["files"], _RECEIPT], "figures": data["figures"], "warnings": warnings}


def _verify_one(store, p, record, event, cache):
    from .geometry import Selection

    row = {**record}
    expected = row.pop("evidence_sha256")
    g = row["geometry"]
    rid = row["run_id"]
    choice = Selection(
        plan_id=g["plan_id"],
        source=g["source"],
        source_run_id=g["source_run_id"],
        rank=g["rank"],
        renderer=row["renderer"],
    )
    _require(
        event["source_run_id"] == choice.source_run_id
        and event["renderer"] == choice.renderer
        and event["plan_id"] == choice.plan_id
        and event["evidence_sha256"] == expected
    )
    key = choice.source, choice.source_run_id, choice.rank
    if key not in cache:
        cache[key] = recover(store, p, choice)
    frame = cache[key]
    _require(fingerprint(frame.geometry) == fingerprint(g))
    prefix = f"results/{rid}/geometry/"
    paths = {}
    files, figures = [], []
    bundles = set()
    receipt = None
    for group in ("files", "figures"):
        for item in p[group]:
            if item.get("run_id") != rid and not item["path"].startswith(prefix):
                continue
            _require(
                item["scope"] == "result"
                and item["run_id"] == rid
                and item["path"].startswith(prefix)
                and item["geometry_source"] == choice.source
                and item["source_run_id"] == choice.source_run_id
            )
            name = item["path"].removeprefix(prefix)
            bare = {
                k: v
                for k, v in item.items()
                if k
                not in {
                    "url",
                    "bundle",
                    "scope",
                    "id",
                    "size",
                    "run_id",
                    "source_run_id",
                    "geometry_source",
                }
            }
            bare["path"] = name
            if group == "figures":
                _require(paths.get(name) == item["url"])
                figures.append(bare)
                continue
            _require(
                name not in paths
                and item["url"] == f"/api/projects/{p['id']}/files/{check_id(item['id'])}"
            )
            paths[name] = item["url"]
            bundles.add(item["bundle"])
            path = store.file(p, item)
            if name == "evidence.json":
                _require(bare == {**_RECEIPT, "sha256": expected} and item["size"] <= 256 * 1024)
                receipt = path.read_bytes()
            else:
                if name == "geometry.xyz":
                    _require(item["sha256"] == g["xyz_sha256"])
                files.append(bare)
    _check_names(choice.renderer, files, figures)
    _require(len(bundles) == 1 and receipt == _payload(p["id"], frame, row, files, figures))


def verify(store, p, *, run_id=None):
    """Check each current drawing exactly once. Prior plan events are audit history only."""
    try:
        views = p.get("geometry_views", [])
        records = {v["run_id"]: v for v in views}
        _require(len(records) == len(views))
        events = {}
        for item in p.get("events", []):
            if item["action"] == "select":
                events.clear()
            elif item["action"] == "geometry":
                _require(item["run_id"] not in events)
                events[item["run_id"]] = item
        ids = set()
        for item in p["files"] + p["figures"]:
            match = _OUTPUT.fullmatch(item["path"])
            if match or item.get("geometry_source") in {"rdkit", "xtb-relax"}:
                _require(match and match[1] == item.get("run_id"))
                ids.add(match[1])
        _require(ids == records.keys() == events.keys())
        if ids:
            _require(not ids.intersection(r.get("run_id") for r in p["results"]))
        cache = {}
        for rid, row in records.items():
            if run_id is None or rid == run_id:
                _verify_one(store, p, row, events[rid], cache)
    except (Missing, KeyError, IndexError, TypeError, AttributeError, ValueError, OSError) as exc:
        raise Conflict(_INVALID) from exc
