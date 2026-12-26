"""Explicit four-point CP2K grid checks. A separate experiment, never a single-point result."""

from __future__ import annotations

import asyncio
import json
import math
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, chemistry, grid_files, grid_import, solid, visual, workflow
from .chemistry.context import context
from .chemistry.periodic import cp2k_text, mesh
from .grid_files import DAMAGED, digest, require
from .models import PlanChoice
from .storage import (
    MAX_FILES,
    MAX_TOTAL,
    Conflict,
    Forbidden,
    Missing,
    encode,
    safe_path,
    timestamp,
    uid,
    usage,
)

KIND = "cp2k-grid"
RESULT = "cp2k-grid-result"
UPLOAD_ROUTES = ("/cp2k/grid/import/preview", "/cp2k/grid/import/save")
UPLOAD_LIMIT = grid_files.MAX_SIZE
IMPORT = "cp2k-grid-import"
PLANS = ("cp2k-pbe", "cp2k-pbe-d3")
POINTS = {"a": (500, 60), "b": (650, 60), "c": (500, 80), "d": (650, 80)}
TIMEOUT = 1200
INVALID = "网格实验只接受当前方案和对应预览、授权或记录编号。"
BAD_SOURCE = "无法核对原始晶胞、原子顺序或已保存的 CP2K 输入。请保留原项目并在新项目中核对重建。"
TICKET = r"^[A-Za-z0-9_-]{32}$"
IDENTIFIER = r"^[0-9a-f]{32}$"
BAD_DATA = (
    OSError,
    Missing,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
    ArithmeticError,
)


class Choice(PlanChoice):
    plan_id: Literal["cp2k-pbe", "cp2k-pbe-d3"]


class Inputs(Choice):
    preview_id: str = Field(pattern=TICKET)


class Run(Inputs):
    consent: bool = False


class Cancel(Choice):
    job_id: str = Field(pattern=IDENTIFIER)


class Result(Choice):
    run_id: str = Field(pattern=IDENTIFIER)


class Download(Result):
    snapshot_id: str = Field(pattern=TICKET)


def _hash(data):
    return digest(json.dumps(data, sort_keys=True, allow_nan=False, ensure_ascii=False).encode())


def _original(store, p, scope, name):
    (item,) = (f for f in p["files"] if f["scope"] == scope and f["path"] == name)
    require(item["system_id"] == "s1" and not item.get("run_id"))
    path = store.file(p, item)
    require(path.stat().st_size <= 16 * 1024**2)
    return path.read_bytes()


def _check_decks(original, decks):
    # Independently pin all physical options to the project's base deck.
    require(set(decks) == POINTS.keys())
    for label, (cutoff, rel) in POINTS.items():
        deck = decks[label]
        expected = re.sub(rb"(?m)^  PROJECT mw_s1_(pbe|d3)$", rb"\g<0>_" + label.encode(), original)
        expected = expected.replace(b"      CUTOFF 500\n", f"      CUTOFF {cutoff}\n".encode())
        expected = expected.replace(b"      REL_CUTOFF 60\n", f"      REL_CUTOFF {rel}\n".encode())
        require(expected == deck)


def _source(store, p, plan):
    if (
        plan["id"] not in PLANS
        or not plan["ready"]
        or plan["system_ids"] != ["s1"]
        or len(p["systems"]) != 1
        or len(p["structures"]) != 1
    ):
        raise Conflict("网格实验只接受一个已就绪的 CP2K PBE 或 PBE-D3 周期晶胞。")
    s, st = p["systems"][0], p["structures"][0]
    ctx = context(p)
    if (
        s["format"] not in {"poscar", "cif"}
        or s["role"] not in {"primary", "bulk"}
        or s.get("fragments")
        or s["charge"] != 0
        or s["multiplicity"] != 1
        or st["pbc"] != [True, True, True]
        or st["periodic"] is not True
        or ctx.has(
            r"表面|薄层|单层|薄膜|界面|吸附|二维|石墨烯|金属态|费米面|铁磁|磁序|磁矩|"
            r"surface|monolayer|slab|thin.film|adsorp|adsorb|graphene|\bmetallic\b|fermi.surface|spin.polar",
            all_text=True,
        )
    ):
        raise Conflict("只支持中性单重态、三维周期的体相 POSCAR 或 CIF。表面、金属与磁性体系不适用。")
    count = len(st["atoms"])
    if not 1 <= count <= 32:
        raise Conflict("四点实验限 1–32 个原子，较大体系请另评估计算资源。")
    # Old plans retain their original wording. Recheck current chemistry eligibility as well.
    current = chemistry.propose_plans({**p, "version": __version__})
    if not any(q["id"] == plan["id"] and q["ready"] for q in current):
        raise Conflict("当前模型不适合此晶胞。请复核周期性、金属性、占据、自旋和数据文件。")
    cell = st["cell"]
    volume = float(np.dot(cell[0], np.cross(cell[1], cell[2])))
    k_mesh = mesh(cell)
    if not 0 < volume <= 1000 or math.prod(k_mesh) > 512:
        raise Conflict("四点实验限晶胞体积不超过 1000 Å³ 且初始 k 网格乘积不超过 512。")
    raw = _original(store, p, "structure", f"structures/s1/s1-original.{s['format']}")
    require(raw == s["text"].encode() == st["original"].encode())
    xyz = _original(store, p, "structure", "structures/s1/s1.xyz")
    require(st["xyz"].encode() == xyz)
    rebuilt = visual.prepare_structure(s)
    fields = (
        "id",
        "format",
        "role",
        "charge",
        "multiplicity",
        "atoms",
        "periodic",
        "pbc",
        "cell",
        "xyz",
    )
    require(_hash([st[k] for k in fields]) == _hash([rebuilt[k] for k in fields]))
    name = f"s1-{plan['id']}.inp"
    original = _original(store, p, "plan", "inputs/cp2k/" + name)
    # Same renderer as write_periodic_inputs. Neither reading the source nor
    # previewing an external archive should create files in the project.
    require(original == cp2k_text(ctx.systems[0], plan["id"] == "cp2k-pbe-d3").encode("ascii"))
    decks = solid.grid_inputs(p, plan)
    _check_decks(original, decks)
    source = {
        "plan_id": plan["id"],
        "system_id": "s1",
        "method": plan["method"],
        "basis": plan["basis"],
        "atom_count": count,
        "elements": [a["element"] for a in st["atoms"]],
        "cell": cell,
        "volume_a3": volume,
        "k_mesh": k_mesh,
        "d3": plan["id"].endswith("-d3"),
        "charge": 0,
        "multiplicity": 1,
        "max_scf": 120,
        "eps_scf": 1e-7,
        "points": [{"id": k, "cutoff_ry": x, "rel_cutoff_ry": y} for k, (x, y) in POINTS.items()],
        "timeout": TIMEOUT,
        "point_timeout": 300,
        "source_sha256": digest(raw),
        "base_input_sha256": digest(original),
        "inputs_sha256": grid_files.hashes(decks),
    }
    return source, decks


def source_for(store, p, query):
    plan = workflow.same_plan(p, query)
    try:
        return _source(store, p, plan)
    except BAD_DATA as exc:
        raise Conflict(BAD_SOURCE) from exc


def preview(store, p, query):
    source, decks = source_for(store, p, query)
    cap = solid.grid_capability(d3=source["d3"])
    budget, count = usage(p)
    space = budget + grid_files.MAX_SIZE <= MAX_TOTAL and count + grid_files.MAX_COUNT <= MAX_FILES
    view = {
        **source,
        "system_name": p["systems"][0]["name"],
        "ready": cap["available"] and space,
        "detail": cap["detail"] if space else "项目需预留 48 MiB 和 32 个文件的配额。请在新项目尝试。",
        "warnings": [
            "固定几何、晶胞和 k 网格，假设非磁性且整数占据。请先确认体系不是金属或开壳层。",
            "四点串行计算，每点最多 300 秒，总计最多 1200 秒。失败或取消后停止，不提供整批差值。",
            "高对称结构受力可能接近零。仍需独立检查 k 点、轨道基组和目标能差。",
        ],
    }
    return view, cap["fingerprint"], decks


def _binding(view, fingerprint):
    return {"view": view, "fingerprint": fingerprint}


@dataclass
class Experiment:
    query: Choice
    binding: dict
    stop: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    finishing: bool = False

    def cancel(self):
        with self.lock:
            if self.finishing:
                return False
            self.stop.set()
            return True

    def finish(self, status):
        with self.lock:
            self.finishing = True
            if self.stop.is_set() and status == "success":
                raise Conflict("核验前已取消本批次，未保留成功结论。")


def authorize(store, p, request, previews):
    if not request.consent:
        raise Forbidden("请先核对四组参数和开销，再单独确认本次 CP2K 批量计算。")
    view, fingerprint, _ = preview(store, p, request)
    binding = _binding(view, fingerprint)
    previews.consume(KIND, p, binding, request.preview_id)
    if not view["ready"]:
        raise Conflict(view["detail"])
    return Experiment(Choice(plan_id=request.plan_id), binding)


def _verify(store, p, data, fingerprint):
    # Solid reads only an immutable copy of the bytes that will be archived.
    with TemporaryDirectory(dir=store.project_dir(p["id"])) as temp:
        for name, raw in data.items():
            target = Path(temp) / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(raw)
        summary = solid.verify_grid(p, workflow.selected(p), Path(temp))
    report = json.loads(data["grid.json"])
    require(report["timeout_s"] == TIMEOUT and report["fingerprint"] == fingerprint)
    points = summary["points"]
    require([r["id"] for r in points] == list(POINTS))
    require(all((r["cutoff_ry"], r["rel_cutoff_ry"]) == POINTS[r["id"]] for r in points))
    if summary["status"] == "success":
        require(all(r["status"] == "success" and math.isfinite(r["energy_eh"]) for r in points))
        require({"comparisons.csv", "force-deltas.csv"} <= data.keys())
        require(
            [(r["from"], r["to"], r["parameter"]) for r in summary["comparisons"]]
            == [
                ("a", "b", "CUTOFF"),
                ("c", "d", "CUTOFF"),
                ("a", "c", "REL_CUTOFF"),
                ("b", "d", "REL_CUTOFF"),
            ]
        )
    else:
        require(summary["status"] in ("failed", "cancelled") and summary["comparisons"] == [])
        require(not {"comparisons.csv", "force-deltas.csv"}.intersection(data))
    return summary


def _check_current(store, p):
    if _hash(store.load(p["id"])) != _hash(p):
        raise Conflict("项目内容已经变化，请重新打开项目核对。")


def _record(store, p, bundle, source, data, summary, fingerprint, *, origin=None):
    """Bind data, scope and provenance before the transaction commits."""
    record = {
        "id": uid(),
        "created_at": timestamp(),
        "plan_id": source["plan_id"],
        "status": summary["status"],
        "bundle": bundle.key,
    }
    if origin is not None:
        record["origin"] = origin
    receipt = encode(
        {
            "version": __version__,
            "project_id": p["id"],
            "record": record,
            "source": source,
            "engine_fingerprint": fingerprint,
            "summary_sha256": _hash(summary),
            "files": grid_files.hashes(data),
        }
    )
    require(len(receipt) <= 65536)
    (bundle.root / "receipt.json").write_bytes(receipt)
    record.update(
        sha256=digest(receipt),
        size=sum(map(len, data.values())) + len(receipt),
        count=len(data) + 1,
    )
    _check_current(store, p)
    p.setdefault("grid_runs", []).insert(0, record)
    size, count = usage(p)
    if size > MAX_TOTAL or count > MAX_FILES:
        raise Conflict("项目空间不足，网格实验未保存。")
    return record["id"]


def run(store, p, experiment):
    _check_current(store, p)
    source, decks = source_for(store, p, experiment.query)
    fingerprint = experiment.binding["fingerprint"]
    require(all(source[key] == experiment.binding["view"][key] for key in source))
    plan = workflow.selected(p)
    with store.transaction(p) as bundle:
        folder = bundle.root / "grid"
        folder.mkdir()
        summary = solid.run_grid(
            p, plan, folder, timeout=TIMEOUT, fingerprint=fingerprint, cancelled=experiment.stop.is_set
        )
        experiment.finish(summary["status"])
        try:
            _check_current(store, p)
            require(_hash(source) == _hash(source_for(store, p, experiment.query)[0]))
            data = grid_files.capture(folder, decks)
            require(_hash(_verify(store, p, data, fingerprint)) == _hash(summary))
            _record(store, p, bundle, source, data, summary, fingerprint)
        except BAD_DATA as exc:
            raise Conflict(DAMAGED) from exc
    return summary["status"] == "success"


def _read(store, p, query):
    source, decks = source_for(store, p, query)
    try:
        (record,) = (v for v in p.get("grid_runs", []) if v["id"] == query.run_id)
        bundle = record["bundle"]
        require(record["plan_id"] == query.plan_id and re.fullmatch(IDENTIFIER, bundle))
        root = safe_path(store.project_dir(p["id"]), "files/" + bundle, regular=False)
        receipt = safe_path(root, "receipt.json")
        require(receipt.stat().st_size <= 65536)
        raw = receipt.read_bytes()
        require(digest(raw) == record["sha256"])
        meta = json.loads(raw)
        require(meta["project_id"] == p["id"] and _hash(meta["source"]) == _hash(source))
        expected = {k: record[k] for k in ("id", "created_at", "plan_id", "status", "bundle")}
        if "origin" in record:
            require(isinstance(record["origin"], dict))
            expected["origin"] = record["origin"]
        require(meta["record"] == expected)
        require(meta["version"] in grid_import.VERSIONS)
        data = grid_files.capture(safe_path(root, "grid", regular=False), decks)
        require(meta["files"] == grid_files.hashes(data) and record["count"] == len(data) + 1)
        require(record["size"] == sum(map(len, data.values())) + len(raw))
        if "origin" in record:
            summary = grid_import.verify_saved(
                p, workflow.selected(p), data, record["origin"], meta["engine_fingerprint"]
            )
        else:
            summary = _verify(store, p, data, meta["engine_fingerprint"])
        require(meta["summary_sha256"] == _hash(summary) and record["status"] == summary["status"])
        provenance = {
            "version": meta["version"],
            "created_at": record["created_at"],
            "run_id": record["id"],
            "engine_fingerprint": meta["engine_fingerprint"],
        }
        view = grid_import.result_view(summary, source, query.run_id, record["created_at"])
        if "origin" in record:
            view["origin"] = record["origin"]
        _check_current(store, p)
        return view, source, data, provenance, record["sha256"]
    except BAD_DATA as exc:
        raise Conflict(DAMAGED) from exc


def _download(name, data):
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-grid-{name}.zip"'},
    )


def _parse(model, body):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    try:
        if len(body) > 4096:
            raise ValueError
        return model.model_validate(json.loads(body.decode(), object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError(INVALID) from exc


def register(app, route, store, jobs, previews):
    _register_uploads(app, route, store, jobs, previews)

    def respond(pid, query):
        if isinstance(query, Run):
            return jobs.submit(pid, query, previews=previews)
        if isinstance(query, Cancel):
            return jobs.cancel_grid(pid, query)
        with jobs.writing(pid) as p:
            if isinstance(query, Result):
                view, source, data, provenance, receipt = _read(store, p, query)
                binding = {"view": view, "receipt": receipt}
                if isinstance(query, Download):
                    previews.verify(RESULT, p, binding, query.snapshot_id)
                    name = "review" if "origin" in view else "results"
                    return _download(name, grid_files.archive(source, data, view, provenance))
                ticket = previews.issue(RESULT, p, binding)
                return {**view, "snapshot_id": ticket["preview_id"]}
            view, fingerprint, decks = preview(store, p, query)
            binding = _binding(view, fingerprint)
            if isinstance(query, Inputs):
                previews.verify(KIND, p, binding, query.preview_id)
                source = {
                    k: v
                    for k, v in view.items()
                    if k not in ("system_name", "detail", "ready", "warnings")
                }
                data = {f"{k}/input.inp": v for k, v in decks.items()}
                return _download("inputs", grid_files.archive(source, data))
            ticket = previews.issue(KIND, p, binding)
            return {**view, "preview_id": ticket["preview_id"]}

    def endpoint(model):
        async def action(pid: str, request: Request):
            query = _parse(model, await request.body())
            return await run_in_threadpool(respond, pid, query)

        return action

    for action, model in (
        ("preview", Choice),
        ("inputs", Inputs),
        ("run", Run),
        ("cancel", Cancel),
        ("result", Result),
        ("download", Download),
    ):
        app.add_api_route(route + "/cp2k/grid/" + action, endpoint(model), methods=["POST"])


def _save_external(store, p, query, source, decks, summary, data, origin, fingerprint):
    try:
        with store.transaction(p) as bundle:
            folder = bundle.root / "grid"
            folder.mkdir()
            for label in POINTS:
                (folder / label).mkdir()
            # Only the exact allowlisted, regenerated files and checked log text
            # can enter the private transaction. The original ZIP is discarded.
            for name, payload in data.items():
                require(grid_files.MEMBER.fullmatch(name))
                with (folder / name).open("xb") as output:
                    output.write(payload)
            require(grid_files.capture(folder, decks) == data)
            require(_hash(source) == _hash(source_for(store, p, query)[0]))
            run_id = _record(store, p, bundle, source, data, summary, fingerprint, origin=origin)
        return {"plan_id": query.plan_id, "run_id": run_id, "origin": origin}
    except BAD_DATA as exc:
        raise Conflict("无法完整保存核验记录，请检查项目空间和写入权限。") from exc


def _receive(store, p, query, raw, previews, ticket):
    binding = {"sha256": digest(raw), "project": _hash(p), "plan_id": query.plan_id}
    if ticket:
        previews.consume(IMPORT, p, binding, ticket)
    source, decks = source_for(store, p, query)
    summary, data, origin, fingerprint = grid_import.verify(p, workflow.selected(p), source, decks, raw)
    for row in p.get("grid_runs", ()):
        parent = row.get("origin", {})
        if not isinstance(parent, dict):
            raise Conflict(DAMAGED)
        if (
            origin["run_id"] in (row["id"], parent.get("run_id"))
            or parent.get("archive_sha256") == origin["archive_sha256"]
        ):
            raise Conflict("当前项目已有这批记录。请直接复核已有批次，或另建同一方案的项目。")
    used, count = usage(p)
    if used + sum(map(len, data.values())) + 65536 > MAX_TOTAL or count + len(data) + 1 > MAX_FILES:
        raise Conflict("项目剩余空间或文件配额不足，请另建同一方案的项目。")
    _check_current(store, p)
    if ticket:
        return _save_external(store, p, query, source, decks, summary, data, origin, fingerprint)
    preview_id = previews.issue(IMPORT, p, binding)["preview_id"]
    return {
        **source,
        **summary,
        "system_name": p["systems"][0]["name"],
        "origin": origin,
        "preview_id": preview_id,
    }


def _upload_options(request, save):
    headers = request.headers
    allowed = {"x-grid-plan"}
    if save:
        allowed.update(("x-grid-consent", "x-grid-preview"))
    if (
        any(k.startswith("x-grid-") and k not in allowed for k in headers)
        or len(headers.getlist("x-grid-plan")) != 1
        or headers["x-grid-plan"] not in PLANS
        or len(headers.getlist("x-molweave-token")) != 1
        or "content-disposition" in headers
    ):
        raise ValueError("仅接受当前已选周期方案和原始 ZIP。请勿提交文件路径或其他参数。")
    if save:
        if headers.getlist("x-grid-consent") != ["true"]:
            raise Forbidden("请核对来源和四点预览，再明确确认保存这份外部记录。")
        if len(headers.getlist("x-grid-preview")) != 1 or not re.fullmatch(
            TICKET, headers["x-grid-preview"]
        ):
            raise ValueError("请先选择 ZIP 并预览。")
    return Choice(plan_id=headers["x-grid-plan"]), headers.get("x-grid-preview")


def _register_uploads(app, route, store, jobs, previews):
    # Bound concurrent memory independently of the normal simulation queue.
    gate = threading.Lock()

    def respond(pid, query, raw, ticket):
        with jobs.writing(pid) as p:
            return _receive(store, p, query, raw, previews, ticket)

    async def upload(pid: str, request: Request):
        save = request.url.path.endswith(UPLOAD_ROUTES[1])
        query, ticket = _upload_options(request, save)
        if not gate.acquire(blocking=False):
            raise Conflict("已有四点结果包正在核验，请稍后再试。")
        try:
            body = bytearray()
            total = int(request.headers["content-length"])
            try:
                async with asyncio.timeout(30):
                    async for part in request.stream():
                        if len(body) + len(part) > min(total, UPLOAD_LIMIT):
                            raise ValueError("ZIP 实际大小超过申报长度或上限。")
                        body.extend(part)
            except TimeoutError as exc:
                raise Conflict("本机读取超时。请重新选择完整结果 ZIP。") from exc
            if len(body) != total or not body:
                raise ValueError("请选择非空的完整 ZIP。")
            return await run_in_threadpool(respond, pid, query, body, ticket)
        finally:
            gate.release()

    for action in UPLOAD_ROUTES:
        app.add_api_route(route + action, upload, methods=["POST"])
