"""An offline scatter plot with the same ordered rows and reference as the preview."""

from decimal import Decimal
from html import escape

from . import __version__
from .frame_geometry_export import _ticks, point_labels

_BOUNDS = (164, 1170, 160, 468)


def _scatter(out, text, points, metric, reference):
    left, right, top, bottom = _BOUNDS
    if not points:
        text(640, 300, "所有模型的横坐标均未定义", align="middle", size=24)
        text(640, 342, "能量和原因见下表。请回原件核对原子编号或改选几何量。", align="middle")
        return
    low, high = min(p[0] for p in points), max(p[0] for p in points)
    energies = [Decimal(0), *(p[1] for p in points)]
    ymin, ymax = min(energies), max(energies)

    def x(v):
        return left + (right - left) * ((v - low) / (high - low) if high > low else 0.5)

    def y(v):
        return bottom - (bottom - top) * (float((v - ymin) / (ymax - ymin)) if ymax > ymin else 0.5)

    for value, label in _ticks(low, high, metric):
        px = x(value)
        out.append(f'<path d="M{px:.6f} {top}V{bottom}" stroke="#c8d9de" stroke-dasharray="3 4"/>')
        text(px, bottom + 32, label, align="middle", size=15)
    zero = y(Decimal(0))
    for v, label in _ticks(ymin, ymax, "energy"):
        py = y(v)
        if abs(py - zero) >= 22:
            out.append(f'<path d="M{left} {py:.6f}H{right}" stroke="#d6e3e9"/>')
            text(left - 16, py + 5, label, align="end", size=15)
    out.append(f'<path d="M{left} {zero:.6f}H{right}" stroke="#527886" stroke-width="2"/>')
    text(left - 16, zero + 5, "0", align="end")
    labels = {}
    for value, energy, i in points:
        px, py = x(value), y(energy)
        labels.setdefault((px, py), set()).add(i)
        if i == reference:
            out.append(
                f'<circle cx="{px:.6f}" cy="{py:.6f}" r="11" stroke="#a44418" stroke-width="3" fill="none"/>'
            )
        out.append(
            f'<circle data-index="{i}" cx="{px:.6f}" cy="{py:.6f}" r="6" fill="#006d66">'
            f"<title>第 {i} 项 · {value} · {energy} kJ/mol</title></circle>"
        )
    out.append('<g stroke="white" stroke-width="4" paint-order="stroke">')
    point_labels(text, labels, (left - 46, right + 46, top - 20, bottom + 20), "项")
    out.append("</g>")


def plot(view):
    geometry = view["geometry"]
    ref = view["reference"]
    axis = f"{geometry['label']} / {geometry['unit']}"
    rows = list(zip(geometry["values"], view["rows"], strict=True))
    points = [
        (v["value"], Decimal(r["relative_kj_mol"]), r["index"])
        for v, r in rows
        if v["value"] is not None
    ]
    height = 708 + 32 * len(rows)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="{height}" viewBox="0 0 1280 {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">同源单点 · {escape(axis)} 与相对电子能</title>',
        f'<desc id="desc">零点为第 {ref} 项。原子按 XYZ 行序编号，独立模型共 {len(rows)} 项，其中 {len(points)} 项可绘。表中按手选次序保留全部读数。</desc>',
        '<rect width="100%" height="100%" fill="white"/>',
        '<rect width="1280" height="94" fill="#edf6f5"/>',
        '<g font-family="Arial, PingFang SC, Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
    ]

    def text(x, y, content, *, color="#173649", size=17, align="start", weight=400):
        out.append(
            f'<text x="{x:.6f}" y="{y:.6f}" text-anchor="{align}" font-size="{size}" font-weight="{weight}" fill="{color}">{escape(str(content))}</text>'
        )

    text(44, 40, "同源单点  ·  几何量与相对电子能", size=27, weight=700)
    text(44, 75, "气相固定几何   /   RKS PBE0/def2-SVP   /   积分网格 3")
    text(1236, 40, f"MolWeave 机理谱  {__version__}", align="end", weight=700, color="#006d66")
    text(1236, 75, f"选入 {len(rows)} 项   /   可绘 {len(points)} 项", align="end")
    text(44, 125, "相对电子能  ΔE / (kJ/mol)", size=19, weight=700)
    marker = (
        "  ·  橙环标示" if geometry["values"][ref - 1]["value"] is not None else "  ·  横坐标未定义"
    )
    text(1236, 125, f"第 {ref} 项作能量参照{marker}", align="end", color="#933c0f", weight=700)
    _scatter(out, text, points, geometry["metric"]["kind"], ref)
    text(640, 538, axis, align="middle", size=20, weight=700)
    text(
        44,
        577,
        "编号为手选次序。重合点按原坐标绘制，逐项见下表。未定义的横坐标不补零。图示位数有限，完整读数见 energies.csv。",
    )
    out.append('<rect x="32" y="600" width="1216" height="34" fill="#e5eff2"/>')
    cols = (48, 157, 483, 742, 978)
    for x, name in zip(
        cols,
        (
            "选择序号",
            f"几何量 / {geometry['unit']}",
            "电子能 / Eh",
            "ΔE / (kJ/mol)",
            "原件 SHA-256 前 16 位",
        ),
        strict=True,
    ):
        text(x, 623, name, weight=700)
    for v, r in rows:
        i = r["index"]
        line = 623 + 32 * i
        if i == ref or i % 2 == 0:
            color = "#fff1e7" if i == ref else "#f4f8fa"
            out.append(f'<rect x="32" y="{line - 22}" width="1216" height="32" fill="{color}"/>')
        text(cols[0], line, f"{i}   参照" if i == ref else i, weight=700)
        value = v["value"]
        text(
            cols[1],
            line,
            value if value is not None else "未定义 · " + v["reason"],
            size=16 if value is not None else 13,
        )
        text(cols[2], line, r["energy_eh"], size=16)
        text(cols[3], line, format(Decimal(r["relative_kj_mol"]), ".10g"), size=16, weight=700)
        text(cols[4], line, v["original_sha256"][:16], size=16)
    text(
        44,
        height - 31,
        "ΔE = (E − E参照) × 2625.49964。仅对照独立模型的电子能，不据此推断连续路径、自由能、实验势垒或速率。",
        size=16,
    )
    out.append("</g></svg>")
    return "\n".join(out).encode()
