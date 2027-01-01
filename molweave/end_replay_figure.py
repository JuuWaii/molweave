"""A self-contained comparison of signed wavenumbers, not a simulated spectrum."""

import math

_INK = "#122f46"
_DIM = "#425871"
_FINE = "#006d70"
_COARSE = "#ad471e"
_PITCH = 32


def _scale(values):
    # Include zero and the full soft region even if all modes have the same sign.
    lo, hi = min(-100, *values), max(100, *values)
    scale = 10 ** math.floor(math.log10((hi - lo) / 5))
    step = next(k * scale for k in (1, 2, 5, 10) if (hi - lo) <= 5 * k * scale)
    first, last = math.floor(lo / step), math.ceil(hi / step)
    return [step * i for i in range(first, last + 1)]


def _text(x, y, value, size=16, *, color=_INK, anchor="start", bold=False):
    return (
        f'<text x="{x:g}" y="{y:g}" font-size="{size}" font-weight="{700 if bold else 400}" '
        f'text-anchor="{anchor}" fill="{color}">{value}</text>'
    )


def _mark(x, y, fine):
    fill = _FINE if fine else "white"
    stroke = _FINE if fine else _COARSE
    return f'<circle cx="{x:.4f}" cy="{y}" r="4" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'


def _panel(side, ticks, offset, bottom):
    def x(v):
        return 86 + 380 * (v - ticks[0]) / (ticks[-1] - ticks[0])

    origin = "负侧" if side["sign"] < 0 else "正侧"
    reference = "与 " + side["reference"] + " 相似" if side["reference"] else "A / B 对应未定"
    count = len(side["modes"])
    yield f'<g transform="translate({offset} 0)">'
    yield _text(0, 147, f"{origin}    ·    {reference}    /    {count} 个振动模式", 21, bold=True)
    yield _text(
        0,
        175,
        f"接受步 {side['step']}   最大原子残余力 {side['max_force_eh_bohr']:.5g} Eh/bohr",
        color=_DIM,
    )
    yield _text(0, 213, "模号", 15)
    yield _text(278, 203, "带符号波数  /  cm⁻¹", anchor="middle")
    yield _text(563, 213, "0.005 Å", color=_FINE, anchor="end", bold=True)
    yield _text(663, 213, "0.010 Å", color=_COARSE, anchor="end", bold=True)
    yield _text(718, 213, "判断", anchor="middle")
    yield f'<rect x="{x(-100):.4f}" y="240" width="{x(100) - x(-100):.4f}" height="{bottom - 240}" fill="#ffefd2"/>'
    for tick in ticks:
        color = "#7c8d99" if tick == 0 else "#d4dfe4"
        yield f'<line x1="{x(tick):.4f}" x2="{x(tick):.4f}" y1="240" y2="{bottom}" stroke="{color}"/>'
        yield _text(
            x(tick),
            231,
            f"{tick:.4g}" if abs(tick) >= 100000 else str(tick),
            14,
            anchor="middle",
            color=_DIM,
        )
    for i, mode in enumerate(side["modes"]):
        y = 240 + i * _PITCH
        yield f'<line x1="0" x2="747" y1="{y}" y2="{y}" stroke="#dce5ec"/>'
        first, last = mode["group"]
        group = f"{first}–{last}" if first != last else ""
        yield _text(0, y + 22, mode["index"], bold=True)
        if group:
            yield _text(68, y + 21, group, 12, color=_DIM, anchor="end")
        for fine, key, col, dy, color in (
            (True, "frequency_cm1", 563, 10, _FINE),
            (False, "coarse_cm1", 663, 22, _COARSE),
        ):
            value = mode[key]
            yield _mark(x(value), y + dy, fine)
            yield _text(col, y + 22, f"{value:.3f}", color=color, anchor="end")
        status = {"positive": "正", "negative": "负", "uncertain": "待核"}[mode["status"]]
        yield _text(718, y + 22, status, anchor="middle", bold=status != "正")
    yield "</g>"


def render(data):
    sides = data["result"]["sides"]
    ticks = _scale(
        [m[k] for side in sides for m in side["modes"] for k in ("frequency_cm1", "coarse_cm1")]
    )
    bottom = 240 + _PITCH * max(len(s["modes"]) for s in sides)
    height = bottom + 187
    title = "两侧松弛末态  ·  双步长振动波数"
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 {height}" width="1600" height="{height}" lang="zh-CN">',
        f"<title>{title}</title><desc>两侧共享横轴。每行列出同侧一个排序序号的两档波数和曲率筛查。</desc>",
        f'<rect width="1600" height="{height}" fill="white"/>',
        '<g font-family="system-ui, sans-serif">',
        _text(40, 51, title, 32, bold=True),
        _text(
            40,
            85,
            "气相 GFN2-xTB   /   tblite 0.8.0   /   自然质量加权，已投影去除平移与转动",
            18,
            color=_DIM,
        ),
        _mark(955, 58, True),
        _text(970, 64, "0.005 Å  细步长", 18, color=_FINE),
        _mark(1170, 58, False),
        _text(1185, 64, "0.010 Å  粗步长", 18, color=_COARSE),
        '<rect x="1373" y="46" width="24" height="21" fill="#ffefd2"/>',
        _text(1407, 64, "软模区 ±100", 18),
        '<line x1="40" x2="1560" y1="106" y2="106" stroke="#50667b"/>',
        '<line x1="800" x2="800" y1="124" y2="' + str(bottom) + '" stroke="#bfced6"/>',
    ]
    for side, offset in zip(sides, (40, 815), strict=True):
        parts.extend(_panel(side, ticks, offset, bottom))
    parts.extend(
        [
            f'<line x1="40" x2="1560" y1="{bottom}" y2="{bottom}" stroke="#50667b"/>',
            _text(
                40,
                bottom + 35,
                "模号按各侧波数升序排列，负值表示虚频。相同序号不表示两侧振型对应。模号旁的区间表示按子空间核对的组。",
                18,
            ),
            _text(
                40,
                bottom + 68,
                "正、负为通过双步长筛查的曲率符号。软模或步长不一致须复核。判断用未舍入值，图中圆点位置只表示波数，不表示强度。",
                18,
            ),
            _text(
                40,
                bottom + 101,
                "两侧指峰顶负模的位移方向。仅复核包内数据，未重算电子结构。局部曲率不能确认全局稳定性、IRC 或反应机理。",
                18,
            ),
            _text(
                40,
                bottom + 148,
                f"MolWeave 机理谱 {data['version']}   /   原包 {data['package_version']}   /   SHA-256   {data['sha256']}",
                16,
                color=_DIM,
            ),
            "</g></svg>",
        ]
    )
    return "\n".join(parts)
