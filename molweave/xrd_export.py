"""Lossless numerical tables plus a small, script-free view of the same pattern."""

import math

from . import __version__, powder
from .compute import _it92
from .compute._it92_worker import encode
from .periodic_export import _csv
from .review_archive import build_commit, review_zip


def archive(pattern):
    data = pattern.data
    peaks, rows = data["peaks"], data["reflections"]
    files = pattern.files()
    if pattern.factors is not None:
        files["it92-request.json"] = encode(_it92.request(data, data["run_id"]))
    files.update(
        {
            "cell.xyz": pattern.xyz,
            "peaks.csv": _csv(
                "peak_index two_theta_deg d_A multiplicity cancelled_count status sum_F2_e2 relative_100",
                (
                    [
                        p[k]
                        for k in (
                            "index",
                            "two_theta",
                            "d",
                            "multiplicity",
                            "cancelled_count",
                            "status",
                            "sum_f2",
                            "relative",
                        )
                    ]
                    for p in peaks
                ),
            ),
            "reflections.csv": _csv(
                "peak_index h k l two_theta_deg d_A s2_Aneg2 cancelled F_real_e F_imag_e F2_e2",
                (
                    [
                        r["peak_index"],
                        *r["hkl"],
                        r["two_theta"],
                        r["d"],
                        r["s2"],
                        int(r["cancelled"]),
                        *(r["f"] or (None, None)),
                        r["f2"],
                    ]
                    for r in rows
                ),
            ),
            "phases.csv": _csv(
                "peak_index h k l element atoms phase_real phase_imag f0_e",
                (
                    [
                        r["peak_index"],
                        *r["hkl"],
                        e,
                        data["element_counts"][i],
                        *r["phase"][i],
                        r["f0"][i] if r["f0"] else None,
                    ]
                    for r in rows
                    for i, e in enumerate(data["elements"])
                ),
            ),
            "powder.svg": figure(data),
            "README.txt": _guide(data).encode("utf-8"),
        }
    )
    return review_zip(
        files,
        "xrd",
        commit=build_commit(),
        schema=data["schema"],
        mode=data["mode"],
        producer_version=data["producer_version"],
        run_id=data["run_id"],
        input_sha256=data["input_sha256"],
        source_sha256=data["source_sha256"],
        structure_sha256=data["structure_sha256"],
        gemmi_version=data["gemmi_version"],
        angle_group_tolerance_deg=powder.GROUP_WIDTH,
        phase_threshold=powder.CANCELLATION,
        weak_below=powder.WEAK,
        limitations=powder.LIMITATIONS,
    )


def _guide(data):
    if data["mode"] == "it92":
        mode = """中性独立原子 IT92 结构因子 · Gemmi 0.7.5
it92-request.json 的各行 s² 由小到大去重，列按 elements 首次出现顺序。
factors.json 是独立解释器的原输出。核对 job_sha256 后可直接读取 f0 行列重算。
如需独立复查，逐元素逐 s² 调用 gemmi.Element(symbol).it92.calculate_sf(s2)。
不对系数归一化。单精度 f0 不能解释末位差异。未附第三方系数表。
F(hkl) = Σ f0(Z,s²) × 相应元素的复相位和，单位 e。
F2_e2 为实部平方加虚部平方。组权重 sum_F2_e2 = Σ|F|²，单位 e²，包含各正负指标。
以窗口内最大非相消组的权重为 100。全相消组相对列记 0，原始列保留数值残差。
若没有正参照，全部相对值留空。非相消组相对值低于 0.01 或无正参照时为 weak。
窗口变化可能改变相对值和弱项提示。强弱仅限该模型，不能当作实验峰强。"""
    else:
        mode = """仅几何及分元素相位。未求原子形状因子。
图中短线等高，峰高、结构因子和权重留空。相位未按元素相消也不保证实验可见。"""
    return f"""机理谱 · 粉末衍射核对
{mode}
单色波长 {data["wavelength"]} Å，2θ {data["two_theta_min"]}° 至 {data["two_theta_max"]}°。
{data["atom_count"]} 原子，{data["reflection_count"]} 条反射（含 {data["cancelled_count"]} 条按元素相消），合为 {data["peak_count"]} 组。
记录 {data["run_id"] or "未保存的几何预览"}，计算版本 {data["producer_version"]}，导出版本 {__version__}。

从输入复算
input.json 的 cell 为行晶格 A，sites 为元素和原始顺序的笛卡尔坐标，单位 Å。
cell.xyz 是相同的规范结构。source_sha256 指原输入，structure_sha256 指 cell.xyz。
u = r A⁻¹，g = (h k l) A⁻ᵀ，不含 2π。1/d² = g·g，s² = 1/(4d²)。
取所有非零整数三元组，各分量绝对值不大于相应行矢量长度乘 2 sin(θmax)/λ。
由 2d sinθ = λ 求 2θ，按度四舍到小数点后 12 位再检查闭区间。
按各元素分别求和 exp[+2πi(hu+kv+lw)]，其中 u、v、w 为分数坐标分量。
peaks.csv 的角和 d 取组内首项。reflections.csv 给各 hkl，phases.csv 逐元素。
cancelled=1 指全部元素分别相消，candidate 只表明几何候选。未计算列为空。
pattern.json 与上述表对应，峰组编号从 1 起。powder.svg 只作定位，近邻角可能在图上重叠。
SHA256SUMS 可校验文件传输。此包包含晶胞及全部原子坐标，分享前请核对权限。

{chr(10).join(data["warnings"] + powder.LIMITATIONS)}
方法资料
https://dictionary.iucr.org/Bragg%27s_law
https://dictionary.iucr.org/Structure_factor
https://gemmi.readthedocs.io/en/stable/scattering.html
https://pypi.org/project/gemmi/0.7.5/
"""


def _ticks(low, high):
    span = high - low
    if span < 1e-7:
        # A legal interval can be as narrow as one binary64 step.
        yield 100, str(low), "start"
        yield 1120, str(high), "end"
        return
    exp = math.floor(math.log10(span / 8))
    step = next(n * 10**exp for n in (1, 2, 5, 10, 20) if n * 10**exp >= span / 8)
    for i in range(math.ceil(low / step), math.floor(high / step) + 1):
        v = i * step
        yield 100 + 1020 * (v - low) / span, f"{v:.12g}", "middle"


def figure(data):
    weighted = data["mode"] == "it92"
    low, high = data["two_theta_min"], data["two_theta_max"]
    peaks = data["peaks"]
    kind = "IT92 · 相对结构因子权重" if weighted else "几何候选 · 等高标记"
    has_scale = weighted and any(p["relative"] is not None for p in peaks)
    series = "只标 2θ 位置，不表示峰强"
    if weighted:
        series = "Σ|F|² · 窗口最大非相消组 = 100" if has_scale else "窗口内无可归一的正参照"
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="600" viewBox="0 0 1200 600">',
        f"<title>机理谱 · 粉末衍射 · {kind}</title>",
        '<rect width="1200" height="600" fill="#fff"/>',
        '<g font-family="sans-serif" fill="#19384b" font-size="16">',
        f'<text x="40" y="48" font-weight="700" font-size="26">粉末衍射　{kind}</text>',
        f'<text x="40" y="86">单色 λ = {data["wavelength"]} Å　·　{data["atom_count"]} 原子　·　{data["reflection_count"]} 条反射 / {len(peaks)} 组</text>',
        f'<text x="1150" y="86" text-anchor="end">{series}</text>',
        '<rect x="100" y="126" width="1020" height="260" fill="#f5f8fa"/>',
    ]
    if has_scale:
        for n in range(0, 101, 25):
            y = 386 - 2.6 * n
            svg.append(
                f'<path d="M100 {y}h1020" stroke="#ccdae2"/><text x="82" y="{y + 5}" text-anchor="end">{n}</text>'
            )
    for x, label, anchor in _ticks(low, high):
        svg.append(
            f'<path d="M{x:.4f} 126V454" stroke="#dbe3eb"/><text x="{x:.4f}" y="478" text-anchor="{anchor}" font-size="14">{label}</text>'
        )
    svg.extend(
        [
            '<path d="M100 386h1020" stroke="#728999"/>',
            '<text x="82" y="410" text-anchor="end" fill="#076960">未消</text>',
            '<text x="82" y="445" text-anchor="end" fill="#955020">相消</text>',
        ]
    )
    labels = []
    for p in peaks:
        x = 100 + 1020 * (p["two_theta"] - low) / (high - low)
        if p["cancelled_count"]:
            svg.append(f'<path d="M{x:.5f} 432v15" stroke="#ac5a1c" stroke-width="2"/>')
        if p["status"] != "cancelled":
            svg.append(f'<path d="M{x:.5f} 397v15" stroke="#007b70" stroke-width="2"/>')
            y = 386 - (2.6 * (p["relative"] or 0) if weighted else 210)
            if y < 386:
                svg.append(f'<path d="M{x:.5f} 386V{y:.5f}" stroke="#086583" stroke-width="2"/>')
                if y < 340:
                    labels.append((y, x, p["index"]))
    # Label taller lines first, so a dense group never hides another line
    # behind a group number. The CSV contains every group.
    used = []
    for y, x, index in sorted(labels):
        if all(abs(x - other) > 74 for other in used):
            svg.append(f'<text x="{x:.5f}" y="{y - 8:.3f}" text-anchor="middle">#{index}</text>')
            used.append(x)
    if not peaks or all(p["status"] == "cancelled" for p in peaks):
        note = "窗口内无非零反射" if not peaks else "窗口内各组均按元素相消"
        svg.append(f'<text x="610" y="246" text-anchor="middle">{note}</text>')
    svg.extend(
        [
            '<text x="610" y="511" text-anchor="middle" font-size="18">2θ (°)</text>',
            '<text x="40" y="546"># 为部分组号，见 peaks.csv。下方两行分别标出组内有未消或相消指标的位置，细读请查逐项表。</text>',
            f'<text x="40" y="578">MolWeave {__version__}　·　输入 {data["input_sha256"][:12]}　·　未计 LP、热运动和仪器展宽。不能据此唯一鉴相。</text>',
            "</g></svg>",
        ]
    )
    return "\n".join(svg).encode()
