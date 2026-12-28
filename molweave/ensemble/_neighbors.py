"""Read-only geometric neighborhoods on the original, unaligned XYZ coordinates."""

from __future__ import annotations

import csv
import io
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from itertools import pairwise

from . import _trajectory
from ._batch import _UNITS
from ._common import selected_structure

_PAGE_SIZE = 50
_WARNINGS = (
    "用原始帧未舍入的 Å 距离逐项判断，等于截断值也计入。中心自身不计入。",
    "最近原子从全部候选中选取，可能在截断外。距离完全相等时取编号最小者。",
    "占帧比例和平均数包含零近邻帧。数量相同也可能换了原子，请核对原子编号和同元素顺序。",
    "帧号表示输入顺序，不代表时间。仅统计几何近邻，不推断成键、配位寿命、自由能或动力学。",
    "未使用周期最小镜像，请先确认轨迹已展开周期边界。",
)


@dataclass(frozen=True, slots=True)
class _Details:
    """Bounded by the input atom-position limit. No source strings or Cartesian coordinates."""

    candidates: tuple[int, ...]
    cutoffs: tuple[float, ...]
    distances: tuple[tuple[float, ...], ...]
    occurrences: tuple[tuple[int, ...], ...]
    preview: str
    source_digest: str


def _selection(elements, center, element, cutoffs):
    if type(center) is not int or not 1 <= center <= len(elements):
        raise ValueError("中心原子须为当前体系中从 1 开始的整数编号。")
    if type(element) is not str or element not in elements:
        raise ValueError("请选择当前体系实际存在的元素，注意元素符号的大小写。")
    candidates = tuple(i for i, s in enumerate(elements, 1) if s == element and i != center)
    if not candidates:
        raise ValueError("排除中心原子后没有该元素的候选原子，请另选元素或中心。")
    if (
        type(cutoffs) is not list
        or not 1 <= len(cutoffs) <= 3
        or any(type(c) not in (int, float) or not 0 < c <= 1_000_000 for c in cutoffs)
        or any(a >= b for a, b in pairwise(cutoffs))
    ):
        raise ValueError("请按严格递增顺序提供 1–3 个有限正数截断值，单位 Å，每个不超过 1000000。")
    return candidates, tuple(map(float, cutoffs))


def _header(_index, title):
    # Geometry statistics ignore electronic state and never echo arbitrary titles.
    text = unicodedata.normalize("NFKC", title)
    if (
        _trajectory.UNSUPPORTED.search(text)
        or any(
            m[1].casefold() not in {"å", "a", "angstrom", "angstroms", "埃"}
            for m in _UNITS.finditer(text)
        )
        or re.fullmatch(r"Frame \d+ aligned to frame 1 \(angstrom\)", text)
    ):
        raise ValueError("近邻统计只接受已展开周期边界、以 Å 为单位的原始 XYZ 帧。")


def _summary(rows, k, cutoff):
    counts = [row["counts"][k] for row in rows]
    hist = Counter(counts)
    return {
        "cutoff": cutoff,
        "mean_count": sum(counts) / len(rows),
        "min_count": min(hist),
        "max_count": max(hist),
        "empty_frames": hist[0],
        "changes": sum(row["changed"][k] for row in rows),
        "same_count_changes": sum(
            row["changed"][k] and row["counts"][k] == prev["counts"][k] for prev, row in pairwise(rows)
        ),
        "histogram": [
            {"count": count, "frames": n, "fraction": n / len(rows)}
            for count, n in sorted(hist.items())
        ],
    }


def neighbor_statistics(
    project: dict,
    plan: dict,
    *,
    system_id: str,
    text: str,
    center: int,
    element: str,
    cutoffs: list[float],
) -> dict:
    """The host verifies the stored original. No alignment, rounding, bond guesses or periodic images."""
    report, _ = _statistics_and_frames(project, plan, system_id, text, center, element, cutoffs)
    return report


def neighborhood(points, center, candidates, cutoffs):
    """Distances, nearest candidate index and inclusive masks in original atom order."""
    xyz = points.tolist()
    origin = xyz[center - 1]
    # math.dist keeps tiny separations. Increasing original numbers break exact ties.
    distances = tuple(math.dist(origin, xyz[i - 1]) for i in candidates)
    nearest = min(range(len(distances)), key=distances.__getitem__)
    return distances, nearest, [bytes(v <= limit for v in distances) for limit in cutoffs]


def _statistics_and_frames(project, plan, system_id, text, center, element, cutoffs):
    """Expose the parsed frames only during this call, never in the retained report."""
    try:
        _, _, elements = selected_structure(project, plan, system_id)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("无法核对当前体系、原子顺序和非周期条件。") from exc
    candidates, limits = _selection(elements, center, element, cutoffs)
    try:
        frames, _ = _trajectory._read(text, elements, check_header=_header)
    except UnicodeError as exc:
        raise ValueError("请核对原始轨迹的 UTF-8 编码。") from exc

    distances, rows = [], []
    totals = [[0] * len(candidates) for _ in limits]
    previous = None
    for number, points in enumerate(frames, 1):
        d, nearest, masks = neighborhood(points, center, candidates, limits)
        distances.append(d)
        for total, mask in zip(totals, masks, strict=True):
            for i, hit in enumerate(mask):
                total[i] += hit
        rows.append(
            {
                "frame": number,
                "nearest_atom": candidates[nearest],
                "nearest_distance": d[nearest],
                "counts": [mask.count(1) for mask in masks],
                "changed": [
                    previous is not None and mask != previous[k] for k, mask in enumerate(masks)
                ],
            }
        )
        previous = masks

    report = {
        "center": center,
        "center_element": elements[center - 1],
        "element": element,
        "cutoffs": list(limits),
        "atom_count": len(elements),
        "candidate_count": len(candidates),
        "frame_count": len(rows),
        "frames": rows,
        "summaries": [_summary(rows, k, c) for k, c in enumerate(limits)],
        "warnings": list(_WARNINGS),
    }
    # Equal distances would also match a different translated or rotated XYZ.
    # Bind the ephemeral table to the exact UTF-8 source and its project context.
    identity = json.dumps([project.get("id"), plan["id"], system_id]).encode()
    source = sha256(identity)
    source.update(text.encode("utf-8"))
    report["_details"] = _Details(
        candidates,
        limits,
        tuple(distances),
        tuple(zip(*totals, strict=True)),
        json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        source.hexdigest(),
    )
    return report, frames


def _details(stats):
    if type(stats) is not dict or not isinstance(stats.get("_details"), _Details):
        raise ValueError("缺少本次近邻明细，请重新统计。")
    return stats["_details"]


def neighbor_page(stats: dict, *, section: str, offset: int, frame: int | None = None) -> dict:
    """Return at most 50 candidate atoms, including those outside all requested cutoffs."""
    data = _details(stats)
    n = len(data.candidates)
    size = len(data.distances)
    if type(offset) is not int or not 0 <= offset < n:
        raise ValueError("分页起点须为从 0 开始且小于候选原子数的整数。")
    stop = min(offset + _PAGE_SIZE, n)
    if section == "atoms" and frame is None:
        rows = [
            {
                "atom": data.candidates[i],
                "occurrences": list(data.occurrences[i]),
                "fractions": [value / size for value in data.occurrences[i]],
            }
            for i in range(offset, stop)
        ]
    elif section == "frame" and type(frame) is int and 1 <= frame <= size:
        d = data.distances[frame - 1]
        # Stable order preserves ascending atom indices for equal distances.
        order = sorted(range(n), key=d.__getitem__)[offset:stop]
        rows = [
            {"atom": data.candidates[i], "distance": d[i], "inside": [d[i] <= c for c in data.cutoffs]}
            for i in order
        ]
    else:
        raise ValueError("逐原子统计不带帧号，逐帧明细须指定从 1 开始的有效原始帧号。")
    return {"section": section, "frame": frame, "offset": offset, "total": n, "rows": rows}


def _csv(columns, rows):
    # Stream numeric rows into UTF-8 bytes. Never build a second table of up
    # to 250,000 Python records for the membership export.
    buf = io.BytesIO()
    with io.TextIOWrapper(buf, encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)
        stream.flush()
        return buf.getvalue()


def _readme(report):
    lines = [
        "按距离统计近邻 · 非周期 XYZ",
        (
            f"中心 {report['center_element']}{report['center']}，候选元素 {report['element']}，"
            f"排除中心后共 {report['candidate_count']} 个候选原子，原始帧共 {report['frame_count']} 帧。"
        ),
        "",
        "截断编号按输入顺序从 1 开始，对应 CSV 列名末尾的数字。",
        *(
            f"{i}  ·  {s['cutoff']} Å，近邻数 {s['min_count']}–{s['max_count']}，"
            f"零近邻 {s['empty_frames']} 帧。集合变化 {s['changes']} 次，"
            f"其中数量不变而原子编号改变 {s['same_count_changes']} 次。"
            for i, s in enumerate(report["summaries"], 1)
        ),
        "",
        "原子编号与帧号从 1 开始。距离单位为 Å，按原始双精度坐标计算，不先舍入到显示位数。",
        "frames.csv 按原帧列出最近候选、距离、各截断内的数量和集合变化标记。",
        "changed 为 1 表示相对前一帧有近邻进入或离开，即使总数没变。首帧没有前帧，记 0。",
        "members.csv 按原帧号、候选原子号排列。inside 为 1 表示在相应截断内，0 表示在外。",
        "atoms.csv 列出每个候选原子进入截断范围的帧数与比例，保留从未进入者。",
        "histogram.csv 仅列实际出现的近邻数、对应帧数与比例。所有比例分母均为全部原始帧。",
        "neighbors.json 保存定义、逐帧统计与各截断汇总。same_count_changes 指数量未变但集合改变的相邻帧对数。",
        "",
        *report["warnings"],
    ]
    return ("\n".join(lines) + "\n").encode()


def _frame_rows(frames):
    for frame in frames:
        row = [frame["frame"], frame["nearest_atom"], frame["nearest_distance"]]
        for count, changed in zip(frame["counts"], frame["changed"], strict=True):
            row.extend((count, int(changed)))
        yield row


def neighbor_files(stats: dict) -> dict[str, bytes]:
    """Create only the six numeric/definition files. The host binds provenance and builds the ZIP."""
    data = _details(stats)
    # Use the original whitelist snapshot, never serialize host or project fields.
    report = json.loads(data.preview)
    if any(stats.get(key) != value for key, value in report.items()):
        raise ValueError("近邻预览与原统计不一致，请重新统计。")
    report["definitions"] = {
        "distance_unit": "Å",
        "index_base": 1,
        "distance": "原始坐标的三维笛卡尔欧氏距离，不对齐，不使用周期最小镜像。",
        "inside": "排除中心本身后，指定元素原子到中心的距离 ≤ 截断值。CSV 列后缀从 1 起对应 cutoffs。",
        "nearest": "全部候选中最近者，距离完全相同时取最小原子编号，允许在截断外。",
        "fraction": "对应帧数 / 全部原始帧数，含零近邻帧。",
        "changed": "当前截断内的原子编号集合与前一原始帧不同。首帧为 false。",
        "same_count_changes": "近邻数量相同但集合改变的相邻帧对数。",
    }
    n = len(data.distances)
    columns = range(1, len(data.cutoffs) + 1)
    return {
        "frames.csv": _csv(
            [
                "frame",
                "nearest_atom",
                "nearest_distance_angstrom",
                *(name for k in columns for name in (f"count_{k}", f"changed_{k}")),
            ],
            _frame_rows(report["frames"]),
        ),
        "atoms.csv": _csv(
            ["atom", *(name for k in columns for name in (f"occurrences_{k}", f"fraction_{k}"))],
            (
                (atom, *(v for hits in values for v in (hits, hits / n)))
                for atom, values in zip(data.candidates, data.occurrences, strict=True)
            ),
        ),
        "histogram.csv": _csv(
            ["cutoff_index", "cutoff_angstrom", "count", "frames", "fraction"],
            (
                (k, summary["cutoff"], item["count"], item["frames"], item["fraction"])
                for k, summary in enumerate(report["summaries"], 1)
                for item in summary["histogram"]
            ),
        ),
        "members.csv": _csv(
            ["frame", "atom", "distance_angstrom", *(f"inside_{k}" for k in columns)],
            (
                (frame, atom, d, *(int(d <= limit) for limit in data.cutoffs))
                for frame, distances in enumerate(data.distances, 1)
                for atom, d in zip(data.candidates, distances, strict=True)
            ),
        ),
        "neighbors.json": (
            json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        ).encode(),
        "README.txt": _readme(report),
    }
