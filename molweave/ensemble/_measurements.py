"""Explicit atom measurements on unaligned, nonperiodic XYZ frames."""

from __future__ import annotations

import math

import numpy as np

MIN_LENGTH = 1e-8  # Å, only for directions, not ordinary distances
MIN_SINE = 1e-8
KINDS = {2: "distance", 3: "angle", 4: "dihedral"}


def selections(measurements, atom_count):
    """Keep the requested orientation. Reversing an entire tuple repeats the measurement."""
    if not isinstance(measurements, list) or len(measurements) > 6:
        raise ValueError("请用数组指定最多 6 项原子测量。")
    groups = []
    for index, item in enumerate(measurements, 1):
        if not isinstance(item, dict) or item.keys() != {"atoms"}:
            raise ValueError(f"第 {index} 项测量只能包含 atoms 原子编号数组。")
        atoms = item["atoms"]
        if not isinstance(atoms, list) or len(atoms) not in KINDS:
            raise ValueError(f"第 {index} 项测量需要 2、3 或 4 个原子编号。")
        if any(type(i) is not int or not 1 <= i <= atom_count for i in atoms):
            raise ValueError(f"第 {index} 项测量的原子编号须为 1 至 {atom_count} 的整数。")
        if len(set(atoms)) != len(atoms):
            raise ValueError(f"第 {index} 项测量内的原子编号不能重复。")
        if atoms in groups or atoms[::-1] in groups:
            raise ValueError(f"第 {index} 项测量与已有项目相同或完全反序，请移除重复项。")
        groups.append(atoms.copy())
    return groups


def _norm(v):
    # hypot also retains tiny, nonzero separations for distance requests.
    return np.hypot.reduce(v, axis=1)


def _dot(u, v):
    return np.einsum("ij,ij->i", u, v)


def _direction(v):
    length = _norm(v)
    valid = length > MIN_LENGTH
    unit = np.divide(v, length[:, None], out=np.zeros_like(v), where=valid[:, None])
    return unit, valid


def _normal(axis, arm):
    # axis × arm rotates the perpendicular projection by +90°. Applying this
    # to both arms preserves their oriented angle and avoids subtractive cancellation.
    normal = np.cross(axis, arm)
    length = _norm(normal)
    valid = (length > MIN_LENGTH) & (length > MIN_SINE * _norm(arm))
    return normal, valid


def _series(frames, atoms):
    points = [frames[:, i - 1] for i in atoms]
    a, b = points[:2]
    if len(points) == 2:
        return _norm(a - b).tolist()
    c = points[2]
    if len(points) == 3:
        left, ok_left = _direction(a - b)
        right, ok_right = _direction(c - b)
        valid = ok_left & ok_right
        sine = _norm(np.cross(left, right))
    else:
        axis, ok_axis = _direction(c - b)
        left, ok_left = _normal(axis, a - b)
        right, ok_right = _normal(axis, points[3] - c)
        valid = ok_axis & ok_left & ok_right
        sine = _dot(axis, np.cross(left, right))
    angles = np.degrees(np.arctan2(sine, _dot(left, right)))
    # Only canonicalize exact endpoint ties. Preserve the signs near the branch cut.
    angles[angles == -180.0] = 180.0
    angles[angles == 0.0] = 0.0
    return [float(v) if ok else None for v, ok in zip(angles, valid, strict=True)]


def measure(frames, groups, elements):
    rows = []
    for atoms in groups:
        kind = KINDS[len(atoms)]
        symbols = [elements[i - 1] for i in atoms]
        series = _series(frames, atoms)
        valid = [v for v in series if v is not None]
        linear = kind != "dihedral" and bool(valid)
        rows.append(
            {
                "atoms": atoms,
                "elements": symbols,
                "kind": kind,
                "label": "–".join(f"{el}{i}" for el, i in zip(symbols, atoms, strict=True)),
                "unit": "Å" if kind == "distance" else "°",
                "series": series,
                "valid_count": len(valid),
                "undefined_count": len(series) - len(valid),
                "minimum": min(valid) if linear else None,
                "maximum": max(valid) if linear else None,
                "mean": math.fsum(valid) / len(valid) if linear else None,
            }
        )
    return rows


def _records(rows):
    fields = [
        (row["kind"], " ".join(map(str, row["atoms"])), " ".join(row["elements"])) for row in rows
    ]
    for i in range(len(rows[0]["series"])):
        for j, row in enumerate(rows):
            v = row["series"][i]
            yield i + 1, j + 1, *fields[j], v, row["unit"], int(v is not None)


def _describe(row):
    n = row["valid_count"]
    label = row["label"]
    kind = row["kind"]
    if not n:
        return f"{label} 在全部帧中均未定义。"
    text = f"{label} 有效 {n}/{len(row['series'])} 帧，"
    if kind == "dihedral":
        start = next(i for i, v in enumerate(row["series"]) if v is not None)
        return text + f"首个有效值为第 {start + 1} 帧的 {row['series'][start]:.6g}°。"
    unit = row["unit"]
    return (
        text + f"范围 {row['minimum']:.6g} 至 {row['maximum']:.6g} {unit}，"
        f"等权均值 {row['mean']:.6g} {unit}。"
    )


def _caption(rows):
    kinds = {r["kind"] for r in rows}
    text = "按原始 XYZ 的原子行号和帧号测量，均从 1 开始。各图纵轴独立，横轴为输入帧号。"
    if "angle" in kinds:
        text += "夹角 ABC 以 B 为顶点，范围 0° 至 180°。"
    if "dihedral" in kinds:
        text += (
            "二面角 ABCD 以 B→C 为正轴，按右手规则从 BA 的垂直投影转到 CD 的垂直投影。"
            "范围 −180° 至 +180°，两端等价。相邻值相差超过 180° 时断线，不作线性均值或极值统计。"
        )
    if any(r["undefined_count"] for r in rows):
        text += "橙色短线标出未定义帧，缺口不插值，统计只含有效帧。"
    return text


def export(out, sid, stem, rows):
    from ._measurement_plots import plot

    stem += "-measurements"
    out.table(
        sid,
        stem,
        "指定原子的逐帧几何测量",
        ["frame", "measurement", "kind", "atoms", "elements", "value", "unit", "defined"],
        _records(rows),
    )
    out.warnings.append("测量只依据原始坐标和指定顺序，不推断成键、氢键占据或动力学过程。")
    missing = {r["kind"] for r in rows if r["undefined_count"]}
    if missing:
        reason = "角边长不超过 10⁻⁸ Å 时，夹角未定义。" if "angle" in missing else ""
        if "dihedral" in missing:
            reason += (
                "二面角中轴长度不超过 10⁻⁸ Å 时方向不定。任一端在垂直于中轴的平面上投影长度"
                "不超过 10⁻⁸ Å，或投影与原边长度比不超过 10⁻⁸ 时，按共线或近共线处理。"
            )
        out.warnings.append(reason + "未定义值在逐帧表中留空，defined 为 0。")
    for start in range(0, len(rows), 3):
        group = rows[start : start + 3]
        out.figure(
            sid,
            stem if not start else stem + "-2",
            f"逐帧几何测量 · 第 {start + 1} 至 {start + len(group)} 项"
            if len(group) > 1
            else f"逐帧几何测量 · {group[0]['label']}",
            _caption(group),
            "".join(_describe(r) for r in group)
            + "仅描述本次输入的几何序列，不能单独据此判断成键、自由能或反应机理。",
            plot(group, start),
        )
