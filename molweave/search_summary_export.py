"""Fixed, offline review tables for a complete selection of article-search pages."""

import csv
import io
import unicodedata
from hashlib import sha256

from . import __version__, attribution, review_archive
from .literature.records import LABELS
from .storage import Conflict, encode

_FORMAT = "molweave.search-summary.v1"
MAX_DOCUMENT = 16 * 1024**2
_STATES = {
    "ok": "有返回",
    "empty": "本页无保留项",
    "partial": "部分可用",
    "timeout": "超时",
    "error": "失败",
    "rate_limited": "限流",
    "auth_error": "授权不足",
    "skipped": "未发送",
}
_README = """机理谱 · 多轮检索汇总
本包覆盖确认时所选的全部轮次，包括无保留位置的页。页面临时筛选、当前文库及普通书目勾选没有参与导出。
包含公开查询词、日期、页码与保留的题录信息。分享前请检查这些内容及各来源的使用条款。软件许可不授予第三方资料使用权。

核对顺序
1. rounds.csv 按项目历史原编号排列。首次指此前所选轮次未见，累计从所选最早一轮算起，独有指只在这一轮出现。
2. sources.csv 按轮、按入口列出本页保留的位置及状态。公开词按原顺序列出，国内入口的主题词可能已排除刊名或刊号。状态描述各次请求，部分可用也可能源于题录不完整。未选择的入口不列出。
3. occurrences.csv 每行一个保留位置。按汇总序号查同一 DOI 的各次原题名，按原编号和入口回查原页。页内位置空白表示未记录。日期保留原精度，日期不确定指与指定日期范围仅部分重叠。
4. summary.json 为完整数值与原题名，含按入口和上游分别统计的 sources 与 upstreams。各自的 DOI 和轮数已去重，statuses 按请求计。空页或失败也计为所选轮次。共同出现指至少两轮，每轮都有另计。题名有别只比较非空原题名，不判哪一版正确。
5. 表格采用 UTF-8 BOM。导入表格软件时请按文本读取 DOI、刊号、题名和日期，可能被当作公式的单元格前加英文单引号，原值见 JSON。SHA256SUMS 覆盖除自身外的文件，只核对包内一致性，不验证上游真实性。

这里不提供引文文件。需要 EndNote 时回到项目，逐条查看题录、补全必要字段，确认普通书目选集后另导出 ENW 或 RIS。
"""


def document(summary, *, version=__version__):
    """Serialize before adding navigation fields. Never take a project or request as input."""
    raw = encode(
        {
            "format": _FORMAT,
            "software": attribution.ATTRIBUTION,
            "version": version,
            "status_labels": _STATES,
            "source_labels": {row["source"]: LABELS[row["source"]] for row in summary["sources"]},
            **summary,
        }
    )
    if len(raw) > MAX_DOCUMENT:
        raise Conflict("多轮汇总超过 16 MiB，请减少轮次并分批核对。")
    return raw


def _cell(value):
    if isinstance(value, str) and unicodedata.normalize("NFKC", value).lstrip().startswith(
        ("=", "+", "-", "@")
    ):
        return "'" + value
    return "是" if value is True else "否" if value is False else value


def csv_table(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header.split())
    writer.writerows([_cell(value) for value in row] for row in rows)
    return stream.getvalue().encode("utf-8-sig")


def files_for_review(summary, document_bytes):
    pages = summary["rounds"]
    files = {
        "summary.json": document_bytes,
        "README.txt": (
            _README
            + "\n"
            + "\n".join(summary["warnings"])
            + "\n\n"
            + attribution.CREDIT
            + "\n"
            + attribution.SOURCE
            + "\n"
            + attribution.TERMS
            + "\n"
        ).encode(),
        "rounds.csv": csv_table(
            "检索原编号 记录时间 公开词 起日 止日 页码 每路上限 ISSN 仅OpenAlex期刊论文和综述 纳入日期不确定 本机等待秒 保留位置 DOI数 首次DOI 累计DOI 本轮独有DOI 无DOI位置",
            (
                (
                    r["history_number"],
                    r["time"],
                    " · ".join(r["terms"]),
                    r["date_from"],
                    r["date_to"],
                    r["page"],
                    r["limit"],
                    r["journal_issn"],
                    r["openalex_journals_only"],
                    r["include_partial_dates"],
                    r["wait_seconds"],
                    r["occurrences"],
                    r["doi_count"],
                    r["new_dois"],
                    r["cumulative_dois"],
                    r["unique_dois"],
                    r["uncertain"],
                )
                for r in pages
            ),
        ),
        "sources.csv": csv_table(
            "检索原编号 页码 入口 上游 该路主题词 状态 保留位置 DOI数 无DOI位置",
            (
                (
                    r["history_number"],
                    r["page"],
                    LABELS[p["source"]],
                    LABELS[p["upstream"]],
                    " · ".join(p["topics"]),
                    _STATES[p["status"]],
                    p["count"],
                    p["doi_count"],
                    p["uncertain"],
                )
                for r in pages
                for p in r["providers"]
            ),
        ),
        "occurrences.csv": csv_table(
            "汇总序号 DOI 出现轮数 题名有别 检索原编号 入口 上游 页内位置 原题名 刊名 发表日期 日期不确定 题录不完整 当次字段冲突",
            (
                (
                    n,
                    row["doi"],
                    row["round_count"],
                    row["title_conflict"],
                    o["history_number"],
                    LABELS[o["source"]],
                    LABELS[o["upstream"]],
                    o["position"],
                    o["title"],
                    o["journal"],
                    o["date"],
                    o["partial_date"],
                    o["metadata_incomplete"],
                    o["metadata_conflict"],
                )
                for n, row in enumerate(summary["rows"], 1)
                for o in row["occurrences"]
            ),
        ),
    }
    return files


def download(summary, document_bytes):
    files = files_for_review(summary, document_bytes)
    return review_archive.review_zip(
        files, _FORMAT, summary_sha256=sha256(document_bytes).hexdigest(), counts=summary["counts"]
    )
