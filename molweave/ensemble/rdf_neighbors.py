"""One directed, center-resolved slice of the periodic RDF, not another cutoff model."""

import math

from . import rdf


def _axis(d, side):
    # Half a box has two equivalent images. Choose the shortest integer
    # translation, keeping the sign of the unwrapped difference even at 3L/2.
    q, r = divmod(abs(d), side)
    magnitude = q + (2 * r > side)
    shift = -magnitude if d > 0 else magnitude
    return d + shift * side, shift, 2 * r == side


def _member(points, i, j, sides, tag, symbol):
    axes = [_axis(y - x, side) for x, y, side in zip(points[i], points[j], sides, strict=True)]
    delta, shift, half = zip(*axes, strict=True)
    squared = sum(t * t for t in delta)
    return squared, {
        "row": j + 1,
        "id": tag,
        "symbol": symbol,
        "distance": math.sqrt(squared) / rdf.SCALE,
        "delta": [t / rdf.SCALE for t in delta],
        "shift": list(shift),
        "half": list(half),
    }


def _counts(points, i, targets, sides, lo2, hi2):
    # Other frames need counts only. No Cartesian product over all centers.
    x, y, z = points[i]
    lx, ly, lz = sides
    count = cumulative = 0
    for j in targets:
        u, v, w = points[j]
        dx, dy, dz = (u - x) % lx, (v - y) % ly, (w - z) % lz
        dx, dy, dz = min(dx, lx - dx), min(dy, ly - dy), min(dz, lz - dz)
        squared = dx * dx + dy * dy + dz * dz
        if squared < hi2:
            cumulative += 1
            count += squared >= lo2
    return count, cumulative


def resolve(series, selection, totals, *, shell, frame, center_row=None, first=1, dump=None):
    """Caller has verified the full RDF totals for this source and selection.

    Frame is always a source ordinal. XYZ numbering is one-based atom order;
    for dump, atom rows follow the same sorted IDs as the converted XYZ.
    """
    sides, limit, a, b = selection
    bins = len(totals)
    if type(shell) is not int or not 1 <= shell <= bins:
        raise ValueError("请选择本次径向分布的一档壳层。")
    if type(frame) is not int or not first <= frame < first + len(series.frames):
        raise ValueError("请选择本次取样范围内的原帧号。")
    if center_row is None:
        center_row = a[0] + 1
    if type(center_row) is not int or center_row - 1 not in a:
        raise ValueError("请按中心元素选择原子行号。dump 以 id 升序编号。")
    i = center_row - 1
    lo2, hi2 = ([0] + rdf.squared_edges(limit, bins))[shell - 1 : shell + 1]
    targets = [j for j in b if j != i]
    centers = [{"row": j + 1, "id": dump.atoms[j][0] if dump else None} for j in a]
    frames = []
    for f, points in enumerate(series.frames, first):
        count, cumulative = _counts(points, i, targets, sides, lo2, hi2)
        frames.append(
            {
                "frame": f,
                "step": dump.steps[f - 1] if dump else None,
                "count": count,
                "cumulative": cumulative,
            }
        )
    chosen = frames[frame - first]
    points = series.frames[frame - first]
    distances = [
        _member(points, i, j, sides, dump.atoms[j][0] if dump else None, series.symbols[j])
        for j in targets
    ]
    members = []
    for d2, atom in sorted(distances, key=lambda pair: (pair[0], pair[1]["row"])):
        region = "inner" if d2 < lo2 else "shell" if d2 < hi2 else "outside"
        members.append(dict(atom, region=region, local_row=len(members) + 2 if d2 < hi2 else None))
    shell_total = totals[shell - 1] - (totals[shell - 2] if shell > 1 else 0)
    found = sum(f["count"] for f in frames), sum(f["cumulative"] for f in frames)
    if (
        sum(m["region"] == "shell" for m in members) != chosen["count"]
        or sum(m["local_row"] is not None for m in members) != chosen["cumulative"]
        or found[0] > shell_total
        or found[1] > totals[shell - 1]
        or (len(a) == 1 and found != (shell_total, totals[shell - 1]))
    ):
        raise ValueError("有向对计数与原壳层无法互核，请重新计算。")
    return dict(
        chosen,
        source_sha256=series.source_sha256,
        center=series.symbols[i],
        neighbor=series.symbols[b[0]],
        centers=centers,
        center_row=center_row,
        center_id=dump.atoms[i][0] if dump else None,
        shell=shell,
        lo=limit * (shell - 1) / (bins * rdf.SCALE),
        hi=limit * shell / (bins * rdf.SCALE),
        mean=totals[shell - 1] / (len(frames) * len(a)),
        frames=frames,
        members=members,
    )
