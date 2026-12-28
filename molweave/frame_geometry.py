"""Read original-frame measurements on the exact union of verified energy records."""

from __future__ import annotations

from hashlib import sha256
from typing import Annotated

from pydantic import Field

from .ensemble import _measurements, _neighbors, _trajectory
from .models import Payload
from .storage import Conflict

INVALID = "请核对已选原帧，并指定 2–4 个不同原子，或中心、近邻元素与 1–3 个递增截断值。"
NOTES = [
    "按原帧号排列，仅取所选帧的未对齐原始 XYZ（Å）。帧号不是时间，散点间不插值。",
    "每种方法的相对能仍以该列全部所选帧中的最低电子能为零，含横轴未定义的帧。单条仅列总能。",
    "未定义的几何量和空缺的能量不补零，不入散点。一个位置可对应多条记录，请对照帧号和表格。",
    "仅供比较同帧几何与固定几何电子能。不能据此推断成键、因果、布居、自由能、势垒或反应路径。",
]


class Measurement(Payload):
    atoms: list[int] = Field(min_length=2, max_length=4)


class Neighbors(Payload):
    center: int = Field(ge=1)
    element: str = Field(pattern=r"^[A-Z][a-z]?$")
    cutoffs: list[Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]] = Field(
        min_length=1, max_length=3
    )


class InvalidMetric(ValueError):
    """Only safe diagnostics from fixed selections may reach the browser."""


def _frames(parent, data, views):
    """Use original decimal tokens, never rendered coordinates or child engine positions."""
    source = data["source"]
    (structure,) = (s for s in parent["structures"] if s["id"] == source["system_id"])
    elements = [atom["element"] for atom in structure["atoms"]]
    texts = []
    for row in data["rows"]:
        view = views[row["frame"]]
        digest = sha256(view["xyz"].encode("ascii")).hexdigest()
        if (
            view["origin"]["frame"] != row["frame"]
            or view["origin"]["xyz_sha256"] != digest
            or any(row[m] and row[m]["xyz_sha256"] != digest for m in ("xtb", "pbe0"))
        ):
            raise Conflict("所选原帧与单点留档的坐标摘要不符，请重新核对来源。")
        texts.append(view["xyz"])
    frames, _ = _trajectory._read("".join(texts), elements, minimum=1)
    if len(frames) != len(texts) or len(elements) != source["atom_count"]:
        raise Conflict("原帧或原子数量与已核能量不符。")
    return elements, frames


def _measure(rows, elements, frames, metric, warnings):
    try:
        groups = _measurements.selections([metric], len(elements))
    except ValueError as exc:
        raise InvalidMetric(str(exc)) from None
    (measured,) = _measurements.measure(frames, groups, elements)
    for row, value in zip(rows, measured["series"], strict=True):
        row["values"] = [value]
    if measured["kind"] == "dihedral":
        warnings.append(
            "按输入顺序绕中间有向轴量取二面角，范围 (−180°, 180°]。两端相邻，跨界读数不连续。"
        )
    if n := measured["undefined_count"]:
        warnings.append(f"有 {n} 帧因方向向量过短或近共线而无法定义角度，具体见逐帧表。")
    return [{k: measured[k] for k in ("kind", "label", "unit")}]


def _shell(candidates, distances, mask, previous):
    members = [
        {"atom": atom, "distance": distance}
        for atom, distance, inside in zip(candidates, distances, mask, strict=True)
        if inside
    ]
    current = {item["atom"] for item in members}
    return {
        "members": members,
        "entered": sorted(current - previous) if previous is not None else None,
        "left": sorted(previous - current) if previous is not None else None,
    }, current


def _neighbors_for_rows(rows, elements, frames, metric, warnings):
    center, element = metric["center"], metric["element"]
    try:
        candidates, limits = _neighbors._selection(elements, center, element, metric["cutoffs"])
    except ValueError as exc:
        raise InvalidMetric(str(exc)) from None
    previous = [None] * len(limits)
    previous_frame = None
    for row, positions in zip(rows, frames, strict=True):
        d, nearest, masks = _neighbors.neighborhood(positions, center, candidates, limits)
        shells = []
        for i, mask in enumerate(masks):
            shell, previous[i] = _shell(candidates, d, mask, previous[i])
            shells.append(shell)
        row.update(
            shells=shells,
            candidates=[
                {"atom": atom, "distance": distance}
                for atom, distance in zip(candidates, d, strict=True)
            ],
            reference_frame=previous_frame,
            nearest_atom=candidates[nearest],
            nearest_distance=d[nearest],
            values=[*(m.count(1) for m in masks), d[nearest]],
        )
        previous_frame = row["frame"]
    label = f"{elements[center - 1]}{center} 周围的 {element}"
    axes = [
        {"kind": "count", "label": f"{label} ≤ {str(c).removesuffix('.0')} Å", "unit": "个"}
        for c in limits
    ]
    axes.append({"kind": "nearest", "label": f"{label} · 最近距离", "unit": "Å"})
    warnings.extend(
        [
            "排除中心。按三维直线距离 ≤ 截断计数，不取周期镜像。最近者可在截断外，等距取原子号小者。",
            "用未舍入的原坐标距离判定。显示相同的距离可能落在截断两侧，可换邻近阈值核对，不宜解读末位差异。",
            "各截断的进入和离开相对上一条已选原帧（按原编号升序，首行无参照）。计数相同也可能更换成员，不判定配位化学。",
        ]
    )
    return axes


def analyze(parent, data, views, selection):
    elements, frames = _frames(parent, data, views)
    metric = selection.model_dump()
    rows = [{"frame": r["frame"], "position": r["position"]} for r in data["rows"]]
    warnings = list(NOTES)
    measure = _measure if isinstance(selection, Measurement) else _neighbors_for_rows
    axes = measure(rows, elements, frames, metric, warnings)
    return {"elements": elements, "metric": metric, "axes": axes, "rows": rows, "warnings": warnings}
