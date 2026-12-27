"""One explicit, bounded set of independent GFN2-xTB points for one RDKit torsion."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import compute, conformer_pbe0, storage, torsion_point, torsion_report, workflow
from . import torsion_records as records
from .assistant._protocol import decode
from .compute._process import executable
from .conformer_pbe0 import Cancel, Download, Result
from .geometry_source import fingerprint
from .storage import Conflict, Forbidden, timestamp
from .torsion_records import BUDGET, INVALID, SCOPE, SECONDS, Choice, Source

MAX_BYTES = 2048
_HISTORY = SCOPE + "-history"


class Inputs(Choice):
    preview_id: Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]


class Run(Inputs):
    consent: bool


_REQUESTS = {
    "options": Source,
    "preview": Choice,
    "inputs": Inputs,
    "run": Run,
    "cancel": Cancel,
    "result": Result,
    "download": Download,
    **torsion_point.REQUESTS,
}
ACTIONS = tuple(f"/{SCOPE}/{key}" for key in _REQUESTS)


@dataclass
class Scan(conformer_pbe0.Batch):
    """Share the cancellation/finalization lock with the other conformer queue."""

    query: Choice
    position: int = 0


def _proposal(store, p, query):
    choice = Choice.model_validate({k: getattr(query, k) for k in Choice.model_fields})
    series = records.prepare(store, p, choice)
    target = None
    if compute.capabilities()["xtb"]["available"]:
        try:
            path = executable("xtb")
            stat = path.stat()
            target = [str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
        except (OSError, RuntimeError) as exc:
            raise Conflict("xTB 解释器配置正在变更，请重新预览。") from exc
    # Reserve a complete series before launching any new worker. Never evict an earlier run.
    size, count = storage.usage(p)
    n = len(records.ANGLES)
    fits = (
        count + 6 + 4 * n <= storage.MAX_FILES
        and size + (2 * n * records.MAX_RAW + 2 * 1024**2) <= storage.MAX_TOTAL
    )
    detail = (
        "已指定本机解释器，确认后验证 tblite 0.8.0。单线程逐点执行，任一点失败即停止。"
        if target
        else "未指定本机 xTB 环境。可先查看并下载输入，启用 tblite 0.8.0 后重启工作台。"
    )
    if not fits:
        detail = "项目剩余配额不足以保证完整保存本批次。仍可下载输入，请在独立项目重新筛查。"
    view = dict(series.view, available=bool(target) and fits, detail=detail)
    proof = {"binding": fingerprint([series.source_digest, view, target, fingerprint(p)])}
    return choice, series, view, proof


def authorize(store, p, request, previews):
    try:
        if not request.consent:
            raise Forbidden("请核对代表、旋转侧和 12 个角度，单独确认本次本机计算。")
        choice, _, view, proof = _proposal(store, p, request)
        previews.consume(SCOPE, p, proof, request.preview_id)
        if not view["available"]:
            raise Conflict(view["detail"])
        records.verified(store, p)
        return Scan(choice, proof)
    finally:
        previews.discard(request.preview_id)


def _confirmed(store, p, scan):
    current = store.load(p["id"])
    _, series, view, proof = _proposal(store, current, scan.query)
    if proof != scan.proof or not view["available"]:
        raise Conflict("确认后项目、原代表或引擎已改变，未保存本批次。请重新预览。")
    return series


def _calculate(p, series, scan, deadline):
    left = math.floor(deadline - time.monotonic())
    if scan.stopped():
        return "cancelled", {}
    if left < 1:
        return "timeout", {}
    try:
        output = compute.run_torsion_point(
            p,
            series.plan,
            series.source,
            scan.query.atoms,
            scan.position,
            timeout=min(SECONDS, left),
            cancelled=scan.stopped,
        )
        if scan.stopped():
            return "cancelled", {}
        if time.monotonic() > deadline:
            return "timeout", {}
        records.point(p, series, scan.position, output)
        return "success", output
    except RuntimeError as exc:
        # Solver errors may contain private paths. Retain only a predefined diagnosis.
        if "未收敛" in str(exc):
            return "convergence", {}
        if "超时" in str(exc) or "时限" in str(exc):
            return "timeout", {}
        if "0.8.0" in str(exc) or "未安装" in str(exc):
            return "version", {}
        return "runtime", {}
    except (Conflict, ValueError, KeyError, TypeError, IndexError, ArithmeticError, OSError):
        return "invalid", {}


def run(store, p, scan):
    if any(
        event.get(key) == scan.id
        for event in p["events"]
        for key in ("run_id", "torsion_batch_id", "conformer_batch_id", "gaussian_batch_id")
    ):
        raise Conflict("扫描编号冲突，请重新预览。")
    deadline = time.monotonic() + BUDGET
    outcomes = []
    for pos in range(1, len(records.ANGLES) + 1):
        series = _confirmed(store, p, scan)
        scan.position = pos
        state = _calculate(p, series, scan, deadline)
        outcomes.append(state)
        if state[0] != "success":
            break
    if scan.finish():
        # A cancel accepted while the last worker was returning invalidates that point.
        outcomes[-1] = ("cancelled", {})
    while len(outcomes) < len(records.ANGLES):
        outcomes.append(("skipped", {}))
    fresh = _confirmed(store, p, scan)
    return records.save(store, p, fresh, scan.id, timestamp(), outcomes)


def register(app, route, store, jobs, previews):
    def handle(pid, query):
        if isinstance(query, Run):
            return jobs.submit(pid, query, previews=previews)
        if isinstance(query, Cancel):
            return jobs.cancel_conformer(pid, query, scan=True)
        with jobs.writing(pid) as p:
            workflow.same_plan(p, query)
            if isinstance(query, torsion_point.Point):
                return torsion_point.handle(store, p, query, previews, _HISTORY)
            if not isinstance(query, (Download, Inputs)):
                previews.discard_scope((torsion_point.SCOPE, pid))
            if isinstance(query, Result):
                (entry,) = records.verified(store, p, query.run_id)
                result, files = entry
                if isinstance(query, Download):
                    previews.verify(_HISTORY, p, result, query.preview_id)
                    return torsion_report.archive(result, files, completed=True)
                return previews.issue(_HISTORY, p, result)
            scope = (SCOPE, pid)
            if not isinstance(query, Inputs):
                previews.discard_scope(scope)
            if not isinstance(query, Choice):
                return records.options(store, p, query)[1]
            _, series, view, proof = _proposal(store, p, query)
            if isinstance(query, Inputs):
                previews.verify(SCOPE, p, proof, query.preview_id)
                return torsion_report.archive(series.view, series.inputs(p), completed=False)
            ticket = previews.issue(SCOPE, p, proof, scope=scope)
            return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)

    def endpoint(model):
        async def action(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode()))
            except (ValueError, TypeError, RecursionError, OverflowError):
                reason = torsion_point.INVALID if issubclass(model, torsion_point.Point) else INVALID
                raise ValueError(reason) from None
            return await run_in_threadpool(handle, pid, query)

        return action

    for action, model in zip(ACTIONS, _REQUESTS.values(), strict=True):
        app.post(route + action)(endpoint(model))
