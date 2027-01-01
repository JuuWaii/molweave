"""Script-free bilingual-file-format reports with one accountable evidence snapshot."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from . import (
    __version__,
    batches,
    conformer_records,
    conformer_report,
    difference,
    difference_line,
    esp_export,
    frame_origin,
    frequencies,
    frontier_export,
    frontier_records,
    gaussian_records,
    gaussian_report,
    geometry_views,
    li_basis_export,
    literature,
    lithium,
    measurements,
    media_export,
    media_records,
    neutral_cp,
    neutral_report,
    records,
    reference_day,
    relaxation,
    sdf_origin,
    search_returns,
    solvation,
    torsion_followup,
    torsion_records,
    torsion_report,
)
from .attribution import (
    ATTRIBUTION,
    CREDIT,
    DOWNLOADS,
    NAME,
    SOURCE,
    TERMS,
    notices,
    software_citation,
    software_files,
)
from .literature.records import partial_date_note
from .models import RelaxStructure
from .rendering import COMPARISON
from .storage import encode, project_fields, safe_path, timestamp, uid
from .workflow import matching_references, reference_state, selected

STYLE = """
:root {color-scheme:light;--ink:#142f39;--soft:#536a72;--teal:#056961;--line:#d6e4e4}
*{box-sizing:border-box}body{margin:0;background:#edf3f3;color:var(--ink);
font:16px/1.8 -apple-system,BlinkMacSystemFont,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
main{background:white;max-width:1000px;margin:32px auto;padding:5%;border:1px solid var(--line)}
header{border-top:5px solid var(--teal);padding-top:14px;color:var(--teal);font-size:13px;letter-spacing:2px}
h1,h2,h3{line-height:1.45}h1{font-size:2.2rem;margin:22px 0 8px}
h2{margin:40px 0 14px;padding-bottom:9px;border-bottom:1px solid var(--line);font-size:1.35rem}
h3{font-size:1.07rem;margin:24px 0 10px;color:var(--teal)}
p,ul,ol{margin:8px 0 10px}li{padding-left:4px}li::marker{color:var(--teal)}
aside{padding:12px 16px;border-left:3px solid #36a194;background:#eff8f6;margin:14px 0}
small{display:block;font-size:.87rem;color:var(--soft);margin:5px 0}
.entries{padding-left:1.8em}.entries li{break-inside:avoid;padding:.6em .2em;border-bottom:1px solid var(--line)}
.entries li::marker{font-variant-numeric:tabular-nums;font-weight:bold}
.downloads{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,12em),1fr));
gap:.25rem 1rem;padding:0;list-style:none;font-size:.92rem}
a{color:#006d68;text-underline-offset:3px}.scroll{overflow-x:auto}
summary{cursor:pointer;color:#056961}details{margin:12px 0;background:#f3f8f7;padding:8px 14px}
details small{font-size:.82rem}a.external{font-size:.9rem;margin-right:1.4em}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:.92rem}
td,th{overflow-wrap:break-word;text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#e8f2f0;color:#255453}tr:nth-child(even){background:#f8fbfb}
@media screen{.readings{white-space:nowrap}}
figure{border:1px solid var(--line);padding:18px;margin:18px 0;border-radius:8px;break-inside:avoid}
img{width:100%;max-height:450px;object-fit:contain}figcaption{font-weight:600}
@media (max-width:650px){main{margin:0;padding:5%}body{font-size:14px}td,th{padding:8px 5px}}
@media print{body{background:white;font-size:10pt}main{margin:0;padding:0;border:none}
details::details-content{display:block;content-visibility:visible}
h2,h3{break-after:avoid}tr{break-inside:avoid}.scroll{overflow:visible}img{max-height:9cm}a{color:inherit}}
"""
RANK_NOTE = (
    "JCR 按 JIF 学科分区，中科院按大类历史版本。中科院表自 2026 年起停更。"
    "期刊分区与 SCIE 收录分别核验，不代表单篇论文质量。受信表由导入者确认。"
)
RUN_NAMES = {
    "rdkit": "内置 RDKit 构象筛查",
    "trajectory": "导入的多帧 XYZ 结构统计",
    "cp2k": "本机 CP2K",
    "pyscf": "本机 PySCF",
    "xtb": "本机 GFN2-xTB · 气相固定几何",
    "xtb-alpb": "本机 GFN2-xTB · 气相与 ALPB 配对单点",
    "xtb-batch": "本机 GFN2-xTB · 多构型固定几何比较",
    "xtb-relax": "本机 GFN2-xTB · 气相局部几何松弛",
    "xtb-frequencies": "本机 GFN2-xTB · 气相谐振频率核验",
    "gaussian": "本机 Gaussian",
    "import": "导入的外部日志",
}
STATUS = {"success": "步骤完成", "partial": "仅部分结果", "failed": "失败"}
SUFFIX = {
    "smiles": "smi",
    "description": "txt",
    "xyz": "xyz",
    "cif": "cif",
    "pdb": "pdb",
    "poscar": "vasp",
}


def plain(s):
    return " ".join(str(s if s is not None else "未知").split())


def html(s):
    return escape(plain(s))


def md(s):
    return re.sub(r"([\\`*_{}\[\]()#+!|>~-])", r"\\\1", escape(plain(s), quote=False))


def article_links(ref):
    """Only form links from identifiers, never use an imported URL as a destination."""
    doi = ref.get("doi", "")
    if re.fullmatch(r"10\.[0-9]{4,9}/[-._;()/:a-zA-Z0-9+]{1,230}", doi) and not any(
        part in ("", ".", "..") for part in doi.split("/")
    ):
        yield "DOI " + doi, "https://doi.org/" + quote(doi, safe="/;():+")
    pmc = ref.get("pmcid") or ""
    if re.fullmatch(r"PMC[1-9][0-9]{0,11}", pmc) and not ref.get("user_review"):
        target = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/"
        if ref.get("method_verified") and ref.get("full_text_url") == target:
            yield "原文 " + pmc, target


def external_link(label, url):
    return (
        f'<a class="external" href="{html(url)}" target="_blank" rel="noreferrer noopener"'
        f' referrerpolicy="no-referrer">{html(label)} ↗</a>'
    )


def display_value(value):
    return format(value, ".9g") if isinstance(value, float) else value


class Document:
    """Write both human-readable formats from the same typed elements."""

    def __init__(self, name, version=__version__):
        self.h = [
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            '<meta name="referrer" content="no-referrer"><meta http-equiv="x-dns-prefetch-control" content="off">',
            """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'">""",
            f"<title>{html(name)} · 机理谱</title><style>{STYLE}</style><body><main>",
            f"<header>机理谱 &nbsp; MOLWEAVE &nbsp; / &nbsp; {version}</header>",
        ]
        self.m = [f"机理谱 · MolWeave {version}"]
        self.line(name, "h1")

    def line(self, text, tag="p"):
        prefix = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### ", "aside": "> "}.get(tag, "")
        self.h.append(f"<{tag}>{html(text)}</{tag}>")
        self.m.append(prefix + md(text))

    def items(self, lines, ordered=False):
        if not lines:
            return
        tag = "ol" if ordered else "ul"
        self.h.append(f"<{tag}>" + "".join(f"<li>{html(t)}</li>" for t in lines) + f"</{tag}>")
        self.m.append("\n".join(("1. " if ordered else "- ") + md(t) for t in lines))

    def table(self, columns, rows, *, readings=False):
        def row(cells, t="td"):
            return "<tr>" + "".join(f"<{t}>{html(v)}</{t}>" for v in cells) + "</tr>"

        wrapper = '<div class="scroll readings" tabindex="0">' if readings else '<div class="scroll">'
        self.h.append(
            wrapper
            + "<table><thead>"
            + row(columns, "th")
            + "</thead><tbody>"
            + "".join(row(r) for r in rows)
            + "</tbody></table></div>"
        )
        self.m.append(
            "\n".join(
                "| " + " | ".join(md(v) for v in cells) + " |"
                for cells in [columns, ["---"] * len(columns), *rows]
            ).replace("\\-\\-\\-", "---")
        )

    def figure(self, fig):
        link = quote(fig["path"])
        title = fig["title"]
        caption = fig.get("caption", "")
        self.h.append(
            f'<figure><img alt="{html(title)}" src="{link}">'
            f"<figcaption>{html(title)}</figcaption><small>{html(caption)}</small></figure>"
        )
        self.m.append(f"![{md(title)}]({link})\n\n{md(caption)}")
        self.line(fig.get("analysis", ""))

    def links(self, pairs):
        if not pairs:
            return
        self.h.append(
            ('<ul class="downloads">' if len(pairs) >= 4 else "<ul>")
            + "".join(f'<li><a href="{quote(path)}">{html(label)}</a></li>' for path, label in pairs)
            + "</ul>"
        )
        self.m.append("\n".join(f"- [{md(label)}]({quote(path)})" for path, label in pairs))

    def entries(self, rows):
        self.h.append('<ol class="entries">')
        for i, (title, details, links) in enumerate(rows, 1):
            extra = "".join(external_link(label, url) for label, url in links)
            self.h.append(
                f"<li><strong>{html(title)}</strong><small>{html(details)}</small>{extra}</li>"
            )
            details += "".join(f" · {label}" for label, _ in links)
            self.m.append(f"{i}. **{md(title)}**  \n   {md(details)}")
        self.h.append("</ol>")

    def citation(self, ref, scope):
        self.line(f"{', '.join(ref['authors'])} · {ref['journal']} ({ref['date']})")
        links = list(article_links(ref))
        self.h.append("<p>" + "".join(external_link(label, url) for label, url in links) + "</p>")
        if not any(label.startswith("DOI ") for label, _ in links):
            self.h.append(f"<small>DOI {html(ref['doi'])}</small>")
        self.m.append("DOI " + md(ref["doi"]))
        for row in ref["rankings"][scope["scheme"]]:
            if row["rank"] not in scope["ranks"]:
                continue
            origin = "公开核验" if row["origin"] == "public" else "用户受信表"
            label = (
                "JCR JIF " + row["rank"]
                if scope["scheme"] == "jcr"
                else "中科院大类 " + row["rank"] + " 区"
            )
            self.line(f"{row['year']} · {row['category']} · {label} · {origin} · SCIE", "small")
        if review := ref.get("user_review"):
            self.line(f"用户核对原文 · {review.get('recorded_at', '')} · {review['locator']}", "aside")
        self.line(ref["relevance"])
        self.h.append("<details><summary>论文、收录与分区的完整证据</summary>")
        self.line(ref["evidence"], "small")
        self.h.append("</details>")

    def finish(self):
        return {
            "report.html": "\n".join([*self.h, "</main></body></html>"]).encode(),
            "report.md": ("\n\n".join(self.m) + "\n").encode(),
        }


_EDITED = {
    "title": "题名",
    "journal": "刊名或载体",
    "date": "出版日期",
    "authors": "署名",
    "volume": "卷",
    "issue": "期",
    "pages": "页码",
    "article_number": "文章号",
    "issn": "ISSN",
    "document_type": "文献类型",
    "language": "语种",
    "keywords": "关键词",
    "classifications": "主题分类",
}


def reading_item(ref):
    authors = "、".join(ref["authors"][:3]) + (" 等" if len(ref["authors"]) > 3 else "")
    source = " / ".join(records.PROVIDERS.get(s, s) for s in ref.get("sources", []))
    parts = [authors, ref["journal"], str(ref.get("date") or ref.get("year") or ""), source]
    if note := partial_date_note(ref):
        parts.append(note)
    copy = ref.get("curation", {})
    if copy.get("kind") == "reused":
        parts.append("本机复用，仅保留普通题录和来源，未沿用核验结论")
    elif copy.get("kind") in ("manual", "corrected"):
        parts.append("人工校补" if copy["kind"] == "corrected" else "手工录入")
        if copy.get("options"):
            labels = [
                records.PROVIDERS[o["source"]]
                for o in copy["options"]
                if o.get("record") and o.get("source") in ("crossref", "openalex", "europe_pmc")
            ]
            if labels:
                parts.append("比对取得题录 · " + " / ".join(labels) + "，来源差异见书目详情")
            else:
                parts.append("对照未取得可用题录，见书目详情")
        if version := copy.get("stored_source"):
            changed = "、".join(_EDITED[k] for k in version["changed_fields"])
            parts.append(
                f"采用本机已存来源第 {version['index']} 条 {records.PROVIDERS[version['source']]}（{version['searched_at']}）"
            )
            parts.append("带入后人工修改了" + changed if changed else "带入后未改动题录字段")
            parts.append("原件、来源字段及摘要见 bibliography/records.json")
        parts.append("核对依据为" + copy["basis"])
    if not ref.get("doi"):
        parts.append("未提供 DOI")
    return ref["title"], " · ".join(filter(None, parts)), list(article_links(ref))


_TOPIC_STATUS = {
    "ok": "已返回",
    "partial": "部分可用",
    "empty": "本页无可用题录",
    "timeout": "请求超时",
    "rate_limited": "上游限流",
    "auth_error": "访问被拒绝",
    "error": "请求失败",
    "skipped": "未发送",
}


def _topic_result(provider):
    name = records.PROVIDERS.get(provider.get("source"), "检索入口")
    status = provider.get("status")
    summary = f"{name} {_TOPIC_STATUS.get(status, '状态未记录')}"
    if status in ("ok", "partial", "empty") and "count" in provider:
        summary += f" {provider['count']} 条"
        if provider.get("imprecise_dates"):
            summary += f"，仅年或年月 {provider['imprecise_dates']} 条"
        if provider.get("incomplete_records"):
            summary += f"，题录不完整 {provider['incomplete_records']} 条"
    elif status == "rate_limited" and provider.get("retry_at"):
        summary += f"，最早重试 {provider['retry_at']}"
    return summary


def _calendar_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def history_item(hit):
    sources = " + ".join(records.PROVIDERS.get(s, s) for s in hit["sources"])
    if hit.get("kind") == "import":
        label = {
            "csl-json": "CSL-JSON",
            "gb-journal": "期刊引用文本（常见 GB/T 7714 写法）",
            "wos": "Web of Science（WoS 纯文本）",
        }
        detail = "本地导入 · " + label.get(hit["format"], f"{sources} · {hit['format']}")
        dates = "按导入题录"
    elif hit.get("kind") == "doi":
        detail = f"{sources} · DOI 精确补录 · " + " / ".join(hit["dois"])
        dates = "不限年份"
    else:
        detail = sources + " · " + (" / ".join(hit["terms"]) or "固定主题词")
        if hit.get("journal_issn"):
            detail += f" · 单刊 ISSN {hit['journal_issn']}（仅作检索条件）"
        if "openalex" in hit["sources"] and (
            hit.get("journal_issn") or hit.get("openalex_journals_only")
        ):
            detail += " · 通用 OpenAlex 仅期刊论文和综述"
            if hit.get("journal_issn"):
                detail += "（按主来源列出的 ISSN 复核）"
        detail += f" · 第 {hit.get('page', 1)} 页"
        if hit.get("limit"):
            detail += f" · 每来源至多 {hit['limit']} 条"
        if hit.get("wait_seconds") in (10, 30):
            detail += f" · 每入口本机等待上限 {hit['wait_seconds']} 秒"
        start, end = hit.get("date_from"), hit.get("date_to")
        if not start or not end:
            dates = "原检索起止日期未记全"
        elif not (_calendar_date(start) and _calendar_date(end) and start <= end):
            dates = "原检索起止日期有误，范围待核"
        elif start == "1000-01-01":
            dates = f"全部年份（不限起始年份，至 {end}）"
        else:
            dates = f"{start} 至 {end}"
    stamp = hit["time"][:19].replace("T", " ") + " UTC"
    counts = f"新增 {hit['added']} 条 · 累计 {hit['total']} 条"
    if hit.get("kind") == "import" and hit.get("review_items"):
        counts = f"按所选导入 {hit['returned']} 条 · 重复或合并 {hit['merged']} 条 · {counts}"
    elif hit.get("kind") == "import" and "skipped" in hit:
        counts = f"接纳 {hit['returned']} 条 · 跳过 {hit['skipped']} 条 · {counts}"
    if hit.get("kind") == "online" and hit.get("providers") and "returned" in hit:
        counts = f"返回 {hit['returned']} 条 · {counts}"
        if "return_id" in hit:
            counts += f" · 各来源共保留 {hit['return_occurrences']} 个位置 · 按 DOI 对照 {hit['return_count']} 行"
        counts += " · " + " · ".join(_topic_result(row) for row in hit["providers"])
        if not hit["added"]:
            counts += (
                " · 已合并已有题录" if hit["returned"] else " · 本页无可加入的题录，请核对来源状态"
            )
    for provider in hit.get("providers", []):
        if provider.get("source") == "openalex" and "rejected_journal_type" in provider:
            if provider.get("status") in ("ok", "partial", "empty"):
                counts += f" · OpenAlex 主来源或类型不符 {provider['rejected_journal_type']} 条"
                if "rejected_issn" in provider:
                    counts += f"，刊号缺失或不符 {provider['rejected_issn']} 条"
            elif provider.get("message") and "include_partial_dates" not in hit:
                counts += " · " + provider["message"]
    if "include_partial_dates" in hit:
        partial = hit["include_partial_dates"] is True
        detail += " · 国内专查" + (
            "保留日期不确定的边界候选" if partial else "只保留日期完全在范围内的题录"
        )
        for provider in hit.get("providers", []):
            stats = provider.get("date_stats")
            if stats:
                name = records.PROVIDERS[provider["source"]]
                counts += f" · {name} 去重前核对 {stats['checked']} 条，日期筛除 {stats['excluded']} 条"
                if partial:
                    counts += f"，边界保留 {stats['partial']} 条"
            elif provider.get("message") and provider["status"] not in ("ok", "partial"):
                counts += " · " + provider["message"]
    return detail, f"{stamp} · {dates} · {counts}", []


def difference_details(doc, result):
    info = result.get("density_difference")
    if not info:
        if result.get("status") == "success" and "interaction_cp_kj_mol" in result:
            doc.line(
                "本次没有可复核的差分电子密度。总密度和 HOMO 不能替代。"
                "如需差分场，请核对水分片及电子态后另行授权运行 PySCF。",
                "aside",
            )
        return
    fragment_state = (
        "A 为 Li⁺，B 为其余全部中性配体，两者均为单重态。"
        if result.get("plan_id") == lithium.CP
        else "每片水为中性单重态。"
    )
    doc.line("固定几何差分电子密度", "h4")
    doc.line(
        f"Δρ = ρ全簇 − Σρ片段。复用本次 system 和 {info['fragment_count']} 个 ghost_i 的收敛密度矩阵。"
        f"{fragment_state}保留全簇原子位置与基函数。双精度矩阵相减后在同一网格取样。"
        "正值表示相对片段之和电子密度增加，负值表示减少，单位 e/bohr³。"
    )
    doc.table(
        ["量", "本次记录"],
        [
            ["全簇基函数数", info["basis_functions"]],
            ["Tr(ΔD S) / e", f"{info['trace_delta']:+.6g}"],
            ["网格 / 每侧边距", f"{info['grid']}³ · {info['margin_bohr']:g} bohr"],
            ["X、Y、Z 步长 / bohr", "、".join(f"{x:.7g}" for x in info["step_bohr"])],
            ["差分 CUBE 的 SHA-256", info["cube_sha256"]],
        ],
    )
    doc.line(
        "电子数核对采用重叠矩阵 S 与各步 Tr(D S)。有限网格不归一化，直接累加或积分不能代替此核对。"
        "报告保留推荐截面，其他位置请在原项目选择 X、Y 或 Z。VMD 脚本须在完整解压并审阅后自行加载。"
    )
    base = f"results/{result['run_id']}"
    fields = base + "/fields/s1-difference/"
    doc.links(
        [
            (base + "/output/s1-pyscf-difference.cube", "带正负号的差分 CUBE"),
            (base + "/output/s1-pyscf-difference.json", "逐步电子数与矩阵"),
            (fields + "summary.json", "网格与等值面定义"),
            (fields + "difference.csv", "推荐截面数值"),
            (fields + "difference.svg", "矢量图"),
            (fields + "difference.vmd", "VMD 双等值面脚本"),
        ]
    )


def lithium_cp_details(doc, r, files):
    prefix = f"results/{r['run_id']}"
    doc.line("Li⁺ 与中性配体整体 · 冻结相互作用", "h4")
    if r["status"] == "success":
        doc.line(
            f"PySCF {r['versions']['pyscf']}，5 次 RKS 均收敛。A 为 Li⁺，B 包括其余全部原子。"
            "带 ghost 的单点在另一片段的位置保留基函数，不放该片段的核或电子。"
        )
        doc.table(
            ["单点", "基函数位置", "电荷", "多重度", "电子数", "能量 / Eh"],
            [
                [s["label"], on, s["charge"], s["multiplicity"], s["electrons"], repr(s["energy_eh"])]
                for s, on in zip(r["steps"], ("AB", "A", "AB", "B", "AB"), strict=True)
            ],
        )
        doc.line(
            f"换算用 1 Eh = {r['eh_to_kj_mol']} kJ/mol。未校正为 system − fragment_1 − fragment_2，"
            f"得 {r['interaction_kj_mol']:+.6f} kJ/mol。CP 值使用 system − ghost_1 − ghost_2，"
            f"得 {r['interaction_cp_kj_mol']:+.6f} kJ/mol。CP 减未校正为 {r['bsse_kj_mol']:+.6f} kJ/mol。"
        )
        doc.line(
            "负值表示该几何下相对指定参考片段电子能降低。B 中的配体彼此保持在原位置。"
            "差值不含形变、熵或溶剂效应，不能当作结合自由能、逐个配体的解离能或离子输运证据。",
            "aside",
        )
        doc.links([(prefix + "/fields/s1-difference/cp-energies.csv", "5 次单点的原子、基组与能量")])
    else:
        doc.line(
            "本次未完成五次单点或差分场复核。请核对诊断，不能给出可信的相互作用能或差分图。", "aside"
        )
    doc.line("本次输入 SHA-256 · " + r["input_sha256"], "small")
    doc.links(
        [
            (f["path"], f["label"])
            for f in files
            if f["path"].startswith(prefix + "/output/")
            and f["path"].endswith(("snapshot.json", "-result.json", ".out"))
        ]
    )


def lithium_details(doc, result, files):
    rid = result["run_id"]
    if result["status"] == "success":
        step = result["steps"][0]
        doc.line(
            f"PySCF {result['versions']['pyscf']} · 气相 RKS 电子自洽收敛。固定输入构型，未做几何优化。"
        )
        doc.table(
            ["电子数", "Tr[DS]", "基函数数", "积分格点（level 3）", "SCF 轮数"],
            [
                [
                    step["electrons"],
                    f"{result['electron_integral']:.8g}",
                    step["basis_functions"],
                    result["grid_points"],
                    f"{result['scf_steps']} / 80",
                ]
            ],
        )
        doc.line(
            "如来自 xTB 松弛，请比对下列原始 XYZ 与来源项目 relaxed.xyz 的 SHA-256，并核对电荷与自旋。"
        )
        doc.line("原始 XYZ · " + result["source_sha256"], "small")
        doc.line("准备结构 XYZ · " + result["geometry_sha256"], "small")
    else:
        doc.line("本次未通过完整性或电子收敛检查，不提供可比较的单点能。", "aside")
    doc.line("本次输入 SHA-256 · " + result["input_sha256"], "small")
    doc.links(
        [(f["path"], f["label"]) for f in files if f["path"].startswith(f"results/{rid}/output/")]
    )


def solvation_details(doc, result, files):
    label = f"{result['solvent_zh']}（{result['solvent']}）"
    if result["complete"]:
        doc.line(
            f"ALPB {label}减气相的模型总能差为 {result['delta_kj_mol']:+.4g} kJ/mol"
            f"（{result['delta_eh']:+.4g} Eh）。仅适用于当前固定构型。",
            "aside",
        )
    else:
        doc.line(result["summary"], "aside")
    doc.line(solvation.ORIENTATION)
    doc.line(
        f"方案使用同一固定几何，先算气相，再独立求解 ALPB {label}。"
        "gsolv 采用 1 L 理想气体到 1 L 液体溶液的等体积约定，未再做标准态换算。"
    )
    doc.line(
        "两侧共用 600 秒，每侧最多 250 轮自洽，accuracy = 0.1，电子占据温度 300 K。"
        "ΔE = E(ALPB) − E(gas)，仅两侧均成功时报告差值。",
        "small",
    )
    rows = []
    for medium, name in [("gas", "气相"), ("alpb", "ALPB " + label)]:
        side = result[medium]
        charges = side.get("atomic_charges_e")
        span = f"{min(charges):.5g} 至 {max(charges):.5g}" if charges else "—"
        success = side["status"] == "success"
        rows.append(
            [
                name,
                side["summary"],
                f"{side['energy_eh']:.8g}" if success else "—",
                f"{side['max_force_eh_bohr']:.5g}" if success else "—",
                span,
            ]
        )
    doc.table(
        ["环境", "单点状态", "总能 / Eh", "最大原子力 / (Eh/bohr)", "逐原子部分电荷范围 / e"], rows
    )
    doc.line(
        "表中数值经舍入。差值按原始总能计算。逐原子 CSV 按输入顺序给出模型电荷和力矢量。"
        "力为负梯度，部分电荷取决于模型。",
        "small",
    )
    doc.line(f"共同坐标 SHA-256　{result['geometry_sha256']}", "small")
    prefix = f"results/{result['run_id']}/xtb-alpb/"
    links = {
        "input/geometry.xyz": "共同几何 XYZ",
        "input/snapshot.json": "参数及来源",
        "comparison/s1-xtb-alpb-comparison.csv": "配对比较 CSV",
        "comparison/s1-xtb-alpb-atoms.csv": "逐原子力和电荷 CSV",
        "records/points.json": "两次单点记录",
        "records/comparison.json": "对照结果与诊断",
    }
    for medium, name in [("gas", "气相"), ("alpb", "ALPB")]:
        stem = f"output/s1-xtb-{medium}"
        for suffix, what in [
            ("-job.json", "输入"),
            (".out", "自洽日志"),
            ("-raw.json", "原始数值"),
            ("-stderr.txt", "诊断"),
        ]:
            links[stem + suffix] = name + what
    paths = {f["path"] for f in files}
    doc.links([(prefix + key, text) for key, text in links.items() if prefix + key in paths])


def original_frame(doc, o):
    doc.line("独立建项 · 原始帧来源", "h3")
    location = "SDF 构型组" if o["source"] == "sdf" else f"轨迹 {o['source_run_id']}"
    doc.line(
        f"取自 {location} 第 {o['frame']} 帧（共 {o['frame_count']} 帧），"
        f"原体系 {o['system_id']}，{o['atom_count']} 个原子，坐标单位 Å。"
        "帧号从 1 起，按归档的原始顺序读取，不使用对齐后的位置或批内提交号。"
    )
    doc.line(
        f"来源项目 {o['source_project_id']} · MolWeave {o['source_version']} · "
        f"当时方案 {o['plan_id'] or '尚未选择'}",
        "small",
    )
    state = "、".join(
        name + ("由用户在建项时补填" if o[key] is None else "沿用来源并经用户确认")
        for key, name in (("charge", "总电荷"), ("multiplicity", "多重度"))
    )
    doc.line(
        f"{state}。建项采用总电荷 {o['selected_charge']:+d}、多重度 {o['selected_multiplicity']}。"
    )
    if o["fragments"]:
        doc.line(f"沿用 {len(o['fragments'])} 组分片，完整原子序号见来源 JSON。")
    if s := o["sdf"]:
        doc.line(
            f"组内帧 {s['group_frame']} ↔ SDF 原条号 {s['position']}（原文件共 {s['record_count']} 条，"
            f"{s['version']}）。显式图仅用于核对来源，文件形式电荷合计 {s['formal_charge']:+d}。"
        )
        for field, label in (
            ("file", "原 SDF"),
            ("record", "原条"),
            ("graph", "显式图"),
            ("group", "构型组"),
        ):
            doc.line(f"{label} SHA-256　" + s[field + "_sha256"], "small")
    for field, label in (("source", "来源多帧 XYZ"), ("xyz", "所选单帧 XYZ"), ("origin", "项目绑定")):
        doc.line(f"{label} SHA-256　" + o[field + "_sha256"], "small")
    doc.items(o["warnings"])
    doc.links(
        [
            (frame_origin.ROOT + "selected.xyz", "所选原帧 XYZ"),
            (frame_origin.ROOT + "origin.json", "建项来源与核对记录"),
        ]
    )


def sdf_summary(doc, group):
    doc.line("SDF 构型组 · 原条号与帧号", "h3")
    doc.line(
        f"原文件共 {group['record_count']} 条，按用户顺序保留 {group['frame_count']} 帧。"
        f"首帧取原第 {group['frames'][0]['position']} 条。仅使用首帧建项，"
        "下方只有标明这组来源的统计或选帧任务使用其余构型。"
    )
    doc.line(
        f"每帧 {group['atom_count']} 个原子、{group['bond_count']} 条显式键。"
        f"形式电荷合计 {group['formal_charge']:+d} 仅作参考，项目总电荷及多重度由用户填写。"
        "按原子编号核对元素、形式电荷、显式连接、键级和配位键方向。XYZ 不携带键表。"
    )
    doc.items(group["warnings"])
    doc.line(
        f"{group['method']} · RDKit {group['rdkit_version']} · MolWeave {group['version']}", "small"
    )
    for field, label in (("file", "原 SDF"), ("graph", "编号图"), ("xyz", "构型组 XYZ")):
        doc.line(f"{label} SHA-256　" + group[field + "_sha256"], "small")
    doc.line("原文件未随项目保留。请用自己的原件核对文件和逐条摘要，摘要不能证明外部来源。", "small")
    doc.table(
        ["帧号", "SDF 原条号", "格式", "单帧 XYZ 摘要前 12 位"],
        [[f["frame"], f["position"], f["version"], f["xyz_sha256"][:12]] for f in group["frames"]],
        readings=True,
    )
    doc.links(
        [
            (sdf_origin.ROOT + "frames.xyz", "原坐标 XYZ"),
            (sdf_origin.ROOT + "frames.csv", "帧号与原条号 CSV"),
            (sdf_origin.ROOT + "mapping.json", "完整摘要和显式图 JSON"),
        ]
    )


def measurement_table(doc, result, files):
    kinds = {"distance": "距离", "angle": "夹角", "dihedral": "有符号二面角"}
    rows = result["measurements"]
    n = result["frame_count"]
    doc.line("指定原子的逐帧几何测量", "h3")
    doc.line(
        f"按原始 XYZ 的原子顺序和输入帧号测量，共 {n} 帧，编号均从 1 开始。"
        "几何接近不足以判定氢键。帧号不代表时间，无法据此推断自由能或速率。",
        "aside",
    )
    summary = []
    for i, item in enumerate(rows, 1):
        if not item["valid_count"]:
            span = "全未定义"
        elif item["kind"] == "dihedral":
            span = "不作线性统计"
        elif item["valid_count"] == 1:
            span = "仅一帧有效"
        elif item["minimum"] == item["maximum"]:
            span = f"{item['minimum']:.6g}（恒定）"
        else:
            span = f"{item['minimum']:.6g} 至 {item['maximum']:.6g}"
        summary.append(
            [
                i,
                item["label"],
                kinds[item["kind"]],
                item["unit"],
                item["valid_count"],
                item["undefined_count"],
                span,
                "—" if item["mean"] is None else f"{item['mean']:.6g}",
            ]
        )
    doc.table(
        ["项", "原子顺序", "测量", "单位", "有效帧", "未定义帧", "范围", "均值"],
        summary,
        readings=True,
    )
    if any(m["kind"] == "dihedral" for m in rows):
        doc.line(
            "二面角按 ABCD 的顺序取 B→C 为正轴，从 BA 的垂直投影右手旋转到 CD 的垂直投影。"
            "−180° 与 +180° 等价，跨界跳变不表示实际翻转。"
        )
    indices = range(n) if n <= 12 else [*range(4), *range(n - 4, n)]
    doc.line(
        ("下表列出全部帧。" if n <= 12 else "下表仅列开头和末尾各 4 帧，完整序列见 CSV。")
        + "距离与夹角只对有效帧等权统计。未定义值在 CSV 中留空，defined 为 0。",
        "small",
    )
    doc.table(
        [
            "帧",
            *(["SDF 原条号"] if "sdf_positions" in result else []),
            *(f"第 {i} 项 / {m['unit']}" for i, m in enumerate(rows, 1)),
        ],
        [
            [
                i + 1,
                *([result["sdf_positions"][i]] if "sdf_positions" in result else []),
                *("未定义" if m["series"][i] is None else f"{m['series'][i]:.6g}" for m in rows),
            ]
            for i in indices
        ],
        readings=True,
    )
    sid = result["system_id"]
    prefix = f"results/{result['run_id']}/trajectory/"
    paths = {f["path"] for f in files}
    links = {
        prefix + measurements.table_name(sid): "逐帧测量 CSV",
        prefix + "trajectory.xyz": "原始多帧 XYZ",
        f"structures/{sid}/{sid}-atoms.csv": "体系原子编号表",
    }
    doc.links([(path, label) for path, label in links.items() if path in paths])


def batch_table(doc, result, files):
    scan = result.get("scan")
    stored = result["batch_source"] == "trajectory"
    if result["batch_source"] == "rdkit":
        doc.line(
            f"从 RDKit 记录 {result['source_run_id']} 读取所选代表构象。"
            "这里只比较 GFN2-xTB 单点能，不与 MMFF94s 势能相减。所选方案的文献不自动适用于本次复算。"
        )
    elif stored:
        rid = result["source_run_id"]
        doc.line(
            f"选自轨迹 {rid} 的 {result['available_count']} 帧，原始帧号按批内顺序为 "
            + "、".join(map(str, result["indices"]))
            + "。从未对齐的 XYZ 原文读取，帧号从 1 开始。选择顺序不代表时间或反应路径。"
        )
        doc.line("原始轨迹 SHA-256　" + result["source_sha256"], "small")
        doc.links([(f"results/{rid}/trajectory/trajectory.xyz", "来源轨迹 XYZ 原文")])
    elif result["batch_source"] == "distance":
        doc.line(
            f"刚性片段间距离序列 · 固定片段 1，沿原始锚原子 {scan['anchor_a']} → {scan['anchor_b']} "
            f"的方向整体平移片段 2。初始锚距 {result['initial_distance_angstrom']:.9g} Å，"
            f"目标区间 {scan['start_angstrom']:g} 至 {scan['stop_angstrom']:g} Å，"
            f"含端点等距采样 {scan['count']} 帧。实际距离按各帧坐标计算。"
        )
        doc.line(
            "本批仅比较固定取向下复合物的总电子能。采样最低点不能确定平衡距离，"
            "曲线不代表反应路径，不能据此求势垒、结合能或自由能。另行选帧松弛时会解除刚性与锚距限制。",
            "aside",
        )
    else:
        doc.line("来源为本次上传或粘贴的多帧 XYZ，按输入顺序编号。")
    doc.line(
        f"每帧 {result['atom_count']} 个原子，总电荷 {result['charge']:+d}，单重态。"
        "仅作相同组成与电子态的固定几何初筛。未进行结构优化、零点能及热力学校正，不能据此推断自由能或构象布居。"
    )
    complete = result["complete"]
    if not complete:
        doc.line("部分或全部帧未完成。仅列出可核对的原始数值，不给出最低帧、相对能或排名。", "aside")
    rows = []
    for index, row in enumerate(result["frames"]):
        ok = row["status"] == "success"
        rows.append(
            [
                row["frame_index"],
                format(row["distance_angstrom"], ".9g") if scan else row["source_index"],
                *([result["sdf_positions"][index]] if "sdf_positions" in result else []),
                "成功" if ok else row.get("summary") or "未完成",
                format(row["energy_eh"], ".13g") if ok else "—",
                display_value(row["relative_kj_mol"]) if complete else "—",
                display_value(row["max_force_eh_bohr"]) if ok else "—",
            ]
        )
    doc.table(
        [
            "批次帧",
            "实测锚距 / Å" if scan else "原始帧号" if stored else "来源序号",
            *(["SDF 原条号"] if "sdf_positions" in result else []),
            "状态",
            "总能 / Eh",
            "相对能 / kJ·mol⁻¹",
            "最大原子力 / Eh·Bohr⁻¹",
        ],
        rows,
        readings=stored,
    )
    doc.line("相对能由未舍入的总能计算。峰值为该帧各原子力矢量模长的最大值。", "small")
    if stored and result["selected_measurements"]:
        series = result["selected_measurements"]
        doc.line("原帧几何与批内相对电子能", "h3")
        doc.table(
            [
                "批次帧",
                "原始帧号",
                *(m["label"] + " / " + m["unit"] for m in series),
                "相对能 / kJ·mol⁻¹",
            ],
            [
                [
                    f["frame_index"],
                    f["source_index"],
                    *(
                        "未定义" if m["series"][i] is None else display_value(m["series"][i])
                        for m in series
                    ),
                    display_value(f["relative_kj_mol"]) if complete else "—",
                ]
                for i, f in enumerate(result["frames"])
            ],
            readings=True,
        )
        doc.line("原帧测量沿用来源记录的原子顺序。未定义角在对照 CSV 中留空，不能按零处理。", "small")
    links = {
        "input/snapshot.json": "计算条件与来源",
        "input/frames.xyz": "刚性平移轨迹 XYZ" if scan else "本批计算坐标",
        "records/frames.json": "逐帧原始记录",
        "comparison/s1-xtb-batch.csv": "比较表 CSV",
        "comparison/s1-xtb-batch-lowest.xyz": "最低能输入帧 XYZ",
    }
    if scan:
        links["input/original.xyz"] = "两片段原始 XYZ"
        links["records/distance.json"] = "距离与受力明细"
    if stored:
        links["records/trajectory-comparison.csv"] = "原始帧与固定单点对照 CSV"
        links["records/trajectory.json"] = "逐帧对应记录"
    prefix = f"results/{result['run_id']}/xtb-batch/"
    paths = {f["path"] for f in files if f.get("run_id") == result["run_id"]}
    doc.links([(prefix + path, label) for path, label in links.items() if prefix + path in paths])


def torsion_snapshot(doc, origin):
    doc.line("松弛起点来源 · 刚性扭转扫描", "h3")
    axis = "–".join(map(str, origin["atoms"]))
    doc.line(
        f"原 RDKit 运行 {origin['source_run_id']} · 代表 {origin['rank']}（ID {origin['rdkit_id']}）。"
        f"扫描 {origin['scan_run_id']} · MolWeave {origin['scan_version']} · {origin['recorded_at']}。"
    )
    doc.table(
        ["四原子编号", "扫描点", "目标角 / °", "实测角 / °", "原单点 / Eh", "原批相对能 / kJ/mol"],
        [
            [
                axis,
                f"{origin['position']} / 12",
                origin["target_deg"],
                origin["actual_deg"],
                display_value(origin["energy_eh"]),
                display_value(origin["relative_kj_mol"]),
            ]
        ],
    )
    doc.line(
        f"GFN2-xTB 气相刚性单点 · tblite {origin['xtb_version']}。相对能以原 12 点中最低的未舍入值为零。"
        f"{origin['snapshot']}本项目未复制其他扫描点，松弛另行评估起点。"
    )
    doc.line(f"原帧 XYZ 的 SHA-256 为 {origin['xyz_sha256']}。", "small")
    doc.links(
        [
            ("structures/scan/point.json", "建项时来源快照"),
            ("structures/s1/s1-original.xyz", "原帧 XYZ"),
        ]
    )


def torsion_endpoints(doc, change):
    def angle(value):
        return "未定义" if value is None else f"{value:z.6f}"

    doc.line("同一轮无约束松弛 · 初末对照", "h4")
    doc.table(
        [
            "四原子编号",
            "初角 / °",
            "末角 / °",
            "最短变化 / °",
            "起点 / Eh",
            "末态 / Eh",
            "能差 / kJ/mol",
        ],
        [
            [
                "–".join(map(str, change["atoms"])),
                angle(change["start_deg"]),
                angle(change["end_deg"]),
                angle(change["delta_deg"]),
                display_value(change["start_energy_eh"]),
                display_value(change["end_energy_eh"]),
                display_value(change["delta_kj_mol"]),
            ]
        ],
    )
    doc.line(
        f"来源为扫描 {change['scan_run_id']} 的第 {change['position']} 点。角变化按末减初折回 [−180°, 180°)，"
        "正负号只表示两端的最短差，不代表实际转动路径。"
        f"本轮两端使用同一精度的气相 GFN2-xTB（tblite {change['xtb_version']}），"
        f"末态减起点，1 Eh ≈ {change['kj_mol_per_eh']:.5f} kJ/mol。{torsion_followup.LIMIT}"
    )
    doc.items(change["warnings"])


def relaxation_details(doc, result, files):
    start = "项目已准备的原始结构"
    if result["start_source"] == "batch":
        start = (
            f"批次 {result['source_run_id']} 的第 {result['frame_index']} 帧"
            f"（原来源序号 {result['source_index']}）"
        )
    elif result["start_source"] == "relaxed":
        start = f"标准松弛记录 {result['source_run_id']} 的已收敛末态"
    doc.line(f"起点为{start}。共 {result['atom_count']} 个原子，总电荷 {result['charge']:+d}，单重态。")
    doc.line(f"起点 XYZ 的 SHA-256 为 {result['start_sha256']}。", "small")
    level = "精细" if result.get("precision") == "tight" else "标准"
    doc.line(
        f"{level}松弛 · tblite 电子精度参数 accuracy = {result.get('accuracy', 0.1)}。"
        f"终止状态为 {result['termination']}。能量变化仅相对于本次档位下重新计算的起点。"
    )
    ok = result["status"] == "success"
    doc.table(
        ["优化器", "电子自洽", "局部几何", "接受步数 / 上限", "评估次数 / 上限", "总时限"],
        [
            [
                result["optimizer"],
                "通过" if result["electronic_converged"] else "未确认",
                "达到力阈值" if ok else "未收敛",
                f"{result['steps']} / {result['max_steps']}",
                f"{result['evaluations']} / {result['max_evaluations']}",
                f"{result['timeout']} s",
            ]
        ],
    )
    doc.line(
        f"所有原子均可移动。几何判据为最大原子力矢量模长不超过 {result['force_threshold_eh_bohr']:.5f} Eh/bohr。"
        "轨迹仅记录起点和接受步，评估次数还包括回溯试探。松弛步骤本身未计算频率，不能据此断定极小值或自由能。"
        "所选方案的文献仅支持已标明的步骤，不能直接作为本次优化的证据。"
    )
    if not ok:
        doc.line("本次未得到可复用的收敛结构。末次可用点仅供排查，不能作为优化终态。", "aside")
    prefix = f"results/{result['run_id']}/xtb-relax/"
    paths = {f["path"] for f in files if f.get("run_id") == result["run_id"]}
    links = {
        "input/snapshot.json": "起点与计算条件",
        "input/start.xyz": "起点 XYZ",
        "analysis/trajectory.csv": "逐步数据 CSV",
        "analysis/trajectory.xyz": "已接受轨迹 XYZ",
        "records/relaxation.json": "逐原子力与完整记录",
        "output/s1-xtb-relax.out": "原始输出",
    }
    if ok:
        links["analysis/relaxed.xyz"] = "局部收敛结构 XYZ"
        if "torsion_change" in result:
            torsion_endpoints(doc, result["torsion_change"])
            links["torsion/change.json"] = "本轮二面角与能差原值"
    else:
        links["analysis/last.xyz"] = "末次可用点 XYZ（未收敛）"
    doc.links([(prefix + path, label) for path, label in links.items() if prefix + path in paths])


def frequency_details(doc, result, files):
    level = "精细" if result.get("source_precision") == "tight" else "标准"
    threshold = result.get("source_force_threshold_eh_bohr", relaxation.FORCE_THRESHOLD)
    doc.line(
        f"来自{level}松弛记录 {result['source_run_id']} 的末态。{result['atom_count']} 个原子，"
        f"总电荷 {result['charge']:+d}，气相单重态。原松弛最大原子力为 "
        f"{display_value(result['source_max_force_eh_bohr'])} Eh/bohr，原力阈值为 {threshold:.5f} Eh/bohr。"
    )
    doc.line(f"中心 XYZ 的 SHA-256 为 {result['geometry_sha256']}。", "small")
    doc.line(
        "频率任务用 accuracy = 0.0001 独立复查中心最大原子力，阈值为 0.0005 Eh/bohr。"
        "以两组位移对解析梯度作中心差分，按天然元素标准原子量对 Hessian 作质量加权。"
        f"共评估 {result['evaluations']} / {result['max_evaluations']} 次，限时 {result['timeout']} 秒。"
        "方案文献仅支持已注明的步骤，不自动证明本次频率核验。"
    )
    if result["status"] == "success":
        shape = "线性" if result["linear"] else "非线性"
        doc.line(
            f"按{shape}末态投影去除 {result['rigid_modes']} 个整体平移与转动自由度。"
            "下表波数及绝对差的单位均为 cm⁻¹。负波数表示虚频，需核对负曲率方向及残余力。"
            "两组数值分别从小到大排序，简并或换序时同一行可能对应不同振型。"
        )
        rows = []
        for mode in result["modes"]:
            f = mode["frequency_cm1"]
            flags = []
            if f < 0:
                flags.append("负曲率")
            if abs(f) < 100:
                flags.append("低频")
            if mode["uncertain"]:
                flags.append("待复核")
            rows.append(
                [
                    mode["index"],
                    display_value(f),
                    display_value(mode["check_frequency_cm1"]),
                    display_value(mode["delta_cm1"]),
                    "、".join(flags) or "—",
                ]
            )
        doc.table(["模式", "主值 · 0.005 Å", "对照 · 0.010 Å", "绝对差", "提示"], rows)
        doc.line(
            "任一波数的绝对值小于 100、两值异号或含零、绝对差超过 5 与主值绝对值 1% 中的较大者，"
            "均标为待复核。该差值只反映步长敏感性。低频按主值计数，可与负曲率重叠。",
            "small",
        )
        doc.line(
            "在工作台选择振型可下载方向图、多帧 XYZ 和 VMD 脚本，或沿正负方向分别建立独立草稿。"
            "局部曲率不能独立确认极小值、过渡态或速率。"
            + (
                "同次梯度输出含分子总偶极（e·bohr）。可在「红外棒谱」复核电偶极近似下的相对红外强度和近简并组和，不能直接指认实验峰。"
                if result.get("infrared") is True
                else "本次没有计算红外强度。"
            ),
            "aside",
        )
    else:
        doc.line(f"终止状态为 {result['termination']}。双步长核验未完成，不提供频率表或振型。", "aside")
        if result.get("max_force_eh_bohr") is not None:
            doc.line(f"中心复核最大原子力为 {display_value(result['max_force_eh_bohr'])} Eh/bohr。")
    prefix = f"results/{result['run_id']}/xtb-frequencies/"
    paths = {f["path"] for f in files if f.get("run_id") == result["run_id"]}
    links = {
        "input/geometry.xyz": "中心几何 XYZ",
        "input/snapshot.json": "来源与假设",
        "analysis/modes.csv": "波数比较 CSV",
        "analysis/mode-vectors.csv": "笛卡尔方向 CSV",
        "records/frequencies.json": "完整数值记录",
        "output/s1-xtb-frequencies-job.json": "复算输入",
        "output/s1-xtb-frequencies.out": "原始梯度",
        "output/s1-xtb-frequencies-hessian.json": "两组 Hessian",
        "analysis/s1-frequencies-status.txt": "核验说明",
    }
    doc.links([(prefix + path, label) for path, label in links.items() if prefix + path in paths])


def system_table(doc, p):
    doc.line("02　体系与起始结构", "h2")
    structures = {s["id"]: s for s in p["structures"]}
    doc.table(
        ["体系", "角色", "格式", "电荷", "多重度", "原子数"],
        [
            [
                s["name"],
                s["role"],
                s["format"],
                s["charge"],
                s["multiplicity"],
                len(structures[s["id"]]["atoms"]) if s["id"] in structures else "无几何",
            ]
            for s in p["systems"]
        ],
    )


def result_heading(doc, i, result):
    origin = RUN_NAMES[result["source"]]
    if result["source"] == "import":
        origin += " · " + result["engine"]
    status = COMPARISON if result.get("comparison") else STATUS[result["status"]]
    doc.line(f"{i:02}　{origin} · {result['system_id']} · {status}", "h3")
    doc.line(
        f"{result.get('method') or '方法未识别'} / {result.get('basis') or '基组未识别'}"
        f" · {result['recorded_at']} · {result['run_id']}",
        "small",
    )


def introduction(p, plan, refs, time, version=__version__):
    doc = Document(p["name"], version)
    doc.line(p["direction"])
    doc.line(f"导出于 {time} · 项目 {p['id']} · 溶剂 {p['solvent'] or '未指定'}", "small")
    availability = "已具备方案输入条件" if plan["ready"] else "仅供规划，须补足条件"
    trajectories = sum(r["source"] == "trajectory" for r in p["results"])
    imports = sum(r["source"] == "import" for r in p["results"])
    comparisons = sum(bool(r.get("comparison")) for r in p["results"])
    doc.line(
        f"{availability}。本机计算记录 {len(p['results']) - imports - trajectories} 条，"
        f"关联日志 {imports - comparisons} 条，独立外部对照 {comparisons} 条，"
        f"多帧统计 {trajectories} 条，已选择文献 {len(refs)} 篇。",
        "aside",
    )
    doc.line("01　所选分析方案", "h2")
    doc.line(plan["title"], "h3")
    doc.line(plan["summary"])
    doc.table(["方法", "基组或表示", "相对成本"], [[plan["method"], plan["basis"], plan["cost"]]])
    return doc


def reference_note(window):
    day = window["as_of"]
    return (
        f"文献核对日 {day}（生成报告时的本机日期）。严格引用的发表范围为 "
        f"{window['window_start']} 至 {day}，含首尾两天，须有完整发表日。"
        "历史检索沿用当时的起止日期。跨日重开时，严格引用资格可能变化。"
    )


def documents(
    p,
    plan,
    refs,
    time,
    source_files,
    endnote,
    bibliography=(),
    *,
    csl_counts=None,
    lines=None,
    conformers=(),
    gaussian_reviews=(),
    torsions=(),
    media_runs=(),
    frontiers=(),
    surfaces=(),
    basis_runs=(),
):
    def csl_link(kind):
        if not csl_counts or kind not in csl_counts:
            return []
        label = f"{records.CSL_LIBRARIES[kind]} · CSL-JSON（{csl_counts[kind]} 条）"
        return [(records.csl_path(kind), label)]

    doc = introduction(p, plan, refs, time)
    doc.line(plan["rationale"])
    doc.items(plan["tradeoffs"])
    if plan["id"] == neutral_cp.PLAN:
        doc.line("双中性片段 · 气相固定几何", "h3")
        doc.table(
            ["片段", "全局原子编号", "电荷", "多重度", "电子数"],
            [
                [
                    f["label"],
                    "、".join(map(str, f["atoms"])),
                    f["charge"],
                    f["multiplicity"],
                    f["electrons"],
                ]
                for f in plan["cp_fragments"]
            ],
        )
        doc.links([(neutral_cp.INPUT, "PySCF 五点固定几何任务 JSON")])
    if plan["id"] in lithium.PLANS:
        sources = [("PBE0 杂化泛函", "10.1063/1.478522"), ("def2 基组系列", "10.1039/B508541A")]
        if plan["id"] == lithium.CP:
            doc.table(
                ["拟用片段", "原始序号", "电荷", "多重度", "电子数"],
                [
                    [
                        label,
                        "、".join(map(str, f["atoms"])),
                        f["charge"],
                        f["multiplicity"],
                        f["electrons"],
                    ]
                    for label, f in zip(("A · Li⁺", "B · 其余全部"), plan["cp_fragments"], strict=True)
                ],
            )
            sources.append(("Boys–Bernardi 反平衡校正", "10.1080/00268977000101561"))
        doc.line("方法与基组出处 · 不计入近两年严格文献", "h3")
        doc.entries(
            [
                (title, "仅说明方法来源，点击 DOI 将联网。", list(article_links({"doi": doi})))
                for title, doi in sources
            ]
        )
        doc.links([(f"inputs/{plan['id']}/{lithium.JOB}", "PySCF 固定几何任务 JSON")])
    doc.line("操作顺序与核验要点", "h3")
    doc.items(plan["steps"], ordered=True)
    if plan["warnings"] or p["warnings"]:
        doc.line("边界与待核事项", "h3")
        doc.items(list(dict.fromkeys(plan["warnings"] + p["warnings"])))
    others = [q for q in p["plans"] if q["id"] != plan["id"]]
    if others:
        doc.line("备选方案对照", "h3")
        doc.table(
            ["方案", "方法", "基组", "成本", "主要取舍"],
            [
                [q["title"], q["method"], q["basis"], q["cost"], " ".join(q["tradeoffs"])]
                for q in others
            ],
        )
    system_table(doc, p)
    for s in p["systems"]:
        if s["format"] == "description":
            doc.line(s["text"])
    doc.links(source_files)
    if "sdf_group" in p:
        sdf_summary(doc, p["sdf_group"])
    if "frame_origin" in p:
        original_frame(doc, p["frame_origin"])
    if "torsion_origin" in p:
        torsion_snapshot(doc, p["torsion_origin"])
    for fig in p["figures"]:
        if fig["scope"] == "structure":
            doc.figure(fig)
    doc.line("03　计算与图像", "h2")
    if not p["results"] and not media_runs and not frontiers and not surfaces and not basis_runs:
        doc.line(
            "尚无计算记录。结构图、距离和角度来自输入或生成的初猜，不能证明已收敛或能量稳定。", "aside"
        )
    elif any(row.get("comparison") for row in p["results"]):
        doc.line(
            "标记为外部对照的图表按日志原方法与基组生成，不计作所选方案的结果。下方文献仅对应所选方案。",
            "aside",
        )
    measured_runs = set()
    for i, result in enumerate(p["results"], 1):
        result_heading(doc, i, result)
        if result["source"] == solvation.ENGINE:
            solvation_details(doc, result, p["files"])
            doc.items([w for w in result["warnings"] if w != solvation.ORIENTATION])
            continue
        doc.line(result["summary"])
        if "sdf_positions" in result:
            doc.line(
                "本次来自已核对的 SDF 构型组。按本次帧序对应原条号 "
                + "、".join(map(str, result["sdf_positions"]))
                + "。"
            )
        if result["values"]:
            doc.table(
                ["量", "数值", "单位"],
                [[x["label"], display_value(x["value"]), x["unit"]] for x in result["values"]],
            )
            doc.line("表中小数最多显示 9 位有效数字。原始数值见项目快照。", "small")
        if plan["id"] == neutral_cp.PLAN:
            neutral_report.describe(doc, result)
        elif plan["id"] == lithium.PLAN:
            lithium_details(doc, result, p["files"])
        elif result["source"] == "pyscf" and plan["id"] in difference.PLANS:
            if plan["id"] == lithium.CP:
                lithium_cp_details(doc, result, p["files"])
            difference_details(doc, result)
            if lines and result.get("run_id") in lines:
                difference_line.describe(doc, lines[result["run_id"]])
        elif result["source"] == "xtb-batch":
            batch_table(doc, result, p["files"])
        elif result["source"] == "xtb-relax":
            relaxation_details(doc, result, p["files"])
        elif result["source"] == "xtb-frequencies":
            frequency_details(doc, result, p["files"])
        elif result["source"] == "trajectory" and result.get("measurements"):
            measurement_table(doc, result, p["files"])
            measured_runs.add(result["run_id"])
            for fig in p["figures"]:
                if fig.get("run_id") == result["run_id"]:
                    doc.figure(fig)
        doc.items(result.get("warnings", []))
    conformer_report.section(doc, conformers)
    gaussian_report.section(doc, gaussian_reviews)
    torsion_report.section(doc, torsions)
    media_export.section(doc, media_runs)
    frontier_export.section(doc, frontiers)
    esp_export.section(doc, surfaces)
    li_basis_export.section(doc, basis_runs)
    for view in p.get("geometry_views", []):
        g = view["geometry"]
        rid = view["run_id"]
        measured_runs.add(rid)
        renderer = {"local": "内置", "pymol": "PyMOL 与内置", "vmd": "VMD 与内置"}[view["renderer"]]
        doc.line(f"已计算构型 · {g['label']} · {renderer}出图", "h3")
        doc.line(f"来源运行 {g['source_run_id']} · {g['recorded_at']} · {g['method']} / {g['basis']}")
        doc.line(
            f"{g['atom_count']} 个原子 · 电荷 {g['charge']:+d} · 多重度 {g['multiplicity']} · "
            f"能量 {g['energy']:.12g} {g['energy_unit']}。本次出图未加载任何网格。"
        )
        doc.line(f"出图 {rid} · {view['recorded_at']} · 构型 XYZ SHA-256 {g['xyz_sha256']}", "small")
        doc.items(view["warnings"])
        doc.links([(f["path"], f["label"]) for f in p["files"] if f.get("run_id") == rid])
        for fig in p["figures"]:
            if fig.get("run_id") == rid:
                doc.figure(fig)
    for fig in p["figures"]:
        if fig["scope"] != "structure" and fig["run_id"] not in measured_runs:
            doc.line("关联记录 " + fig["run_id"], "small")
            doc.figure(fig)
    doc.line("04　文献与分区证据", "h2")
    doc.line(reference_note(p["reference_window"]), "small")
    scope = p["reference_filter"]
    label = "JCR JIF" if scope["scheme"] == "jcr" else "中科院大类"
    doc.line(f"筛选条件为 {label} {' / '.join(scope['ranks'])}。{RANK_NOTE}")
    if not refs:
        doc.line("没有已勾选且符合条件的文献。未生成正式参考文献题录。", "aside")
    else:
        doc.line("点击 DOI 或 PMC 原文将联网并在新页中打开。可展开每条的完整核查依据。", "small")
    for n, ref in enumerate(refs, 1):
        doc.line(f"{n:02}　{ref['title']}", "h3")
        doc.citation(ref, scope)
    doc.links([(path, "EndNote · " + path) for path in endnote] + csl_link("references"))
    if bibliography:
        doc.line(f"普通书目 · {len(bibliography)} 条", "h3")
        doc.line(
            "这是另行勾选的阅读清单，可含较早、无 DOI、未分区或未核实的题录。请与正式参考文献分库导入。",
            "aside",
        )
        if not refs and any(ref.get("doi") for ref in bibliography):
            doc.line("点击 DOI 或 PMC 原文将联网并在新页中打开。", "small")
        doc.entries(reading_item(ref) for ref in bibliography)
        doc.links(
            [
                ("bibliography/bibliography.ris", "普通书目 · RIS"),
                ("bibliography/bibliography.enw", "普通书目 · ENW"),
                *csl_link("bibliography"),
                ("bibliography/records.json", "题录详情与来源"),
            ]
        )
    if history := p.get("search_history"):
        doc.line("检索与导入记录", "h3")
        doc.entries(history_item(hit) for hit in history)
        if any(hit.get("include_partial_dates") is True for hit in history):
            doc.line(
                "国内专查只筛选上游返回的本页。边界候选只有年或年月，所代表的全年或整月与检索期"
                "仅部分重叠。请核对原始发表日，不能据此确认严格引用。通用入口规则不变。",
                "small",
            )
        doc.line(
            "各入口条数按本次保留的题录统计，来源间可能重复。新增数为去重后的增量，包含未核实项。"
            "超时或未发送不能当作零命中。实际查询参数与各来源返回状态见检索记录。",
            "small",
        )
        doc.links([("metadata/searches.json", "检索记录与参数")])
        if any("return_id" in hit for hit in history):
            doc.line(
                "按检索记录序号查当次保留的题名、来源位置与题名命中词。相同 DOI 可重复出现，无 DOI 逐条计，"
                "不按相似题名判为同一篇。题名命中不能证明原文采用该方法。旧记录无逐次清单时不推测。",
                "small",
            )
            doc.links([(search_returns.FILE, "各次主题检索返回清单（JSON）")])
    if p["candidate_count"]:
        doc.line("待核实候选", "h3")
        doc.line(
            f"共 {p['candidate_count']} 条未满足正式引用条件的候选。可与普通书目重叠，未写入正式题录。",
            "aside",
        )
        if csl_counts and "candidates" in csl_counts:
            doc.line("CSL-JSON 仅含题录完整的候选。完整清单另见 CSV 和来源 JSON。", "small")
        doc.links(
            [
                ("candidates/candidates.csv", "候选清单（CSV）"),
                ("candidates/candidates.json", "候选来源及核查状态（JSON）"),
                *csl_link("candidates"),
            ]
        )
    doc.line("05　输入输出与追溯", "h2")
    doc.line("请完整解压后使用相对路径。原始结构、日志、检索词和核对记录可能含敏感信息，分享前请检查。")
    doc.links(
        [(f["path"], f"{f['label']} · {f['path']}") for f in p["files"]]
        + [
            ("metadata/project.json", "项目快照"),
            ("metadata/evidence.json", "所选文献证据"),
            ("manifest.json", "内容清单"),
            ("SHA256SUMS", "文件校验值"),
        ]
    )
    doc.line("软件来源与许可", "h3")
    doc.line(f"{NAME} {__version__} · {CREDIT} · {SOURCE}")
    doc.line(
        f"{TERMS} 公开报告、研究或演示请注明软件来源。研究者输入和输出不因使用归属本项目。", "small"
    )
    credit = software_citation()
    doc.line(credit["zh"])
    doc.line(credit["en"])
    doc.line("软件引文单独存放，不计入方法文献、分区证据或普通书目。", "small")
    doc.links(
        [
            ("software/ATTRIBUTION.txt", "中英文署名"),
            *(
                (f"software/{name}", "软件引文 · " + ("BibTeX" if ext == "bib" else ext.upper()))
                for ext, name in DOWNLOADS.items()
            ),
            ("NOTICE", "软件来源与署名示例"),
            ("LICENSE", "非商业使用与来源署名许可"),
        ]
    )
    return doc.finish()


def snapshot(p, refs, time, *, as_of=None):
    data = project_fields(p)
    # Parent project identity is only a local navigation hint.
    if data.pop("model_origin", None) is not None:
        data["events"] = [
            {k: v for k, v in event.items() if k not in {"model_origin_sha256", "model_point_sha256"}}
            for event in data["events"]
        ]
    # Only the explicitly selected ordinary rows are written under bibliography/.
    data.pop("curated", None)
    # Crystal experiments have independent verification and downloads.
    data.pop("grid_runs", None)
    data.pop("kpoint_runs", None)
    data.pop("volume_runs", None)
    data.pop("xrd_runs", None)
    data.update(
        literature=refs,
        reference_window=reference_day.window(as_of or reference_day.current()),
        candidate_count=len(records.unverified(p)),
        retrieved_count=len(p["literature"]),
        exported_at=time,
        exported_by_version=__version__,
    )
    for key in ("files", "figures"):
        data[key] = [{k: v for k, v in item.items() if k not in {"url", "bundle"}} for item in p[key]]
    return data


def verified_records(store, p):
    """Replay the same scientific evidence for a full report or its editable synopsis."""
    plan = selected(p)
    frame_origin.verify(store, p)
    sdf_origin.verify(store, p)
    lithium.verify_project(store, p)
    neutral_cp.verify_project(store, p)
    torsion_followup.verify_project(store, p, replay=False)
    geometry_views.verify(store, p)
    conformers = [r for r, _ in conformer_records.verified(store, p)]
    gaussian_reviews = [r for r, _ in gaussian_records.verified(store, p)]
    torsions = [r for r, _ in torsion_records.verified(store, p)]
    media = media_records.verified(store, p)
    frontiers = frontier_records.verified(store, p)
    surfaces = frontier_records.verified(store, p, field=frontier_records.ESP)
    basis_runs = frontier_records.verified(store, p, field=frontier_records.LI_BASIS)
    lines = difference.report_lines(store, p)
    measurements.verify(store, p, plan)
    for row in p["results"]:
        if solvation.ENGINE in (plan["id"], row.get("source"), row.get("plan_id"), row.get("engine")):
            solvation.verified(store, p, row)
        elif row["source"] == "xtb-batch" or row.get("batch_source") in ("distance", "trajectory"):
            batches.replay(store, p, row)
        elif row["source"] == frequencies.ENGINE and row["status"] == "success":
            frequencies.verified(store, p, RelaxStructure(plan_id=plan["id"], run_id=row["run_id"]))
        elif row["source"] == "xtb-relax" and row["status"] == "success":
            relaxation.verified_xyz(store, p, RelaxStructure(plan_id=plan["id"], run_id=row["run_id"]))
    return conformers, gaussian_reviews, torsions, media, frontiers, surfaces, lines, basis_runs


def manifest(p, software, ordinary_count, csl_counts, line_count, paths):
    """One definition of the complete report inventory, based on its public snapshot."""
    return {
        "software": "MolWeave",
        "attribution": ATTRIBUTION,
        "software_citation_files": sorted(software),
        "version": p["exported_by_version"],
        "created_at": p["exported_at"],
        "project_id": p["id"],
        "plan_id": p["selected_plan_id"],
        "ranking_filter": p["reference_filter"],
        "reference_count": len(p["literature"]),
        "bibliography_count": ordinary_count,
        "candidate_count": p["candidate_count"],
        "csl_counts": csl_counts,
        "search_count": len(p.get("search_history", [])),
        "result_count": len(p["results"]),
        "geometry_view_count": len(p.get("geometry_views", [])),
        "conformer_batch_count": len(p.get("conformer_batches", [])),
        "gaussian_batch_count": len(p.get("gaussian_batches", [])),
        "torsion_batch_count": len(p.get("torsion_batches", [])),
        "torsion_point_count": int("torsion_origin" in p),
        "torsion_change_count": sum("torsion_change" in r for r in p["results"]),
        "pyscf_line_count": line_count,
        "pyscf_difference_count": sum("density_difference" in r for r in p["results"]),
        "trajectory_count": sum(r["source"] == "trajectory" for r in p["results"]),
        **({"frame_origin_sha256": p["frame_origin"]["origin_sha256"]} if "frame_origin" in p else {}),
        **(
            {
                "sdf_frame_count": p["sdf_group"]["frame_count"],
                "sdf_group_sha256": p["sdf_group"]["group_sha256"],
            }
            if "sdf_group" in p
            else {}
        ),
        "trajectory_measurement_count": sum(len(r.get("measurements", [])) for r in p["results"]),
        "xtb_alpb_count": sum(r["source"] == solvation.ENGINE for r in p["results"]),
        "xtb_media_count": len(p.get("media_runs", [])),
        **({"li_basis_count": len(p["li_basis_runs"])} if p.get("li_basis_runs") else {}),
        **({"esp_count": len(p.get("esp_runs", []))} if p.get("esp_runs") else {}),
        **({"frontier_count": len(p.get("frontier_runs", []))} if p.get("frontier_runs") else {}),
        "xtb_batch_count": sum(r["source"] == "xtb-batch" for r in p["results"]),
        "xtb_trajectory_batch_count": sum(
            r["source"] == "xtb-batch" and r.get("batch_source") == "trajectory" for r in p["results"]
        ),
        "xtb_distance_count": sum(
            r["source"] == "xtb-batch" and r.get("batch_source") == "distance" for r in p["results"]
        ),
        "xtb_relax_count": sum(r["source"] == "xtb-relax" for r in p["results"]),
        "xtb_tight_count": sum(
            r["source"] == "xtb-relax" and r.get("precision") == "tight" for r in p["results"]
        ),
        "xtb_refinement_count": sum(
            r["source"] == "xtb-relax" and r.get("start_source") == "relaxed" for r in p["results"]
        ),
        "xtb_frequencies_count": sum(r["source"] == frequencies.ENGINE for r in p["results"]),
        "xtb_frame_count": sum(r["frame_count"] for r in p["results"] if r["source"] == "xtb-batch"),
        "comparison_count": sum(bool(r.get("comparison")) for r in p["results"]),
        "files": sorted(paths),
    }


def make_archive(store, p):
    """Never zip a whole directory. Re-validate the recorded selection and every declared file."""
    day = reference_day.current()
    plan = selected(p)
    conformers, gaussian_reviews, torsions, media, frontiers, surfaces, lines, basis_runs = (
        verified_records(store, p)
    )
    time = timestamp()
    p = reference_state(p, as_of=day)
    refs = matching_references(p)
    reading = records.selected_bibliography(p)
    data = snapshot(p, refs, time, as_of=day)
    destination = store.exports(p["id"])
    key = uid()
    software = {f"software/{name}": content for name, content in software_files().items()}
    files = {
        **notices(),
        **software,
        **search_returns.archive(p),
        "metadata/project.json": encode(data),
        "metadata/evidence.json": encode(refs),
    }
    if pending := records.unverified(p):
        files["candidates/candidates.csv"] = records.candidate_csv(pending)
        files["candidates/candidates.json"] = encode(pending)
    csl_counts = {}
    for kind, rows in (("references", refs), ("bibliography", reading), ("candidates", pending)):
        if rows and (content := literature.export_csl(rows, kind=kind)):
            files[records.csl_path(kind)] = content
            csl_counts[kind] = len(json.loads(content))
    if searches := p.get("search_history"):
        files["metadata/searches.json"] = encode(searches)
    for series, originals in media:
        for path, content in media_export.files(series, originals, "gas").items():
            files[f"media/{series['run_id']}/{path}"] = content
    for v, originals in basis_runs:
        for name, content in li_basis_export.files(v, originals).items():
            files[f"li_basis/{v['run_id']}/{name}"] = content
    for v, originals in frontiers:
        for name, content in frontier_export.files(v, originals).items():
            files[f"frontier/{v['run_id']}/{name}"] = content
    for v, originals in surfaces:
        for name, content in esp_export.files(v, originals).items():
            files[f"esp/{v['run_id']}/{name}"] = content
    source_links = []
    for s in p["systems"]:
        path = f"source/{s['id']}.{SUFFIX[s['format']]}"
        files[path] = s["text"].encode("utf-8")
        source_links.append((path, f"{s['name']} · {path}"))
    output = destination / (key + ".zip")
    with TemporaryDirectory(dir=destination) as work:
        tmp = Path(work)
        names = []
        if refs:
            info = literature.export_endnote(refs, tmp)
            for item in info["files"]:
                path = safe_path(tmp, item["path"])
                name = "references/" + item["path"]
                files[name] = path.read_bytes()
                names.append(name)
            if not {".ris", ".enw"} <= {Path(n).suffix.lower() for n in names}:
                raise RuntimeError("文献格式不完整，未保存报告")
        else:
            files["references/README.txt"] = "没有已选择且通过筛选的文献，未生成题录文件。\n".encode()
        if reading:
            files["bibliography/records.json"] = encode(reading)
            for path, content in records.bibliography_files(reading, tmp).items():
                files["bibliography/" + path] = content
        for result in p["results"]:
            if "density_difference" in result:
                files.update(difference_line.files(lines[result["run_id"]], result))
        files.update(
            documents(
                data,
                plan,
                refs,
                time,
                source_links,
                names,
                reading,
                csl_counts=csl_counts,
                lines=lines,
                conformers=conformers,
                gaussian_reviews=gaussian_reviews,
                torsions=torsions,
                media_runs=[v for v, _ in media],
                frontiers=[v for v, _ in frontiers],
                surfaces=[v for v, _ in surfaces],
                basis_runs=[v for v, _ in basis_runs],
            )
        )
        temporary = tmp / "report.zip"
        checks = {}
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
            for f in data["files"]:
                # Find the internal bundle only via the server manifest.
                item = next(x for x in p["files"] if x["id"] == f["id"])
                path = store.file(p, item)
                z.write(path, f["path"])
                checks[f["path"]] = f["sha256"]
            files["manifest.json"] = encode(
                manifest(
                    data,
                    software,
                    len(reading),
                    csl_counts,
                    len(lines),
                    [*checks, *files, "manifest.json", "SHA256SUMS"],
                )
            )
            for name, content in files.items():
                z.writestr(name, content)
                checks[name] = hashlib.sha256(content).hexdigest()
            z.writestr("SHA256SUMS", "".join(f"{checks[k]}  {k}\n" for k in sorted(checks)).encode())
        os.replace(temporary, output)
    return key
