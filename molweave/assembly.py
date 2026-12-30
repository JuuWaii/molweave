"""Stateless, offline A/B previews. Keep only short-lived approval digests in RAM."""

from __future__ import annotations

import csv
import io
from typing import Annotated, Literal

from fastapi import Request, Response
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import __version__, storage
from . import assembly_geometry as geometry
from .assistant._protocol import decode
from .chemistry import neutral_cp
from .chemistry.context import position
from .consent import Previews
from .models import Payload
from .review_archive import build_commit, review_zip
from .storage import Conflict, Forbidden
from .visual.formats import read_xyz

ROOT = "/api/assembly/"
MAX_REQUEST = 192 * 1024
INVALID = "请核对两份 XYZ、片段状态、局部整数编号、1–20 Å 锚距和 −180 至 180° 绕轴角。"
_LOCAL = {"id": "assembly", "selected_plan_id": None, "updated_at": __version__}
_INDEX = Annotated[int, Field(ge=1, le=geometry.MAX_ATOMS)]
_TICKET = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{32}$")]


class Input(Payload):
    xyz: str = Field(min_length=1, max_length=geometry.LIMIT, repr=False)


class Fragment(Input):
    charge: int
    multiplicity: int
    confirmed: bool


class Placement(Payload):
    a: Fragment
    b: Fragment
    anchor_a: _INDEX
    anchor_b: _INDEX
    distance: float = Field(ge=1.0, le=20.0, allow_inf_nan=False)
    direction: Literal["+x", "-x", "+y", "-y", "+z", "-z", "atom"]
    from_a: _INDEX | None
    align_b: _INDEX | None
    twist: float = Field(ge=-180, le=180, allow_inf_nan=False)


class Discard(Payload):
    preview_id: _TICKET


class Transfer(Discard):
    input: Placement
    xyz_sha256: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
    confirmed: bool


_ACTIONS = {
    "inspect": Input,
    "preview": Placement,
    "apply": Transfer,
    "neutral": Transfer,
    "download": Transfer,
    "discard": Discard,
}
ROUTES = tuple(ROOT + key for key in _ACTIONS)


def _coordinates(data):
    """CSV contains only validated symbols, indices and numbers, never an XYZ comment."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(
        [
            "fragment",
            "local_index",
            "global_index",
            "element",
            "anchor",
            "input_x_A",
            "input_y_A",
            "input_z_A",
            "model_x_A",
            "model_y_A",
            "model_z_A",
        ]
    )
    model = read_xyz(data["xyz"]).atoms
    for key, group in zip(("a", "b"), data["fragments"], strict=True):
        anchor = data["parameters"]["anchor_" + key]
        for atom, i in zip(data[key]["atoms"], group, strict=True):
            idx = atom["index"]
            writer.writerow(
                [
                    key.upper(),
                    idx,
                    i,
                    atom["element"],
                    int(idx == anchor),
                    *position(atom),
                    *position(model[i - 1]),
                ]
            )
    return out.getvalue().encode("utf-8-sig")


def archive(p, view):
    metadata = {
        "software": "MolWeave",
        "version": __version__,
        "commit": build_commit(),
        "method": "rigid-assembly-v1",
        "units": {"length": "angstrom", "twist": "degree"},
        "sources": [
            {
                "fragment": key.upper(),
                "file": f"{key.upper()}.xyz",
                "sha256": view[key]["sha256"],
                "charge": 0,
                "multiplicity": 1,
                "user_confirmed": True,
            }
            for key in ("a", "b")
        ],
        "model": {"file": "combined.xyz", "charge": 0, "multiplicity": 1, "role": "complex"},
        "mapping": "atoms.csv",
        "numbering": "one-based A followed by B",
        "convention": "column vectors: x_model = target + rotation @ (x_B - pivot)",
        "tolerance_angstrom": geometry.TOLERANCE,
        **view,
    }
    params = view["parameters"]
    anchor, nearest = view["anchor"], view["nearest"]
    guide = f"""机理谱 {__version__} · 搭建双片段 · 气相初猜
A.xyz 和 B.xyz 是本次传入的 UTF-8 原文，含注释与全部坐标。请核对分享权限。
combined.xyz 为单帧普通 XYZ，先 A 后 B，坐标单位 Å。两片段均由用户分别确认为中性闭壳层单重态。
atoms.csv 对照原子序号、锚与坐标（Å）。局部和全局均从 1 起，B 的全局号为其局部号加 {view["a"]["atom_count"]}。
assembly.json 收录两份输入摘要、摆放参数、分组、右手旋转矩阵和实际距离。SHA256SUMS 逐件核对。

A 固定。方向 {params["direction"]}，atom 表示从 A 的 from_a 指向 A 锚。axis 为该方向的单位向量。
B 锚移至 A 锚沿轴前进 {params["distance"]} Å 处。若 align_b 不为空，先把 B 锚指向该原子的向量以最小转角对齐正轴。
平行保持，反平行取原方向与绝对分量最小的坐标基向量的叉积为旋转轴（并列依 x、y、z），转 180°。
之后一律依右手定则绕正轴转 {params["twist"]}°。列向量复算 x' = target + rotation × (x − pivot)。
pivot 是输入 B 锚。先以十进制相减再按双精度旋转。A 坐标数值不变，B 输出至小数点后 12 位。
按输出重新查锚距、逆变换和两侧全部片内距离，容差 10⁻⁹ Å。最近接触按三维实距，完全并列按 A、B 局部号先后取第一对。
令 S 为两原子的 RDKit 共价半径之和。片内距离小于 max(0.50 Å, 0.55 S) 时拒绝。
片内用距离不超过 1.30 S 的原子对粗查连通。跨片段间距不大于 max(0.80 Å, 1.16 S) 拒绝，
不大于 max(1.10 Å, 1.45 S) 提示近接触。检查只按几何进行，不给出键表。
实际锚距 A{anchor["a"]} → B{anchor["b"]} 为 {anchor["distance"]} Å。
跨片最近 A{nearest["a"]} → B{nearest["b"]} 为 {nearest["distance"]} Å。
{chr(10).join(view["warnings"])}
气相固定取向的距离序列只比较整体系总能和力。反平衡相互作用另有片段和理论条件，均须单独选方案、预览和批准。
仅适用于已获授权的普通非生物小分子。软件许可和署名见随附文件，不授予输入数据的传播权。
"""
    return review_zip(
        {
            "A.xyz": p.a.xyz.encode(),
            "B.xyz": p.b.xyz.encode(),
            "combined.xyz": view["xyz"].encode("ascii"),
            "atoms.csv": _coordinates(view),
            "assembly.json": storage.encode(metadata),
            "README.txt": guide.encode(),
        },
        "rigid-assembly",
        xyz_sha256=view["xyz_sha256"],
        a_sha256=view["a"]["sha256"],
        b_sha256=view["b"]["sha256"],
    )


def _preview(p):
    for name, fragment in (("A", p.a), ("B", p.b)):
        if not fragment.confirmed:
            raise Forbidden(f"请单独核实片段 {name} 的 Å 单位、中性电荷和闭壳层单重态。")
        if (fragment.charge, fragment.multiplicity) != (0, 1):
            raise ValueError(f"片段 {name} 的电子态不适用。" + geometry.STATE)
    view = geometry.build(p)
    try:
        neutral_cp.draft(view)
    except ValueError as exc:
        view["neutral_cp"] = {"available": False, "reason": str(exc)}
    else:
        view["neutral_cp"] = {
            "available": True,
            "reason": "核对两份原位片段参照，另选方案并分别确认后方可计算。",
        }
    return view


def _run(previews, action, req):
    if action == "discard":
        previews.discard(req.preview_id)
        return {"discarded": True}
    if action == "inspect":
        return geometry.inspect(req.xyz)
    if action == "preview":
        return {**previews.issue("assembly", _LOCAL, _preview(req)), "expires_in": Previews.TTL}
    try:
        if not req.confirmed:
            raise Forbidden("请先核对当前双片段模型和本次操作范围，再单独确认。")
        view = _preview(req.input)
        if view["xyz_sha256"] != req.xyz_sha256:
            raise Conflict("本次组合 XYZ 已变化，请重新预览。")
        binding = ("assembly", _LOCAL, view, req.preview_id)
        if action in ("apply", "neutral"):
            previews.consume(*binding)
            return {
                **{k: view[k] for k in ("xyz", "xyz_sha256", "fragments", "water_pair")},
                "charge": 0,
                "multiplicity": 1,
                **(neutral_cp.draft(view) if action == "neutral" else {}),
                "role": "complex",
                "format": "xyz",
            }
        previews.verify(*binding)
        raw = archive(req.input, view)
        previews.verify(*binding)
    except (Conflict, ValueError, Forbidden):
        previews.discard(req.preview_id)
        raise
    return Response(
        raw,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-assembly.zip"'},
    )


def register(app, error):
    previews = Previews()

    async def dispatch(request: Request):
        body = await request.body()
        if len(body) > MAX_REQUEST:
            return error(413, "双片段请求过大，请缩短原始 XYZ。")
        action = request.url.path.removeprefix(ROOT)
        data = None
        try:
            data = decode(body.decode("utf-8"))
            req = _ACTIONS[action].model_validate(data)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            if isinstance(data, dict) and isinstance(data.get("preview_id"), str):
                previews.discard(data["preview_id"])
            if isinstance(exc, ValidationError) and any(
                e["type"] == "string_too_long" and e["loc"][-1:] == ("xyz",)
                for e in exc.errors(include_input=False)
            ):
                return error(413, "每份 XYZ 不得超过 32 KiB。")
            return error(422, INVALID)
        try:
            return await run_in_threadpool(_run, previews, action, req)
        except geometry.TooLarge as exc:
            return error(413, str(exc))

    for path in ROUTES:
        app.post(path)(dispatch)
