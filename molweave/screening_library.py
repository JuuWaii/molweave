"""Read-only bridge from a verified private screening batch to an ordinary draft."""

from __future__ import annotations

import re
from collections import Counter

from . import curation, literature, records, search_returns
from .literature.export import bibliography_exportable
from .literature.online import doi_key
from .literature.records import _return_text
from .models import BIBLIOGRAPHY_LIMIT as LIMIT
from .storage import Conflict

KIND = "screening-library"
ACTIONS = ("/literature/screening/library/preview", "/literature/screening/library/add")
INVALID = "请核对当前草稿和拟保留行号，明确确认后再加入。"
MAX_BYTES = 1024**2
_STALE = "无法核对普通书目或原始来源。请保留草稿，刷新项目后重新核对。"
_CODES = (
    "available",
    "checked",
    "removed",
    "incomplete",
    "unmatched",
    "ambiguous",
    "conflict",
    "duplicate",
)
_BAD_DATA = (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError)


def _selection(current, ids):
    """Use the save boundary plus the common eligibility test of ENW, RIS and CSL."""
    selected = records.selected_bibliography({**current, "selected_bibliography_ids": ids})
    if not all(bibliography_exportable(row) for row in selected):
        raise Conflict("草稿中已有题录不完整，请先回一般文库核对原勾选。")
    return {literature.reference_key(r) for r in selected}


def _origins(ref):
    # Search positions differ across pages and are not part of a source identity.
    # A single retained provider snapshot may substantiate several occurrences.
    return {
        (s["source"], _return_text(s["title"]), _return_text(s["journal"]), s["date"])
        for s in ref["source_records"]
        if s.get("mode") == "keyword" and doi_key(s.get("doi")) == doi_key(ref.get("doi"))
    }


def _original_matches(ref, book):
    """With no DOI, a same-title record cannot silently stand in for the source."""
    fields = ("title", "authors", "journal", "date")
    source = next(s for s in ref["source_records"] if s.get("mode") == "keyword" and not s.get("doi"))
    if any(source[k] != ref[k] for k in fields):
        return False
    if book and "curation" in book:
        original = book["curation"]["original"]
        if any(original.get(k) != ref[k] for k in fields):
            return False
    return True


def _source_issue(ref, row):
    if row["title_conflict"] or any(o["title"] != ref["title"] for o in row["occurrences"]):
        return "conflict", "原命中题名之间或与当前题名有差异，请核对不同来源。"
    if (
        ref.get("metadata_conflict")
        or any(
            o["metadata_conflict"] or o["year"] != ref["year"] or o["journal"] != ref["journal"]
            for o in row["occurrences"]
        )
        or {"title", "authors", "journal"} & set(ref["metadata_differences"])
    ):
        return "conflict", "题名、署名、刊名、年份或来源标识有差异，请对照原刊。"
    return None


def _copy_issue(book, item):
    audit = book["curation"]
    # A correction may supply a DOI to an original that had none. The link then
    # still comes from that exact original, not a lookup by the newly supplied DOI.
    if (
        audit.get("kind") != "corrected"
        or audit["original"]["doi"] != item["doi"]
        or (item["doi"] and doi_key(book.get("doi")) != item["doi"])
    ):
        return "conflict", "校补副本与原条目身份不一致，请核对原 DOI 和校补来源。"
    try:
        curation.check_stored(book)
    except ValueError:
        return "conflict", "校补副本的已存来源无法核对，请回一般文库检查。"
    return None


class _Library:
    def __init__(self, project, draft_ids):
        # Never trust an old exportable flag or an identifier supplied by a client.
        refs = literature.apply_rankings(literature.reference_view(project), project["rankings"])
        self.current = {**project, "literature": refs}
        self.links = search_returns.current_links(self.current)
        # Count distinct fingerprints, not repeated hits. A single merged
        # citation can contain several otherwise indistinguishable DOI-less versions.
        self.anonymous = Counter(
            ref["id"] for matches in self.links[0].values() for ref in matches if not ref.get("doi")
        )
        self.origins = {}
        self.draft = set(draft_ids)
        self.saved = set(project.get("selected_bibliography_ids", []))
        self.id_counts = Counter(
            r["id"]
            for r in [*refs, *project.get("curated", [])]
            if r["plan_id"] == project["selected_plan_id"]
        )
        if any(self.id_counts[key] != 1 for key in self.draft):
            raise Conflict(_STALE)
        self.draft_keys = _selection(self.current, draft_ids)
        self.books = {r["id"]: r for r in records.ordinary_rows(self.current)}
        self.key_counts = Counter(literature.reference_key(r) for r in self.books.values())
        self.first = {}

    def classify(self, entry, row, item):
        rid, bid = entry["reference_id"], entry["bibliography_id"]
        refs = self.links[0].get(item["doi"] or item.get("source_sha256"), ())
        if not refs:
            return "unmatched", "未找到同一来源的原条目，请回原检索位置核对。"
        if not bid or not rid or self.id_counts[rid] != 1 or self.id_counts[bid] != 1:
            return "ambiguous", "原题录或校补副本不能唯一定位，请在一般文库逐条核对。"
        if bid in self.draft:
            return "checked", "普通书目草稿已勾选，不重复加入。"
        if entry["saved"]:
            return "removed", "原已保存，本次草稿已取消。若要恢复，请回一般文库手动勾选。"
        if not item["doi"] and self.anonymous[rid] != 1:
            return "ambiguous", "无 DOI，原题录对应多个来源版本，请逐一核对原刊。"
        if rid not in self.origins:
            self.origins[rid] = _origins(refs[0])
        if any(
            (o["source"], o["title"], o["journal"], o["date"]) not in self.origins[rid]
            for o in row["occurrences"]
        ):
            return "unmatched", "原检索入口、题名、刊名或日期无法回指已保存来源，请回原位置核对。"
        book = self.books.get(bid)
        if not item["doi"] and not _original_matches(refs[0], book):
            return "conflict", "无 DOI，原始署名或出版信息与现有记录不一致，请回原文核对。"
        if entry["curated"]:
            if book and (issue := _copy_issue(book, item)):
                return issue
        elif issue := _source_issue(refs[0], row):
            return issue
        if not book or not bibliography_exportable(book):
            return (
                "incomplete",
                "题录未通过普通导出检查。请核查署名是否完整、题名、刊名和年份，必要时校补。",
            )
        key = literature.reference_key(book)
        if key in self.draft_keys:
            return "duplicate", "草稿已有相同 DOI 或重复题录，请在一般文库核对版本。"
        if self.key_counts[key] != 1:
            return "ambiguous", "一般文库中存在多个同 DOI 或重复题录版本，请先核对。"
        if key in self.first:
            entry["duplicate_of"] = first = self.first[key]
            return "duplicate", f"与汇总第 {first} 行指向同一书目，只可从该行加入。"
        self.first[key] = entry["row_number"]
        if entry["curated"]:
            return "available", "可加入人工校补副本。请对照原命中和副本中的题录字段。"
        if not item["doi"]:
            return "available", "无 DOI，按已保存的原始来源指纹唯一回指。请核对原文。"
        return "available", "按规范 DOI 找到唯一可导出的普通书目。"

    def entries(self, pages, keys, choices):
        rows = []
        for n, (row, item, key) in enumerate(
            zip(pages.data["rows"], pages.originals, keys, strict=True), 1
        ):
            if key not in choices or choices[key].status != "keep":
                continue
            link = search_returns.link(item, *self.links)
            for field in ("reference_id", "bibliography_id"):
                if link[field] is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", link[field]):
                    raise Conflict(_STALE)
            entry = {
                "row_number": n,
                "row_key": key,
                "reference_id": link["reference_id"],
                "bibliography_id": link["bibliography_id"],
                "curated": link["curated"],
                "saved": link["bibliography_id"] in self.saved,
                "duplicate_of": None,
            }
            entry["code"], entry["detail"] = self.classify(entry, row, item)
            rows.append(entry)
        return rows


def review(pages, keys, choices, draft_ids, selection=None):
    """Resolve again at confirmation. Return additions only, never write them."""
    try:
        library = _Library(pages.project, draft_ids)
        rows = library.entries(pages, keys, choices)
        remaining = LIMIT - len(draft_ids)
        if selection is None:
            totals = Counter(r["code"] for r in rows)
            counts = {"keep": len(rows), **{key: totals[key] for key in _CODES}}
            return {"rows": rows, "counts": counts, "limit": LIMIT, "remaining": remaining}
        if len(selection) > remaining:
            raise Conflict(f"普通书目最多 {LIMIT} 条，当前还可加入 {remaining} 条。请减少本次选择。")
        available = {r["row_number"]: r["bibliography_id"] for r in rows if r["code"] == "available"}
        if not all(n in available for n in selection):
            raise Conflict("所选行不在本批可新增的拟保留项中，请重新核对。")
        additions = [available[n] for n in selection]
        _selection(library.current, [*draft_ids, *additions])
        return {"added_ids": additions}
    except _BAD_DATA:
        raise Conflict(_STALE) from None
