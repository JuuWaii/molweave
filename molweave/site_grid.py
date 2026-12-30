"""Read-only 2×2 MGRID comparison of two ordered sites, separate from native bulk grid jobs."""

from __future__ import annotations

import threading
from collections import OrderedDict
from decimal import Decimal, localcontext

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import site_energy
from . import site_grid_files as files
from .assistant._protocol import decode
from .chemistry import writers
from .chemistry.periodic import cp2k_text
from .sdf_group import fingerprint
from .solid import _site_grid as grid
from .storage import Conflict, Forbidden

KIND = "site-grid"
REVIEW = "site-grid-review"
ACTIONS = tuple(
    "/site-grid/" + action for action in ("preview", "inputs", "verify", "download", "revoke")
)
UPLOADS = ACTIONS[2:4]
MAX_BYTES = 4096
UPLOAD_LIMIT = 4 * (files.MAX_RAW // 3) + 8192
INVALID = "请选择同一运行的两个不同体系。仅提交同一组原件与本次许可，网格回传限 12 MiB。"
_CHANGES = (
    ("a", "b", "仅提高 CUTOFF，REL_CUTOFF = 60 Ry"),
    ("a", "c", "仅提高 REL_CUTOFF，CUTOFF = 500 Ry"),
    ("b", "d", "仅提高 REL_CUTOFF，CUTOFF = 750 Ry"),
    ("c", "d", "仅提高 CUTOFF，REL_CUTOFF = 85 Ry"),
    ("a", "d", "同时提高两项截断"),
    ("original", "a", "回传基准减原项目，设置相同"),
)


class Permission(site_energy.Download):
    consent: bool


class Upload(Permission):
    archive: str | None = None
    files: dict[str, str] | None = Field(default=None, max_length=16)


def prepare(store, project, query):
    view, decks, _ = prepare_points(store, project, query)
    return view, decks


def prepare_points(store, project, query):
    """The public point receipt and its private registration are both rebuilt at every step."""
    try:
        if len(query.records) != 2 or len({s.system_id for s in query.records}) != 2:
            raise ValueError
        source, proof, originals_checked = site_energy.inspect_points(store, project, query)
        # inspect_points has already required byte equality with the archived inputs.
        # Regenerate both decks here so even a second disk read cannot supply commands.
        (plan,) = (r for r in project["plans"] if r["id"] == query.plan_id)
        context, recipe = writers.selected(project, plan, "cp2k")
        selected = {r.system_id for r in query.records}
        originals = {
            s["id"]: cp2k_text(s, recipe["id"] == "cp2k-pbe-d3").encode("ascii")
            for s in context.systems
            if s["id"] in selected
        }
        decks, points = grid.decks(source, originals)
    except site_energy._BAD:
        raise Conflict(
            "无法重建两个同批次的标准输入。需原机项目中可复核的 CP2K 2025.1、PBE 或 PBE-D3、500/60 Ry、EPS_SCF 1e-7 原件。"
        ) from None
    batch = fingerprint([KIND, proof, points])
    return (
        {
            "source": source,
            "points": points,
            "batch_sha256": batch,
            "command": "cp2k -i deck.inp -o run.out",
            "warnings": [
                *source["warnings"],
                "8 次独立 ENERGY_FORCE。只改 CUTOFF 与 REL_CUTOFF，保持晶胞、几何、基组、赝势、k 点及 SCF 控制。较高网格会增加时间与内存。",
                "a 也要独立复算。回传只核对本机原件与日志可见项目，不能证明执行者、可执行文件、数据文件、隐藏设置或日志真伪。",
                "各档均按整胞 B−A。仅反映这两项网格参数的敏感性，不能证明数值收敛、方法精度、吸附能或热力学排序。",
            ],
        },
        decks,
        originals_checked,
    )


def check_next(checked, point):
    """Keep the same cross-point invariants during execution and both replay paths."""
    for previous in checked:
        folder = point["folder"]
        if previous["cutoff_ry"] == point["cutoff_ry"] and previous["pw_meshes"] != point["pw_meshes"]:
            raise ValueError(f"{folder} 四层实际网格尺寸与相同 CUTOFF 的其他点不一致。")
        if previous["orbitals"] != point["orbitals"]:
            raise ValueError(f"{folder} 电子或轨道数与同批其他点不一致。")
        if previous["output_sha256"] == point["output_sha256"]:
            raise ValueError(f"{folder} 与另一点共用日志。请在独立目录核对每个点。")
    checked.append(point)


def _read_points(view, decks, entries, diagnostics=None):
    checked = []
    for p in view["points"]:
        folder = p["folder"]
        path = folder + "/deck.inp"
        if decks[path] != entries[path]:
            raise ValueError(f"{path} 与本批预期字节不符。请核对体系号、网格和换行，使用未编辑的输入。")
        result = grid.inspect(
            p,
            decks[path],
            entries[folder + "/run.out"],
            view["source"],
            local_stderr=None if diagnostics is None else diagnostics[folder],
        )
        check_next(checked, result)
    return checked


def calculate(view, decks, upload):
    entries, archive_sha = files.read(upload, decks)
    return summarize(view, decks, entries, archive_sha=archive_sha)


def summarize(view, decks, entries, *, archive_sha=None, diagnostics=None):
    """Apply one evidence and arithmetic contract to a complete batch from either origin."""
    with localcontext() as ctx:
        ctx.prec = site_energy.ENERGY_PRECISION
        points = _read_points(view, decks, entries, diagnostics)
        energies = {(p["key"], p["role"]): Decimal(p["energy_printed"]) for p in points}
        delta = {k: energies[k, "B"] - energies[k, "A"] for k in grid.LEVELS}
        delta["original"] = Decimal(view["source"]["delta"]["exact_eh"])
        rows = [
            {
                "key": k,
                "cutoff_ry": cut,
                "rel_cutoff_ry": rel,
                "delta": site_energy.energy_units(delta[k]),
                "vs_base": site_energy.energy_units(delta[k] - delta["a"]),
            }
            for k, (cut, rel) in grid.LEVELS.items()
        ]
        changes = [
            {
                "from": low,
                "to": high,
                "label": label,
                "change": site_energy.energy_units(delta[high] - delta[low]),
            }
            for low, high, label in _CHANGES
        ]
        repeated = {
            r["role"]: site_energy.energy_units(energies["a", r["role"]] - Decimal(r["energy_printed"]))
            for r in view["source"]["records"]
        }
    data = {
        **view,
        "points": points,
        "rows": rows,
        "changes": changes,
        "baseline_repeat": repeated,
        "archive_sha256": archive_sha,
    }
    return {**data, "receipt_sha256": fingerprint(data)}


def _package(raw, kind):
    return Response(
        raw,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-site-grid-{kind}.zip"'},
    )


class _Tickets:
    """Allow cancellation by the still-visible preview even during receipt delivery."""

    def __init__(self, previews):
        self.p = previews
        self.lock = threading.Lock()
        self.links = OrderedDict()

    def preview(self, scope, project, binding):
        with self.lock:
            self.links.pop(scope, None)
            self.p.discard_scope(scope)
            return self.p.issue(KIND, project, binding, scope=scope)["preview_id"]

    def exchange(self, scope, project, binding, key, receipt):
        with self.lock:
            self.p.consume(KIND, project, binding, key)
            result = self.p.issue(REVIEW, project, receipt, scope=scope)["preview_id"]
            while len(self.links) >= self.p.CAPACITY:
                old, (_, ticket, _) = self.links.popitem(last=False)
                self.p.discard(ticket, scope=old)
            self.links[scope] = (key, result, receipt["receipt"])
            return result

    def verify_review(self, scope, project, binding, key):
        # Only a live receipt can authorize unpacking the original files again.
        with self.lock:
            link = self.links.get(scope)
            if not link or link[1] != key:
                raise Conflict("网格复核已失效，请重新预览并选择原件。")
            self.p.verify(REVIEW, project, {**binding, "receipt": link[2]}, key)

    def revoke(self, scope, key):
        with self.lock:
            if scope in self.links and key in self.links[scope][:2]:
                _, key, _ = self.links.pop(scope)
            self.p.revoke(key, scope=scope)
        return {"revoked": True}


def _parse(body, action, previews, scope):
    model = (site_energy.Query, Permission, Upload, Upload, site_energy.Revoke)[action]
    raw = None
    try:
        # Fixed ASCII fields plus base64. Bound JSON collection sizes before decoding.
        if (
            len(body) > (UPLOAD_LIMIT if action in (2, 3) else MAX_BYTES)
            or body.count(b'"') > 180
            or body.count(b"[") > 2
            or body.count(b"{") > 6
            or body.count(b",") > 64
        ):
            raise ValueError
        raw = decode(body.decode("utf-8"))
        q = model.model_validate(raw)
        if isinstance(q, site_energy.Query) and (
            len(q.records) != 2 or q.records[0].system_id == q.records[1].system_id
        ):
            raise ValueError
        if isinstance(q, Upload) and not (
            (q.archive and "files" not in raw) or (q.files and "archive" not in raw)
        ):
            raise ValueError
        return q
    except (ValueError, TypeError, RecursionError, OverflowError):
        if (
            model is not site_energy.Revoke
            and isinstance(raw, dict)
            and isinstance(raw.get("preview_id"), str)
        ):
            previews.discard(raw["preview_id"], scope=scope)
        raise ValueError(INVALID) from None


def register(app, route, store, jobs, previews):
    tickets = _Tickets(previews)
    capacity = threading.BoundedSemaphore(2)

    def respond(action, pid, body):
        scope = (KIND, pid)
        q = _parse(body, action, previews, scope)
        if action == 4:
            return tickets.revoke(scope, q.preview_id)
        key = q.preview_id if action else None
        # A second concurrent attempt that cannot claim the project must not
        # burn the permission being exercised by the first request.
        claim = jobs.reading_sites if action == 0 else jobs.writing
        with claim(pid) as project:
            keep = False
            try:
                if action and not q.consent:
                    raise Forbidden("请先核对本次操作和文件范围，单独确认后再继续。")
                view, decks = prepare(store, project, q)
                binding = {"batch": view["batch_sha256"]}
                if action == 0:
                    ticket = tickets.preview(scope, project, binding)
                    return {**view, "preview_id": ticket, "expires_in": previews.TTL}
                if action == 1:
                    previews.verify(KIND, project, binding, key)
                    package = files.inputs(view, decks)
                    previews.use_view(
                        KIND,
                        project,
                        binding,
                        key,
                        used_message="本批输入已下载。需要再取一次请重新预览。",
                    )
                    keep = True
                    return _package(package, "inputs")
                if action == 2:
                    previews.verify(KIND, project, binding, key)
                else:
                    tickets.verify_review(scope, project, binding, key)
                data = calculate(view, decks, q)
                # No in-app writer can run under this claim. Also detect replacement
                # of an original project, input or log during external log parsing.
                current, _ = prepare(store, store.load(pid), q)
                if current != view:
                    raise Conflict("原项目或文件在核对时发生变化，请重新打开结果。")
                proof = {**binding, "receipt": data["receipt_sha256"]}
                if action == 2:
                    ticket = tickets.exchange(scope, project, binding, key, proof)
                    return {**data, "preview_id": ticket, "expires_in": previews.TTL}
                previews.consume(REVIEW, project, proof, key)
                return _package(files.review(data), "review")
            except files.TooLarge as exc:
                return JSONResponse({"error": str(exc)}, status_code=413)
            finally:
                if key and not keep:
                    previews.discard(key, scope=scope)

    def endpoint(action):
        async def post(pid: str, request: Request):
            large = action in (2, 3)
            if large and not capacity.acquire(blocking=False):
                raise Conflict("本机正在核对其他网格原件。请稍后重新预览。")
            try:
                return await run_in_threadpool(respond, action, pid, await request.body())
            finally:
                if large:
                    capacity.release()

        return post

    for index, suffix in enumerate(ACTIONS):
        app.post(route + suffix)(endpoint(index))
