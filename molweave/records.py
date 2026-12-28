"""Project evidence: accumulate searches by DOI and isolate unverified exports."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory

from . import curation, literature, search_returns
from .storage import Conflict, Missing, safe_path, timestamp

CSL_LIBRARIES = {
    "references": "严格文献",
    "bibliography": "普通书目",
    "candidates": "待核实候选",
}


def csl_path(kind):
    if kind not in CSL_LIBRARIES:
        raise Missing("无此 CSL-JSON 文库")
    return f"{kind}/{kind}.csl.json"


PROVIDERS = {
    "builtin": "内置文献",
    "crossref": "Crossref",
    "europe_pmc": "Europe PMC",
    "openalex": "OpenAlex",
    "cnjournals": "国内期刊（OpenAlex）",
    "cn_crossref": "国内期刊（Crossref）",
    "doaj": "DOAJ",
    "cn_doaj": "国内期刊（DOAJ）",
    "cnki": "中国知网",
    "wanfang": "万方",
    "vip": "维普",
    "import": "本地导入",
    "manual": "人工录入或校补",
    "reuse": "本机复用",
}


def prepare_journal_import(project, content):
    """Align accepted records to their original lines before deduplication.

    A pasted citation is too weak to change, or revoke, a trusted record.
    Use the same bibliographic identity as merge_references when one side
    lacks a DOI. Distinct DOIs remain distinct even for identical titles.
    """
    protected_dois = set()
    protected_titles = set()
    protected_without_doi = set()
    for ref in project["literature"]:
        if ref["plan_id"] != project["selected_plan_id"]:
            continue
        if not (
            ref.get("user_review")
            or ref.get("method_verified")
            or ref.get("metadata_verified")
            or "builtin" in ref.get("sources", ())
        ):
            continue
        if ref.get("doi"):
            protected_dois.add(literature.reference_key(ref))
        if ref.get("authors"):
            title_key = literature.reference_key({**ref, "doi": ""})
            protected_titles.add(title_key)
            if not ref.get("doi"):
                protected_without_doi.add(title_key)

    rows = iter(content["records"])
    accepted = []
    excluded = 0
    seen = {}
    for entry in content["entries"]:
        if not entry["accepted"]:
            continue
        row = next(rows)
        key = literature.reference_key(row)
        if (
            key in protected_dois
            or key in protected_titles
            or literature.reference_key({**row, "doi": ""}) in protected_without_doi
        ):
            entry.update(accepted=False, warnings=["与内置或已核对的题录重复，保留项目原记录"])
            excluded += 1
            continue
        if "index" not in entry:  # The item picker checks all formats against the exact selection.
            if key in seen:
                entry["warnings"].append(f"与第 {seen[key]} 行题录重复，合并后请核对字段差异")
            else:
                seen[key] = entry["start_line"]
        accepted.append(row)
    if excluded:
        content["warnings"].append(
            f"另跳过 {excluded} 条与内置或已核对题录重复的引用，保留项目原记录。"
        )
        content["skipped"] += excluded
        content["records"] = accepted


def journal_items(content):
    """Return only citation metadata and local line references, never the source block."""
    rows = iter(content["records"])
    items = []
    for entry in content["entries"]:
        row = next(rows) if entry["accepted"] else {}
        items.append(
            {
                **entry,
                **{
                    key: row.get(key, "")
                    for key in ("title", "journal", "doi", "volume", "issue", "pages", "article_number")
                },
                "year": row.get("year"),
                "authors": row.get("authors", []),
                "metadata_incomplete": bool(row.get("metadata_incomplete")),
            }
        )
    return items


def merge(project, refs):
    """Merge sources before rechecking eligibility. Never silently transfer a prior review."""
    before = len(project["literature"])
    combined = literature.merge_references([*project["literature"], *refs])
    current = literature.apply_rankings(combined, project["rankings"])
    project["literature"] = current
    plan_id = project["selected_plan_id"]
    by_id = {r["id"]: r for r in current if r["plan_id"] == plan_id}
    originals = project.setdefault("review_originals", {})
    invalidated = set()
    for rid in list(originals):
        updated = by_id.get(rid)
        if not updated or not updated.get("user_review"):
            originals.pop(rid)
            invalidated.add(rid)
            continue
        # Reversing a manual review restores the candidate with its latest source trail.
        for key in ("sources", "source_records", "searched_at", "search_terms"):
            if key in updated:
                originals[rid][key] = updated[key]
    if invalidated:
        project["warnings"].append("合并后题录或内置证据发生变化，已撤销受影响条目的原文核对和勾选。")
    scheme, ranks = (project["reference_filter"][k] for k in ("scheme", "ranks"))
    keep = {
        rid
        for rid, r in by_id.items()
        if rid not in invalidated
        and r["verified"]
        and r["eligible"][scheme]
        and any(item["rank"] in ranks for item in r["rankings"][scheme])
    }
    project["selected_literature_ids"] = [i for i in project["selected_literature_ids"] if i in keep]
    chosen = project.get("selected_bibliography_ids", [])
    ordinary = {r["id"] for r in ordinary_rows(project)}
    project["selected_bibliography_ids"] = [i for i in chosen if i in ordinary and i not in invalidated]
    if len(project["selected_bibliography_ids"]) < len(chosen):
        project["warnings"].append("普通书目中有题录被合并、变更或无法导出，请重新核对选集。")
    return max(len(current) - before, 0)


def add_search(project, refs, view, *, imported=None, warnings=()):
    previous = project["literature"]
    added = merge(project, refs)
    warnings = list(dict.fromkeys([*warnings, *getattr(refs, "warnings", [])]))
    project["warnings"].extend(warnings)
    info = getattr(refs, "search_info", {}) or {}
    record = {
        k: view[k]
        for k in (
            "terms",
            "sources",
            "queries",
            "date_from",
            "date_to",
            "include_partial_dates",
            "limit",
            "page",
            "journal_issn",
            "openalex_journals_only",
            "wait_seconds",
            "format",
            "dois",
        )
        if k in view
    }
    record.update(
        kind="import" if imported is not None else "doi" if "dois" in view else "online",
        time=timestamp(),
        added=added,
        total=len(project["literature"]),
        warnings=warnings,
        providers=info.get("providers", []),
        returned=imported if imported is not None else info.get("returned", len(refs)),
    )
    if record["kind"] == "online":
        record["plan_id"] = project["selected_plan_id"]
    if record["kind"] == "online" and not added and record["providers"]:
        page = record.get("page", 1)
        if record["returned"]:
            note = (
                f"第 {page} 页返回的题录均与现有记录合并。核对来源与字段差异，重复出现不提高证据等级。"
            )
        else:
            note = f"第 {page} 页没有可加入的题录。请检查来源状态、日期与筛选条件，不能由此断定后续页为空。"
        warnings.append(note)
        project["warnings"].append(note)
    if record["kind"] == "online" and "return_items" in info:
        search_returns.record(project, record, previous, info["return_items"])
    project.setdefault("search_history", []).append(record)
    return record


def unverified(project):
    return [
        r
        for r in project["literature"]
        if not r["verified"] and r["plan_id"] == project["selected_plan_id"]
    ]


def _cell(value):
    item = " ".join(str(value or "").split())
    if item.lstrip(" \ufeff").startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + item
    return item


def candidate_csv(rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "状态",
            "标题",
            "作者",
            "期刊",
            "日期",
            "DOI",
            "来源",
            "最近检索",
            "检索词",
            "与方案的关系",
            "收录及分区核查依据",
        ]
    )
    for r in rows:
        values = [
            "待核实候选",
            r["title"],
            " | ".join(r["authors"]),
            r["journal"],
            r.get("date"),
            r.get("doi"),
            " / ".join(PROVIDERS.get(s, s) for s in r.get("sources", [])),
            r.get("searched_at"),
            " | ".join(r.get("search_terms", [])),
            r["relevance"],
            r.get("evidence"),
        ]
        writer.writerow(map(_cell, values))
    return stream.getvalue().encode("utf-8-sig")


def candidate_file(project, ext):
    if ext not in {"csv", "ris", "enw"}:
        raise Missing("无此候选格式")
    current = literature.apply_rankings(literature.reference_view(project), project["rankings"])
    rows = unverified({**project, "literature": current})
    if not rows:
        raise Missing("当前没有待核实候选")
    if ext == "csv":
        return candidate_csv(rows)
    with TemporaryDirectory() as folder:
        info = literature.export_candidates(rows, Path(folder))
        expected = "candidates." + ext
        if not any(f["path"] == expected for f in info["files"]):
            raise Missing("没有题录完整的待核实候选，请先查看候选清单")
        return safe_path(Path(folder), expected).read_bytes()


def ordinary_rows(project):
    copies = project.get("curated", [])
    replaced = {r["curation"].get("reference_id") for r in copies}
    return [
        r
        for r in [*project["literature"], *copies]
        if r.get("bibliography_exportable")
        and r.get("plan_id") == project["selected_plan_id"]
        and r["id"] not in replaced
    ]


def selected_bibliography(project):
    ids = project.get("selected_bibliography_ids", [])
    available = {r["id"]: r for r in ordinary_rows(project)}
    if len(set(ids)) != len(ids) or any(i not in available for i in ids):
        raise Conflict("普通书目选择无效，请检查当前方案、重复项及题录的完整性")
    if len({literature.reference_key(available[i]) for i in ids}) != len(ids):
        raise Conflict("普通书目含重复的 DOI 或题录，请为同一文献只保留一个版本")
    for identifier in ids:
        curation.check_stored(available[identifier])
    return [available[i] for i in ids]


def bibliography_files(rows, folder):
    info = literature.export_bibliography(rows, folder)
    expected = {"bibliography.ris", "bibliography.enw"}
    if not expected <= {item["path"] for item in info["files"]}:
        raise Conflict("普通书目格式不完整，请检查题录")
    return {name: safe_path(folder, name).read_bytes() for name in sorted(expected)}


def bibliography_file(project, ext):
    if ext not in {"ris", "enw"}:
        raise Missing("无此普通书目格式")
    current = literature.apply_rankings(literature.reference_view(project), project["rankings"])
    rows = selected_bibliography({**project, "literature": current})
    if not rows:
        raise Missing("请先选择并保存普通书目")
    with TemporaryDirectory() as folder:
        return bibliography_files(rows, Path(folder))["bibliography." + ext]
