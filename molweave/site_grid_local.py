"""Eight fresh CP2K single points on an ordered pair. No uploaded input enters this runner."""

from __future__ import annotations

import threading
import time
from hashlib import sha256
from typing import Literal

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import grid, site_energy, site_grid, site_grid_files, storage
from . import site_grid_store as records
from .assistant._protocol import decode
from .models import Payload
from .sdf_group import fingerprint
from .solid import _grid, _grid_setup, _run, _site_grid
from .storage import Conflict, Forbidden

KIND = "site-grid-local"
REVIEW = "site-grid-local-review"
POINT_SECONDS = 600
TOTAL_SECONDS = 4800
MAX_BYTES = 4096
INVALID = "请从同次原位点核对选择 A、B 与本机批次，不接受外部输入、命令或参数。"
_BAD = (*site_energy._BAD, Conflict)


class Run(site_grid.Permission):
    pass


class Cancel(Payload):
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    plan_id: Literal["cp2k-pbe", "cp2k-pbe-d3"]
    run_id: str = Field(pattern=r"^[a-f0-9]{12}$")


class Result(site_energy.Query):
    site_grid_run_id: str = Field(pattern=r"^[a-f0-9]{12}$")


class Review(Result, site_energy.Revoke):
    consent: bool


_MODELS = {
    "local": site_energy.Query,
    "run": Run,
    "cancel": Cancel,
    "result": Result,
    "review": Review,
    "local-revoke": site_energy.Revoke,
}
ACTIONS = tuple("/site-grid/" + v for v in _MODELS)


def _scope(pid):
    return KIND, pid


def _query(q):
    return site_energy.Query(**q.model_dump(include=set(site_energy.Query.model_fields)))


def _preview(store, p, q, *, active=None, busy=False):
    view, _ = site_grid.prepare(store, p, q)
    histories, space, inventory = records.history(store, p, view)
    config = None
    if busy:
        detail = "此项目的位点网格正在执行，请等待或回到同次运行、同一 A/B 查看进度。"
    elif not space:
        detail = records.FULL
    else:
        try:
            config = _grid_setup.installation(q.plan_id == "cp2k-pbe-d3")
            detail = "已核对本机程序与数据文件，未启动。请确认安装为 CP2K 2025.1，实际版本将逐点核验。"
        except (OSError, ValueError, RuntimeError):
            detail = "请管理员设置 MOLWEAVE_CP2K_EXE 和 MOLWEAVE_CP2K_DATA，备齐基组、赝势及所需色散数据。仍可外部交回或核对已保存的本机记录。"
    local = {
        "ready": config is not None,
        "detail": detail,
        "point_seconds": POINT_SECONDS,
        "total_seconds": TOTAL_SECONDS,
        "threads": 1,
        "points": 8,
        "max_batches": records.LIMIT,
        "reserve_mib": records.RESERVE // 1024**2,
        "history": [h for h in histories if not active or h["id"] != active["site_grid_run_id"]],
        "active": active,
    }
    # Include the resolved installation location in the private grant, not in any client data.
    binding = {
        "batch": view["batch_sha256"],
        "inventory": inventory,
        "installation": fingerprint([str(config[0]), str(config[1]), config[2]]) if config else None,
        "budget": [POINT_SECONDS, TOTAL_SECONDS, records.RESERVE, records.LIMIT],
    }
    return {**view, "local": local}, binding, config


class Batch(grid.Experiment):
    def __init__(self, q, binding, config):
        super().__init__(_query(q), binding)
        self.id = storage.uid()[:12]
        self.config = config
        self.point = None
        self.completed = 0
        self.message = ""

    def cancel(self):
        with self.lock:
            if self.finishing or self.stop.is_set():
                return False
            self.stop.set()
            return True

    def progress(self, item):
        with self.lock:
            item.update(site_grid_run_id=self.id, point=self.point, completed=self.completed)
            if self.message:
                item["message"] = self.message
            elif item["status"] == "failed":
                return item
            elif self.stop.is_set():
                item["message"] = "正在取消位点网格计算，等待清理临时目录。"
            elif self.completed == 8:
                item["message"] = "八点已返回，正在核对整批原件。"
            elif self.point:
                item["message"] = f"本机位点网格 · 第 {self.completed + 1}/8 点 · {self.point}"
        return item

    def begin(self, folder):
        with self.lock:
            self.point = folder

    def advance(self):
        with self.lock:
            self.completed += 1
            self.point = None

    def seal(self, reason):
        with self.lock:
            self.finishing = True
            return "cancelled" if self.stop.is_set() else reason


def authorize(store, p, q, previews):
    try:
        if not q.consent:
            raise Forbidden("须逐批明确授权本机顺序运行并保存八个点。")
        view, binding, config = _preview(store, p, q)
        previews.verify(KIND, p, binding, q.preview_id)
        previews.consume(KIND, p, binding, q.preview_id)
        if not config:
            raise Conflict(view["local"]["detail"])
        return Batch(q, binding, config)
    finally:
        previews.discard(q.preview_id, scope=_scope(p["id"]))


def _checked(view, decks, materials, row):
    """Replay all points from bytes. Local receipt hashes cover streams, ordered roles and run."""
    entries, diagnostics = {}, {}
    for point in view["points"]:
        folder = point["folder"]
        entries[folder + "/deck.inp"] = materials[folder + "/input.inp"]
        entries[folder + "/run.out"] = materials[folder + "/run.out"]
        diagnostics[folder] = materials[folder + "/stderr.txt"]
    if sum(map(len, entries.values())) > site_grid_files.MAX_RAW:
        raise ValueError
    data = site_grid.summarize(view, decks, entries, diagnostics=diagnostics)
    data.pop("receipt_sha256")
    data["local"] = records.info(row, receipt=True)
    data["local"].update(
        evidence_sha256=fingerprint(row["files"]),
        command="cp2k -i input.inp",
        point_seconds=POINT_SECONDS,
        total_seconds=TOTAL_SECONDS,
        threads=1,
    )
    data["warnings"] = [
        *view["source"]["warnings"],
        "本机受控运行。八点串行，逐点从原始输入和日志重算。安装摘要不证明执行环境或结果真实无误。",
        "a 是同一设置的独立复算。整胞 B−A 的变化只反映网格敏感性，不能证明网格收敛、方法精度、位点稳定性或吸附自由能。",
    ]
    data["changes"][-1]["label"] = "本机复算基准减原项目，设置相同"
    return {**data, "receipt_sha256": fingerprint(data)}


def _replay(store, p, q):
    view, decks = site_grid.prepare(store, p, q)
    return replay_prepared(store, p, q, view, decks)


def replay_prepared(store, p, q, view, decks):
    """Reopen a registered batch against the same trusted, regenerated decks."""
    row, materials = records.load(store, p, view, q.site_grid_run_id)
    try:
        data = _checked(view, decks, materials, row)
        if row["proof"] != data["receipt_sha256"]:
            raise ValueError
        return data, row
    except _BAD:
        raise Conflict(records.DAMAGED) from None


def _unchanged(store, p, q, row):
    # The project claim excludes application writers. Check for out-of-band
    # replacements as well, including changes while a review ZIP was built.
    current = store.load(p["id"])
    view, _ = site_grid.prepare(store, current, q)
    verified, _ = records.load(store, current, view, q.site_grid_run_id, hashes_only=True)
    if row != verified:
        raise Conflict(records.DAMAGED)


def _execute(view, decks, task, materials, deadline):
    d3 = task.query.plan_id == "cp2k-pbe-d3"
    if task.stop.is_set():
        return "cancelled"
    if not _run._GATE.acquire(blocking=False):
        return "busy"
    try:
        if _grid_setup.installation(d3) != task.config:
            return "changed"
        total = 0
        checked = []
        for point in view["points"]:
            folder = point["folder"]
            task.begin(folder)
            deck = decks[folder + "/deck.inp"]
            raw, diag, code = _grid._execute(
                task.config, deck, d3, deadline, task.stop.is_set, point_seconds=POINT_SECONDS
            )
            if code != "exited":
                return (
                    code
                    if code in ("timeout", "process", "changed", "quota", "cancelled")
                    else "process"
                )
            total += len(deck) + len(raw)
            if (
                total > site_grid_files.MAX_RAW
                or len(raw) > site_grid_files.MAX_LOG
                or len(diag) > records.MAX_DIAG
            ):
                return "quota"
            try:
                current = _site_grid.inspect(point, deck, raw, view["source"], local_stderr=diag)
                site_grid.check_next(checked, current)
            except ValueError as exc:
                return "scf" if "SCF 未收敛" in str(exc) or "EPS_SCF" in str(exc) else "invalid"
            materials[folder + "/input.inp"] = deck
            materials[folder + "/run.out"] = raw
            materials[folder + "/stderr.txt"] = diag
            task.advance()
        return "success"
    except (RuntimeError, OSError, ValueError):
        return "changed"
    finally:
        _run._GATE.release()


def run(store, p, task):
    """Called only after Jobs has claimed the project and consumed a separate local grant."""
    try:
        return _run_batch(store, p, task)
    except _BAD:
        raise Conflict("本机网格运行未能核对或保存，原件或环境可能已变。请重新打开项目检查。") from None


def _run_batch(store, p, task):
    pid = p["id"]
    current = store.load(pid)
    view, decks = site_grid.prepare(store, current, task.query)
    _, space, inventory = records.history(store, current, view)
    if (
        not space
        or inventory != task.binding["inventory"]
        or view["batch_sha256"] != task.binding["batch"]
    ):
        raise Conflict("原始运行或可用空间已变，请重新核对。")
    materials = {}
    deadline = time.monotonic() + TOTAL_SECONDS
    reason = _execute(view, decks, task, materials, deadline)
    row = records.record(view, task.id, task.config[2], reason, task.completed)
    if reason == "success":
        row["files"] = {name: sha256(data).hexdigest() for name, data in materials.items()}
        try:
            row["proof"] = _checked(view, decks, materials, row)["receipt_sha256"]
        except _BAD:
            reason = "invalid"
    latest = store.load(pid)
    verified, _ = site_grid.prepare(store, latest, task.query)
    if verified != view:
        raise Conflict("计算期间原件已变，请检查本机项目。")
    if reason == "success" and time.monotonic() >= deadline:
        reason = "timeout"
    reason = task.seal(reason)
    if reason != "success":
        materials = {}
        row.update(files={}, proof=None, reason=reason)
    records.publish(store, latest, row, materials)
    task.message = records.info(row)["message"]
    return reason == "success"


def register(app, route, store, jobs, previews):
    capacity = threading.BoundedSemaphore(2)

    def respond(pid, action, body):
        scope = _scope(pid)
        args = None
        try:
            if len(body) > MAX_BYTES:
                raise ValueError
            args = decode(body.decode("utf-8"))
            q = _MODELS[action].model_validate(args)
            if isinstance(q, site_energy.Query) and (
                len(q.records) != 2 or q.records[0].system_id == q.records[1].system_id
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError, OverflowError):
            if (
                action != "local-revoke"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=scope)
            raise ValueError(INVALID) from None
        if action == "run":
            return jobs.submit(pid, q, previews=previews)
        if action == "cancel":
            return jobs.cancel_site_grid(pid, q)
        if action == "local-revoke":
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        if action == "local":
            with jobs.reading_sites(pid) as p:
                previews.discard_scope(scope)
                busy, active = jobs.site_status(pid, q)
                view, binding, _ = _preview(store, p, q, active=active, busy=busy)
                key = previews.issue(KIND, p, binding, scope=scope)["preview_id"]
                return {**view, "preview_id": key, "expires_in": previews.TTL}
        with jobs.writing(pid) as p:
            try:
                if action == "review" and not q.consent:
                    raise Forbidden("请确认下载本机位点网格复核表。")
                if action == "result":
                    previews.discard_scope(scope)
                data, row = _replay(store, p, q)
                proof = {"id": q.site_grid_run_id, "receipt": data["receipt_sha256"]}
                if action == "result":
                    _unchanged(store, p, q, row)
                    key = previews.issue(REVIEW, p, proof, scope=scope)["preview_id"]
                    return {**data, "preview_id": key, "expires_in": previews.TTL}
                previews.verify(REVIEW, p, proof, q.preview_id)
                package = site_grid_files.review(data)
                _unchanged(store, p, q, row)
                previews.consume(REVIEW, p, proof, q.preview_id)
                return site_grid._package(package, "local")
            finally:
                if action == "review":
                    previews.discard(q.preview_id, scope=scope)

    def endpoint(action):
        async def post(pid: str, request: Request):
            heavy = action in ("result", "review")
            if heavy and not capacity.acquire(blocking=False):
                raise Conflict("本机正在复核其他批次，请稍后重试。")
            try:
                return await run_in_threadpool(respond, pid, action, await request.body())
            finally:
                if heavy:
                    capacity.release()

        return post

    for action, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(action))
