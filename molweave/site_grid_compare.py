"""Read two selected local eight-point receipts. Never schedule work or accept energy values."""

from __future__ import annotations

import threading
from contextlib import ExitStack
from dataclasses import dataclass
from decimal import Decimal, localcontext

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, site_energy, site_grid, site_grid_compare_files, site_methods, storage
from . import site_grid_local as local
from . import site_grid_store as records
from ._report_zip import Invalid
from .assistant._protocol import decode
from .sdf_group import fingerprint
from .solid._site_grid import LEVELS
from .storage import Conflict, Forbidden

KIND = "site-grid-compare"
MAX_BYTES = local.MAX_BYTES
INVALID = "请从当前项目已复核的本机八点结果选择另一项目与成功批次，不要传入能量、路径或文件。"
_STALE = "项目、批次或原件已变化。请重新打开本机结果并选择另一份成功批次。"
_MISSING = "无法定位另一批次的源运行。请找回同一原项目的结构、计算输入、日志与本机八点目录。"


class Options(local.Result):
    receipt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    other_project_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class Compare(Options):
    revision_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    other_grid_run_id: str = Field(pattern=r"^[0-9a-f]{12}$")


class Download(Compare, site_energy.Revoke):
    consent: bool


_MODELS = {
    "compare-options": Options,
    "compare": Compare,
    "compare-download": Download,
    "compare-revoke": site_energy.Revoke,
}
ACTIONS = tuple("/site-grid/" + name for name in _MODELS)


@dataclass
class _Batch:
    query: local.Result
    data: dict
    row: dict
    originals: list

    def public(self):
        source, info = self.data["source"], self.data["local"]
        return {
            **{k: source[k] for k in ("plan_id", "project_version", "run_id", "registration_sha256")},
            "site_grid_run_id": info["id"],
            "systems": self.row["systems"],
            **{k: info[k] for k in ("created_at", "evidence_sha256", "installation_sha256")},
            **{k: self.data[k] for k in ("batch_sha256", "receipt_sha256", "points")},
        }


def _index(store, q, peer):
    plan = peer["selected_plan_id"]
    if {plan, q.plan_id} != site_methods.METHODS.keys():
        raise Conflict("需分别选择 PBE 和 PBE-D3 原项目。请改选另一种方法，不要对比同一方法。")
    rows = records.registrations(store, peer["id"])
    batches = [
        {k: row[k] for k in ("id", "created_at", "systems", "batch_sha256")}
        for row in rows.values()
        if row["plan_id"] == plan and row["reason"] == "success"
    ]
    batches.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
    revision = fingerprint(
        [KIND, q.model_dump(include=set(Options.model_fields)), peer["updated_at"], plan, rows]
    )
    return {
        "other_project_id": peer["id"],
        "plan_id": plan,
        "revision_sha256": revision,
        "batches": batches,
    }


def _open(store, project, q, prepared):
    view, decks, originals = prepared
    data, row = local.replay_prepared(store, project, q, view, decks)
    return _Batch(q, data, row, originals)


def _peer(store, project, chosen):
    # v0.99 records bind the source registration (including the run ID) via batch_sha256,
    # but do not store the source ID separately. Only an exact reconstruction identifies it.
    systems = chosen["systems"]
    groups = {}
    for point in project["results"]:
        if (
            point.get("engine") == "cp2k"
            and point.get("status") == "success"
            and point["system_id"] in systems
            and point["plan_id"] == project["selected_plan_id"]
        ):
            groups.setdefault(point["run_id"], []).append(point)
    # A candidate must own at least two distinct registered output logs.
    if len(groups) > storage.MAX_FILES:
        raise Conflict(_MISSING)
    for rid, selected in reversed(groups.items()):
        by_id = {s["system_id"]: s for s in selected}
        if len(selected) != 2 or set(by_id) != set(systems):
            continue
        try:
            q = local.Result(
                updated_at=project["updated_at"],
                plan_id=project["selected_plan_id"],
                site_grid_run_id=chosen["id"],
                run_id=rid,
                records=[{k: by_id[s][k] for k in site_energy.Selection.model_fields} for s in systems],
            )
            prepared = site_grid.prepare_points(store, project, q)
        except (ValueError, KeyError, Conflict):
            continue
        if prepared[0]["batch_sha256"] == chosen["batch_sha256"]:
            return _open(store, project, q, prepared)
    raise Conflict(_MISSING)


def _compatible(pbe, d3):
    try:
        site_methods.same_conditions(pbe.originals, d3.originals, local=True)
    except Invalid as exc:
        raise Conflict(str(exc)) from None
    # Both batches have independently been checked against the fixed 2025.1 recipe.
    # Compare the shared installation files, not the installation digest (D3 adds dftd3.dat).
    if any(d3.row["installation"][k] != v for k, v in pbe.row["installation"].items()):
        raise Conflict("两批的 CP2K 程序、基组或赝势数据摘要不同。请选择使用相同安装文件的两批结果。")
    if pbe.originals[0].sites.keys() == pbe.originals[1].sites.keys():
        raise Conflict("A 与 B 是相同的元素和位置，无法区分方向。请选择两个不同构型的八点批次。")
    for left, right in zip(pbe.data["points"], d3.data["points"], strict=True):
        if any(
            left[k] != right[k]
            for k in ("key", "role", "cutoff_ry", "rel_cutoff_ry", "pw_meshes", "orbitals")
        ):
            raise Conflict("两边同档网格尺寸、角色或电子与轨道数不一致，请核对两份本机原件。")
    for key in ("input_sha256", "output_sha256"):
        if len({point[key] for batch in (pbe, d3) for point in batch.data["points"]}) != 16:
            raise Conflict("16 点中存在重复输入或日志，无法核对两批独立结果。")


def _summary(pbe, d3):
    _compatible(pbe, d3)
    # Each replay computes Δ from the two decimal FORCE_EVAL tokens in this exact level.
    # Carry exact_eh through both subtractions. Display floats never enter the arithmetic.
    with localcontext() as ctx:
        ctx.prec = site_energy.ENERGY_PRECISION
        rows, differences = [], {}
        for key, left, right in zip(LEVELS, pbe.data["rows"], d3.data["rows"], strict=True):
            if left["key"] != key or right["key"] != key:
                raise Conflict(_STALE)
            x, y = left["delta"], right["delta"]
            differences[key] = Decimal(y["exact_eh"]) - Decimal(x["exact_eh"])
            rows.append(
                {
                    "key": key,
                    "cutoff_ry": LEVELS[key][0],
                    "rel_cutoff_ry": LEVELS[key][1],
                    "pbe": x,
                    "d3": y,
                    "delta": site_energy.energy_units(differences[key]),
                    "vs_base": site_energy.energy_units(differences[key] - differences["a"]),
                }
            )
        changes = [
            {
                "from": a,
                "to": b,
                "label": label,
                "change": site_energy.energy_units(differences[b] - differences[a]),
            }
            for a, b, label in site_grid._CHANGES
            if a != "original"
        ]
    source = pbe.data["source"]
    data = {
        "schema": "site-grid-compare-v1",
        "version": __version__,
        "kj_mol_per_eh": source["kj_mol_per_eh"],
        "settings": {
            "cp2k_version": source["version"],
            "basis": source["basis"],
            "k_mesh": source["k_mesh"],
            "controls": source["controls"],
        },
        "methods": {"pbe": pbe.public(), "d3": d3.public()},
        "rows": rows,
        "changes": changes,
        "warnings": [
            "同档、固定几何下的整胞电子能差。δ 为正表示加入 D3 后 B−A 增大。不同网格不可相减来代表方法改变。",
            "只比较两种处理的差值变化，不能分离单独的 D3 项或证明收敛、精度、位点稳定性及吸附自由能。",
            "未扣除基底与客体，未按分子数折算。原件相符只说明记录自洽，不能认证计算来源。",
        ],
    }
    return {**data, "receipt_sha256": fingerprint(data)}


def _respond(store, projects, pid, q, previews):
    p, peer = projects[pid], projects[q.other_project_id]
    first = _open(store, p, q, site_grid.prepare_points(store, p, q))
    if first.data["receipt_sha256"] != q.receipt_sha256:
        raise Conflict(_STALE)
    index = _index(store, q, peer)
    if not isinstance(q, Compare):
        local._unchanged(store, p, q, first.row)
        return index
    if index["revision_sha256"] != q.revision_sha256:
        raise Conflict(_STALE)
    chosen = next((r for r in index["batches"] if r["id"] == q.other_grid_run_id), None)
    if chosen is None:
        raise Conflict("仅能选择另一份项目已成功保存的本机八点批次。请刷新列表。")
    other = _peer(store, peer, chosen)
    result = _summary(first, other) if q.plan_id == "cp2k-pbe" else _summary(other, first)
    proof = {"revision": q.revision_sha256, "receipt": result["receipt_sha256"]}
    if isinstance(q, Download):
        previews.verify(KIND, p, proof, q.preview_id)
        package = site_grid_compare_files.archive(result)
    # Claims exclude app writers; re-read both original registrations and all local
    # artifact bytes in case a backup was replaced during comparison or packaging.
    local._unchanged(store, p, first.query, first.row)
    local._unchanged(store, peer, other.query, other.row)
    if _index(store, q, peer) != index:
        raise Conflict(_STALE)
    if isinstance(q, Download):
        previews.consume(KIND, p, proof, q.preview_id)
        return site_grid._package(package, "compare")
    key = previews.issue(KIND, p, proof, scope=(KIND, pid))["preview_id"]
    return {**result, "preview_id": key, "expires_in": previews.TTL}


def register(app, route, store, jobs, previews):
    capacity = threading.BoundedSemaphore(2)

    def respond(pid, action, body):
        scope = KIND, pid
        args = None
        try:
            if len(body) > MAX_BYTES:
                raise ValueError
            args = decode(body.decode("utf-8"))
            q = _MODELS[action].model_validate(args)
            if isinstance(q, Options) and (
                len(q.records) != 2 or q.records[0].system_id == q.records[1].system_id
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError, OverflowError):
            if (
                action == "compare-download"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=scope)
            raise ValueError(INVALID) from None
        if action == "compare-revoke":
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        try:
            if isinstance(q, Download) and not q.consent:
                previews.discard(q.preview_id, scope=scope)
                raise Forbidden("请确认下载两批本机结果的同档比较图表。")
            if pid == q.other_project_id:
                if isinstance(q, Download):
                    previews.discard(q.preview_id, scope=scope)
                raise Conflict("请选择另一种方法的独立原项目。")
            with ExitStack() as stack:
                projects = {
                    key: stack.enter_context(jobs.writing(key))
                    for key in sorted((pid, q.other_project_id))
                }
                # A duplicate refused at claim time must not retire the first request's ticket.
                if isinstance(q, Download):
                    stack.callback(previews.discard, q.preview_id, scope=scope)
                return _respond(store, projects, pid, q, previews)
        except site_energy._BAD:
            if isinstance(q, Download):
                previews.discard(q.preview_id, scope=scope)
            raise Conflict(_MISSING) from None

    def endpoint(action):
        async def post(pid: str, request: Request):
            heavy = action != "compare-revoke"
            if heavy and not capacity.acquire(blocking=False):
                raise Conflict("正在复核其他本机批次，请稍后重试。")
            try:
                return await run_in_threadpool(respond, pid, action, await request.body())
            finally:
                if heavy:
                    capacity.release()

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
