"""Static, self-contained bilingual data figure and accessible Chinese reading page."""

from __future__ import annotations

from html import escape


def _summary(data):
    if data["change_eh"] is None:
        value = data["records"][0]["delta_kj_mol"]
        meaning = (
            "两态差值为零" if not value else ("五重态电子能较低" if value < 0 else "单重态电子能较低")
        )
        return "垂直差 Δ", value, meaning
    if any(r["delta_eh"] == 0 for r in data["records"]):
        meaning = "有 Δ 为零，不作变号判断"
    else:
        meaning = "两种方法的 Δ 异号" if data["sign_changed"] else "两种方法的 Δ 同号"
    return "Δ(PBE0) − Δ(PBE)", data["change_kj_mol"], meaning


def _short(value):
    return f"{value:+.7g}" if value else "0"


def plot(data):
    """A common symmetric scale, including an explicit all-zero case."""
    rows = data["records"]
    width = max(abs(r["delta_kj_mol"]) for r in rows)
    name, value, meaning = _summary(data)
    heading = f"{name} = {_short(value)} kJ/mol"
    height = 364 + (len(rows) - 1) * 68
    end = height - 106
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 {height}" width="920" height="{height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">六水合铁(II) · {heading}</title>',
        f'<desc id="desc">{meaning}。左负右正。'
        + "，".join(f"{r['method'].upper()} 垂直差 {r['delta_kj_mol']} kJ/mol" for r in rows)
        + "。只比较同一气相几何下的电子能。</desc>",
        '<rect width="100%" height="100%" rx="18" fill="#f3f8f7"/>',
        '<g font-family="system-ui,sans-serif" fill="#173536">',
        '<text x="36" y="41" font-size="19">六水合铁(II)   /   垂直自旋差 · 固定几何</text>',
        '<text x="884" y="41" font-size="16" text-anchor="end">气相   ·   def2-SVP   ·   DF</text>',
        f'<text x="36" y="91" font-size="28" font-weight="bold">{heading}</text>',
        f'<text x="884" y="90" font-size="19" text-anchor="end">{meaning}</text>',
        '<path d="M36 118H884" stroke="#b2ceca"/>',
        (
            '<g font-size="16"><text x="142" y="151">−  五重态较低</text>'
            '<text x="410" y="151" text-anchor="middle">0</text>'
            '<text x="678" y="151" text-anchor="end">单重态较低  +</text>'
            '<text x="884" y="151" text-anchor="end">Δ / (kJ/mol)</text></g>'
        ),
    ]
    for i, r in enumerate(rows):
        x = 410 + (268 * (r["delta_kj_mol"] / width) if width else 0)
        y = 201 + 68 * i
        color = "#126663" if r["method"] == "pbe" else "#71428b"
        svg.extend(
            [
                f'<text x="36" y="{y + 7}" font-size="21" font-weight="bold" fill="{color}">{r["method"].upper()}</text>',
                f'<path d="M142 {y}H678" stroke="#d6e6e4" stroke-width="26"/>',
                f'<path d="M410 {y}H{x:.8f}" stroke="{color}" stroke-width="22"/>',
                f'<circle cx="{x:.8f}" cy="{y}" r="5" fill="{color}"/>',
                f'<text x="884" y="{y + 7}" text-anchor="end" font-size="20" font-weight="bold">{_short(r["delta_kj_mol"])}</text>',
            ]
        )
    svg += [
        f'<path d="M410 166V{end - 22}" stroke="#173536" stroke-width="1.5"/>',
        f'<text x="36" y="{end + 8}" font-size="17">Δ = E(M=5, UKS) − E(M=1, RKS)　·　同图按最大 |Δ| 共用刻度，原值见 gaps.csv</text>',
        f'<text x="36" y="{end + 40}" font-size="16">仅用于有限基组下的垂直电子能比较。不能判定基态、自由能或实际自旋。</text>',
        f'<text x="36" y="{end + 78}" font-size="14">MolWeave 机理谱 {data["version"]}  ·  MolWeave contributors  ·  非商业使用与来源署名许可 1.0</text>',
        f'<text x="884" y="{end + 78}" font-size="14" text-anchor="end">XYZ SHA-256　{data["model"]["structure_file_sha256"][:16]}…</text>',
        "</g></svg>",
    ]
    return "".join(svg)


_STYLE = """
*{box-sizing:border-box}body{margin:0 auto;max-width:980px;padding:clamp(14px,4vw,32px);font:16px/1.65 system-ui,sans-serif;color:#183536;background:#fff}
h1{font-size:clamp(22px,3.5vw,32px);margin:.1em 0;text-wrap:balance}h2{font-size:21px;margin:1.6em 0 .3em}
header,small{color:#30605d}svg{display:block;width:100%;height:auto}div{overflow:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;border-bottom:1px solid #b2ceca;text-align:right;white-space:nowrap}
th{background:#edf6f4}th:first-child,td:first-child{text-align:left}
section{border-inline-start:4px solid #126663;padding-inline:14px}p{margin:.6em 0}li{margin:.4em 0}
code,small{overflow-wrap:anywhere}footer{margin-top:2em;border-top:1px solid #b2ceca;padding-top:1em}
@media screen and (max-width:700px){
table,tbody,tr,td{display:block}thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
tr{margin:.8em 0}td{padding:5px 8px;white-space:normal;overflow-wrap:anywhere}td:first-child{background:#edf6f4;font-weight:bold;text-align:right}
td::before{content:attr(data-label);color:#30605d;float:left;margin-right:.6em}td::after{content:"";display:block;clear:both}}
@media print{body{font-size:10pt;padding:0}div{overflow:visible}th,td{padding:4px}section,svg,table{break-inside:avoid}}
"""


def _table(title, columns, rows):
    header = "".join(f'<th scope="col">{escape(label)}</th>' for label in columns)
    cells = "".join(
        "<tr>"
        + "".join(
            f'<td data-label="{escape(k)}">{escape(str(x))}</td>'
            for k, x in zip(columns, values, strict=True)
        )
        + "</tr>"
        for values in rows
    )
    return (
        f'<div role="region" tabindex="0" aria-label="{title}"><table><thead><tr>{header}</tr></thead>'
        f"<tbody>{cells}</tbody></table></div>"
    )


def page(data, svg):
    name, value, meaning = _summary(data)
    records = data["records"]
    gaps = [(r["method"].upper(), r["delta_eh"], r["delta_kj_mol"]) for r in records]
    if data["change_eh"] is not None:
        gaps.append((name, data["change_eh"], value))
    title = "六水合铁(II) · 垂直自旋差复核"
    lines = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">""",
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{title}</title><style>{_STYLE}</style></head><body>",
        f"<header>MolWeave 机理谱 {data['version']}　/　离线复核</header><main><h1>{title}</h1>",
        f"<p><strong>{name} = {_short(value)} kJ/mol</strong>。{meaning}。图中仅显示近似值，表中保留原读数。</p>",
        svg,
        "<h2>从总电子能重算</h2><p>同一构型，Δ = E(M=5) − E(M=1)。负值表示此计算的五重态电子能较低。</p>",
        _table(
            "两态总电子能",
            ["方法", "单重态 RKS / Eh", "五重态 UKS / Eh"],
            [(r["method"].upper(), *(s["energy_eh"] for s in r["states"])) for r in records],
        ),
        _table("垂直差和方法变化", ["垂直差 Δ 或其变化", "Eh", "kJ/mol"], gaps),
        f"<p>按未舍入的 Eh 差乘 {data['kj_mol_per_eh']}。"
        + (
            "变化为正表示 PBE0 的 Δ 比 PBE 大，不能据此选择更可靠的方法。"
            if len(records) == 2
            else "只核对了一种方法，未计算方法间变化。"
        )
        + "</p>",
        "<h2>共同条件与自旋核对</h2>",
        (
            "<p>[Fe(H₂O)₆]²⁺，84 电子，六个中性闭壳层水。气相固定单点，def2-SVP 与 def2-universal-jkfit 密度拟合，"
            "积分网格 level 2，atom 初猜，SCF 能量阈值 10⁻⁸ Eh，上限 90 轮。Nα / Nβ 取自最终占据。⟨S²⟩ 单位为 ℏ²。</p>"
        ),
    ]
    common = [w for w in records[0]["warnings"] if all(w in r["warnings"] for r in records)]
    for r in records:
        versions = r["versions"]
        kind = "杂化泛函，25% 精确交换" if r["method"] == "pbe0" else "广义梯度近似，无精确交换"
        specific = [w for w in r["warnings"] if w not in common]
        count = r["observations"]["occupation_warnings"]
        lines.extend(
            [
                f"<section><h3>{r['method'].upper()} · {kind}</h3>",
                _table(
                    "自旋与收敛",
                    ["M", "Nα / Nβ", "⟨S²⟩", "目标", "实际网格点", "SCF 轮数", "收敛"],
                    [
                        (
                            s["multiplicity"],
                            f"{o['alpha']} / {o['beta']}",
                            s["s2"],
                            s["target_s2"],
                            s["grid_points"],
                            s["cycles"],
                            "是",
                        )
                        for s, o in zip(r["states"], r["occupations"], strict=True)
                    ],
                ),
                f"<p>两态迭代中记录了 {count} 条占据警告。请结合 scf.csv 和 review.json 核对。</p>",
                f"<small>试算版本 {r['producer_version']} · PySCF {versions['pyscf']} · Libxc {versions['libxc']} · NumPy {versions['numpy']} · SciPy {versions['scipy']}</small>",
                f"<p>record.json SHA-256　<code>{r['record_sha256']}</code></p>",
                "".join(f"<p>{escape(w)}</p>" for w in specific) + "</section>",
            ]
        )
    lines.extend(
        [
            "<h2>模型与读数的限制</h2>",
            "<ul>" + "".join(f"<li>{escape(w)}</li>" for w in common) + "</ul>",
            "<h2>转交前请核对</h2>",
            f"<p>本包 structure.xyz SHA-256　<code>{data['model']['structure_file_sha256']}</code></p>",
            "<ul>" + "".join(f"<li>{escape(w)}</li>" for w in data["warnings"]) + "</ul>",
            "<p>本表仅摘录已复核的读数。文件完整性、回查路径和软件引用见 README.txt，校验和不能证明真实执行。</p>",
            "</main><footer>MolWeave contributors · 2026 · 非商业使用与来源署名许可 1.0 · github.com/JuuWaii/molweave</footer></body></html>",
        ]
    )
    return "".join(lines)
