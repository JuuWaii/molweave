"""One-dimensional rigid translation from one explicit, verified two-fragment XYZ."""

from __future__ import annotations

import math
from hashlib import sha256

import numpy as np

from ..visual.formats import xyz_text
from . import _batch, _trajectory

_KEYS = {"anchor_a", "anchor_b", "start_angstrom", "stop_angstrom", "count"}


def _parameters(scan, groups):
    if not isinstance(scan, dict) or scan.keys() != _KEYS:
        raise ValueError("请仅指定两个锚原子、起止距离（Å）和帧数。")
    a, b, count = scan["anchor_a"], scan["anchor_b"], scan["count"]
    if type(count) is not int or not 3 <= count <= _batch.MAX_FRAMES:
        raise ValueError("距离序列需 3–8 帧，帧数必须为整数。")
    if type(a) is not int or type(b) is not int or a not in groups[0] or b not in groups[1]:
        raise ValueError("锚原子按全体系从 1 编号，A 须属于片段 1，B 须属于片段 2。")
    start, stop = scan["start_angstrom"], scan["stop_angstrom"]
    if (
        type(start) not in (int, float)
        or type(stop) not in (int, float)
        or not 1.0 <= start < stop <= 20.0
    ):
        raise ValueError("锚距须为递增的有限数，范围 1.0–20.0 Å。")
    # Match the preview boundary even for values such as (2.67 - 2.60) / 7.
    if stop - start < (0.01 - 1e-12) * (count - 1):
        raise ValueError("相邻目标锚距的步长须至少为 0.01 Å。")
    return a - 1, b - 1, float(start), float(stop), count


def _length(delta):
    # Explicit arithmetic keeps frame bytes independent of BLAS reduction order.
    x, y, z = delta.tolist()
    return math.sqrt(x * x + y * y + z * z)


def generate(project, system, elements, scan):
    from ..chemistry.distance import check_distance_contacts

    st = project["structures"][0]
    groups = system.get("fragments")
    n = len(elements)
    if (
        system["format"] != "xyz"
        or not isinstance(groups, list)
        or len(groups) != 2
        or any(not isinstance(group, list) or not group for group in groups)
        or sum(map(len, groups)) != n
        or any(type(i) is not int for group in groups for i in group)
        or set(groups[0] + groups[1]) != set(range(1, n + 1))
        or groups != st.get("fragments")
        or st.get("original", system["text"]) != system["text"]
    ):
        raise ValueError("请以已准备的原始 XYZ 声明两个非空、互斥且完整覆盖全体系的片段。")
    a, b, start, stop, count = _parameters(scan, groups)
    indices = list(range(1, count + 1))
    _batch.validate_indices(indices, count, n)
    original, _ = _trajectory._read(system["text"], elements, minimum=1, limit=1)
    pos = original[0]
    if not np.array_equal(pos, [[atom[k] for k in "xyz"] for atom in st["atoms"]]) or (
        "xyz" in st and st["xyz"] != xyz_text(st)
    ):
        raise ValueError("准备结构与原 XYZ 的坐标或顺序不一致，请重新准备。")
    _batch.validate_positions(pos, 0)
    vector = pos[b] - pos[a]
    initial = _length(vector)
    direction = vector / initial
    moving = np.array(groups[1]) - 1
    frames, distances = [], []
    for i in range(count):
        target = stop if i == count - 1 else start + (stop - start) * i / (count - 1)
        coords = pos.copy()
        coords[moving] += (target - initial) * direction
        _batch.validate_positions(coords, i + 1)
        try:
            check_distance_contacts(elements, coords.tolist(), groups)
        except ValueError as exc:
            raise ValueError(f"第 {i + 1} 帧（目标锚距 {target:.6g} Å）无法使用。{exc}") from exc
        actual = _length(coords[b] - coords[a])
        if not math.isclose(actual, target, rel_tol=0, abs_tol=1e-9):
            raise ValueError(f"第 {i + 1} 帧实测锚距与目标不符，请核实坐标和单位。")
        distances.append(actual)
        frames.append(_batch.frame_text(elements, coords, system["charge"]))
    return {
        "frames": frames,
        "indices": indices,
        "atom_count": n,
        "frame_count": count,
        "available_count": count,
        "initial_distance_angstrom": initial,
        "distances_angstrom": distances,
        "warnings": [
            f"固定片段 1，片段 2 沿原 {elements[a]}{a + 1}→{elements[b]}{b + 1} 方向刚性平移。原锚距 {initial:.6g} Å，原子从 1 编号。",
            "请确认分片未切断共价键，各点总电荷与单重态适用。距离筛查不能证明成键或排除电子态变化，未推定片段电荷。",
            "各点仅做气相固定几何单点。最低采样点不能确定平衡距离、结合能、自由能、反应路径或势垒。",
        ],
    }


def prepare_distance_frames(project: dict, *, scan: dict) -> dict:
    """Build the frames without accepting external coordinates, paths or indices."""
    system, elements = _batch.context(project, "distance")
    return generate(project, system, elements, scan)


def metadata(system, scan, prepared):
    return {
        "scan": scan.copy(),
        "source_sha256": sha256(system["text"].encode("utf-8")).hexdigest(),
        "initial_distance_angstrom": prepared["initial_distance_angstrom"],
        "distances_angstrom": prepared["distances_angstrom"],
    }


def check_archive(project, batch, rows):
    """Reconstruct every input even when only a later refinement is requested."""
    if batch["batch_source"] != "distance":
        if any(k in batch for k in ("scan", "initial_distance_angstrom", "distances_angstrom")) or any(
            "distance_angstrom" in r for r in rows
        ):
            raise ValueError("距离序列不能改标为普通批次。")
        return
    scan = batch.get("scan")
    expected = prepare_distance_frames(project, scan=scan)
    frames = expected["frames"]
    distances = batch.get("distances_angstrom")
    info = metadata(project["systems"][0], scan, expected)
    if (
        len(rows) != len(frames)
        or batch.get("source_run_id") is not None
        or type(batch.get("initial_distance_angstrom")) not in (int, float)
        or not isinstance(distances, list)
        or any(type(d) not in (int, float) for d in distances)
        or any(batch.get(k) != v for k, v in info.items())
        or batch["input_sha256"] != sha256("".join(frames).encode()).hexdigest()
        or any(
            type(row.get("distance_angstrom")) not in (int, float)
            or row["distance_angstrom"] != d
            or row["frame_sha256"] != sha256(text.encode()).hexdigest()
            for row, d, text in zip(rows, distances, frames, strict=True)
        )
    ):
        raise ValueError("原始两片段、实测锚距或各帧坐标摘要与保存的距离序列不一致。")
