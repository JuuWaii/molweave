"""A center-relative, identity-preserving companion to a verified periodic RDF."""

import csv
import io
from hashlib import sha256

from . import __version__, attribution
from .ensemble.rdf import SCALE, tick_text
from .rdf_export import _METHOD, _SOURCES, _references
from .review_archive import build_commit, review_zip
from .storage import encode

_VMD = """# MolWeave: source view.tcl in an empty VMD session.
# No guessed bonds, global display changes or labels taken from the input.
apply {{} {
    if {[llength [molinfo list]]} {error "Use a new, empty VMD session"}
    set xyz [file normalize [file join [file dirname [info script]] neighbors.xyz]]
    if {![file isfile $xyz] || [file type $xyz] ne "file"} {error "Missing neighbors.xyz"}
    set ch [open $xyz rb]
    binary scan [read $ch @LIMIT@] H* bytes
    close $ch
    if {![info exists bytes] || $bytes ne "@HEX@"} {error "Check neighbors.xyz and view.tcl together"}
    set m [mol new $xyz type xyz waitfor all autobonds off]
    if {[molinfo $m get numatoms] != @N@} {error "Atom count mismatch"}
    mol modselect 0 $m {index 0}
    mol modcolor 0 $m ColorID 3
    mol modstyle 0 $m VDW 0.34 18
    set rep 0
    foreach {lo hi color} {1 @INNER@ 0 @START@ @END@ 1} {
        if {$lo <= $hi} {
            incr rep
            mol addrep $m
            mol modselect $rep $m "index $lo to $hi"
            mol modcolor $rep $m ColorID $color
            mol modstyle $rep $m VDW 0.23 16
        }
    }
    mol rename $m {MolWeave RDF - center / inner / shell}
}}
"""


def _vmd(xyz, inner, n):
    # Only generated ASCII hex and bounded nonnegative integers enter Tcl.
    # Compare exact bytes before allowing the XYZ plugin to see the file.
    return (
        _VMD.replace("@LIMIT@", str(len(xyz) + 1))
        .replace("@HEX@", xyz.hex())
        .replace("@N@", str(n))
        .replace("@INNER@", str(inner))
        .replace("@START@", str(inner + 1))
        .replace("@END@", str(n - 1))
        .encode("ascii")
    )


def _delta(atom):
    # |delta_i| <= 500 Å. At 10^-12 Å precision these integers are
    # below 2^49, so conversion to the API float and back is unambiguous.
    return [tick_text(round(d * SCALE)) for d in atom["delta"]]


def _xyz(v):
    lines = [str(1 + v["cumulative"]), "MolWeave RDF local images (Angstrom)", f"{v['center']} 0 0 0"]
    for atom in v["members"]:
        if atom["local_row"] is not None:
            if atom["local_row"] != len(lines) - 1:
                raise ValueError("局部快照与近邻次序不同，请重新核对。")
            lines.append(" ".join([atom["symbol"], *_delta(atom)]))
    if len(lines) != 3 + v["cumulative"]:
        raise ValueError("局部快照与累计数不同，请重新核对。")
    return ("\n".join(lines) + "\n").encode("ascii")


def _tables(v):
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(
        [
            "row",
            "id",
            "symbol",
            "region",
            "local_row",
            "vmd_index",
            "distance_A",
            "dx_A",
            "dy_A",
            "dz_A",
            "h",
            "k",
            "l",
            "half_x",
            "half_y",
            "half_z",
            "source_frame",
            "step",
            "shell",
        ]
    )
    selection = [v["frame"], v["step"], v["shell"]]
    w.writerow(
        [v["center_row"], v["center_id"], v["center"], "center", 1, 0, 0, *([0] * 9), *selection]
    )
    for m in v["members"]:
        local = m["local_row"]
        w.writerow(
            [
                m["row"],
                m["id"],
                m["symbol"],
                m["region"],
                local,
                local - 1 if local else None,
                m["distance"],
                *_delta(m),
                *m["shift"],
                *map(int, m["half"]),
                *selection,
            ]
        )
    frames = io.StringIO(newline="")
    table = csv.DictWriter(frames, ("frame", "step", "count", "cumulative"))
    table.writeheader()
    table.writerows(v["frames"])
    return {
        "neighbors.csv": out.getvalue().encode("utf-8-sig"),
        "frames.csv": frames.getvalue().encode("utf-8-sig"),
    }


def _svg(view, v):
    """All sampled counts and all targets, with no interpolation or capped rows."""

    def text(x, y, label, attrs=""):
        return f'<text x="{x}" y="{y}" {attrs}>{label}</text>'

    def axes(y, labels):
        for ratio, label in labels:
            height = y - 186 * ratio
            yield f'<path d="M112 {height:g}H1112" stroke="#cbd5e1"/>'
            yield text(99, height + 6, label, 'text-anchor="end"')
        yield f'<path d="M112 {y - 186}V{y}H1112" stroke="#334155" fill="none"/>'

    def xpos(i, n):
        return 612 if n == 1 else 112 + 1000 * i / (n - 1)

    def labels(n, y, describe, limit=10):
        # Use real integer positions, including both endpoints. Dense plots
        # remain inspectable by hovering and through the two companion tables.
        steps = min(n - 1, limit)
        for k in range(steps + 1):
            i = round((n - 1) * k / steps) if steps else 0
            yield text(xpos(i, n), y, describe(i), 'text-anchor="middle"')

    frames, members = v["frames"], v["members"]
    first, last = frames[0]["frame"], frames[-1]["frame"]
    origin = f"原帧 {v['frame']} / 选段 {first}–{last}"
    who = f"中心 {v['center']} 行 {v['center_row']}"
    if v["step"] is not None:
        origin += f" · 步号 {v['step']}"
        who += f" · id {v['center_id']}"
    marks = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 870" width="1200" height="870">',
        "<title>周期最小镜像 · 逐帧计数与距离</title>",
        '<rect width="1200" height="870" fill="white"/>',
        '<g font-family="sans-serif" font-size="17" fill="#172b42">',
        text(44, 46, f"周期近邻　{who} → {v['neighbor']}", 'font-size="26" font-weight="bold"'),
        text(
            44,
            80,
            f"{origin}　·　第 {v['shell']}/{view['bins']} 壳　[{v['lo']:.12g}, {v['hi']:.12g}) Å",
        ),
        text(
            44,
            115,
            f"当前中心 · 本帧本壳 {v['count']}，含内层 {v['cumulative']}　|　选段全部中心平均 N(&lt;上沿) = {v['mean']:.8g}",
        ),
        text(44, 160, "同一中心逐帧计数（个）　蓝方框 = 累计　橙圆 = 本壳　竖带 = 当前原帧"),
    ]
    top = max(1, max(f["cumulative"] for f in frames))
    ticks = sorted({round(top * k / 4) for k in range(5)})
    marks.append(
        f'<rect x="{xpos(v["frame"] - first, len(frames)) - 8:g}" y="177" width="16" height="202" fill="#bbdfd6"/>'
    )
    marks.extend(axes(370, [(t / top, t) for t in ticks]))
    for i, f in enumerate(frames):
        x = xpos(i, len(frames))
        y = 370 - 186 * f["cumulative"] / top
        z = 370 - 186 * f["count"] / top
        marks.append(
            f"<g><title>原帧 {f['frame']} · 累计 {f['cumulative']} · 本壳 {f['count']}</title>"
            f'<rect x="{x - 5:.3f}" y="{y - 5:.3f}" width="10" height="10" fill="none" stroke="#185ea8" stroke-width="2"/>'
            f'<circle cx="{x:.3f}" cy="{z:.3f}" r="3" fill="#b7430a"/></g>'
        )
    marks.extend(
        [
            text(28, 402, "原帧"),
            *labels(len(frames), 402, lambda i: frames[i]["frame"]),
            text(
                44, 451, "本帧距离（Å）　蓝方块 = 内层　橙圆 = 本壳　灰叉 = 上沿及以外　虚线 = 壳边界"
            ),
        ]
    )
    extent = max(v["hi"], members[-1]["distance"])
    marks.extend(axes(666, [(k / 4, f"{extent * k / 4:.5g}") for k in range(5)]))
    for edge in (v["lo"], v["hi"]):
        marks.append(
            f'<path d="M112 {666 - 186 * edge / extent:.3f}H1112" stroke="#64748b" stroke-dasharray="6 4"/>'
        )
    for i, m in enumerate(members):
        x, y = xpos(i, len(members)), 666 - 186 * m["distance"] / extent
        shape = {
            "shell": '<circle r="4" fill="#b7430a"/>',
            "inner": '<rect x="-4" y="-4" width="8" height="8" fill="#185ea8"/>',
            "outside": '<path d="M-4 -4L4 4M-4 4L4 -4" stroke="#596576" stroke-width="2"/>',
        }[m["region"]]
        tag = "" if m["id"] is None else f" · id {m['id']}"
        marks.append(
            f'<g transform="translate({x:.3f} {y:.3f})"><title>行 {m["row"]}{tag} · {m["distance"]} Å</title>{shape}</g>'
        )
    if len(members) <= 3:
        for i, m in enumerate(members):
            side = (
                "middle"
                if len(members) == 1 or i == 1 and len(members) == 3
                else "start"
                if i == 0
                else "end"
            )
            identity = f"行 {m['row']}" if m["id"] is None else f"id {m['id']}"
            marks.append(
                text(
                    xpos(i, len(members)),
                    696,
                    f"{identity} · {m['distance']:.7g} Å",
                    f'text-anchor="{side}"',
                )
            )
    else:
        marks.extend(labels(len(members), 696, lambda i: i + 1))
    marks.extend(
        [
            text(
                612,
                722,
                f"目标按距离排序（共 {len(members)} 个，等距按稳定行号）",
                'text-anchor="middle"',
            ),
            text(
                44,
                755,
                "图点可重合。左闭右开，按整数平方判定。核对 frames.csv 与 neighbors.csv，勿据图猜测成键或配位寿命。",
            ),
            text(44, 786, _SOURCES[view["source_type"]]),
            text(
                44,
                826,
                f"机理谱 MolWeave {__version__} · MolWeave contributors　原输入 SHA-256 前 16 位 {v['source_sha256'][:16]}",
            ),
            "</g></svg>",
        ]
    )
    return "\n".join(marks).encode()


def _notes(view, v, digest):
    first, last = v["frames"][0]["frame"], v["frames"][-1]["frame"]
    source = "普通 XYZ，按每帧原子行编号，不含首两行。软件无法发现同元素互换。"
    if "dump" in view:
        d = view["dump"]
        source = f"""LAMMPS dump，步号 {v["step"]}，中心 id {v["center_id"]}。按 id 升序的稳定行号，不是 dump 中每帧的打印顺序。
映射、原始盒边界、选段步号及换算见 dump.json。步号和 ID 较长时，请在表格软件中将对应列按文本导入，用 JSON 核对原值。xs ys zs 用打印下界加分数坐标乘原盒长，x y z 直接读取。
盒长取 8 位、坐标取 12 位小数（Å，最近值，正中取偶）。原单位 {d["units"]}。舍入可能影响临界归属。"""
    return f"""机理谱 MolWeave {__version__}　周期径向分布 · 单中心近邻
{_SOURCES[view["source_type"]]}
{source}
原帧 {first}–{last}，本帧 {v["frame"]}。中心 {v["center"]} 行 {v["center_row"]} → 目标 {v["neighbor"]}。
盒长 {view["box"]} Å，三向周期正交盒。半径 {view["radius"]} Å，{view["bins"]} 等分。
第 {v["shell"]} 壳 [{v["lo"]}, {v["hi"]}) Å，本帧本壳 {v["count"]} 个，含内层共 {v["cumulative"]} 个。
选段全部中心 N(<上沿) = {v["mean"]}，是累计有向对数除以帧数和每帧中心数，不是单帧整数。
原输入 UTF-8 SHA-256 {v["source_sha256"]}
局部 XYZ SHA-256 {digest}
本包不含原轨迹，请另行保留原文件。复算请在「周期轨迹径向分布」按上述来源和参数选取同一段、帧、中心和壳。

读表与复核
neighbors.csv 首行数据为中心，其后为全部目标（同元素排除自己），按距离再按稳定行号排列。
inner 为内层，shell 为本壳，outside 含上沿及更远目标。frames.csv 是同一中心在各原帧的本壳数和累计数。
按有向对统计，同元素的反方向归入另一中心。全体中心合计见 neighbors.json 的 rdf_row。
位移 Δ = 目标坐标 − 中心坐标 + (h Lx, k Ly, l Lz)。平移加给目标，正为向轴正向，负为反向。
每轴独立选最小镜像。half 为 1 时恰半盒，保留原差的方向，取平移绝对值较小的像。
换像不记录运动路径。r = |Δ|，以 10⁻¹² Å 整数计算平方，与 (kR/箱数)² 精确比较，不用显示值。
图中点可能重叠。无拓扑，含分子内相邻对。不能据此推断键、实验结果、配位化学或寿命。

VMD 查看
仅在可信目录完整解压、核对 SHA256SUMS 和脚本后，在全新空白 VMD 会话的 Extensions → Tk Console
切换至该目录并执行 source view.tcl。脚本仅核读同目录 neighbors.xyz，拒绝非空会话，关闭自动猜键。
中心、内层和本壳依次用颜色编号 3、0 和 1。小球大小仅供区分。VMD 的 index 从 0 起，对应 local_row − 1。
也可手动打开 XYZ 并改用 VDW，忽略查看器猜测的连线。读入精度受查看器限制，定量请查 CSV。
中心平移至原点，仅保留 r < 上沿的最近像。XYZ 不保留原点、盒、原 ID、类型、键或注释，不能当原轨迹或计算输入。
CSV/JSON 也含上沿外目标的相对位置、编号和帧统计。分享前请确认有权提供这些数据。
方法与格式出处见 neighbors.json，软件署名、许可及复核见 software/、LICENSE、NOTICE 和 SHA256SUMS。
""".encode()


def neighbor_archive(view, detail, receipt=None):
    snapshot = _xyz(detail)
    digest = sha256(snapshot).hexdigest()
    data = dict(
        detail,
        version=__version__,
        software=attribution.NAME,
        source_description=_SOURCES[view["source_type"]],
        format="lammps" if receipt is not None else "xyz",
        selected_frames=view["frames"],
        first=detail["frames"][0]["frame"],
        last=detail["frames"][-1]["frame"],
        parameters={
            k: view[k]
            for k in (
                "source_type",
                "box",
                "volume",
                "radius",
                "bins",
                "atoms",
                "n_a",
                "n_b",
                "effective_b",
            )
        },
        rdf_row=view["rows"][detail["shell"] - 1],
        snapshot_sha256=digest,
        method=dict(
            _METHOD,
            shift="target minus center plus integer shift times box lengths",
            half="retain sign of unwrapped difference",
            order="distance squared, then row",
            local_origin="center",
            local_row="one-based center then all targets below upper edge",
        ),
        references=_references(view)
        + [
            "https://www.ks.uiuc.edu/Research/vmd/plugins/molfile/xyzplugin.html",
            "https://www.ks.uiuc.edu/Research/vmd/current/ug/node140.html",
        ],
    )
    extra = {}
    if receipt is not None:
        d = view["dump"]
        origin = dict(
            d,
            **receipt,
            version=__version__,
            coordinate_units="angstrom",
            statistics_scope="rounded_coordinates and outside count the entire source",
            source_sha256=view["source_sha256"],
            selected_steps=d["steps"][d["first"] - 1 : d["last"]],
            conversion="lo + scaled*(hi-lo)" if d["scaled"] else "x y z",
            order="increasing atom id; inclusive 1-based frame numbers",
            rounding="decimal half-even; 8 places for box lengths, 12 for coordinates (angstrom)",
            xyz_sha256_scope="selected full trajectory in separate RDF archive",
        )
        extra["dump.json"] = encode(origin)
    return review_zip(
        {
            **extra,
            "neighbors.xyz": snapshot,
            "neighbors.json": encode(data),
            "neighbors.svg": _svg(view, detail),
            "view.tcl": _vmd(
                snapshot, detail["cumulative"] - detail["count"], 1 + detail["cumulative"]
            ),
            "README.txt": _notes(view, detail, digest),
            **_tables(detail),
        },
        "rdf-neighbors",
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        snapshot_sha256=digest,
        source_type=view["source_type"],
        format="lammps" if receipt is not None else "xyz",
        includes_coordinates=True,
        frame=detail["frame"],
        step=detail["step"],
        center_row=detail["center_row"],
        center_id=detail["center_id"],
        shell=detail["shell"],
    )
