"""Files and figures derived only from checked representatives and numerical evidence."""

from __future__ import annotations

import csv
import io
from hashlib import sha256
from html import escape

from . import conformer_report
from .storage import encode

RATIONALE = (
    "PBE1PBE 是 Gaussian 的 PBE0 名称。25% 精确交换提供统一的固定几何电子能参照。"
    "6-31G(d,p) 为分裂价基组，在重原子与氢上加极化函数，兼顾方向性和多帧成本。"
    "固定 5D、紧 SCF 阈值和 UltraFine 积分网格以便跨帧核对。"
)
NOTES = [
    "独立外部文件交换，仅在本人有权使用的环境中逐帧运行。工作台不会启动 Gaussian 或 VMD。",
    "同批气相固定几何单点。未加额外色散修正、弥散函数或热修正。小能差可能随基组和积分格点改变。",
    "请勿混入 PySCF 的 def2-SVP、其他批次或力场绝对能。不能据此判定全局最低、热布居、自由能或能垒。",
    "日志可能含用户名和路径。仅在本机核对，保存时只保留核验数据与摘要，不保存或转发原文。",
    "输入、证据及报告包含分子坐标，分享前请检查。",
]
REFERENCES = [
    "PBE0 · Adamo 与 Barone（1999）· DOI 10.1063/1.478522",
    "Gaussian 09 用户参考 · https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/ 下的 k_dft.htm、k_sp.htm、k_scf.htm、k_integral.htm、m_basis_sets.htm",
    "VMD XYZ 格式说明 · https://www.ks.uiuc.edu/Research/vmd/plugins/molfile/xyzplugin.html",
    "上述为方法与格式资料，不作为近年论文或分区核验证据。请按实际使用的软件版本另行引用。",
]
LABELS = {
    "geometry.xyz": "原代表 XYZ",
    "single.gjf": "Gaussian 09 固定单点输入",
    "representatives.xyz": "VMD 多帧代表 XYZ",
    "view.tcl": "VMD 本机查看脚本",
    "index.csv": "批内号、原代表与 VMD 帧号",
    "structures.svg": "原构型三视图",
    "source.json": "原始代表与交接参数",
    "evidence.json": "外部日志结构化核验节选",
    "comparison.csv": "外部电子能与日志对应表",
    "comparison.svg": "同批外部相对电子能",
    "result.json": "外部核对结果",
}
_COLORS = {"C": "#223c50", "H": "#edf4f7", "O": "#b5342e", "F": "#08865d", "N": "#395ddb"}
_INDEX = (
    "position",
    "vmd_frame",
    "rank",
    "rdkit_id",
    "source_run_id",
    "batch_id",
    "title",
    "xyz_sha256",
    "gjf_sha256",
)
_TABLE = (
    "position",
    "vmd_frame",
    "rank",
    "rdkit_id",
    "log_index",
    "energy_eh",
    "relative_kj_mol",
    "cycles",
    "max_error_angstrom",
    "gaussian_version",
    "log_sha256",
    "xyz_sha256",
)


def _csv(rows, columns):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({**row, "vmd_frame": row["position"] - 1})
    return buffer.getvalue().encode("utf-8-sig")


def _text(x, y, text, size=16, bold=False):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{650 if bold else 400}">{escape(str(text))}</text>'


def _image(view, title, height, items):
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{height}" viewBox="0 0 1100 {height}" role="img">',
            f"<title>{escape(title)}</title>",
            '<rect width="100%" height="100%" fill="white"/><g font-family="system-ui,sans-serif" fill="#17333a">',
            _text(34, 43, title, 24, True),
            *items,
            _text(
                34,
                height - 47,
                f"交接组 {view['batch_id']}  /  RDKit 来源 {view['source_run_id']}  /  PBE1PBE / 6-31G(d,p) · 5D · 0 1",
                14,
            ),
            _text(
                34,
                height - 21,
                "MolWeave 机理谱 · MolWeave contributors · https://github.com/JuuWaii/molweave",
                14,
            ),
            "</g></svg>",
            "",
        ]
    ).encode()


def _structures(view, bonds):
    """Orthographic projections with a common scale, no inferred connectivity or fitting."""
    items = [
        _text(
            34,
            75,
            "同一比例，保留原方向。连线取自已核对的 SDF，不区分键级。投影可能重叠，三维坐标见 XYZ。",
        )
    ]
    items.append(_text(34, 116, "批内号 / 代表序号", 16, True))
    planes = ((0, 1), (0, 2), (1, 2))
    for j, (h, v) in enumerate(planes):
        items.append(_text(332 + j * 276, 116, f"{'XYZ'[h]} →    {'XYZ'[v]} ↑", 15, True))
    projected = []
    for f in view["frames"]:
        atoms = [
            (e, tuple(map(float, xyz)))
            for e, *xyz in (line.split() for line in f["xyz"].splitlines()[2:])
        ]
        bounds = [(min(axis), max(axis)) for axis in zip(*(p for _, p in atoms), strict=True)]
        projected.append((atoms, bounds))
    scale = 124 / max(b - a for _, bounds in projected for a, b in bounds)
    for i, (atoms, bounds) in enumerate(projected):
        frame = view["frames"][i]
        y = 209 + i * 164
        items.extend(
            [
                f'<rect x="25" y="{y - 78}" width="1050" height="156" rx="11" fill="#f4f7f9"/>',
                _text(43, y - 20, f"{i + 1}  /  代表 {frame['rank']}", 18, True),
                _text(43, y + 7, f"RDKit ID  {frame['rdkit_id']}"),
                _text(43, y + 33, f"VMD 帧  {i}"),
            ]
        )
        center = [(a + b) / 2 for a, b in bounds]
        for j, (h, v) in enumerate(planes):
            depth = 3 - h - v
            points = [
                (368 + 276 * j + (xyz[h] - center[h]) * scale, y - (xyz[v] - center[v]) * scale)
                for _, xyz in atoms
            ]
            for a, b, _ in bonds:
                x1, y1 = points[a - 1]
                x2, y2 = points[b - 1]
                light = "H" in (atoms[a - 1][0], atoms[b - 1][0])
                width, color = (1.6, "#9daeba") if light else (4, "#526a7c")
                items.append(
                    f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" stroke="{color}" stroke-width="{width}"/>'
                )
            for index, (e, _) in sorted(enumerate(atoms, 1), key=lambda z: z[1][1][depth]):
                x0, y0 = points[index - 1]
                r = 4 if e == "H" else 7
                items.append(
                    f'<circle cx="{x0:.3f}" cy="{y0:.3f}" r="{r}" fill="{_COLORS[e]}" stroke="#334e65"><title>{e}{index}</title></circle>'
                )
    y = 163 + 164 * len(projected)
    for j, e in enumerate(sorted({e for e, _ in projected[0][0]})):
        x = 44 + j * 78
        items.extend(
            [
                f'<circle cx="{x}" cy="{y - 5}" r="6" fill="{_COLORS[e]}" stroke="#334e65"/>',
                _text(x + 13, y, e),
            ]
        )
    items.append(_text(487, y, "VMD 从第 0 帧开始。请按 index.csv 核对位置、代表和题行。"))
    return _image(view, "交接构型  /  原子位置索引", y + 85, items)


def index(view, bonds):
    rows = [
        {
            **{k: v for k, v in f.items() if k not in ("gjf", "xyz")},
            "batch_id": view["batch_id"],
            "gjf_sha256": sha256(f["gjf"].encode()).hexdigest(),
        }
        for f in view["frames"]
    ]
    return {
        "index.csv": _csv(rows, _INDEX),
        "structures.svg": _structures(view, bonds),
        "source.json": encode(dict(view, frames=rows, sdf_bonds_1based=bonds)),
    }


def _comparison(result):
    scale = max(1.0, max(f["relative_kj_mol"] for f in result["frames"]))
    items = [
        _text(
            34,
            76,
            f"外部日志核对  /  {result['gaussian_version']}  /  选集内独立归零，显示范围 0 至 {scale:.6g} kJ/mol",
        ),
        _text(34, 116, "批内号  /  代表  /  ID", 16, True),
        _text(275, 116, "电子能 (Eh)", 16, True),
        _text(520, 116, "相对电子能 (kJ/mol)", 16, True),
    ]
    for i, f in enumerate(result["frames"]):
        y = 153 + i * 58
        delta = f["relative_kj_mol"]
        items.extend(
            [
                _text(34, y + 8, f"{i + 1}  /  #{f['rank']}  /  {f['rdkit_id']}", 18, True),
                _text(275, y + 8, f"{f['energy_eh']:.12g}"),
                f'<rect x="520" y="{y - 10}" width="346" height="20" fill="#e6edef" rx="3"/>',
                f'<rect x="520" y="{y - 10}" width="{(delta / scale) * 346:.8f}" height="20" fill="#097969" rx="3"/>',
                _text(884, y + 8, f"{delta:.7g}", 17, True),
            ]
        )
    y = 145 + 58 * len(result["frames"])
    items.append(
        _text(
            34, y, "固定几何。小差异需复核。仅核对输入与文本的一致性，不证明实际运行、热布居或自由能。"
        )
    )
    return _image(result, "Gaussian 09  /  同批固定几何单点", y + 83, items)


def derived(result):
    files = {
        "result.json": encode(result),
        "comparison.csv": _csv(
            [dict(f, gaussian_version=result["gaussian_version"]) for f in result["frames"]], _TABLE
        ),
    }
    if len(result["frames"]) > 1:
        files["comparison.svg"] = _comparison(result)
    return files


def _readme(info, reviewed):
    lines = [
        "MolWeave 机理谱  /  Gaussian 09 与 VMD 代表构象交接",
        f"协议 {info['protocol']} · 交接组 {info['batch_id']} · RDKit 运行 {info['source_run_id']}",
        "按选择顺序的代表序号 " + ", ".join(map(str, info["ranks"])),
        "在 structures.svg 查看原始构型的三个投影。index.csv 对照批内号、代表序号、RDKit ID、VMD 帧号及题行。",
        "在 VMD 中以 XYZ 格式打开 representatives.xyz，第一帧编号为 0。也可在检查内容后手动载入同目录的 view.tcl。",
        "XYZ 的长度单位为 Å，不含键级或显式连接。请对照 source.json 中的 sdf_bonds_1based 三元组（原子号、原子号、原图键级）核查 VMD 依距离猜测的键。",
        "",
        "每个 frames/NN/ 目录包含一份原始 geometry.xyz 和单独的 single.gjf。",
        "每帧分别提交。保留路由、题行、顺序、精度、姿态及 0 1 电荷和多重度，不要串接作业。用不同的输出文件名避免覆盖。",
        info["route"],
        info["rationale"],
        "在原项目选择同一次 RDKit 筛查、相同代表及顺序，重新预览，按交接组核对。一次选择所有完整 .log 或 .out（每份最多 2 MiB）。",
        "本机按题行识别文件顺序，核对原姿态、输入参数、SCF 及终止。全批一致后另行确认保存。",
    ]
    if reviewed:
        lines += [
            "",
            f"外部日志核对记录 {info['run_id']} · {info['recorded_at']} · {info['gaussian_version']}",
            info["summary"],
            "见 result.json、comparison.csv 和各帧 evidence.json。log_index 是文件选择顺序（从 1 开始），log_sha256 可对照自行保留的原文件。",
            "最大偏差按单一笛卡尔分量计（Å）。电子能为 Eh。仅多帧时减去本批最低电子能，再乘 2625.49964 得 kJ/mol，见 comparison.svg。",
            "仅作文本一致性复核，不是本机实算证明。原始日志请自行保管，不在此包中。",
        ]
    else:
        lines.append("仅生成输入，未计算电子能。")
    lines += [
        "",
        *info["warnings"],
        *info["references"],
        "SHA256SUMS 可核对包内文件变化，不能认证来源。",
    ]
    return ("\n".join(lines) + "\n").encode()


def archive(view, files, *, reviewed):
    kind = "review" if reviewed else "inputs"
    return conformer_report.package(
        view,
        files,
        kind=f"conformer-g09-{kind}",
        label=f"conformer-g09-{view.get('run_id', view['batch_id'])}-{kind}",
        description=_readme(view, reviewed),
        metadata={
            "batch_id": view["batch_id"],
            "protocol": view["protocol"],
            "origin": view.get("origin", "inputs"),
        },
    )


def section(doc, records):
    for r in records:
        root = f"conformer-g09/{r['run_id']}/"
        doc.line(f"Gaussian 09 外部日志核对 · {r['run_id']}", "h3")
        doc.line(
            f"{r['gaussian_version']} · RDKit 来源 {r['source_run_id']} · 组号 {r['batch_id']} · 核对时间 {r['recorded_at']}"
        )
        doc.line("仅在本机核对外部文件，不是本机执行或外部身份认证。原始日志由用户自行保存。", "aside")
        doc.line(f"固定几何气相单点，电荷 0，单重态。路由 {r['route']}")
        doc.line(r["rationale"])
        doc.line(r["summary"])
        doc.table(
            [
                "批内号",
                "代表",
                "RDKit ID",
                "VMD 帧",
                "日志序号",
                "SCF 轮数",
                "最大分量差 (Å)",
                "电子能 (Eh)",
                "相对电子能 (kJ/mol)",
            ],
            [
                [
                    f["position"],
                    f["rank"],
                    f["rdkit_id"],
                    f["position"] - 1,
                    f["log_index"],
                    f["cycles"],
                    f"{f['max_error_angstrom']:.6g}",
                    repr(f["energy_eh"]),
                    "—" if f["relative_kj_mol"] is None else repr(f["relative_kj_mol"]),
                ]
                for f in r["frames"]
            ],
        )
        if len(r["frames"]) > 1:
            doc.figure(
                {
                    "path": root + "comparison.svg",
                    "title": "同批相对电子能",
                    "caption": "仅选集内归零，1 Eh = 2625.49964 kJ/mol。不能据此推断热布居。",
                }
            )
        doc.items(r["warnings"])
        doc.links(
            [
                (root + path, LABELS[path])
                for path in (
                    "index.csv",
                    "structures.svg",
                    "representatives.xyz",
                    "comparison.csv",
                    "result.json",
                )
            ]
        )
        doc.items(r["references"])
