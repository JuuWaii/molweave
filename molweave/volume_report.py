"""Deterministic UTF-8 notes and an offline view of a rechecked CP2K scan."""

from html import escape

from .attribution import ATTRIBUTION

_LIMITS = (
    "固定形状和分数坐标，未弛豫内部原子。网格、基组、赝势和 k 点误差都会影响曲率。",
    "未计入温度、振动与熵。仅在本批采样范围内读数，不据此判定实验体积模量、弹性张量、相变、热力学稳定性或机理。",
    "不能与其他材料、方案、晶胞或批次的绝对能量混减。分享前检查输入结构和原始日志中的路径、环境和主机信息。",
)
_RULES = (
    "体积比 r = V/Vref。晶格向量和笛卡尔坐标同时乘 r 的立方根。100% 为原单点输入，未做晶格或原子优化。",
    "标称 Monkhorst–Pack 网格取参考晶胞 0.32 Å⁻¹ 目标间距向上取整。固定三个整数，倒空间实际间距随体积变化。程序实际处理的点数可能较少。",
    "ΔE = (E − 七点最低总能) × 27211.386245981 / 原子数，单位 meV/原子。最大力为同一点各原子力向量的最大二范数，单位 eV/Å，编号从 1 开始。",
    "三阶 Birch–Murnaghan 以 x = (Vref/V)^(2/3) − 1 为变量，对 E − Eref 作三次最小二乘。仅在区间内估计正曲率极小点。",
    "B₀ = (4/9)(1+x₀)² E″(x₀) / V₀，乘 27.211386245981 × 160.2176634 从 Eh/Å³ 换至 GPa。RMS 是能量拟合的均方根残差，不能代表实验精度。",
)
_SOURCES = (
    "CP2K 体积模量练习 https://www.cp2k.org/exercises%3A2016_uzh_cmest%3Abulk_modulus_calculation",
    "CP2K 2025.1 KPOINTS https://manual.cp2k.org/cp2k-2025_1-branch/CP2K_INPUT/FORCE_EVAL/DFT/KPOINTS.html",
    "状态方程与可复现性 https://doi.org/10.1038/s42254-023-00655-3",
    "方程形式对照 https://docs.ase-lib.org/_modules/ase/eos.html",
)


def _settings(source):
    mesh = " × ".join(map(str, source["k_mesh"]))
    return (
        f"CP2K · {source['method']} · {source['basis']} · {source['atom_count']} 原子/胞",
        f"参考体积 {source['volume_a3']:.10g} Å³/胞 · k 网格 {mesh} · CUTOFF 500 Ry · REL_CUTOFF 60 Ry",
        "三维中性、非磁性、整数占据体相 · ENERGY_FORCE · EPS_SCF 1.0E-7 · MAX_SCF 120",
    )


def _trace(source, summary):
    lines = [f"本机结构文本 SHA-256  {source['source_sha256']}"]
    if summary:
        lines.append(f"本地批次 {summary['run_id']} · {summary['created_at']}")
    if summary and (origin := summary.get("origin")):
        lines.extend(
            [
                "本机仅核对七份规范输入、外部日志及据此重算的数值，不能认证原主机、执行身份或真实性。派生复核包不可再次导入。",
                f"执行端声明 MolWeave {origin['run_version']} · CP2K {origin['cp2k_version']} · 原包版本 {origin['archive_version']}",
                f"原批次 {origin['run_id']} · {origin['created_at']}",
                f"原包 SHA-256  {origin['archive_sha256']}",
                f"原结构文本 SHA-256  {origin['source_sha256']}",
            ]
        )
    return lines


def _estimates(summary):
    labels = [f"{p['volume_percent']}%" for p in summary["points"] if p["id"] in summary["minimum_ids"]]
    yield "本批采样最低点为 " + "、".join(labels) + "。拟合值单列，仅供核对采样窗口的影响。"
    for window, fit in (
        ("七点 94%–106%", summary["fit"]),
        ("中央五点 96%–104%", summary["central_fit"]),
    ):
        rms = fit["rms_mev_per_atom"]
        result = (
            f"拟合 V₀ ≈ {fit['volume0_a3']:.6g} Å³/胞，B₀ ≈ {fit['bulk_modulus_gpa']:.4g} GPa。"
            if fit["valid"]
            else "不报告 V₀ 或 B₀。"
        )
        if rms is not None:
            result += f"RMS {rms:.4g} meV/原子。"
        yield f"{window} · {result}{fit['reason']}"
    wide, narrow = summary["fit"], summary["central_fit"]
    if wide["valid"] and narrow["valid"]:
        dv = narrow["volume0_a3"] - wide["volume0_a3"]
        db = narrow["bulk_modulus_gpa"] - wide["bulk_modulus_gpa"]
        yield f"收窄窗口后（五点减七点）V₀ 变化 {dv:+.3g} Å³/胞，B₀ 变化 {db:+.3g} GPa。差异大时应另选范围核实。"


def _rows(source, summary):
    for r in summary["points"]:
        atom = r["max_force_atom"]
        yield (
            r["id"],
            f"{r['volume_percent']}%",
            f"{r['volume_a3']:.10g}",
            r.get("energy_eh_printed") or "—",
            f"{r['relative_mev_per_atom']:.7g}" if r["relative_mev_per_atom"] is not None else "—",
            f"{r['max_force_ev_a']:.6g}" if atom else "—",
            f"{source['elements'][atom - 1]} {atom}" if atom else "—",
            str(r.get("scf_steps") or "—"),
            {"success": "通过", "failed": "失败", "cancelled": "取消", "skipped": "未运行"}[
                r["status"]
            ],
        )


_COLS = (
    "目录",
    "体积比",
    "Å³/胞",
    "总能 Eh/胞",
    "ΔE meV/原子",
    "最大力 eV/Å",
    "原子",
    "SCF 步数",
    "状态",
)


def instructions(source, summary, version):
    heading = (
        "外部复核" if summary and "origin" in summary else "本机批次" if summary else "仅输入，未执行"
    )
    lines = [
        "# CP2K 七点体积扫描 · " + heading,
        "",
        *_settings(source),
        "",
        "| 目录 | 体积比 | 边长倍率 | 体积 Å³/胞 | 三方向间距 Å⁻¹ |",
        "| ---- | -----: | -------: | ----------: | ---------------- |",
    ]
    for row in source["points"]:
        steps = " / ".join(f"{x:.7g}" for x in row["spacing_inv_a"])
        lines.append(
            f"| {row['id']} | {row['volume_percent']}% | {row['scale']:.10g} | {row['volume_a3']:.10g} | {steps} |"
        )
    lines += ["", *_RULES[:2], ""]
    if not summary:
        required = "BASIS_MOLOPT、GTH_POTENTIALS" + ("、dftd3.dat" if source["d3"] else "")
        lines += [
            f"各目录的 input.inp 独立使用。需自备同一 CP2K 版本和同一组 {required}，本包不含引擎和数据文件。",
            "工作台经单独授权后串行执行七点，每点上限 300 秒，总计不超过 2100 秒。手工运行的日志不能拼成工作台原包。",
        ]
    else:
        lines += [
            summary["message"],
            "",
            "| " + " | ".join(_COLS) + " |",
            "| " + " | ".join("---" for _ in _COLS) + " |",
            *("| " + " | ".join(row) + " |" for row in _rows(source, summary)),
            "",
            *summary["warnings"],
        ]
        if summary["status"] == "success":
            lines += [
                "",
                *_estimates(summary),
                "",
                *_RULES[2:],
                "",
                "解压后打开 report.html。图为 volume.svg，points.csv 保留原始采样与相对能。",
                "各目录 input.inp、output.out、forces.csv 记录规范输入、日志和同序力分量（Eh/bohr）。",
            ]
        else:
            lines += ["", "未完整成功，仅供诊断。无整批相对能、最低点或拟合。"]
        lines += [
            "summary.json 为核验摘要。volume.json 保留计算点、单位、程序版本和配置摘要。",
            "原始日志可能包含主机或用户名等环境信息，分享前请检查。",
        ]
    lines += [
        "",
        "## 假设与来源",
        "",
        *_LIMITS,
        "",
        *_trace(source, summary),
        "",
        "manifest.json 记录方法、数据来源和文件清单。SHA256SUMS 用于核对副本完整性。",
        "",
        "## 方法资料（不授予论文分区或方法证据）",
        "",
        *_SOURCES,
        "",
        f"{ATTRIBUTION['name']} {version} · {ATTRIBUTION['copyright']}",
        ATTRIBUTION["source"],
        ATTRIBUTION["terms"],
        "保留 LICENSE、NOTICE 和 software/ 的软件署名。",
        "",
    ]
    return "\n".join(lines).encode()


def html(source, summary, version):
    """A local image, CSS-only zoom and a print view. No scripts or remote requests."""

    def paragraphs(values):
        return "".join(f"<p>{escape(v)}</p>" for v in values)

    def row(values, tag):
        return "<tr>" + "".join(f"<{tag}>{escape(v)}</{tag}>" for v in values) + "</tr>"

    badge = "外部日志复核 · 本机未执行" if "origin" in summary else "本机计算 · 完整七点"
    table = "".join(row(values, "td") for values in _rows(source, summary))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' file:; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>七点体积扫描 · MolWeave</title>
<style>
body{{margin:auto;padding:24px;max-width:1024px;color:#163440;font:16px/1.6 system-ui,sans-serif}}
h1,h2{{line-height:1.3;text-wrap:balance}}h1{{font-size:clamp(1.45rem,4vw,2rem)}}h2{{font-size:1.2em;margin-top:1.6em}}p{{margin:.5em 0;overflow-wrap:anywhere}}
header,footer{{border-top:3px solid #087668;padding-top:10px}}strong{{color:#087668}}
img{{display:block;width:100%;height:auto;margin:1em 0}}section{{overflow:auto}}
table{{border-collapse:collapse;font-size:.88rem;white-space:nowrap;font-variant-numeric:tabular-nums;width:100%}}
td,th{{padding:.45rem;text-align:right;border-bottom:1px solid #bcd7d3}}
th{{color:#105a56;background:#e9f5f4}}footer{{font-size:.87rem;margin-top:2em}}
#zoom,label,.hint{{display:none}}
@media screen and (max-width:940px){{
  body{{padding:1em}}#zoom,label{{display:inline}}#zoom{{accent-color:#087668}}
  label,.hint{{color:#07645b;font-weight:600;font-size:.93rem}}
  label{{cursor:pointer;padding:.5em .25em}}.hint{{display:block}}
  #zoom:checked + label + section img{{min-width:990px}}section{{overscroll-behavior-x:contain}}
}}
@media print{{body{{max-width:none;font-size:10pt;padding:0}}table{{font-size:8pt}}td,th{{padding:3pt}}img,table{{break-inside:avoid}}}}
</style></head><body>
<header><strong>{badge}</strong><h1>固定分数坐标下的体积与能量</h1>{paragraphs(_settings(source))}</header>
<input type="checkbox" id="zoom" autocomplete="off"><label for="zoom">放大曲线，横向滚动查看</label>
<section tabindex="0" aria-label="七点能量图"><img src="volume.svg" alt="七点能量与体积曲线，数值见下表"></section>
{paragraphs(_estimates(summary))}
<h2>七个独立单点</h2>
<p class="hint">表格可横向滚动，查看最大受力原子和收敛步数。</p>
<section tabindex="0" aria-label="完整七点读数，可横向滚动"><table><thead>{row(_COLS, "th")}</thead><tbody>{table}</tbody></table></section>
<p>逐点数据见 points.csv。子目录中的 forces.csv 列出各原子力分量，单位为 Eh/bohr。</p>
<h2>如何核对</h2>{paragraphs(_RULES)}{paragraphs(summary["warnings"])}{paragraphs(_LIMITS)}
<h2>来源与复核</h2>{paragraphs(_trace(source, summary))}
<p>原始记录见 volume.json 和各点日志。方法资料、单位与文件说明见 README.md。</p>
<footer>{escape(ATTRIBUTION["name"])} {escape(version)} · {escape(ATTRIBUTION["copyright"])}
{paragraphs((ATTRIBUTION["source"], ATTRIBUTION["terms"]))}</footer></body></html>""".encode()
