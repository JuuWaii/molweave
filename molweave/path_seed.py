"""Read-only preparation from plain coordinates or replayed tight xTB endpoints."""

from __future__ import annotations

import json
import threading
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from typing import Literal

import numpy as np
from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, path_geometry, path_neb_runner, path_report, xtb_pair, xtb_thermo
from .assembly_geometry import TooLarge
from .assistant._protocol import decode
from .complete_model import Ticket
from .compute import _process, _rrho_pair
from .models import Payload
from .storage import Conflict, Forbidden

KIND = "path-seed"
_LOCAL = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_SCOPE = (KIND,)
INVALID = "请重新核对两端来源、原子编号、旋向与图像数。只接受本机选项，请勿附加文件名或其他参数。"
MAX_BYTES = 192 * 1024
_STALE = "两端原件或选项已变化，请重新检查端点并确认对应关系。"


class Text(Payload):
    kind: Literal["xyz"]
    a: str = Field(repr=False)
    b: str = Field(repr=False)


class Example(Payload):
    kind: Literal["example", "butane"]


class Archived(Payload):
    kind: Literal["xtb"]
    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    query: xtb_pair.Pair


class Inspect(Payload):
    source: Text | Example | Archived


class Preview(Inspect):
    source_digest: str = Field(pattern="^[0-9a-f]{64}$")
    method: Literal["linear", "arc"]
    images: int
    atoms: list[int] = Field(max_length=4)
    direction: Literal["positive", "negative"] | None
    mapping_confirmed: bool
    state_confirmed: bool


class Download(Ticket):
    input: Preview
    confirmed: bool


_MODELS = {"inspect": Inspect, "preview": Preview, "download": Download, "revoke": Ticket}
ACTIONS = tuple("/api/path-seed/" + k for k in _MODELS)


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _plain(view):
    if view["source"]["charge"] != 0 or view["source"]["multiplicity"] != 1:
        raise ValueError("请选两份中性单重态的气相分子末态。")
    return path_geometry.coordinates(
        [
            dict(element=x["element"], **dict(zip("xyz", x["xyz_angstrom"], strict=True)))
            for x in view["atoms"]
        ]
    )


@contextmanager
def _endpoints(source, store, jobs):
    """Reserve just the chosen archives until the final artifact and manifest recheck."""
    if not isinstance(source, Archived):
        if isinstance(source, Text):
            texts = source.a, source.b
        else:
            texts = path_geometry.BUTANE if source.kind == "butane" else path_geometry.EXAMPLE
        yield texts, {}, {}
        return
    q = source.query
    with ExitStack() as stack:
        try:
            ids = (source.project_id, q.other.project_id)
            snapshots = {key: xtb_pair._snapshot(store, key) for key in sorted(set(ids))}
            projects = {key: stack.enter_context(jobs.writing(key)) for key in snapshots}
            a, b = (projects[key] for key in ids)
            if any(p["systems"][0].get("fragments") for p in (a, b)):
                raise _rrho_pair.Incompatible("本工具只接受一个完整分子的两份末态，不能带片段分组。")
            pair, files = xtb_pair.review(store, a, b, q)
            evidence = {
                k: {
                    name: pair[k]["source"][name]
                    for name in (
                        "geometry_sha256",
                        "relaxation_records_sha256",
                        "relaxation_output_sha256",
                        "records_sha256",
                    )
                }
                for k in ("a", "b")
            }
        except (_rrho_pair.Incompatible, xtb_thermo.InvalidConditions):
            raise
        except (*xtb_pair._BAD, Conflict):
            raise Conflict("精细松弛或频率原件已变动、缺失或忙，请重开双构型对照。") from None
        yield (_plain(pair["a"]), _plain(pair["b"])), snapshots, evidence
        try:
            for pid, items, label in zip(ids, files, ("A", "B"), strict=True):
                xtb_pair._check_files(store, projects[pid], items, label)
            if any(xtb_pair._snapshot(store, k) != v for k, v in snapshots.items()):
                raise Conflict(_STALE)
        except xtb_pair._BAD:
            raise Conflict(_STALE) from None


@contextmanager
def checked(q, store, jobs):
    """Build from both originals and verify the archive again before releasing it."""
    if isinstance(q, Preview) and not (q.mapping_confirmed and q.state_confirmed):
        raise Forbidden("请分别核实两端同号原子对应、相同连接及中性闭壳层单重态。未知状态只能看端点。")
    with _endpoints(q.source, store, jobs) as (texts, snapshots, evidence):
        source_digest = _digest((__version__, q.source.model_dump(), texts, snapshots, evidence))
        if isinstance(q, Preview) and source_digest != q.source_digest:
            raise Conflict(_STALE)
        view = path_geometry.inspect(*texts)
        view.update(kind=q.source.kind, source_digest=source_digest)
        if evidence:
            view["archive_sha256"] = evidence
        if isinstance(q, Preview):
            view = path_geometry.seed(view, q.method, q.images, q.atoms, q.direction)
        yield view


def _describe(view):
    available = _process._executable("xtb") is not None
    view["budget"] = path_neb_runner.budget(view, available)
    if view["kind"] in ("example", "butane"):
        view["suggestion"] = {
            "method": "arc",
            "images": 7,
            "direction": "positive",
            "atoms": [1, 2, 3, 4] if view["kind"] == "butane" else [4, 1, 3, 5],
        }
    return view


def _respond(store, jobs, previews, request):
    download = isinstance(request, Download)
    q = request.input if download else request
    with checked(q, store, jobs) as view:
        if not isinstance(q, Preview):
            return _describe(view)
        proof = {"input": _digest(q.model_dump()), "result": _digest(view)}
        if download:
            previews.verify(KIND, _LOCAL, proof, request.preview_id)
            if not view["ready"]:
                raise Conflict("当前路径含高风险帧，请调整后重新检查。")
            blob = path_report.archive(view)
    if download:
        previews.consume(KIND, _LOCAL, proof, request.preview_id)
        return Response(
            blob,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-path-seed.zip"'},
        )
    if view["ready"]:
        ticket = previews.issue(KIND, _LOCAL, proof, scope=_SCOPE)
        view.update(preview_id=ticket["preview_id"], expires_in=previews.TTL)
    else:
        view.update(preview_id=None, expires_in=0)
    return _describe(view)


def register(app, store, jobs, previews, error):
    slots = threading.BoundedSemaphore(2)

    def handle(action, body):
        args = None
        try:
            args = decode(body.decode())
            request = _MODELS[action].model_validate(args)
        except (ValueError, TypeError, ArithmeticError, RecursionError):
            if (
                action == "download"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=_SCOPE)
            raise ValueError(INVALID) from None
        if action == "revoke":
            previews.revoke(request.preview_id, scope=_SCOPE)
            return {"revoked": True}
        with ExitStack() as stack:
            if isinstance(request, Download):
                stack.callback(previews.discard, request.preview_id, scope=_SCOPE)
                if not request.confirmed:
                    raise Forbidden("请先确认保存两端及各帧坐标、参数和核对记录。")
            if not slots.acquire(blocking=False):
                raise Conflict("当前正在核对其他路径，请稍后重试。")
            stack.callback(slots.release)
            try:
                return _respond(store, jobs, previews, request)
            except TooLarge as exc:
                return error(413, str(exc))
            except (np.linalg.LinAlgError, ArithmeticError):
                raise ValueError("端点几何无法可靠对齐，请检查坐标、量纲和编号。") from None

    def endpoint(action):
        async def post(request: Request):
            return await run_in_threadpool(handle, action, await request.body())

        return post

    for action, url in zip(_MODELS, ACTIONS, strict=True):
        app.post(url)(endpoint(action))
