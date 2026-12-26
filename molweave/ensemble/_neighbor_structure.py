"""Distance-sorted view of one verified frame, retaining original XYZ identities and coordinates."""

from __future__ import annotations

import json
from collections import Counter

from ._neighbors import _details, _statistics_and_frames

_LIMIT = 48
_PRIORITY = {"entered": 0, "left": 0, "initial": 1, "retained": 1, "outside": 2}
_STALE = "原始轨迹、近邻选择或统计记录已改变，请重新统计。"


def _verified(project, plan, system_id, text, stats):
    saved = _details(stats)
    try:
        report, frames = _statistics_and_frames(
            project, plan, system_id, text, stats["center"], stats["element"], stats["cutoffs"]
        )
        # This checks the full source binding, ordered candidates, distances, and
        # occurrences. Check the public fields separately, distinguishing booleans
        # from numbers. Neither source coordinates nor text persist in the preview.
        current = report.pop("_details")
        public = json.dumps({k: stats[k] for k in report}, sort_keys=True, allow_nan=False)
    except (KeyError, TypeError, IndexError, OverflowError, RecursionError, ValueError) as exc:
        raise ValueError(_STALE) from exc
    if saved != current or public != json.dumps(report, sort_keys=True, allow_nan=False):
        raise ValueError(_STALE)
    return report, current, frames


def _status(distance, previous, cutoff):
    inside = distance <= cutoff
    if previous is None:
        return "initial" if inside else "outside"
    if previous <= cutoff:
        return "retained" if inside else "left"
    return "entered" if inside else "outside"


def _visible(candidates, distances, statuses, focus):
    # Increasing candidate indices make both stable sorts resolve distance ties
    # by the original atom number. Inclusion priority does not change display order.
    ordered = sorted(range(len(candidates)), key=distances.__getitem__)
    if len(ordered) <= _LIMIT:
        return ordered
    keep = {ordered[0]}
    if focus is not None:
        keep.add(candidates.index(focus))
    for i in sorted(ordered, key=lambda i: _PRIORITY[statuses[i]]):
        keep.add(i)
        if len(keep) == _LIMIT:
            break
    return [i for i in ordered if i in keep]


def neighbor_structure(
    project: dict,
    plan: dict,
    *,
    system_id: str,
    text: str,
    stats: dict,
    frame: int,
    cutoff_index: int,
    focus_atom: int | None = None,
) -> dict:
    """Return one original frame only. The host rechecks the session and files on each request."""
    report, data, frames = _verified(project, plan, system_id, text, stats)
    if type(frame) is not int or not 1 <= frame <= len(data.distances):
        raise ValueError("请指定本次统计中从 1 开始的原始帧号。")
    if type(cutoff_index) is not int or not 1 <= cutoff_index <= len(data.cutoffs):
        raise ValueError("请从本次统计的截断值中选择，从 1 开始编号。")
    if focus_atom is not None and (type(focus_atom) is not int or focus_atom not in data.candidates):
        raise ValueError("指定原子须为本次统计中除中心自身以外的候选原子。")

    k = cutoff_index - 1
    cutoff = data.cutoffs[k]
    coords = frames[frame - 1]
    current = data.distances[frame - 1]
    previous = data.distances[frame - 2] if frame > 1 else None
    statuses = [
        _status(d, previous[i] if previous is not None else None, cutoff) for i, d in enumerate(current)
    ]
    totals = Counter(statuses)
    visible = _visible(data.candidates, current, statuses, focus_atom)
    omitted = len(data.candidates) - len(visible)
    warnings = [
        "按原始三维距离 ≤ 截断值判定，单位 Å。投影长度不能用于读距离。",
        "仅比较几何近邻，不推断成键、配位寿命或动力学。未使用周期最小镜像。",
    ]
    if previous is None:
        warnings.append("首帧没有前一帧，只标记初始范围内外，不统计进入或离开。")
    else:
        warnings.append("按原子编号与前一原始帧比较。离开的原子标在当前帧的实际位置。")
    if omitted:
        warnings.append(
            "计数包含全部候选。优先保留焦点和最近者，再按进出、范围内、范围外依次取近者。完整明细见表格。"
        )

    return {
        "frame": frame,
        "previous_frame": frame - 1 if frame > 1 else None,
        "cutoff_index": cutoff_index,
        "cutoff": cutoff,
        "focus_atom": focus_atom,
        "center_element": report["center_element"],
        "center_xyz": coords[report["center"] - 1].tolist(),
        "candidate_count": len(data.candidates),
        "count": report["frames"][frame - 1]["counts"][k],
        "previous_count": report["frames"][frame - 2]["counts"][k] if frame > 1 else None,
        "entered": totals["entered"] if frame > 1 else None,
        "left": totals["left"] if frame > 1 else None,
        "retained": totals["retained"] if frame > 1 else None,
        "limit": _LIMIT,
        "omitted": omitted,
        "atoms": [
            {
                "atom": data.candidates[i],
                "xyz": coords[data.candidates[i] - 1].tolist(),
                "distance": current[i],
                "previous_distance": previous[i] if previous is not None else None,
                "status": statuses[i],
            }
            for i in visible
        ],
        "warnings": warnings,
    }
