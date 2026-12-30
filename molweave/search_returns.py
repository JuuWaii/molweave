"""Local evidence for individual article searches, independent of cumulative library merges."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from hashlib import sha256

from . import __version__
from .assistant._protocol import decode
from .attribution import ATTRIBUTION
from .literature import matching
from .literature.online import DOMESTIC_SOURCES, UPSTREAMS, doi_key
from .literature.reading import match_query_title
from .literature.records import LABELS, source_fingerprint
from .models import SearchReturns
from .storage import ID, Conflict, encode, uid

ROUTE = "/literature/returns"
MAX_REQUEST = 4096
INVALID = "请只选择当前方案的一次或两次不同的主题检索。"
_BAD = "无法核对本次返回与原检索记录，请刷新并选择同一方案下有逐次记录的查询。"
_FORMAT = "molweave.search-returns.v1"
FILE = "literature/search-returns.json"
_LIMIT = "这里仅包含各来源在所选页通过本机筛选的题录。未列出不表示论文不存在或未被收录。"
_TITLE = "按本版规则重读当次题名。摘要仅列原检索留存的额外命中词，缺记录不能判为未命中。命中不证明采用了方法，也不代表 SCIE 收录或期刊分区。"
_UNCERTAIN = "无 DOI 的位置各自列出。即使题名相同，也无法确认只出现一次或两次共有。"
_INCOMPLETE = "请逐个查看来源状态。部分可用时只核对保留的题录，超时、未发送或失败不能当成零命中。"
_FIELDS = (
    "source",
    "position",
    "title",
    "journal",
    "date",
    "partial_date",
    "metadata_incomplete",
    "metadata_conflict",
    "previous_sources",
)
_STATES = {"ok", "empty", "partial", "timeout", "error", "skipped", "rate_limited", "auth_error"}


def parse(body):
    try:
        return SearchReturns.model_validate(decode(body.decode("utf-8")))
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _digest(project, index, hit, items):
    # This is a local integrity check. It is not authentication of a remote database.
    content = [_FORMAT, project["id"], project["selected_plan_id"], index, hit, items]
    raw = json.dumps(
        content, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":")
    )
    return sha256(raw.encode()).hexdigest()


def _count(items):
    return len({r["doi"] for r in items if r["doi"]}) + sum(not r["doi"] for r in items)


def _consistent(project, hit, items):
    sources = hit["sources"]
    limit = hit["limit"]
    if not (
        hit["kind"] == "online"
        and hit["plan_id"] == project["selected_plan_id"]
        and 1 <= len(sources) <= len(UPSTREAMS)
        and len(set(sources)) == len(sources)
        and 1 <= limit <= 50
        and [p["source"] for p in hit["providers"]] == sources
        and [q["source"] for q in hit["queries"]] == sources
        and len(items) == hit["return_occurrences"] <= len(sources) * limit
        and _count(items) == hit["return_count"]
    ):
        return False
    # v0.93 stores only the bounded ordered subset, never abstract text.
    # Missing key is valid for all prior versions and non-abstract providers.
    for item in items:
        if "abstract_hits" in item and item["abstract_hits"] is not None:
            extra = item["abstract_hits"]
            if not (
                item["source"] in {"doaj", "europe_pmc"}
                and isinstance(extra, list)
                and len(extra) <= 12
                and extra == [word for word in hit["terms"] if word in extra]
            ):
                return False
    counts = Counter(row["source"] for row in items)
    for row in hit["providers"]:
        source = row["source"]
        if (
            source not in UPSTREAMS
            or row["status"] not in _STATES
            or row["count"] != counts[source]
            or row["count"] > limit
            or row["page"] != hit["page"]
            or row["limit"] != limit
            or row["upstream"] != UPSTREAMS[source]
            or row["status"] in {"empty", "error", "skipped", "auth_error"}
            and row["count"]
        ):
            return False
    return all(
        row["source"] in sources
        and row["doi"] == doi_key(row["doi"])
        and (row["position"] is None or 1 <= row["position"] <= limit)
        and (
            not row["partial_date"]
            or (row["source"] in DOMESTIC_SOURCES and hit.get("include_partial_dates"))
        )
        for row in items
    )


def record(project, hit, previous, items):
    """Save a bounded projection of provider positions before publishing the new manifest."""
    prior = {
        k: [s for s in r.get("sources", ()) if s in LABELS] or None
        for r in previous
        if r.get("plan_id") == hit["plan_id"] and (k := doi_key(r.get("doi")))
    }
    items = [{**r, "previous_sources": prior.get(r["doi"], []) if r["doi"] else None} for r in items]
    key = uid()
    hit.update(return_id=key, return_count=_count(items), return_occurrences=len(items))
    book = project.setdefault("search_returns", {})
    if key in book or not _consistent(project, hit, items):
        raise Conflict(_BAD)
    book[key] = {"items": items, "sha256": _digest(project, len(project["search_history"]), hit, items)}


def index_by_id(project):
    book = project.get("search_returns", {})
    index = {}
    for i, hit in enumerate(project.get("search_history", ())):
        if not isinstance(hit, dict):
            raise Conflict(_BAD)
        if any(k in hit for k in ("return_id", "return_count", "return_occurrences")):
            key = hit.get("return_id")
            if not isinstance(key, str) or not ID.fullmatch(key) or key in index:
                raise Conflict(_BAD)
            index[key] = i
    if not isinstance(book, dict) or book.keys() != index.keys():
        raise Conflict(_BAD)
    return index


def verified(project, index):
    """Recheck the saved request, source outcomes, order and receipt as one snapshot."""
    try:
        hit = project["search_history"][index]
        saved = project["search_returns"][hit["return_id"]]
        items = saved["items"]
        if (
            set(saved) != {"items", "sha256"}
            or _digest(project, index, hit, items) != saved["sha256"]
            or not _consistent(project, hit, items)
        ):
            raise Conflict(_BAD)
        return hit, items
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError, OverflowError):
        raise Conflict(_BAD) from None


def _matched(hit, items):
    # Domestic sources can remove a journal name or ISSN from the keyword list.
    words = {q["source"]: q.get("topics", hit["terms"]) for q in hit["queries"]}
    for item in items:
        topics = words[item["source"]]
        title = matching.title_text(item)
        status, hits, reason = match_query_title(title, topics)
        abstract = item.get("abstract_hits")
        yield {
            **{k: item[k] for k in _FIELDS},
            "year": int(item["date"][:4]),
            "status": status,
            "hits": hits,
            "abstract_hits": None if abstract is None else [w for w in abstract if w not in hits],
            "partial_title_hits": matching.partial_hits(title, topics, hits),
            "reason": reason,
        }


def current_links(project):
    """Map to the current library only for navigation. Never use it to reconstruct a hit."""
    plan = project["selected_plan_id"]
    originals = defaultdict(list)
    copies = defaultdict(list)
    for ref in project["literature"]:
        if ref["plan_id"] != plan:
            continue
        if key := doi_key(ref.get("doi")):
            originals[key].append(ref)
        elif not ref.get("doi"):
            keys = {
                source_fingerprint(s)
                for s in ref.get("source_records", [])
                if s.get("mode") == "keyword" and not s.get("doi")
            }
            for key in keys:
                originals[key].append(ref)
    for ref in project.get("curated", []):
        if ref["plan_id"] == plan and (parent := ref["curation"].get("reference_id")):
            copies[parent].append(ref)
    return originals, copies


def link(item, originals, copies):
    """Point to an unambiguous local record, independently of past hits."""
    doi = item["doi"]
    refs = originals.get(doi or item["source_sha256"], [])
    ref = refs[0] if len(refs) == 1 else {}
    replacements = copies.get(ref.get("id"), [])
    ordinary = ref
    if replacements:
        ordinary = replacements[0] if len(replacements) == 1 else {}
        # A no-DOI correction can have one further, separately confirmed DOI copy.
        if versions := copies.get(ordinary.get("id")):
            ordinary = versions[0] if len(versions) == 1 else {}
    return {
        "identity": "doi" if doi else "uncertain",
        "doi": doi,
        "reference_id": ref.get("id"),
        "bibliography_id": ordinary.get("id"),
        "curated": bool(replacements and ordinary),
        "exportable": ordinary.get("bibliography_exportable") is True,
    }


def view(project, request):
    if request.plan_id != project["selected_plan_id"] or request.updated_at != project["updated_at"]:
        raise Conflict("项目或方案已变更，请重新打开检索记录。")
    index = index_by_id(project)
    current = current_links(project)
    groups = {}
    warnings = [_LIMIT, _TITLE]
    for side, key in zip(("a", "b"), request.return_ids):
        if key not in index:
            raise Conflict(_BAD)
        hit, items = verified(project, index[key])
        if any(row["status"] not in {"ok", "empty"} for row in hit["providers"]):
            warnings.append(_INCOMPLETE)
        for n, (item, occurrence) in enumerate(zip(items, _matched(hit, items), strict=True)):
            identity = item["doi"] or (side, n)
            if identity not in groups:
                groups[identity] = {**link(item, *current), "a": [], "b": []}
            groups[identity][side].append(occurrence)
    counts = {"a_only": 0, "both": 0, "b_only": 0, "uncertain": 0}
    for row in groups.values():
        row["side"] = "both" if row["a"] and row["b"] else "a_only" if row["a"] else "b_only"
        counts[row["side"]] += 1
        if row["identity"] == "uncertain":
            counts["uncertain"] += 1
    if counts["uncertain"]:
        warnings.append(_UNCERTAIN)
    return {
        "project_id": project["id"],
        **request.model_dump(),
        "rows": list(groups.values()),
        "counts": counts,
        "warnings": list(dict.fromkeys(warnings)),
    }


def archive_header(i, hit):
    """Public query and provider fields common to the writer and the read-only check."""
    return {
        "history_number": i + 1,
        **{
            k: hit[k]
            for k in (
                "return_id",
                "time",
                "sources",
                "terms",
                "date_from",
                "date_to",
                "limit",
                "page",
                "journal_issn",
                "openalex_journals_only",
                "include_partial_dates",
                "wait_seconds",
                "return_count",
                "return_occurrences",
                "added",
                "returned",
            )
            if k in hit
        },
        "providers": [
            {
                k: p[k]
                for k in (
                    "source",
                    "upstream",
                    "count",
                    "status",
                    "date_stats",
                    "imprecise_dates",
                    "incomplete_records",
                    "rejected_issn",
                    "rejected_journal_type",
                )
                if k in p
            }
            for p in hit["providers"]
        ],
    }


def archive(project):
    """A linear ledger of original occurrences. Never grow the ZIP quadratically with pairs."""
    index = index_by_id(project)
    if not index:
        return {}
    pages = []
    for i in index.values():
        hit, items = verified(project, i)
        pages.append(
            {
                **archive_header(i, hit),
                "occurrences": [
                    {"doi": source["doi"], "identity": "doi" if source["doi"] else "uncertain", **row}
                    for source, row in zip(items, _matched(hit, items), strict=True)
                ],
            }
        )
    return {
        FILE: encode(
            {
                "schema": _FORMAT,
                "software": {**ATTRIBUTION, "version": __version__},
                "plan_id": project["selected_plan_id"],
                "notes": [
                    _LIMIT,
                    _TITLE,
                    _UNCERTAIN,
                    _INCOMPLETE,
                    "history_number 从 1 开始，指向 metadata/searches.json 中的原记录和请求参数。没有逐次证据的旧记录不补写。",
                    "同一 DOI 的不同来源或位置保留各自题名。return_occurrences 计保留位置，return_count 合并相同 DOI，无 DOI 逐条计。",
                    "previous_sources 表示当次查询前同 DOI 的原文库来源，空数组表示此前未见该 DOI，null 表示无法核对。校补副本不在其中。",
                    "各次出现与本次文库净新增 added、原合并规则计数 returned、书目勾选及严格审查相互独立。",
                ],
                "searches": pages,
            }
        )
    }
