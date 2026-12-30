"""Explicit private handoff. Join to the public review tables only by summary row number."""

from hashlib import sha256

from . import __version__, review_archive, search_summary_export
from .literature.records import LABELS
from .storage import encode

FORMAT = "molweave.screening.v1"
STATES = {"unread": "未处理", "review": "待核", "keep": "拟保留", "exclude": "排除"}
REASONS = {
    "": "",
    "method": "方法或基组相关",
    "system": "体系不同",
    "metadata": "缺题录资料",
    "fulltext": "需原文核对",
    "goal": "目标不符",
    "other": "其他",
}
_NOTICE = (
    "本包包含个人筛读决定与理由。覆盖本批所有条目，含未处理，忽略页面筛选。分享前请核对公开检索条件、题录与个人选择。",
    "决定由阅读者填写。拟保留不代表已入选普通书目或严格引用，排除不表示研究无效。方法、基组和分区须独立核实。",
    "一条规范 DOI 对应一项决定。无 DOI 每个位置独立，无论题名是否相同。每项只表示这批清单中的判断。",
)


def _csv_row(item):
    occurrence = item["occurrences"][0]
    return (
        item["row_number"],
        STATES[item["status"]],
        REASONS[item["reason"]],
        item["doi"],
        "、".join(map(str, item["history_numbers"])),
        len(item["occurrences"]),
        item["title_conflict"],
        LABELS[occurrence["source"]],
        occurrence["position"],
        occurrence["title"],
    )


def files_for_review(summary, document, entries, counts, *, version=__version__):
    # Never pass a local row key, a ticket or the store's document to the writer.
    rows = [
        {**row, "row_number": number, "status": entry["status"], "reason": entry["reason"]}
        for number, (row, entry) in enumerate(zip(summary["rows"], entries, strict=True), 1)
    ]
    checksum = sha256(document).hexdigest()
    files = search_summary_export.files_for_review(summary, document)
    files["screening.json"] = encode(
        {
            "format": FORMAT,
            "version": version,
            "summary_sha256": checksum,
            "status_labels": STATES,
            "reason_labels": REASONS,
            "counts": counts,
            "search_counts": summary["counts"],
            "rounds": summary["rounds"],
            "rows": rows,
            "warnings": [*_NOTICE, *summary["warnings"]],
        }
    )
    files["screening.csv"] = search_summary_export.csv_table(
        "汇总序号 人工筛读 理由 DOI 检索原编号 保留位置数 题名有别 首次入口 首次页内位置 首次原题名",
        map(_csv_row, rows),
    )
    totals = "，".join(f"{label} {counts[k]}" for k, label in STATES.items())
    files["README.txt"] = (
        "机理谱 · 私人筛读核对包\n"
        f"本批 {len(rows)} 项。{totals}。\n"
        + "\n".join(_NOTICE)
        + "\n\n先看 screening.csv 的汇总序号、状态和理由，再按同一序号查 occurrences.csv 的全部原题名、来源与位置。"
        "首次题名只供定位。screening.json 保留各次题录，summary_sha256 对应本包未附加筛读的 summary.json。"
        "本包供核对，不用于自动回填。继续处理时请在原本机项目中重选同一批检索。\n\n"
    ).encode() + files["README.txt"]
    return files


def download(summary, document, entries, counts):
    files = files_for_review(summary, document, entries, counts)
    return review_archive.review_zip(
        files, FORMAT, summary_sha256=sha256(document).hexdigest(), counts=counts
    )
