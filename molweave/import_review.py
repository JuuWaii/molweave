"""Local import selection. Original positions stay in the preview, never in citations."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256

from . import bibliography, literature, records
from .literature.export import bibliography_exportable
from .literature.records import merge_keys
from .literature.search import local_candidate
from .storage import encode


def _candidates(content, plan):
    """Keep parser entries and normalized citations aligned even for rejected rows."""
    candidates = {}
    accepted = []
    rows = iter(content["records"])
    for entry in content["entries"]:
        if not entry["accepted"]:
            continue
        row = next(rows)
        try:
            ref = local_candidate(row, plan, content["source"])
        except (AttributeError, TypeError, ValueError, OverflowError):
            entry.update(accepted=False, warnings=["题录字段无效，请核对题名、载体和出版日期"])
            content["skipped"] += 1
            continue
        candidates[entry["index"]] = ref
        accepted.append(row)
    content["records"] = accepted
    return candidates


def _identities(existing, candidates):
    # A DOI-less citation can be an alias only with exactly one possible DOI
    # in this group. Removing one row can change the identity of another.
    keys = list(merge_keys([*existing, *candidates.values()]))
    saved = dict(zip(keys[: len(existing)], existing, strict=True))
    return saved, dict(zip(candidates, keys[len(existing) :], strict=True))


def _difference(row, other, source):
    if not other or not row.get("doi") or row["doi"] != other.get("doi"):
        return ""
    changed = [
        label
        for field, label in (
            ("title", "题名"),
            ("authors", "作者或顺序"),
            ("journal", "载体"),
            ("date", "日期或精度"),
            ("volume", "卷"),
            ("issue", "期"),
            ("pages", "页码"),
            ("article_number", "文章号"),
            ("issns", "刊号"),
        )
        if row.get(field) != other.get(field) and (row.get(field) or other.get(field))
    ]
    if row.get("import_format") == other.get("import_format") == "wos" and any(
        row.get(key) != other.get(key) for key in ("print_issn", "electronic_issn")
    ):
        changed.append("印刷或电子刊号")
    if not changed:
        return ""
    return f"与{source}的 DOI 相同，{'、'.join(changed)}不同，请对照原文核实"


def _items(project, content, candidates, selected):
    existing = [row for row in project["literature"] if row["plan_id"] == project["selected_plan_id"]]
    saved, keys = _identities(existing, candidates)
    if len(selected) == len(candidates):
        selected_saved, selected_keys = saved, keys
    else:
        selected_saved, selected_keys = _identities(existing, {i: candidates[i] for i in selected})
    seen = {}
    warned = set()
    included = set()
    items = records.journal_items(content)
    for item in items:
        index = item["index"]
        row = candidates.get(index, {})
        item.update(
            source=row.get("sources", [""])[0],
            date=row.get("date", ""),
            document_type=row.get("document_type", ""),
            language=row.get("language", ""),
            existing=False,
            duplicate_of=None,
            status="skip",
        )
        if content["format"] == "wos":
            item.update(
                issns=row.get("issns", []),
                print_issn=row.get("print_issn", ""),
                electronic_issn=row.get("electronic_issn", ""),
            )
        if not row:
            continue
        key = keys[index]
        prior = seen.get(key)
        seen.setdefault(key, index)
        old = saved.get(key)
        repeated = bool(prior)
        if index in selected_keys:
            chosen_key = selected_keys[index]
            old = selected_saved.get(chosen_key)
            repeated = chosen_key in included
            included.add(chosen_key)
        notes = list(item["warnings"])
        if old:
            notes.append("项目已有相同 DOI 或匹配题录，导入时按现有规则合并来源")
        if prior:
            notes.append(f"与本批第 {prior} 条标识匹配，实际合并取决于勾选")
        if message := _difference(row, old, "项目记录"):
            notes.append(message)
        if message := _difference(row, candidates.get(prior), f"本批第 {prior} 条"):
            notes.append(message)
            # The first row must also be findable under the cautions filter.
            if prior not in warned:
                items[prior - 1]["warnings"].append(
                    _difference(candidates[prior], row, f"本批第 {index} 条")
                )
                warned.add(prior)
        item.update(
            existing=bool(old),
            duplicate_of=prior,
            status="merge" if old or repeated else "add",
            warnings=notes,
        )
    return items


def _trial(project, selection, candidates):
    """Run the normal merge on detached state. Persist precisely that state on consent."""
    chosen = [candidates[entry["index"]] for entry in selection["entries"]]
    refs = literature.apply_rankings(literature.merge_references(chosen), project["rankings"])
    sources = list(dict.fromkeys(row["source"] for row in selection["records"]))
    trial = {
        **project,
        "warnings": [],
        "events": list(project["events"]),
        "search_history": list(project.get("search_history", [])),
        "review_originals": deepcopy(project.get("review_originals", {})),
    }
    hit = records.add_search(
        trial,
        refs,
        {"sources": sources, "terms": [], "queries": [], "format": selection["format"]},
        imported=len(chosen),
        warnings=selection["warnings"],
    )
    hit.update(review_items=True, merged=len(chosen) - hit["added"])
    return trial


def _blocked(project, trial):
    if any(
        project.get(key, []) != trial.get(key, [])
        for key in ("selected_bibliography_ids", "selected_literature_ids")
    ):
        return "合并会改变已保存的文献勾选。请取消冲突条目或先核对已保存的选集，再重新预览。"

    # Older projects can contain an attestation without a restoration snapshot.
    def reviewed(p):
        return {r["id"] for r in p["literature"] if r.get("user_review")}

    if reviewed(project) - reviewed(trial) or (
        project.get("review_originals", {}).keys() - trial["review_originals"].keys()
    ):
        return "合并会撤销已有的原文核对。请取消冲突条目，再重新预览。"
    return ""


def prepare(project, plan, request):
    content = bibliography.parse_items(request.text, source=request.source, format=request.format)
    if content["format"] == "gb-journal":
        records.prepare_journal_import(project, content)
    candidates = _candidates(content, plan)
    indices = request.selected_indices if request.selected_indices is not None else list(candidates)
    trial = None
    added = exportable = 0
    warnings = []
    blocked = ""
    unavailable_ids = []
    if indices:
        selection = bibliography.select_items(content, indices)
        indices = [entry["index"] for entry in selection["entries"]]
        trial = _trial(project, selection, candidates)
        added = trial["search_history"][-1]["added"]
        exportable = sum(bibliography_exportable(candidates[i]) for i in indices)
        blocked = _blocked(project, trial)
        # The browser alone knows its unsaved checkboxes. Expose only local
        # IDs which would disappear, never a draft or an existing citation.
        available = {r["id"] for r in records.ordinary_rows(trial)}
        unavailable_ids = [r["id"] for r in records.ordinary_rows(project) if r["id"] not in available]
        warnings = list(dict.fromkeys(trial["warnings"]))
        trial["warnings"] = [*project["warnings"], *warnings]
    return {
        "plan_id": request.plan_id,
        "review_items": True,
        "source": content["source"],
        "format": content["format"],
        "request_sha256": sha256(encode([request.source, request.format, request.text])).hexdigest(),
        "total": content["total"],
        "accepted": len(indices),
        "exportable": exportable,
        "skipped": content["skipped"],
        "added": added,
        "merged": len(indices) - added,
        "warnings": warnings,
        "blocked": blocked,
        "unavailable_ids": unavailable_ids,
        "selected_indices": indices,
        "items": _items(project, content, candidates, indices),
    }, trial
