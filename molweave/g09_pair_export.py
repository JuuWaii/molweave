"""Coordinate-bearing handoff only for a re-parsed, matched pair."""

import csv
import io
from html import escape

from fastapi import Response

from . import __version__, attribution
from .compute._g09_alignment import positions
from .review_archive import build_commit, review_zip
from .storage import encode

_SOURCES = {
    "frequency": "https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/k_freq.htm",
    "basis": "https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/m_basis_sets.htm",
    "alignment": "https://www.nist.gov/publications/purely-algebraic-justification-kabsch-umeyama-algorithm",
}


def _csv(header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def _atoms(view):
    opt, freq, g = view["opt"], view["freq"], view["geometry"]
    columns = ["index", "element", "opt_line", "freq_line"]
    for name in ("opt", "freq", "aligned_freq", "raw_delta", "aligned_delta"):
        columns.extend(f"{name}_{axis}_a" for axis in "xyz")
    columns.append("residual_a")
    rows = []
    for i, (a, b, c) in enumerate(
        zip(positions(opt["xyz"]), positions(freq["xyz"]), g["atoms"], strict=True)
    ):
        rows.append(
            [
                i + 1,
                c["element"],
                opt["first_atom_line"] + i,
                freq["first_atom_line"] + i,
                *(f"{v:.6f}" for v in (*a, *b)),
                *(a + c["aligned_a"]),
                *c["raw_a"],
                *c["aligned_a"],
                c["residual_a"],
            ]
        )
    return _csv(columns, rows)


def _modes(vib):
    columns = ["index", "frequency_cm1", "ir_km_mol", "line", "first_atom_line", "last_atom_line"]
    return _csv(
        [*columns, "negative", "abs_below_100_cm1"],
        [
            [*(m[k] for k in columns), m["frequency_cm1"] < 0, abs(m["frequency_cm1"]) < 100]
            for m in vib["modes"]
        ],
    )


def _frame(xyz, title, synthetic):
    lines = xyz.splitlines()
    lines[1] = ("SYNTHETIC " if synthetic else "") + title + " (angstrom)"
    return "\n".join(lines) + "\n"


def _figure(view):
    opt, freq, g, v = view["opt"], view["freq"], view["geometry"], view["vibrations"]
    scope = "虚构教学数据" if view["synthetic"] else "外部文件"
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1150" height="860" viewBox="0 0 1150 860" role="img">',
        f"<title>{scope} · Gaussian 09 优化与频率核对</title>",
        "<desc>上图按原子编号列出对齐残差。下图按原振型号列出波数，不代表谱峰高度。</desc>",
        '<rect width="1150" height="860" fill="white"/><g font-family="Arial, Microsoft YaHei, sans-serif" fill="#182c32">',
    ]

    def text(x, y, label, size=17, anchor="start"):
        out.append(
            f'<text x="{x:.3f}" y="{y:.3f}" text-anchor="{anchor}" font-size="{size}">{escape(str(label))}</text>'
        )

    def rule(y):
        out.append(f'<path d="M115 {y:.4f}H1090" stroke="#96adb3"/>')

    def axis(n):
        return lambda j: 602.5 if n == 1 else 115 + 975 * (j - 1) / (n - 1)

    def ticks(n, y):
        for i in sorted({1 + round(j * (n - 1) / 10) for j in range(11)}):
            text(axis(n)(i), y, i, 14, "middle")

    text(35, 43, "Gaussian 09  优化末步与独立频率核对", 26)
    text(1090, 43, f"{scope} · 在所核范围内相符", 20, "end")
    text(
        35,
        80,
        f"{opt['revision']}  {opt['scf_method']} / {opt['basis']}    电荷 {opt['charge']}    多重度 {opt['multiplicity']}    优化第 {opt['step_count']} 步",
    )
    text(
        35,
        113,
        f"RMSD  原始 {g['raw_rmsd_a']:.7g} Å    正旋转对齐后 {g['rmsd_a']:.7g} Å    最大原子对距离差 {g['max_pair_delta_a']:.7g} Å",
    )
    text(
        35,
        157,
        f"对齐残差 / Å    最大值 {g['max_residual_a']:.7g} Å（原子 {g['max_atom']}）    上沿为逐原子限值",
        19,
    )
    for i in range(3):
        rule(332 - i * 73)
        text(106, 337 - i * 73, f"{g['residual_limit_a'] * i / 2:.4g}", 14, "end")
    for a in g["atoms"]:
        i = a["index"]
        x = axis(len(g["atoms"]))(i)
        y = 332 - 146 * a["residual_a"] / g["residual_limit_a"]
        out.append(
            f'<path d="M{x:.3f} 332V{y:.4f}" stroke="#146a73"/><circle cx="{x:.3f}" cy="{y:.4f}" r="3.7" fill="#146a73"><title>{a["element"]}{i} · {a["residual_a"]:.8g} Å</title></circle>'
        )
    ticks(len(g["atoms"]), 358)
    text(35, 358, "原子编号", 14)
    text(
        35,
        414,
        f"波数 / cm⁻¹    共 {v['mode_count']} 个振型，负值 {v['negative_count']} 个，|ν| < 100 共 {v['low_count']} 个（两者可重叠）",
        19,
    )
    values = [m["frequency_cm1"] for m in v["modes"]]
    low, high = min(0, min(values)), max(0, max(values))
    if high == low:
        low, high = -1, 1

    def ordinate(n):
        return 615 - 165 * (n - low) / (high - low)

    for value in (low, high):
        rule(ordinate(value))
        text(106, ordinate(value) + 5, f"{value:.6g}", 14, "end")
    if low < 0 < high:
        rule(ordinate(0))
        if 469 < ordinate(0) < 596:
            text(106, ordinate(0) + 5, "0", 14, "end")
    for m in v["modes"]:
        value = m["frequency_cm1"]
        x, y = axis(len(v["modes"]))(m["index"]), ordinate(value)
        tip = f"<title>振型 {m['index']} · {value:.4f} cm⁻¹ · 行 {m['line']}</title>"
        if value < 0:
            out.append(
                f'<path transform="translate({x:.3f} {y:.4f})" d="M-4 -4L4 4M-4 4L4 -4" stroke="#ad3909" stroke-width="2">{tip}</path>'
            )
        else:
            out.append(f'<circle cx="{x:.3f}" cy="{y:.4f}" r="3" fill="#245d9b">{tip}</circle>')
    ticks(len(values), 641)
    text(35, 641, "振型编号", 14)
    text(35, 683, "× 虚频    ● 非负波数    纵轴是波数，不是 IR 强度。密集处请读 modes.csv。")
    text(35, 715, "不换序，不反射，不缩放。仅核对所选打印结果，不认证来源，也不证明极小值。")
    for y, name, src in [(751, "Opt", opt), (778, "Freq", freq)]:
        text(35, y, f"{name} SHA-256   {src['source_sha256']}", 15)
    text(
        35,
        823,
        f"MolWeave 机理谱 {__version__}    ·    {attribution.AUTHOR}    ·    {attribution.SOURCE}",
        15,
    )
    return ("\n".join(out) + "\n</g></svg>\n").encode()


def _notes(view):
    opt, freq, v, g = view["opt"], view["freq"], view["vibrations"], view["geometry"]
    label = "明确标记的虚构教学示例" if view["synthetic"] else "两份外部输出的本机核对"
    return f"""MolWeave 机理谱 {__version__} · Gaussian 09 优化末步和独立频率
{label}。在本工具检查的范围内相符。未运行 Gaussian，无法认证文件或未打印的参数。
含两份完整标准取向坐标和计算数值，分享前请核对许可。原始日志请另行保留。

1. 先用 SHA256SUMS 核对交接包，再将原始日志的字节摘要与 pair.json 对照。
   Opt  SHA-256  {opt["source_sha256"]}
   Freq SHA-256  {freq["source_sha256"]}
   {opt["revision"]}    {opt["scf_method"]} / {opt["basis"]}    电荷 {opt["charge"]}，多重度 {opt["multiplicity"]}。
   第 {opt["step_count"]} 步。Opt 标准取向第 {opt["orientation_line"]} 行，SCF 第 {opt["scf_line"]} 行。
   Freq 标准取向第 {freq["orientation_line"]} 行，SCF 第 {freq["scf_line"]} 行。
   Opt {opt["energy_printed"]} Eh，Freq {freq["energy_printed"]} Eh。
   Freq 减 Opt 为 {view["energy_delta_eh"]:.10g} Eh。绝对差不超过 {view["energy_tolerance_eh"]} Eh，
   两份各至少 6 位小数。这个保守门槛只作数值核查，不是物理误差估计或能量排序。

2. 按编号核对 atoms.csv。长度用 Å，原子编号与行号从 1 开始，所有偏移均为 Freq 减 Opt。
   原始 RMSD {g["raw_rmsd_a"]:.9g}，等权刚体叠合后 RMSD {g["rmsd_a"]:.9g}。
   最大残差 {g["max_residual_a"]:.9g}（原子 {g["max_atom"]}），最大原子对距离差 {g["max_pair_delta_a"]:.9g}
   （原子 {g["max_pair"][0]} 和 {g["max_pair"][1]}）。不交换原子、缩放或反射。
   行向量按 Freq @ rotation + translation_a 对齐到 Opt。RMSD 是逐原子三维残差平方的平均值开根。
   每个分量按六位小数舍入，单点误差界 √3 × 0.5×10⁻⁶。两份打印结构的 RMSD 上限
   √3 × 10⁻⁶，原子对距离差上限为其两倍。另保守要求最大残差不超过后者。
   三项各留 10⁻¹⁰ Å 浮点余量。对称、近共线或近共面的结构仍需人工确认原子对应和构型。

3. VMD 中按 XYZ 分别打开 original.xyz 和 aligned.xyz，每个文件各两帧。
   帧 0 都是 Opt 末步。帧 1 分别是 Freq 原取向和对齐的 Freq 取向。
   两帧不是时间演化，也不是振动动画。对齐多写的小数只为复核运算。XYZ 没有键表。

4. pair.svg 和 modes.csv 共 {v["mode_count"]} 个振型。负波数 {v["negative_count"]} 个，
   |ν| < 100 cm⁻¹ 共 {v["low_count"]} 个，两组可重叠。IR 用打印的 km/mol。
   结合编号、波数行和位移行，回到“读取 Gaussian 振动”用同一份 Freq 输出逐个检查。
   请另核对原始设置、几何收敛、低频与虚频。不能用本包证明物种、极小值或反应机理。

{chr(10).join(view["warnings"])}

方法说明与对齐依据
{chr(10).join(_SOURCES.values())}
软件署名与许可见 software/、LICENSE 和 NOTICE。
""".encode()


def download(view):
    if not view["can_download"] or view["status"] != "matched":
        raise ValueError("仅可导出已通过联合核对的结果。")
    opt, freq, g = view["opt"], view["freq"], view["geometry"]

    def frame(xyz, label):
        return _frame(xyz, label, view["synthetic"])

    first = frame(opt["xyz"], f"G09 Opt step {opt['step_count']}")
    doc = dict(
        view,
        units={"xyz": "angstrom", "energy": "Eh", "frequency": "cm^-1", "ir": "km/mol"},
        alignment="Equal weights, same indices. Aligned row = Freq @ rotation + translation_a. Delta = Freq - Opt.",
        sources=_SOURCES,
    )
    files = {
        "pair.json": encode(doc),
        "atoms.csv": _atoms(view),
        "modes.csv": _modes(view["vibrations"]),
        "original.xyz": (first + frame(freq["xyz"], "G09 Freq original")).encode("ascii"),
        "aligned.xyz": (first + frame(g["aligned_xyz"], "G09 Freq aligned to Opt")).encode("ascii"),
        "pair.svg": _figure(view),
        "README.txt": _notes(view),
    }
    payload = review_zip(
        files,
        "gaussian09-pair",
        commit=build_commit(),
        opt_sha256=opt["source_sha256"],
        freq_sha256=freq["source_sha256"],
        synthetic=view["synthetic"],
        example=view["example"],
    )
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-pair.zip"'},
    )
