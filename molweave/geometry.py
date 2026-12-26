"""Only an explicit, one-use selection may produce images of a computed geometry."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal

from fastapi import Request
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool

from . import geometry_views, rendering, visual, workflow
from .geometry_source import fingerprint, recover
from .models import Payload
from .storage import Conflict, Forbidden, timestamp, uid

ACTIONS = ("/geometry/preview", "/geometry/run")
MAX_BYTES = 2048
INVALID = "请选择本项目的原运行、有效构型和出图方式。请勿提交文件、坐标、程序路径或额外字段。"


class Selection(Payload):
    plan_id: Literal["rdkit-conformers", "xtb-gfn2"]
    source: Literal["rdkit", "xtb-relax"]
    source_run_id: str = Field(pattern="^[a-f0-9]{12}$")
    rank: int | None = Field(default=None, ge=1, le=24)
    renderer: Literal["local", "pymol", "vmd"]

    @model_validator(mode="after")
    def choice(self):
        if self.source == "rdkit":
            if self.plan_id != "rdkit-conformers" or self.rank is None:
                raise ValueError(INVALID)
        elif self.rank is not None:
            raise ValueError(INVALID)
        return self


class Run(Selection):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")
    consent: bool


@dataclass(frozen=True)
class Drawing:
    id: str
    choice: Selection
    binding: str


def _prepare(store, p, choice):
    frame = recover(store, p, choice)
    g = frame.geometry
    structure = visual.prepare_structure(
        {
            "id": "s1",
            "format": "xyz",
            "text": frame.xyz,
            "charge": g["charge"],
            "multiplicity": g["multiplicity"],
        }
    )
    renderer = choice.renderer
    exe = None
    signature = None
    if renderer == "local":
        detail = "内置双视图和三维测量，同时保存原精度 XYZ 与 VMD 脚本。无需外部渲染器。"
    else:
        name = {"pymol": "PyMOL", "vmd": "VMD"}[renderer]
        exe = rendering.executable(renderer)
        if exe is not None:
            try:
                stat = exe.stat()
                signature = [str(exe), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
            except OSError:
                raise Conflict("本机渲染器已变更，请检查配置并重新预览。") from None
            detail = f"仅将选中构型交给本机 {name} 渲染一次，限时 120 秒。不加载输入结构的网格。"
        else:
            detail = f"未配置可用的本机 {name}。可另选内置出图并重新预览。"
    view = {
        "renderer": renderer,
        "ready": renderer == "local" or exe is not None,
        "detail": detail,
        "xyz": frame.xyz,
        "geometry": g,
        "atoms": structure["atoms"],
        "bonds": structure["bonds"],
        "warnings": frame.warnings,
    }
    # Never return the executable identity or the project snapshot to the browser.
    binding = fingerprint([choice.model_dump(), frame.fingerprint, view, signature, p["updated_at"]])
    return binding, view, frame, exe


def preview(store, p, choice, previews):
    binding, view, _, _ = _prepare(store, p, choice)
    ticket = previews.issue("geometry", p, {"binding": binding})
    return dict(view, preview_id=ticket["preview_id"], expires_in=previews.TTL)


def authorize(store, p, request, previews):
    try:
        if not request.consent:
            raise Forbidden("请核对所选构型与出图方式，单独确认本次出图。")
        choice = Selection.model_validate(request.model_dump(exclude={"consent", "preview_id"}))
        binding, view, _, _ = _prepare(store, p, choice)
        previews.consume("geometry", p, {"binding": binding}, request.preview_id)
        if not view["ready"]:
            raise Conflict(view["detail"])
        return Drawing(uid()[:12], choice, binding)
    finally:
        previews.discard(request.preview_id)


def _confirmed(store, p, drawing):
    current = store.load(p["id"])
    if fingerprint(current) != fingerprint(p):
        raise Conflict("项目自确认后已改变，请重新预览。")
    binding, view, frame, exe = _prepare(store, current, drawing.choice)
    if not view["ready"] or binding != drawing.binding:
        raise Conflict("来源或出图配置自确认后已改变，请重新预览。")
    return frame, exe


def run(store, p, drawing):
    frame, exe = _confirmed(store, p, drawing)
    rid, choice = drawing.id, drawing.choice
    renderer = choice.renderer
    record = {
        "run_id": rid,
        "recorded_at": timestamp(),
        "renderer": renderer,
        "geometry": frame.geometry,
    }

    def draw(folder):
        data = visual.render_geometry(
            frame.xyz,
            folder,
            geometry=frame.geometry.copy(),
            renderer=renderer,
            executable=exe,
            timeout=120,
        )
        # No task writes the project before the source, the renderer and all returned
        # artifacts have passed a second check. The transaction discards partial images.
        _confirmed(store, p, drawing)
        return geometry_views.seal(folder, p["id"], frame, record, data)

    if any(item.get("run_id") == rid for item in p["events"]):
        raise Conflict("出图编号冲突，请重新预览。")
    with store.transaction(p) as bundle:
        bundle.collect(
            f"results/{rid}/geometry",
            "result",
            draw,
            run_id=rid,
            geometry_source=choice.source,
            source_run_id=choice.source_run_id,
        )
        p.setdefault("geometry_views", []).append(record)
        workflow.event(
            p,
            "geometry",
            run_id=rid,
            plan_id=choice.plan_id,
            source_run_id=choice.source_run_id,
            renderer=renderer,
            evidence_sha256=record["evidence_sha256"],
        )
    return True


def _parse(body, model):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError
        return data

    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        return model.model_validate(json.loads(body.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def register(app, route, store, jobs, previews):
    def read(pid, choice):
        with jobs.writing(pid) as p:
            return preview(store, p, choice, previews)

    @app.post(route + ACTIONS[0])
    async def preview_geometry(pid: str, request: Request):
        return await run_in_threadpool(read, pid, _parse(await request.body(), Selection))

    @app.post(route + ACTIONS[1])
    async def draw_geometry(pid: str, request: Request):
        query = _parse(await request.body(), Run)
        return await run_in_threadpool(jobs.submit, pid, query, previews=previews)
