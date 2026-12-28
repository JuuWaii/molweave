"""Offline geometry / electronic-energy tables and static, script-free vector charts."""

from __future__ import annotations

import csv
import io
import re
from hashlib import sha256
from html import escape

from . import __version__, attribution
from .assistant._protocol import decode
from .storage import encode

_METHODS = ("xtb", "pbe0")
_SERIES = {"xtb": ("GFN2-xTB", "#00796d"), "pbe0": ("PBE0/def2-SVP", "#934221")}
_INK = "#142f42"
_MUTED = "#426077"
_WIDTH = 1120
_LEFT, _RIGHT, _TOP, _BOTTOM = 112, 1050, 158, 492


def _commit():
    # A distribution supplies this identifier. A working copy need not have
    # Git installed, and we never launch a command or read a user's repository.
    path = attribution.ROOT / "BUILD.json"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
            return None
        build = decode(path.read_text(encoding="utf-8"))
        if (
            build["version"] == __version__
            and build["source"] == attribution.SOURCE
            and re.fullmatch("[0-9a-f]{40}", build["commit"])
        ):
            return build["commit"]
    except (KeyError, TypeError, ValueError, RecursionError, OSError):
        pass
    return None


def _csv(columns, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(columns.split())
    writer.writerows(rows)
    return output.getvalue().encode("utf-8-sig")


def _numbers(items):
    return " ".join(map(str, items)) if items is not None else None


def _values(point):
    if point is None:
        return [None, None, "not_selected"]
    status = "total_only" if point["relative_kj_mol"] is None else "relative"
    return [point["energy_eh"], point["relative_kj_mol"], status]


def _table(energy, geometry):
    metric = geometry["metric"]
    for r, e in zip(geometry["rows"], energy["rows"], strict=True):
        for i, axis in enumerate(geometry["axes"]):
            shell = r["shells"][i] if axis["kind"] == "count" else None
            yield [
                r["frame"],
                r["position"],
                i,
                axis["kind"],
                r["values"][i],
                axis["unit"],
                int(r["values"][i] is not None),
                _numbers(metric.get("atoms")),
                metric.get("center"),
                metric.get("element"),
                metric["cutoffs"][i] if shell else None,
                r.get("nearest_atom"),
                r.get("nearest_distance"),
                r.get("reference_frame") if shell else None,
                _numbers([m["atom"] for m in shell["members"]]) if shell else None,
                _numbers(shell["entered"]) if shell else None,
                _numbers(shell["left"]) if shell else None,
                *_values(e["xtb"]),
                *_values(e["pbe0"]),
                (e["xtb"] or e["pbe0"])["xyz_sha256"],
            ]


def _members(geometry):
    for r in geometry["rows"]:
        for i, shell in enumerate(r["shells"]):
            for m in shell["members"]:
                yield [
                    r["frame"],
                    r["position"],
                    i,
                    geometry["metric"]["cutoffs"][i],
                    m["atom"],
                    m["distance"],
                    r["reference_frame"],
                    None if shell["entered"] is None else int(m["atom"] in shell["entered"]),
                ]


def _origin(data):
    source = data["source"]
    entry = "SDF 构型组" if source["source"] == "sdf" else "轨迹 " + source["source_run_id"]
    return f"{entry} · {source['system_id']} · 原始数据 SHA-256 前 16 位 {source['source_sha256'][:16]}"


def _refs(data):
    for method in data["methods"]:
        frames = method["zero_frames"]
        baseline = "、".join(map(str, frames)) or "单帧，仅列总能"
        yield f"{method['label']} · {method['version']} · 所选 {method['count']} 帧 · 零点原帧 {baseline}"


def archive(energy, geometry):
    commit = _commit()
    notes = [
        f"MolWeave 机理谱 {__version__} · 几何量与原帧单点电子能",
        "软件提交（发行包标记） " + (commit or "当前运行目录没有可核对的发行包标记"),
        _origin(energy),
        "仅导出本次选择。原帧 frame 与 SDF 原条 sdf_position 均从 1 起。普通 XYZ 无原条。",
        "geometry.json 的 elements 按原顺序从 1 编号。以 frame 和 sdf_position 对照 energies.json 的同一行。",
        "在 energies.json 核对来源、各次运行、设置和输入输出摘要，再与本机留档核对。原 SDF 按项目保存的映射复核。",
        "geometry.csv 每个原帧每个横轴各一行。axis 从 0 起，对应 axis-N.svg。defined=0 表示几何未定义。",
        "原子编号以空格分隔。能量栏 not_selected 表示该列此帧不在选集中，不据此推断是否计算过。",
        "total_only 仅有一个总能。relative 表示在该列所选帧内独立比较。ΔE = (E − E最低) × 2625.49964 kJ/mol，总能单位 Eh。",
        "相同横坐标或重合的点请逐帧对照表格。图示有限位数，复算请用 JSON 或 CSV 的原始数值。",
        "",
        *_refs(energy),
        "",
        *(f"横轴 {i} · {a['label']} / {a['unit']}" for i, a in enumerate(geometry["axes"])),
    ]
    files = {
        "geometry.json": encode(geometry),
        "energies.json": encode(energy),
        "geometry.csv": _csv(
            "frame sdf_position axis kind value unit defined atoms center element cutoff_angstrom "
            "nearest_atom nearest_distance_angstrom reference_frame members entered left "
            "xtb_energy_eh xtb_relative_kj_mol xtb_status pbe0_energy_eh pbe0_relative_kj_mol "
            "pbe0_status xyz_sha256",
            _table(energy, geometry),
        ),
    }
    if "center" in geometry["metric"]:
        notes.extend(
            [
                "members.csv 每个截断内的每个原子各一行，距离单位 Å。没有成员时请查 geometry.csv 的零计数。",
                "candidates.csv 含中心到指定元素每个候选原子的距离（Å），包括截断外。请用保存的数值复核边界。",
                "reference_frame 为空表示首行无参照。其余行 entered 与 left 分别列新增和离开号码，空白表示没有变化。",
            ]
        )
        files["members.csv"] = _csv(
            "frame sdf_position axis cutoff_angstrom atom distance_angstrom reference_frame entered",
            _members(geometry),
        )
        files["candidates.csv"] = _csv(
            "frame sdf_position center atom distance_angstrom",
            (
                (
                    r["frame"],
                    r["position"],
                    geometry["metric"]["center"],
                    item["atom"],
                    item["distance"],
                )
                for r in geometry["rows"]
                for item in r["candidates"]
            ),
        )
    else:
        notes.append("按输入顺序测量。键角以第二个原子为顶点，二面角按第二到第三个原子的有向轴计算。")
    notes.extend(["", *geometry["warnings"], *energy["warnings"], ""])
    files["README.txt"] = "\n".join(notes).encode()
    for i in range(len(geometry["axes"])):
        files[f"axis-{i}.svg"] = svg(energy, geometry, i)
    metadata = {
        "commit": commit,
        "source_sha256": energy["source"]["source_sha256"],
        "frame_count": len(energy["rows"]),
        "geometry_sha256": sha256(files["geometry.json"]).hexdigest(),
        "energies_sha256": sha256(files["energies.json"]).hexdigest(),
    }
    return files, metadata


def _number(value, digits=9):
    return "未定义" if value is None else format(value, f".{digits}g")


def _ticks(low, high, kind):
    if low == high:
        return [(low, _number(low))]
    if kind == "count":
        n = int(high - low)
        ticks = sorted({round(low + n * i / min(6, n)) for i in range(min(6, n) + 1)})
        return [(t, str(t)) for t in ticks]
    # Very close but distinct values should not collapse to one printed tick.
    for divisions in (4, 2, 1):
        ticks = [low, *(low + (high - low) * i / divisions for i in range(1, divisions)), high]
        for digits in (5, 8, 11, 15, 17):
            labels = [_number(t, digits) for t in ticks]
            if len(set(labels)) == len(labels) and (max(map(len, labels)) <= 15 or divisions == 1):
                return list(zip(ticks, labels, strict=True))
    raise ValueError("横轴刻度无法区分。")


def _relative(row, key):
    return row[key]["relative_kj_mol"] if row[key] is not None else None


def _energy_cell(row, key):
    point = row[key]
    if point is None:
        return "未选入"
    value = point["relative_kj_mol"]
    return _number(value) if value is not None else f"{_number(point['energy_eh'], 12)} Eh（仅总能）"


def _chart(rows, kind):
    values = [x for x, _ in rows if x is not None]
    low = min(values, default=0)
    high = max(values, default=0)
    if kind == "dihedral":
        low, high = -180, 180
    points = [
        (x, value, row, m)
        for x, row in rows
        if x is not None
        for m in _METHODS
        if (value := _relative(row, m)) is not None
    ]
    top = max((v for _, v, _, _ in points), default=0)
    return low, high, top, points


def svg(energy, geometry, axis):
    """All data glyphs use the actual coordinates. Labels can be grouped, points never jitter."""
    choice = geometry["axes"][axis]
    kind = choice["kind"]
    rows = [(g["values"][axis], r) for g, r in zip(geometry["rows"], energy["rows"], strict=True)]
    low, high, top, points = _chart(rows, kind)
    height = 784 + 29 * len(rows)
    title = f"{choice['label']} / {choice['unit']}"
    caption = f"横轴 {title}。不同方法按各自选集独立归零。图下逐帧表列出未定义项、重叠点和单条总能。"
    out = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{_WIDTH}" height="{height}" '
            f'viewBox="0 0 {_WIDTH} {height}" role="img" aria-labelledby="title description">'
        ),
        f'<title id="title">同帧几何与相对电子能 · {escape(title)}</title>',
        f'<desc id="description">{escape(caption)}</desc>',
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="Arial, PingFang SC, Microsoft YaHei, Noto Sans CJK SC, sans-serif">',
    ]

    def text(x, y, content, *, color=_INK, size=16, weight=400, align="start"):
        out.append(
            f'<text x="{x:.4f}" y="{y:.4f}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{align}">{escape(str(content))}</text>'
        )

    def axis_x(v):
        ratio = (v - low) / (high - low) if high > low else 0.5
        return _LEFT + ratio * (_RIGHT - _LEFT)

    def axis_y(v):
        return _BOTTOM - (v / top if top else 0) * (_BOTTOM - _TOP)

    def glyph(x, y, method):
        color = _SERIES[method][1]
        if method == "xtb":
            out.append(
                f'<circle cx="{x:.6f}" cy="{y:.6f}" r="8" fill="none" stroke="{color}" stroke-width="3"/>'
            )
        else:
            out.append(f'<path d="M{x:.6f} {y - 6:.6f}l6 6-6 6-6-6z" fill="{color}"/>')

    out.append('<rect x="0" y="0" width="1120" height="96" fill="#edf6f5"/>')
    text(44, 42, "同帧几何与相对电子能", weight=700, size=27)
    text(44, 76, _origin(energy), color=_MUTED)
    text(1070, 40, "MolWeave 机理谱  " + __version__, color="#126d62", weight=700, align="end")
    text(1070, 76, f"选入 {len(rows)} 帧   /   可绘 {len(points)} 点", align="end", color=_MUTED)
    text(44, 131, "相对电子能  ΔE / (kJ/mol)", weight=700, size=18)
    for i, h in enumerate(energy["methods"]):
        x = 462 + 317 * i
        key = h["id"]
        glyph(x, 124, key)
        text(x + 19, 130, f"{_SERIES[key][0]}   ·   {h['count']} 帧", color=_SERIES[key][1], weight=600)
    out.append(
        f'<rect x="{_LEFT}" y="{_TOP}" width="{_RIGHT - _LEFT}" height="{_BOTTOM - _TOP}" fill="#f8fafc"/>'
    )
    for value, label in _ticks(0, top, "energy") if points else ():
        y = axis_y(value)
        out.append(f'<path d="M{_LEFT} {y:.6f}H{_RIGHT}" stroke="#c2d2da"/>')
        text(_LEFT - 15, y + 5, label, size=14, color=_MUTED, align="end")
    if any(x is not None for x, _ in rows):
        for value, label in _ticks(low, high, kind):
            x = axis_x(value)
            out.append(f'<path d="M{x:.6f} {_TOP}V{_BOTTOM}" stroke="#d2dee4" stroke-dasharray="3 4"/>')
            align = "start" if x == _LEFT else "end" if x == _RIGHT else "middle"
            text(x, _BOTTOM + 28, label, size=15, color=_MUTED, align=align)
    out.append(f'<path d="M{_LEFT} {_TOP}V{_BOTTOM}H{_RIGHT}" stroke="#8499a6" fill="none"/>')
    if not points:
        text(578, 318, "没有可绘的同帧相对能", align="middle", weight=700, size=21)
        text(578, 355, "请查逐帧表。横轴未定义时留空，单一记录只列总能。", align="middle", color=_MUTED)
    labels = {}
    for x, y, record, key in points:
        px, py = axis_x(x), axis_y(y)
        frame = record["frame"]
        labels.setdefault((px, py), set()).add(frame)
        desc = f"原帧 {frame} · {_SERIES[key][0]} · {x} {choice['unit']} · {y} kJ/mol"
        out.append(f'<g data-frame="{frame}" data-method="{key}"><title>{escape(desc)}</title>')
        glyph(px, py, key)
        out.append("</g>")
    # Place a compact frame key only where neither the data nor other labels are obscured.
    used = []
    for (x, y), ids in labels.items():
        tag = ",".join(map(str, sorted(ids))) if len(ids) <= 3 else f"{len(ids)} 帧"
        width = 10 * len(tag) + 7
        for left, baseline in [
            (x + 14, y + 5),
            (x - width - 14, y + 5),
            (x + 14, y - 18),
            (x - width - 14, y - 18),
            (x + 14, y + 27),
            (x - width - 14, y + 27),
        ]:
            if left < _LEFT or left + width > _RIGHT or baseline < _TOP + 15 or baseline > _BOTTOM - 4:
                continue
            if any(
                left - 12 < px < left + width + 12 and baseline - 26 < py < baseline + 16
                for px, py in labels
            ):
                continue
            if any(l < left + width and left < r and abs(b - baseline) < 21 for l, r, b in used):
                continue
            text(left, baseline, tag, size=14, color=_MUTED)
            used.append((left, left + width, baseline))
            break
    text(580, 554, title, align="middle", size=18, weight=600)
    text(
        44,
        592,
        "标注为原帧号。点可能重叠，请逐行对照。各列独立归零，横轴未定义的帧仍参与能量比较。",
        color=_MUTED,
    )
    caution = {
        "dihedral": "有符号二面角 (−180°, 180°]，图的左右两端在角度上相邻。",
        "count": "按未舍入距离计数，显示相同也可能跨界。同数也可换成员。",
        "nearest": "排除中心。最近原子可在截断外，等距取小编号。",
    }.get(kind, "按原子编号测量未对齐坐标，不据距离和角度推断成键。")
    text(44, 620, caution + "帧序不代表时间，不能据此推断势垒或自由能。", color=_MUTED)
    out.append('<rect x="36" y="642" width="1048" height="38" rx="5" fill="#e9f0f5"/>')
    for x, header in zip(
        (50, 158, 300, 527, 793),
        ("原帧", "SDF 原条", f"横轴 / {choice['unit']}", "GFN2-xTB  ΔE", "PBE0/def2-SVP  ΔE"),
        strict=True,
    ):
        text(x, 668, header, size=16, weight=600)
    for i, (value, r) in enumerate(rows):
        y = 701 + 29 * i
        if i % 2:
            out.append(f'<rect x="36" y="{y - 20}" width="1048" height="29" fill="#f2f7f9"/>')
        text(50, y, r["frame"])
        text(158, y, r["position"] or "—")
        display = _number(value, 12)
        if kind == "dihedral" and value is not None and abs(value) < 180 and abs(float(display)) == 180:
            display = str(value)  # Keep the observed side of the branch cut.
        text(300, y, display)
        for x, key in zip((527, 793), _METHODS, strict=True):
            text(x, y, _energy_cell(r, key), color=_SERIES[key][1] if r[key] else _MUTED, size=15)
    text(
        44,
        height - 65,
        "ΔE 单位为 kJ/mol。仅总能用 Eh 标出。图表数字为显示值，完整数值与来源请查看核对 ZIP。",
        color=_MUTED,
        size=15,
    )
    text(
        44,
        height - 35,
        f"{attribution.CREDIT}   ·   {attribution.SOURCE}   ·   非商业免费，商用须授权。",
        size=14,
        color=_MUTED,
    )
    out.append("</g></svg>")
    return "\n".join(out).encode()
