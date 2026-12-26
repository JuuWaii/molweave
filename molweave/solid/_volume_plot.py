"""Self-contained sampled-energy plot. Never read or embed a supplied graphic."""

from xml.etree.ElementTree import Element, SubElement, tostring

from molweave.attribution import CREDIT, SOURCE, TERMS

_INK = "#142f44"
_DIM = "#425e70"
_TEAL = "#006e69"
_RUST = "#ac3e15"


def volume_svg(data):
    """Only fixed labels, numbers and internal reason strings enter this template."""
    rows = data["points"]
    root = Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        width="1240",
        height="770",
        viewBox="0 0 1240 770",
        role="img",
    )
    SubElement(root, "title").text = "固定分数坐标的七点体积与相对能量"
    SubElement(root, "desc").text = "实心圆为单点，菱形为最低采样点。连线仅引导视线。右侧单列区间估计。"
    g = SubElement(
        root, "g", {"font-family": "system-ui, 'Microsoft YaHei', 'PingFang SC', sans-serif"}
    )

    def label(x, y, value, size=17, color=_INK, *, weight=400, anchor="start"):
        SubElement(
            g,
            "text",
            {
                "x": str(x),
                "y": str(y),
                "font-size": str(size),
                "fill": color,
                "font-weight": str(weight),
                "text-anchor": anchor,
            },
        ).text = value

    def panel(x, y, w, h, color, radius=0):
        SubElement(
            g, "rect", x=str(x), y=str(y), width=str(w), height=str(h), rx=str(radius), fill=color
        )

    def line(x1, y1, x2, y2, color):
        SubElement(g, "line", x1=str(x1), y1=str(y1), x2=str(x2), y2=str(y2), stroke=color)

    panel(0, 0, 1240, 770, "#ffffff")
    panel(0, 0, 1240, 7, _TEAL)
    label(42, 61, "均匀压缩与拉伸 · 七点体积扫描", 31, weight=700)
    method = "PBE-D3" if data["plan_id"] == "cp2k-pbe-d3" else "PBE"
    mesh = "×".join(map(str, data["k_mesh"]))
    label(
        42,
        97,
        f"数据来自 CP2K {rows[0]['version']} 日志   /   ENERGY_FORCE   /   {method}   /   "
        f"{data['atom_count']} 原子   /   固定 {mesh} k 网格   /   500 与 60 Ry",
        17,
        _DIM,
    )
    label(42, 151, "相对能量  ΔE  (meV/原子)", 20, weight=600)
    label(796, 151, "菱形为最低采样点，连线仅作引导", 16, _RUST, anchor="end")
    top, bottom = 195, 485
    left, right = 125, 773
    peak = max(r["relative_mev_per_atom"] for r in rows)
    for j in range(5 if peak else 1):
        y = bottom - j * (bottom - top) / 4
        line(left - 12, y, right + 12, y, "#d9e4e9" if j else "#849ba7")
        label(left - 24, y + 6, f"{peak * (j / 4):.4g}", 16, _DIM, anchor="end")
    coords = []
    for j, r in enumerate(rows):
        x = left + j * (right - left) // 6
        dy = r["relative_mev_per_atom"] / peak if peak else 0
        y = round(bottom - dy * (bottom - top), 3)
        coords.append((x, y))
    SubElement(
        g,
        "polyline",
        {
            "points": " ".join(f"{x},{y}" for x, y in coords),
            "fill": "none",
            "stroke": _TEAL,
            "stroke-width": "3",
            "stroke-linejoin": "round",
        },
    )
    minima = []
    for (x, y), r in zip(coords, rows, strict=True):
        low = r["id"] in data["minimum_ids"]
        if low:
            minima.append(f"{r['volume_percent']}%")
            SubElement(g, "path", d=f"M{x},{y - 10}l10,10 -10,10 -10,-10Z", fill=_RUST)
        else:
            SubElement(g, "circle", cx=str(x), cy=str(y), r="6", fill=_TEAL)
        label(x, 525, f"{r['volume_a3']:.5g}", 17, anchor="middle")
        label(x, 553, f"{r['volume_percent']}%", 16, _RUST if low else _DIM, anchor="middle")
    label(449, 590, "晶胞体积  (Å³/胞)    ·    相对于原晶胞的体积百分比", 17, _DIM, anchor="middle")
    label(449, 633, "最低采样点   " + "  /  ".join(minima), 18, _RUST, weight=600, anchor="middle")

    panel(831, 128, 368, 515, "#f0f6f8", 16)
    label(857, 171, "区间内估计", 22, weight=700)
    label(857, 200, "三阶 Birch–Murnaghan", 17, _DIM)
    for key, title, y in (
        ("fit", "七点  ·  94% 至 106%", 249),
        ("central_fit", "中央五点  ·  96% 至 104%", 442),
    ):
        info = data[key]
        line(857, y - 27, 1173, y - 27, "#c5d7df")
        label(857, y, title, 18, _TEAL, weight=600)
        if info["valid"]:
            label(857, y + 40, f"V₀    {info['volume0_a3']:.5g}  Å³/胞", 20, weight=600)
            label(857, y + 76, f"B₀    {info['bulk_modulus_gpa']:.4g}  GPa", 20, weight=600)
            label(857, y + 116, f"RMS   {info['rms_mev_per_atom']:.3g}  meV/原子", 16, _DIM)
        else:
            label(857, y + 39, "未给出估计", 19, _RUST, weight=600)
            reason = info["reason"]
            if len(reason) <= 18:
                lines = [reason]
            else:
                cut = reason.find("，") + 1 or (len(reason) + 1) // 2
                lines = [reason[:cut], reason[cut:]]
            for j, text in enumerate(lines):
                label(857, y + 75 + j * 25, text, 16, _DIM)
    line(42, 665, 1199, 665, "#c5d7df")
    label(
        42,
        694,
        "固定晶胞形状与分数坐标，未松弛。基组、两类网格和温度均可能影响结果。曲率估计不能代替实验模量或稳定性判据。",
        16,
    )
    label(42, 724, f"MolWeave 机理谱   ·   {CREDIT}   ·   {SOURCE}", 14, _DIM)
    label(42, 747, TERMS, 14, _DIM)
    return tostring(root, encoding="utf-8", xml_declaration=True)
