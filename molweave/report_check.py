"""Compare one untrusted complete report with its own records, without importing it."""

from __future__ import annotations

import asyncio
import io
import json
import re
import threading
import zipfile
import zlib
from datetime import date, datetime
from urllib.parse import quote

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from . import (
    __version__,
    literature,
    records,
    reference_day,
    report,
    schema_versions,
    search_returns,
    storage,
    workflow,
)
from ._report_zip import MAX_UPLOAD, MIB, Archive, Invalid, Limit, digest, require
from .attribution import ATTRIBUTION, CREDIT, TERMS, notices, software_files
from .literature.export import _record, _selection

__all__ = ["MAX_UPLOAD", "ROUTE", "check", "headers", "register"]

ROUTE = "/api/report/check"
VERSIONS = (
    "0.76.0",
    "0.77.0",
    "0.78.0",
    "0.79.0",
    "0.80.0",
    "0.81.0",
    "0.82.0",
    "0.83.0",
    "0.84.0",
    "0.85.0",
    "0.86.0",
    "0.87.0",
    "0.88.0",
    "0.89.0",
    "0.90.0",
    "0.91.0",
    "0.92.0",
    "0.93.0",
    "0.94.0",
    "0.95.0",
    "0.96.0",
    "0.97.0",
    "0.98.0",
    "0.99.0",
    "0.100.0",
    "0.101.0",
    "0.102.0",
    "0.103.0",
    "0.104.0",
    "0.105.0",
    "0.106.0",
    "0.107.0",
    "0.108.0",
    "0.109.0",
    "0.110.0",
    "0.111.0",
    "0.112.0",
    "0.113.0",
    "0.114.0",
    "0.115.0",
    "0.116.0",
    "0.117.0",
    "0.118.0",
    "0.119.0",
    "0.120.0",
    "0.121.0",
    "0.122.0",
    "0.123.0",
    "0.124.0",
    "0.125.0",
    "0.126.0",
    "0.127.0",
    "0.128.0",
    "0.129.0",
    "0.130.0",
)
_SHA = re.compile("[a-f0-9]{64}")
_RID = re.compile("[0-9a-f]{12}")
_ID = re.compile("[a-z][a-z0-9-]{0,79}")
_METADATA = "清单、项目快照或方案信息不一致。请重新导出完整报告。"
_FILES = "报告的实际条目、登记文件或来源摘要不一致。请重新导出。"
_RESULT = "计算、导入或轨迹记录与方案、运行索引或附件不符。请核对原项目。"
_BOOKS = "严格引用、普通书目或候选的选集、计数和导出文件不符。请重新导出。"
_HISTORY = "检索历史、逐次返回清单或计数不符。请重新导出。"
_INVALID = "无法读取常规完整报告。请选择机理谱 0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 导出的原始完整 ZIP。"
_POLICY = "仅核对包内清单、摘要和可交叉检查的记录。无法证明作者、真伪、授权、计算正确性或论文结论。"
_ARTIFACT_TYPES = frozenset(
    [
        "xyz",
        "csv",
        "json",
        "gjf",
        "inp",
        "cube",
        "out",
        "log",
        "txt",
        "sdf",
        "pdb",
        "tcl",
        "vmd",
        "png",
        "svg",
        "cif",
        "poscar",
        "vasp",
        "smi",
        "mol",
        "dat",
        "md",
    ]
)
_BATCHES = {
    "conformer": ("conformer-pbe0", "conformer_batches"),
    "gaussian": ("conformer-g09", "gaussian_batches"),
    "torsion": ("torsion", "torsion_batches"),
}


def _list(items, max_items=8192):
    require(type(items) is list, _METADATA)
    if len(items) > max_items:
        raise Limit("报告中的记录数超出核对范围。请分项目导出。")
    return items


def _check_file(z, name, content, problem):
    require(z.hashes.get(name) == digest(content), problem)


def _same(a, b):
    # No True == 1, truncated floats, or equality between unordered arrays.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def _identifier(value):
    return isinstance(value, str) and bool(storage.ID.fullmatch(value))


def _plan(p, version):
    require(
        _identifier(p["id"])
        and type(p["schema_version"]) is int
        and p["schema_version"] == 1
        and p["exported_by_version"] == version
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00", p["exported_at"], re.ASCII)
        and datetime.fromisoformat(p["exported_at"])
        and all(
            isinstance(p[k], str) and len(p[k]) <= n
            for k, n in (("name", 128), ("direction", 1200), ("solvent", 100))
        )
        and len({x["id"] for x in _list(p["plans"], 64)}) == len(p["plans"]),
        _METADATA,
    )
    plan = workflow.selected(p)
    require(
        _ID.fullmatch(plan["id"])
        and type(plan["ready"]) is bool
        and bool(_list(plan["engines"], 32)) == plan["ready"]
        and all(isinstance(plan[k], str) and len(plan[k]) <= 2048 for k in ("cost", "summary"))
        and all(
            isinstance(plan[k], str)
            and 0 < len(plan[k]) <= 256
            and plan[k].isprintable()
            and not re.search(
                r"[<>\\@]|://|(?:^|\s)/[\w.]+/|(?:token|password|api[_-]?key)\s*[:=]",
                plan[k],
                re.IGNORECASE,
            )
            for k in ("title", "method", "basis")
        ),
        _METADATA,
    )
    return {k: plan[k] for k in ("id", "title", "method", "basis", "ready")}


def _document(z, p, paths):
    intro = report.introduction(
        p, workflow.selected(p), p["literature"], p["exported_at"], p["exported_by_version"]
    )
    doc = report.Document("")
    start = len(doc.h)
    report.system_table(doc, p)
    table = "\n".join(doc.h[start:]).encode()
    start = len(doc.h)
    for i, r in enumerate(p["results"], 1):
        report.result_heading(doc, i, r)
    headers = doc.h[start:]
    scope = p["reference_filter"]
    scheme = "JCR JIF" if scope["scheme"] == "jcr" else "中科院大类"
    doc.line(f"筛选条件为 {scheme} {' / '.join(scope['ranks'])}。{report.RANK_NOTE}")

    # Compare only inert bytes. Never load a document, resolve a link or execute its contents.
    def verify(ext, lines, sep, end):
        data = z.read("report." + ext, 32 * MIB)
        require(data.startswith((sep.join(lines) + sep).encode()) and data.endswith(end), _METADATA)
        return data

    markdown = verify("md", intro.m, "\n\n", b"\n")
    page = verify("html", intro.h, "\n", b"</main></body></html>")
    require(table in page and doc.h[-1].encode() in page, _METADATA)
    if p["exported_by_version"] in schema_versions(111):
        # A received report is a dated snapshot, never reassess it against the recipient's clock.
        window = p["reference_window"]
        last = window["as_of"]
        require(_same(window, reference_day.window(date.fromisoformat(last))), _METADATA)
        first = window["window_start"]
        doc.line(report.reference_note(window), "small")
        require(doc.h[-1].encode() in page and doc.m[-1].encode() in markdown, _METADATA)
        for ref in p["literature"]:
            raw = ref["date"]
            require(
                date.fromisoformat(raw).isoformat() == raw
                and first <= raw <= last
                and ref["in_window"] is True
                and ref["date_status"] == reference_day.date_status(raw, first, last),
                _BOOKS,
            )
    pos = 0
    for header in headers:
        line = header.encode()
        pos = page.find(line, pos)
        require(pos >= 0, _RESULT)
        pos += len(line)
    links = set(re.findall(rb'<a href="([^"]{1,900})">', page))
    images = set(re.findall(rb'<img alt="[^"]*" src="([^"]{1,900})">', page))
    require(all(quote(f["path"]).encode() in links for f in p["files"]), _FILES)
    require(images <= {quote(k).encode() for k in paths}, _FILES)
    require(
        {quote(f["path"]).encode() for f in p["figures"]}
        == {k for k in images if k.startswith((b"results/", b"structures/"))},
        _FILES,
    )


def check_software(z, version):
    citations = {"software/" + k: v for k, v in software_files().items()}
    for k, payload in (citations | notices()).items():
        content = payload.replace(__version__.encode(), version.encode()).replace(
            __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
        )
        require(
            z.read(k, 65536).replace(b"\r\n", b"\n") == content.replace(b"\r\n", b"\n"),
            "软件版本、引文或许可文件不一致，请取得原始 ZIP。",
        )
    return set(citations)


def _systems(z, p, paths):
    systems = {}
    structures = {v["id"]: v for v in _list(p["structures"], 8)}
    require(len(structures) == len(p["structures"]) and _list(p["systems"], 8), _METADATA)
    for i, s in enumerate(p["systems"], 1):
        sid = s["id"]
        require(sid == f"s{i}", _METADATA)
        name = "source/" + sid + "." + report.SUFFIX[s["format"]]
        _check_file(z, name, s["text"].encode(), _FILES)
        paths.add(name)
        require(
            isinstance(s["name"], str)
            and len(s["name"]) <= 256
            and isinstance(s["role"], str)
            and len(s["role"]) <= 128
            and all(s[k] is None or type(s[k]) is int for k in ("charge", "multiplicity")),
            _METADATA,
        )
        st = structures.pop(sid, {})
        require(
            st.get("format", s["format"]) == s["format"] and type(st.get("periodic", False)) is bool,
            _METADATA,
        )
        systems[sid] = {
            "id": sid,
            "format": s["format"],
            "atoms": len(_list(st.get("atoms", []), 100000)),
            "periodic": st.get("periodic", False),
        }
    require(not structures, _METADATA)
    return systems


def _artifacts(z, p, paths, systems):
    by_path, ids, owners = {}, set(), set()
    total = 0
    for f in _list(p["files"], storage.MAX_FILES):
        path, fid, scope = f["path"], f["id"], f["scope"]
        require(
            path not in by_path
            and _identifier(fid)
            and fid not in ids
            and type(f["size"]) is int
            and f["size"] == z.size(path)
            and z.hashes[path] == f["sha256"]
            and f.get("system_id") in (None, *systems)
            and path.rsplit(".", 1)[-1].lower() in _ARTIFACT_TYPES,
            _FILES,
        )
        if scope in _BATCHES:
            root = _BATCHES[scope][0]
            rid = f[scope + "_batch_id"]
            require(_RID.fullmatch(rid), _FILES)
            prefix = f"{root}/{rid}/"
            owners.add((scope, rid))
        elif scope == "result":
            rid = f["run_id"]
            require(_RID.fullmatch(rid), _FILES)
            prefix = f"results/{rid}/"
            owners.add((scope, rid))
        else:
            prefix = {"structure": "structures/", "plan": "inputs/"}[scope]
        require(path.startswith(prefix), _FILES)
        total += f["size"]
        ids.add(fid)
        by_path[path] = f
    require(total <= storage.MAX_TOTAL, _FILES)
    figures = set()
    for fig in _list(p["figures"], storage.MAX_FILES):
        name = fig["path"]
        f = by_path[name]
        require(
            name not in figures
            and f["kind"] in ("png", "svg")
            and all(fig.get(k) == f.get(k) for k in ("scope", "run_id")),
            _FILES,
        )
        figures.add(name)
    for scope, (_, index) in _BATCHES.items():
        rows = _list(p.get(index, []))
        require(
            sorted(i["run_id"] for i in rows) == sorted(r for s, r in owners if s == scope), _RESULT
        )
    paths.update(by_path)
    return {r for s, r in owners if s == "result"}


def _basis_runs(z, p, paths):
    """Check bounded public bytes without creating a project or invoking an engine."""
    from . import compute, li_basis_export
    from . import frontier_records as records
    from .compute import _li_basis as calc
    from .geometry_source import fingerprint

    entries = _list(p.get("li_basis_runs", []), records.MAX_RUNS)
    start = max(i for i, event in enumerate(p["events"]) if event["action"] == "select")
    field = records.LI_BASIS
    events = [e for e in p["events"][start + 1 :] if e["action"] == field.engine or field.tag in e]
    require(len(entries) == len(events), _RESULT)
    if not entries:
        return
    versions = schema_versions(field.first_version)
    plan = workflow.selected(p)
    require(p["exported_by_version"] in versions and plan["id"] == report.lithium.CP, _RESULT)
    (system,), (structure,) = p["systems"], p["structures"]
    source = system["text"].encode()
    parent = f"inputs/{plan['id']}/s1-pyscf-job.json"
    binding = fingerprint([p["id"], p["events"][start], plan, z.hashes[parent]])
    # Only this bounded, literal XYZ may enter the same pure input validator used by
    # the submitting client. Never resolve resources or infer a structure from a name.
    require(
        system["format"] == structure["format"] == "xyz"
        and len(system["text"]) <= 4_000_000
        and len(system["text"].strip("\r\n").splitlines()) <= 26
        and 4 <= len(_list(structure["atoms"], 24)) <= 24,
        _RESULT,
    )
    _check_file(z, parent, compute.li_cp_input(p, plan), _RESULT)
    _check_file(z, "structures/s1/s1-original.xyz", source, _RESULT)
    for header, event in zip(entries, events, strict=True):
        rid = header["run_id"]
        root = f"li_basis/{rid}/"
        require(
            _RID.fullmatch(rid)
            and root + "job.json" not in paths
            and event["action"] == field.engine
            and event[field.tag] == rid
            and event["plan_id"] == plan["id"],
            _RESULT,
        )
        raw = {
            root_name: z.read(root + root_name, limit) for root_name, limit in calc.limits(None).items()
        }
        data = z.json(root + "job.json", 16384)
        require(
            event["confirmed_fragments"] is True
            and event["scf_count"] == 10
            and event["input_sha256"] == digest(raw["job.json"]),
            _RESULT,
        )
        require(
            data["origin_sha256"] == binding
            and data["source_sha256"] == digest(source)
            and data["parent_input_sha256"] == z.hashes[parent]
            and data["geometry_sha256"] == z.hashes["structures/s1/s1.xyz"]
            and _same(data["cp_fragments"], plan["cp_fragments"])
            and structure["xyz"].encode() == raw["geometry.xyz"],
            _RESULT,
        )
        result = calc.verify(data, rid, raw)
        expected = records._header(data, rid, header["created_at"], result, field)
        version = z.json(root + "receipt.json", 16384)["version"]
        require(_same(header, expected) and version in versions, _RESULT)
        raw["receipt.json"] = records._receipt(header, version, raw)
        view = {**records.describe(data, field), **header, **result, "producer_version": version}
        for name, content in li_basis_export.files(view, raw).items():
            # The 0.84–0.86 basis guide is identical. Keep verifying it on upgrade.
            _check_file(z, root + name, content, _RESULT)
            paths.add(root + name)


def _sidecars(z, p, paths):
    for scope, other in (
        ("frontier", {"levels.csv", "view.vmd", "frontier.svg"}),
        ("esp", {"surface.csv", "view.tcl", "surface.svg"}),
        ("media", {"energies.csv"}),
    ):
        for head in _list(p.get(scope + "_runs", [])):
            rid = head["run_id"]
            root = f"{scope}/{rid}/"
            receipt = root + "receipt.json"
            require(
                (_identifier(rid) if scope == "media" else _RID.fullmatch(rid))
                and head["plan_id"] == p["selected_plan_id"]
                and receipt not in paths,
                _RESULT,
            )
            details = z.json(receipt, 65536)
            require(_same(details["header"], head) and details["sha256"], _RESULT)
            extras = other | {"summary.json", "README.txt", "receipt.json"}
            if scope == "media":
                if head["completed"]:
                    extras.add("atoms.csv")
                if head["complete"]:
                    extras.add("comparison.svg")
            summary = z.json(root + "summary.json")
            if scope == "esp" and summary["charge"]:
                extras.add("surface-wide.svg")
            for k, h in details["sha256"].items():
                require(k not in extras and z.hashes[root + k] == h, _RESULT)
                paths.add(root + k)
            require(summary["run_id"] == rid and summary["plan_id"] == p["selected_plan_id"], _RESULT)
            paths.update(root + k for k in extras)


def _results(z, p, systems, owners, paths):
    selections = [i for i, e in enumerate(p["events"]) if e["action"] == "select"]
    require(selections and p["events"][selections[-1]]["plan_id"] == p["selected_plan_id"], _METADATA)
    runs = {}
    for e in p["events"][selections[-1] + 1 :]:
        if "statuses" in e:
            rid = e["run_id"]
            require(
                rid not in runs and e["plan_id"] == p["selected_plan_id"] and _list(e["statuses"], 64),
                _RESULT,
            )
            runs[rid] = (e["action"], list(e["statuses"]))
    # The public snapshot also binds some successful runs to individual bytes.
    # A digest from a different run is not backing evidence for this one.
    artifacts = {
        (f.get("run_id"), f.get("system_id"), f["sha256"]) for f in p["files"] if f["scope"] == "result"
    }
    rows = []
    lines = set()
    for i, r in enumerate(p["results"], 1):
        source, status, rid, sid = r["source"], r["status"], r["run_id"], r["system_id"]
        action, statuses = runs[rid]
        require(
            source == action
            and r["plan_id"] == p["selected_plan_id"]
            and sid in systems
            and statuses
            and status == statuses.pop(0)
            and _RID.fullmatch(rid)
            and (status == "failed" or rid in owners)
            and (not r.get("comparison") or source == "import"),
            _RESULT,
        )
        if status == "success":
            keys = {
                "trajectory": ("trajectory_sha256", "origin_sha256"),
                "pyscf": ("input_sha256", "output_sha256"),
                "xtb": ("input_sha256", "output_sha256", "raw_sha256"),
                "cp2k": ("output_sha256",),
            }.get(source, ())
            require(all((rid, sid, r[k]) in artifacts for k in keys if k in r), _RESULT)
        kind = {"import": "imported", "trajectory": "trajectory"}.get(source, "local")
        label = "独立外部对照" if r.get("comparison") else report.RUN_NAMES[source]
        if source == "import":
            label += " · " + {"cp2k": "CP2K", "gaussian": "Gaussian"}[r["engine"]]
        require(
            all(
                isinstance(r.get(k) or "", str) and len(r.get(k) or "") <= 512
                for k in ("method", "basis", "recorded_at")
            ),
            _RESULT,
        )
        rows.append(
            {"index": i, "source": label, "status": report.STATUS[status], "system": sid, "kind": kind}
        )
        if "density_difference" in r:
            root = f"derived/{rid}/density-line/line."
            line = z.json(root + "json")
            require(
                source == "pyscf"
                and rid not in lines
                and line["kind"] == "derived-density-line"
                and all(
                    line[k] == r[k]
                    for k in ("run_id", "plan_id", "system_id", "input_sha256", "output_sha256")
                )
                and all(
                    line[k] == r["density_difference"][k] for k in ("cube_sha256", "evidence_sha256")
                )
                and len(line["points"]) == 201,
                _RESULT,
            )
            lines.add(rid)
            paths.update(root + suffix for suffix in ("csv", "json", "svg", "png"))
    require(not any(rest for _, rest in runs.values()), _RESULT)
    return rows, len(lines)


def _records(rows, limit=8192):
    # A string where a list is expected would expand into one export tag per character.
    for row in _list(rows, limit):
        for field in ("authors", "sources", "keywords", "search_terms"):
            items = _list(row.get(field, []))
            require(all(isinstance(v, str) for v in items), _BOOKS)
    return rows


def _library(z, p, paths):
    refs = _records(p["literature"], 300)
    require(
        _list(p["selected_literature_ids"], 300) == [r["id"] for r in refs]
        and workflow.matching_references(p) == refs,
        _BOOKS,
    )
    _check_file(z, "metadata/evidence.json", storage.encode(refs), _BOOKS)
    if not refs:
        name = "references/README.txt"
        _check_file(z, name, "没有已选择且通过筛选的文献，未生成题录文件。\n".encode(), _BOOKS)
        paths.add(name)
    ids = _list(p.get("selected_bibliography_ids", []))
    ordinary = []
    if ids:
        name = "bibliography/records.json"
        ordinary = _records(z.json(name))
        require(
            [r["id"] for r in ordinary] == ids
            and len(ids) == len(set(ids))
            and all(
                r["plan_id"] == p["selected_plan_id"] and r["bibliography_exportable"] is True
                for r in ordinary
            ),
            _BOOKS,
        )
        paths.add(name)
    count = p["candidate_count"]
    require(
        type(count) is int
        and count >= 0
        and type(p["retrieved_count"]) is int
        and p["retrieved_count"] >= count + len(refs),
        _BOOKS,
    )
    candidates = []
    if count:
        name = "candidates/candidates.json"
        candidates = _records(z.json(name, 48 * MIB))
        require(
            len(candidates) == count
            and all(
                r["verified"] is False and r["plan_id"] == p["selected_plan_id"] for r in candidates
            ),
            _BOOKS,
        )
        _check_file(z, "candidates/candidates.csv", records.candidate_csv(candidates), _BOOKS)
        paths.update((name, "candidates/candidates.csv"))
    csl = {}
    for kind, rows in (("references", refs), ("bibliography", ordinary), ("candidates", candidates)):
        if not rows:
            continue
        if kind != "candidates":
            general = kind == "bibliography"
            chosen, _ = _selection(rows, candidate=False, general=general)
            require(len(chosen) == len(rows), _BOOKS)
            # Replay the declared export format. Trying both layouts would accept
            # a rewritten library even after a third party regenerated SHA256SUMS.
            legacy_tags = p["exported_by_version"] in ("0.76.0", "0.77.0")
            pairs = [
                _record(r, doi, general=general, legacy_tags=legacy_tags) for r, doi in chosen.values()
            ]
            for i, ext in enumerate(("ris", "enw")):
                name = f"{kind}/{kind}.{ext}"
                _check_file(z, name, "".join(pair[i] for pair in pairs).encode(), _BOOKS)
                paths.add(name)
        if content := literature.export_csl(rows, kind=kind):
            name = records.csl_path(kind)
            _check_file(z, name, content, _BOOKS)
            paths.add(name)
            csl[kind] = len(json.loads(content))
    return len(ids), csl


def _searches(z, p, paths):
    history = _list(p.get("search_history", []))
    if not history:
        return 0
    name = "metadata/searches.json"
    _check_file(z, name, storage.encode(history), _HISTORY)
    paths.add(name)
    indexed = [(i, h) for i, h in enumerate(history, 1) if "return_id" in h]
    if not indexed:
        return 0
    ledger = z.json(search_returns.FILE, 48 * MIB)
    require(
        ledger["schema"] == "molweave.search-returns.v1"
        and ledger["software"] == {**ATTRIBUTION, "version": p["exported_by_version"]}
        and ledger["plan_id"] == p["selected_plan_id"]
        and len(ledger["searches"]) == len(indexed)
        and len({h["return_id"] for _, h in indexed}) == len(indexed),
        _HISTORY,
    )
    for (i, h), page in zip(indexed, ledger["searches"], strict=True):
        require(
            h["plan_id"] == p["selected_plan_id"]
            and _identifier(h["return_id"])
            and _same(
                {key: value for key, value in page.items() if key != "occurrences"},
                search_returns.archive_header(i - 1, h),
            )
            and search_returns._consistent(p, h, _list(page["occurrences"]))
            and all(
                row["identity"] == ("doi" if row["doi"] else "uncertain") for row in page["occurrences"]
            ),
            _HISTORY,
        )
    paths.add(search_returns.FILE)
    return len(indexed)


_TITLES = {
    "report.md": "先读方案、范围与逐项结果（Markdown）",
    "report.html": "完整图文报告（HTML）",
    "manifest.json": "报告内容清单",
    "SHA256SUMS": "逐文件摘要（不含自身）",
    "metadata/project.json": "项目快照与记录索引",
    "metadata/evidence.json": "已选严格引用的依据、分区与核对记录",
    "metadata/searches.json": "检索历史与来源状态",
    "references/README.txt": "未选严格引用的说明",
    "references/references.ris": "严格引用 · RIS",
    "bibliography/bibliography.ris": "普通书目 · RIS",
    "candidates/candidates.csv": "待核候选表",
    search_returns.FILE: "逐次检索与当页返回",
    "NOTICE": "软件署名说明",
    "LICENSE": "软件许可",
}
_AREAS = {
    "structures": "结构与几何",
    "inputs": "方案输入",
    "results": "结果或出图附件",
    "source": "原始体系输入",
    "software": "软件引文与署名",
    "bibliography": "普通书目",
    "candidates": "待核候选",
    "references": "严格引用",
    "conformer-pbe0": "代表构象 PBE0 复算",
    "conformer-g09": "代表构象外部对照",
    "torsion": "刚性扭转扫描",
    "media": "多介质对照",
    "frontier": "前线轨道",
    "li_basis": "单锂换基组复算",
    "esp": "表面静电势",
    "derived": "派生数据",
}
_FOCUS = (
    ("/cp-energies.csv", "反平衡单点能量明细"),
    ("-interaction.png", "相互作用能图"),
    ("/difference.png", "差分密度截面"),
    ("/line.png", "差分密度剖面"),
    ("/surface.svg", "表面静电势"),
    ("/frontier.svg", "前线轨道图"),
    ("/comparison.svg", "对照图"),
)


def _purpose(path):
    if path in _TITLES:
        return _TITLES[path]
    if path.startswith("li_basis/") and path.endswith("/comparison.csv"):
        return "换基组相互作用能对照"
    for suffix, description in _FOCUS:
        if path.endswith(suffix):
            return description
    area = _AREAS[path.split("/")[0]]
    ext = path.rsplit(".", 1)[-1]
    detail = {
        "enw": "EndNote Tagged",
        "png": "图像 PNG",
        "svg": "矢量图 SVG",
        "csv": "数表 CSV",
        "xyz": "坐标 XYZ",
        "cube": "网格 CUBE",
        "tcl": "显示脚本（不执行）",
        "vmd": "显示脚本（不执行）",
        "log": "日志",
        "out": "输出",
        "gjf": "Gaussian 输入",
    }.get(ext, ext.upper())
    if path.endswith(".csl.json"):
        detail = "CSL-JSON"
    if "/density-line/" in path:
        area = "差分密度剖面"
    elif "/fields/" in path:
        area = "网格截面"
    return f"{area} · {detail}"


def _suggestions(paths):
    priority = ["report.md"]
    if path := next(
        (k for k in paths if k.startswith("li_basis/") and k.endswith("/comparison.csv")), None
    ):
        priority.append(path)
    for suffix, _ in _FOCUS:
        if path := next((k for k in paths if k.endswith(suffix)), None):
            priority.append(path)
    if len(priority) == 1:
        for area in ("results/", "structures/"):
            if path := next((k for k in paths if k.startswith(area) and k.endswith(".png")), None):
                priority.append(path)
                break
    reading = (
        "references/references.ris",
        "bibliography/bibliography.ris",
        "candidates/candidates.csv",
    )
    history = search_returns.FILE if search_returns.FILE in paths else "metadata/searches.json"
    return [
        {"path": k, "purpose": _purpose(k)} for k in [*priority[:5], history, *reading] if k in paths
    ]


def _guidance(m, counts, indexed, paths):
    extras = [
        (m.get(key + "_count", 0), text)
        for key, text in (
            ("pyscf_line", "差分密度剖面"),
            ("trajectory", "多帧统计"),
            ("trajectory_measurement", "轨迹测量"),
            ("comparison", "独立外部对照"),
            ("geometry_view", "结果构型出图"),
            ("conformer_batch", "代表构象复算批次"),
            ("gaussian_batch", "Gaussian 交换批次"),
            ("torsion_batch", "扭转批次"),
            ("frontier", "前线轨道批次"),
            ("li_basis", "单锂换基组复算批次（每批 10 次收敛 SCF）"),
            ("esp", "表面静电势批次"),
            ("xtb_media", "多介质批次"),
        )
    ]
    extras.extend(
        ((indexed, "带逐次返回的检索"), (sum(k.startswith("inputs/") for k in paths), "方案输入文件"))
    )
    highlights = [f"{text} {n} 份" for n, text in extras if n]
    for suffix, label in (
        ("-interaction.png", "相互作用能图"),
        ("/difference.png", "差分密度截面"),
        ("/density.png", "电子密度截面"),
        ("/orbital.png", "轨道截面"),
    ):
        if any(k.startswith("results/") and k.endswith(suffix) for k in paths):
            highlights.append(label)
    cubes = sum(k.startswith("results/") and "/cube/" in k and k.endswith(".cube") for k in paths)
    if cubes:
        highlights.append(f"外部 CUBE {cubes} 份")
    notes = []
    if m.get("li_basis_count"):
        notes.append(
            "换基组复算独立计批，不计入普通结果列表。核对 comparison.csv 与十个原始单点，不能据此断定基组收敛。"
        )
    elif not counts["local_success"]:
        notes.append("结果列表中无本机成功记录。请区分计划、输入、外部资料和独立批次。")
    if counts["imported"]:
        notes.append("外部日志由用户关联。请核对原结构、计算条件和程序终止状态。")
    if not counts["references"]:
        notes.append("没有已选严格引用。需要引用时，请回原项目核对方法证据、筛选条件和勾选。")
    if not counts["bibliography"]:
        notes.append("本包没有已选普通书目。需要时请发件人另行勾选并导出。")
    if counts["candidates"] > m["csl_counts"].get("candidates", 0):
        notes.append("部分候选未进入 CSL-JSON。请用候选表核对题录完整性与重复情况。")
    if not counts["searches"]:
        notes.append("包内没有检索历史，不能据此判断是否有相关论文。")
    elif indexed < counts["searches"]:
        notes.append("部分历史没有逐次返回清单。检索记录数不能当作成功联网次数或命中数。")
    notes.append("核对完整性不重跑计算或检索。分享原包前请检查坐标、日志、检索词与核对记录。")
    return highlights, notes


def _receipt(v):
    c = v["counts"]
    comparison = "另行提供的摘要也一致" if v["compared"] else "未提供独立摘要"
    return "\n".join(
        (
            f"机理谱 MolWeave {__version__} · 完整报告核对回执",
            f"报告版本 {v['report_version']}　导出时间 {v['created_at']}",
            f"整包 SHA-256  {v['sha256']}",
            f"ZIP {v['bytes']} 字节　展开 {v['expanded_bytes']} 字节",
            f"清单一致，共 {v['file_count']} 项，逐项摘要 {v['checked_count']} 项（SHA256SUMS 不自校验）。{comparison}。",
            f"结果列表 {c['results']} 条，其中本机成功 {c['local_success']}、外部导入 {c['imported']}。登记图 {c['figures']} 张。",
            f"检索记录 {c['searches']} 条。严格引用 {c['references']}、普通书目 {c['bibliography']}、待核候选 {c['candidates']}。三组可重叠。",
            "仅对应本次读取的字节。未复算、未联网，不重新认定分区和文献资格。",
            _POLICY,
            CREDIT,
            TERMS,
            "",
        )
    )


def site_runs(p):
    """Candidate identifiers only. Checking the originals requires a separate confirmation."""
    plan = p["selected_plan_id"]
    if plan not in ("cp2k-pbe", "cp2k-pbe-d3") or p["exported_by_version"] not in schema_versions(91):
        return []
    batches = {}
    for r in p["results"]:
        if (
            r["source"] == r.get("engine") == "cp2k"
            and r["status"] == "success"
            and r.get("run_type") == "ENERGY_FORCE"
            and type(r.get("atom_count")) is int
            and 1 <= r["atom_count"] <= 512
            and re.fullmatch("s[1-8]", r["system_id"])
        ):
            batches.setdefault(r["run_id"], []).append(
                {"system_id": r["system_id"], "atom_count": r["atom_count"]}
            )
    return [
        {"run_id": rid, "plan_id": plan, "systems": sorted(rows, key=lambda x: x["system_id"])}
        for rid, rows in batches.items()
        if len(rows) >= 2 and len({r["system_id"] for r in rows}) == len(rows)
    ]


def verified(z):
    """Check the entire archive before exposing its metadata to a second, local replay."""
    m = z.json("manifest.json", 4 * MIB)
    version = m["version"]
    require(
        version in VERSIONS,
        "仅支持 0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 与 0.130.0 导出的常规完整报告。可用新版从原项目重新导出。",
    )
    require(m["files"] == sorted(z.entries) and m["software"] == "MolWeave", _FILES)
    software = check_software(z, version)
    paths = {
        "manifest.json",
        "SHA256SUMS",
        "metadata/project.json",
        "metadata/evidence.json",
        "report.md",
        "report.html",
        "NOTICE",
        "LICENSE",
        *software,
    }
    p = z.json("metadata/project.json", 64 * MIB)
    _list(p["results"])
    _list(p["events"], 50000)
    _list(p["literature"], 300)
    plan = _plan(p, version)
    systems = _systems(z, p, paths)
    owners = _artifacts(z, p, paths, systems)
    results, lines = _results(z, p, systems, owners, paths)
    try:
        if report.neutral_cp.check_scope(p):
            require(version in schema_versions(89), _RESULT)
            report.neutral_cp.check_records(p, lambda item, limit: z.read(item["path"], limit))
    except report.neutral_cp.ERRORS:
        require(False, _RESULT)
    _sidecars(z, p, paths)
    _basis_runs(z, p, paths)
    indexed = _searches(z, p, paths)
    ordinary, csl = _library(z, p, paths)
    require(paths == z.entries.keys(), _FILES)
    _document(z, p, paths)
    expected = report.manifest(p, software, ordinary, csl, lines, paths)
    require(_same(expected, m), _METADATA)
    counts = {
        "results": len(results),
        "local_success": sum(
            row["kind"] == "local" and r["status"] == "success"
            for row, r in zip(results, p["results"], strict=True)
        ),
        "imported": sum(row["kind"] == "imported" for row in results),
        "figures": len(p["figures"]),
        "searches": m["search_count"],
        "references": m["reference_count"],
        "bibliography": ordinary,
        "candidates": m["candidate_count"],
    }
    highlights, notes = _guidance(m, counts, indexed, paths)
    if lines:
        highlights.append("每条剖面 201 个采样点")
    if plan["id"] in (report.lithium.CP, report.neutral_cp.PLAN):
        batches = [r for r in p["results"] if r["source"] == "pyscf" and r["status"] == "success"]
        if batches:
            require(
                all(
                    len(r["steps"]) == 5
                    and all(step["converged"] is True for step in r["steps"])
                    and "interaction_cp_kj_mol" in r
                    for r in batches
                ),
                _RESULT,
            )
            highlights.insert(0, f"反平衡 {len(batches)} 组，每组 5 次收敛 SCF")
    return {
        "report_version": version,
        "site_runs": site_runs(p),
        "created_at": p["exported_at"],
        "expanded_bytes": z.total,
        "file_count": len(paths),
        "checked_count": len(paths) - 1,
        "plan": plan,
        "systems": list(systems.values()),
        "results": results,
        "counts": counts,
        "ranking": m["ranking_filter"],
        "csl_counts": {k: csl.get(k, 0) for k in ("references", "bibliography", "candidates")},
        "highlights": highlights,
        "notes": notes,
        "suggestions": _suggestions(m["files"]),
        "files": [
            {"path": k, "purpose": _purpose(k), "size": z.size(k), "sha256": z.hashes[k]}
            for k in m["files"]
        ],
    }, p


class Mismatch(Invalid):
    pass


def check(source, expected=None):
    with source.getbuffer() as raw:
        actual = digest(raw)
        if expected is not None and actual != expected.lower():
            raise Mismatch("整包 SHA-256 与另行提供的值不符。请重新确认文件和摘要来源。")
        value, _ = verified(Archive(source, raw))
        value.update(sha256=actual, compared=expected is not None, version=__version__, bytes=len(raw))
        value["receipt"] = _receipt(value)
        return value


def headers(req, error):
    h = req.headers
    if h.getlist("content-type") != ["application/zip"]:
        return error(415, "请选择原始完整报告 ZIP。")
    if (
        req.scope["query_string"]
        or any(k in h for k in ("authorization", "x-api-key", "content-disposition"))
        or len(h.getlist("x-molweave-token")) != 1
        or h.getlist("x-molweave-check") != ["confirm"]
    ):
        return error(422, "请单独确认只在本机核对一个报告包，无需附加参数或凭据。")
    values = h.getlist("x-molweave-sha256")
    if values and (len(values) != 1 or not _SHA.fullmatch(values[0].lower())):
        return error(422, "独立 SHA-256 应为 64 位十六进制，未提供时请留空。")
    return None


def register(app, error):
    def receive(source, headers):
        return check(source, headers.get("x-molweave-sha256"))

    register_reader(app, error, ROUTE, receive, _INVALID)


def register_reader(
    app, error, route, receive, invalid, *, authorize=None, busy=None, upload_seconds=None
):
    """Share a single upload slot across related readers if supplied."""
    if busy is None:
        busy = threading.Lock()

    @app.post(route)
    async def check_report(req: Request):
        if not busy.acquire(blocking=False):
            return error(409, "正在核对另一份 ZIP。请稍后重新确认。")
        try:
            handler = authorize(req) if authorize else receive
            length = int(req.headers["content-length"])
            with io.BytesIO() as source:
                try:
                    async with asyncio.timeout(upload_seconds):
                        async for block in req.stream():
                            if source.tell() + len(block) > length:
                                return error(400, "上传内容超过声明的长度，请重新选择完整 ZIP。")
                            source.write(block)
                except TimeoutError:
                    if upload_seconds is None:
                        raise
                    return error(408, "本机未能及时收齐文件，请检查原件后重新确认。")
                if source.tell() != length:
                    return error(400, "未能完整读取 ZIP，请重新选择原件。")
                return await run_in_threadpool(handler, source, req.headers)
        except ClientDisconnect:
            return error(400, "上传已取消。")
        except Mismatch as exc:
            return error(409, str(exc))
        except Limit as exc:
            return error(413, str(exc))
        except Invalid as exc:
            return error(422, str(exc))
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            OverflowError,
            RecursionError,
            OSError,
            RuntimeError,
            zipfile.BadZipFile,
            zlib.error,
            storage.Missing,
            storage.Conflict,
        ):
            # Never echo a raw exception: ZIP paths and text belong to the sender.
            return error(422, invalid)
        finally:
            busy.release()
