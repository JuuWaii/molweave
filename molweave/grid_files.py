"""Private CP2K grid bundles and stand-alone, checksum-listed offline downloads."""

from __future__ import annotations

import io
import re
from hashlib import sha256
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import __version__
from .attribution import ATTRIBUTION, notices, software_files
from .storage import Conflict, encode, safe_path

# Four 10 MiB outputs, diagnostics and tabular data. The regular project quota also applies.
MAX_SIZE = 48 * 1024**2
MAX_COUNT = 32
MEMBER = re.compile(
    r"(?:[abcd]/(?:input\.inp|output\.out|stderr\.txt|forces\.csv)|"
    r"grid\.json|(?:points|comparisons|force-deltas)\.csv)"
)
DAMAGED = "网格实验原件、参数或记录无法一致核验。已停用对照与下载，请检查原项目或重新预览。"


def digest(raw):
    return sha256(raw).hexdigest()


def require(condition):
    if not condition:
        raise Conflict(DAMAGED)


def capture(folder, decks):
    """Take a bounded snapshot. Do not follow files that were not part of this experiment."""
    data = {}
    remaining = MAX_SIZE - 65536
    for directory in ("", *decks):
        root = safe_path(folder, directory, regular=False) if directory else folder
        for item in root.iterdir():
            name = item.relative_to(folder).as_posix()
            if name in decks:
                require(item.is_dir())
                continue
            require(MEMBER.fullmatch(name) and len(data) < MAX_COUNT - 1)
            path = safe_path(folder, name)
            size = path.stat().st_size
            require(0 <= size <= min(remaining, 10 * 1024**2))
            with path.open("rb") as stream:
                raw = stream.read(size + 1)
            require(len(raw) == size)
            remaining -= size
            data[name] = raw
    for key, deck in decks.items():
        require(data.get(f"{key}/input.inp") == deck)
    require({"grid.json", "points.csv"} <= data.keys())
    return data


def hashes(data):
    return {k: digest(data[k]) for k in sorted(data)}


def _instructions(source, summary, version):
    origin = summary and summary.get("origin")
    heading = "外部导入的一致性复核" if origin else "实验记录" if summary else "四点输入，未执行"
    lines = [
        "# CP2K 网格敏感性 · " + heading,
        "",
        f"{source['method']} / {source['basis']}，共 {source['atom_count']} 个原子。",
        "按输入晶胞和坐标固定的三维周期 ENERGY_FORCE。中性闭壳层，非磁性、整数占据假设。",
        "Monkhorst-Pack " + " × ".join(map(str, source["k_mesh"])) + "，EPS_SCF 1.0E-7，MAX_SCF 120。",
        "各子目录独立，input.inp 仅区分作业名及两种截断。基组、赝势、色散开关与其他物理设置相同。",
        "",
        "| 目录 | CUTOFF / Ry | REL_CUTOFF / Ry |",
        "| ---- | ----------: | --------------: |",
        *(f"| {p['id']} | {p['cutoff_ry']} | {p['rel_cutoff_ry']} |" for p in source["points"]),
        "",
        "CUTOFF 控制最细密度网格。REL_CUTOFF 影响高斯函数乘积在多级网格上的分配。",
        "a→b、c→d 只提高 CUTOFF。a→c、b→d 只提高 REL_CUTOFF。",
        "ΔE = (E后 − E前) × 每 Hartree 的 meV 数 ÷ 原子数。正值表示后者总能较高。",
        "力差为同序原子逐个做向量差再取二范数，换算为 eV/Å 后取最大值，原子号从 1 起。",
        "高对称结构可能因对称性而各点受力都很小。应另检验非等价结构、目标能差、k 点和轨道基组。",
        "四点变化不能证明普适收敛、相稳定性或机理，不能跨体系、跨方案或跨批次相减。",
        "",
    ]
    if origin:
        lines += [
            "本机未运行这批 CP2K。仅核对当前晶胞、输入、外部日志及重算的数值，不证明外部执行或身份。",
            "这是重建的派生核验包，不能再次导入。换机请保留最初由执行端导出的完整结果 ZIP。",
            f"原结果 ZIP SHA-256  {origin['archive_sha256']}",
            (
                f"原包由 MolWeave {origin['archive_version']} 导出，记录版本 {origin['run_version']}，"
                f"日志标示 CP2K {origin['cp2k_version']}。"
            ),
            f"原批次 {origin['run_id']}，原记录时间 {origin['created_at']}。",
            f"本地记录 {summary['run_id']}，本地保存时间 {summary['created_at']}。",
            f"原记录声明的结构文本 SHA-256  {origin['source_sha256']}",
            f"本机结构文本 SHA-256  {source['source_sha256']}",
            "原包不含原始 POSCAR 或 CIF。核对以四份相同的规范输入及晶胞、方法等设置为准。",
            "",
        ]
    if summary is None:
        files = "BASIS_MOLOPT、GTH_POTENTIALS" + (" 和 dftd3.dat" if source["d3"] else "")
        lines += [
            f"使用同一 CP2K 版本和同一组数据文件（{files}）。本包不含引擎和数据文件。",
            "可在工作台配置 CP2K 后重新预览、确认本机执行。若自行复算，请在各自目录依次运行",
            "`cp2k -i input.inp -o output.out`，核对 SCF、正常终止和完整原子力。外部日志不能替代工作台批次。",
        ]
    else:
        lines += [
            "仅完整且通过复核的四点才有差值。核对 summary.json、grid.json、points.csv 及各点输入与原始日志。",
            "原始日志可能含本机标识、路径等信息。请核查后再决定是否分享。",
        ]
        if summary["status"] == "success":
            lines += [
                "",
                "四点均通过本次复核。图见 comparison.svg，逐原子差值见 force-deltas.csv，四条对照见 comparisons.csv。",
                "",
                "| 对照 | ΔE / meV 每原子 | 最大力差 / (eV/Å) | 原子 |",
                "| ---- | ---------------: | ----------------: | ---- |",
                *(
                    f"| {r['from']}→{r['to']} | {r['delta_mev_per_atom']:+.9g} | "
                    f"{r['max_force_delta_ev_a']:.9g} | {r['element']}{r['atom']} |"
                    for r in summary["comparisons"]
                ),
            ]
        else:
            lines.append("本批次已取消或未完整成功，仅供诊断，不能用于四点对照。")
    lines += [
        "",
        "manifest.json 记录来源与设置。SHA256SUMS 列出除自身外的所有文件，供核对副本。",
        "CP2K 手册 https://manual.cp2k.org/trunk/methods/dft/cutoff.html",
        "",
        f"{ATTRIBUTION['name']} {version} · {ATTRIBUTION['copyright']}",
        ATTRIBUTION["source"],
        ATTRIBUTION["terms"],
        "请保留 LICENSE、NOTICE 和 software/ 中的软件署名。",
        "",
    ]
    return "\n".join(lines).encode()


def _figure(source, summary, version):
    """A stand-alone print view. Only canonical values and fixed labels enter the SVG."""
    rows = summary["comparisons"]
    energy_scale = max(abs(r["delta_mev_per_atom"]) for r in rows)
    force_scale = max(r["max_force_delta_ev_a"] for r in rows)
    svg = ET.Element(
        "svg", xmlns="http://www.w3.org/2000/svg", width="1220", height="630", viewBox="0 0 1220 630"
    )
    ET.SubElement(svg, "title").text = "CP2K 网格敏感性 · 每原子能量变化和同序原子最大力差"
    ink, muted, teal, blue = "#152f3f", "#466174", "#007566", "#315f9f"
    face = "Arial, PingFang SC, Microsoft YaHei, sans-serif"

    def label(x, y, text, size=16, color=ink, *, bold=False, align="start"):
        ET.SubElement(
            svg,
            "text",
            x=str(x),
            y=str(y),
            fill=color,
            **{
                "font-family": face,
                "font-weight": "bold" if bold else "normal",
                "font-size": str(size),
                "text-anchor": align,
            },
        ).text = text

    def rect(x, y, w, h, color):
        ET.SubElement(svg, "rect", x=str(x), y=str(y), width=str(w), height=str(h), fill=color)

    def track(zero, y, width, value, scale, color, *, signed=False):
        rect(zero - width if signed else zero, y - 2, width * 2 if signed else width, 4, "#d0dde3")
        rect(zero - 1, y - 12, 2, 24, muted)
        dx = (value / scale) * width if scale else 0
        rect(min(zero, zero + dx), y - 4, abs(dx), 8, color)
        ET.SubElement(svg, "circle", cx=str(zero + dx), cy=str(y), r="5", fill=color)

    rect(0, 0, 1220, 630, "#ffffff")
    rect(0, 0, 1220, 6, teal)
    origin = summary.get("origin")
    title = "CP2K 网格敏感性" + (" · 外部导入复核" if origin else "")
    label(36, 53, title, 29, bold=True)
    label(1184, 51, "固定晶胞与几何   /   ENERGY_FORCE", 17, teal, bold=True, align="end")
    mesh = " × ".join(map(str, source["k_mesh"]))
    label(
        36,
        88,
        f"{source['method']}   ·   {source['basis']}   ·   {source['atom_count']} 原子   ·   k 网格 {mesh}",
        18,
        muted,
    )
    rect(28, 111, 1164, 64, "#eaf1f4")
    label(46, 138, "对照", 17, bold=True)
    label(139, 138, "变化参数 / Ry", 17, bold=True)
    label(425, 138, "ΔE / (meV 每原子)", 17, teal, bold=True)
    label(824, 138, "同序原子最大力差 / (eV/Å)", 17, blue, bold=True)
    label(46, 161, "方向", 14, muted)
    label(139, 161, "下行为固定参数", 14, muted)
    label(425, 161, "负  ←         0         →  正      后减前", 14, muted)
    label(824, 161, "从 0 起向右增大，右侧标原子号", 14, muted)
    by_id = {p["id"]: p for p in source["points"]}
    for i, row in enumerate(rows):
        y = 214 + i * 74
        if i % 2 == 1:
            rect(28, y - 37, 1164, 74, "#f5f8f9")
        a, b = by_id[row["from"]], by_id[row["to"]]
        change = row["parameter"]
        fixed = "REL_CUTOFF" if change == "CUTOFF" else "CUTOFF"
        key = change.lower() + "_ry"
        label(46, y + 6, f"{a['id'].upper()} → {b['id'].upper()}", 19, bold=True)
        label(139, y - 4, f"{change}   {a[key]} → {b[key]}", 17, bold=True)
        label(139, y + 19, f"{fixed}   {a[fixed.lower() + '_ry']}", 15, muted)
        de, df = row["delta_mev_per_atom"], row["max_force_delta_ev_a"]
        track(518, y, 95, de, energy_scale, teal, signed=True)
        track(824, y, 148, df, force_scale, blue)
        label(774, y + 6, f"{de:+.6g}" if de else "0", 18, teal, bold=True, align="end")
        label(1120, y + 6, f"{df:.6g}", 18, blue, bold=True, align="end")
        label(1177, y + 6, f"{row['element']}{row['atom']}", 17, bold=True, align="end")
    label(
        36,
        505,
        "两列独立线性刻度，各以本列最大绝对值为满幅。原子编号从 1 起，力差按每个原子的三维向量差取模后再取最大。",
        16,
    )
    label(
        36,
        535,
        "高对称晶胞可能受力极小。图示只反映所选四点，基组、k 点及目标性质仍需另查。完整数值见 comparisons.csv。",
        16,
    )
    rect(36, 555, 1148, 1, "#cbd9dd")
    label(
        36,
        582,
        f"MolWeave 机理谱 {version}   ·   {ATTRIBUTION['copyright']}   ·   {ATTRIBUTION['source']}",
        14,
        muted,
    )
    label(36, 606, ATTRIBUTION["terms"], 14, muted)
    label(
        1182,
        606,
        (
            f"原包 {origin['archive_version']} · SHA-256 前 12 位  {origin['archive_sha256'][:12]}"
            if origin
            else f"输入 SHA-256 前 12 位  {source['source_sha256'][:12]}    /    批次  {summary['run_id'][:12]}"
        ),
        14,
        muted,
        align="end",
    )
    return ET.tostring(svg, encoding="utf-8", xml_declaration=True)


def members(source, data, summary, provenance, *, version=__version__):
    """Rebuild even the non-scientific attachments, including the previous release's credits."""
    software = software_files()
    if version != __version__:
        # Both supported releases use the same credits and one versioned BibTeX key.
        software = {
            k: v.replace(__version__.encode(), version.encode()).replace(
                __version__.replace(".", "_").encode(), version.replace(".", "_").encode()
            )
            for k, v in software.items()
        }
    files = {
        **data,
        **notices(),
        **{f"software/{k}": v for k, v in software.items()},
        "README.md": _instructions(source, summary, version),
    }
    kind = "cp2k-grid-inputs"
    if summary is not None:
        kind = "cp2k-grid-review" if "origin" in summary else "cp2k-grid-results"
        files["summary.json"] = encode(summary)
        if summary["status"] == "success":
            files["comparison.svg"] = _figure(source, summary, version)
    files["manifest.json"] = encode(
        {
            "schema_version": 1,
            "version": version,
            "software": ATTRIBUTION,
            "kind": kind,
            **({"origin": summary["origin"]} if kind == "cp2k-grid-review" else {}),
            "source": source,
            "run": provenance,
            "status": summary["status"] if summary else "not_run",
            "files": sorted([*files, "manifest.json", "SHA256SUMS"]),
        }
    )
    files["SHA256SUMS"] = checksums(files)
    return files


def checksums(files):
    return "".join(f"{h}  {n}\n" for n, h in hashes(files).items()).encode()


def archive(source, data, summary=None, provenance=None):
    """Never include private project JSON, paths, previews or unrelated single-point files."""
    files = members(source, data, summary, provenance)
    output = io.BytesIO()
    with ZipFile(output, "w") as z:
        for name, raw in sorted(files.items()):
            z.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
    return output.getvalue()
