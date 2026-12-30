"""Read selected search receipts, independently of the current merged bibliography."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from html import unescape
from typing import Annotated

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import project_indexes, retrieval, search_returns, search_summary_export
from .assistant._protocol import decode
from .cnjournals._dates import date_bounds
from .literature.online import DOMESTIC_SOURCES, UPSTREAMS
from .literature.records import _return_text
from .models import Payload, PlanChoice
from .storage import Conflict, check_id

KIND = "search-summary"
ACTIONS = tuple(f"/literature/summary/{name}" for name in ("preview", "download", "revoke"))
MAX_BYTES = 4096
INVALID = "请选择当前方案的 2–12 轮不同主题检索。下载前请确认分享所有所选轮次的公开词与题录。"
_STALE = "项目、方案或所选记录已变化。请刷新项目，再选择有逐次清单的主题检索。"
_UNSAFE = "所选清单含无法安全分享的文本。请核对原题录，改选其他轮次。"
_FIELDS = (
    "source",
    "position",
    "title",
    "journal",
    "date",
    "partial_date",
    "metadata_incomplete",
    "metadata_conflict",
)
Ticket = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{32}$")]
_WARNINGS = (
    "范围仅限所选页在本机保留的位置。首次与独有按所选历史轮次计算，同轮重复或多个入口命中只计一轮。",
    "国内与通用入口可能使用同一上游。不同入口的命中数不能相加当作独立论文数。",
    "命中不证明方法适用、原文已核、SCIE 收录、JCR JIF 或中科院分区。严格参考文献与普通书目请另行核对。",
)


class Selection(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    return_ids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]] = Field(
        min_length=2, max_length=12
    )


class Download(Selection):
    preview_id: Ticket
    summary_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm_public: bool


class Revoke(Payload):
    preview_id: Ticket


def _public(value):
    # Check already filtered title/journal and query terms again at the sharing
    # boundary. Do not rewrite the original display text or strip markup to "fix" it.
    if not isinstance(value, str) or len(value) > 600:
        raise Conflict(_UNSAFE)
    text = unicodedata.normalize("NFKC", unescape(value))
    if (
        _return_text(value) != value
        or (value != text and _return_text(text) != text)
        or re.search(
            r"(?i)<(?:[!?]|/?[a-z][^<>]*>)|(?:javascript|mailto|vbscript):|data:(?:[^,\s]*,|text/|image/)"
            r"|(?:[a-z]:[\\/]|\\\\|(?:^|\s)[~/]/?\w+/)|(?<=\S)@[^\s@]+\.[^\s@]+"
            r"|\b(?:password|secret|token|session[_-]?id|api[ _-]?key)\s*[:=]"
            r"|\b(?:sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,})",
            text,
        )
    ):
        raise Conflict(_UNSAFE)


def _occurrence(item, hit, number):
    source = item["source"]
    for field in ("title", "journal"):
        _public(item[field])
    first, last = date_bounds(item["date"])
    start, end = hit["date_from"], hit["date_to"]
    partial = source in DOMESTIC_SOURCES and (first < start or last > end)
    if (
        first > end
        or last < start
        or item["partial_date"] is not partial
        or type(item["metadata_incomplete"]) is not bool
        or type(item["metadata_conflict"]) is not bool
        or (item["position"] is not None and type(item["position"]) is not int)
    ):
        raise Conflict(f"原第 {number} 轮的日期、来源位置或字段标记无法核对。")
    return {
        "history_number": number,
        "upstream": UPSTREAMS[source],
        "year": int(first[:4]),
        **{key: item[key] for key in _FIELDS},
    }


def _round(project, plan, index):
    hit, items = search_returns.verified(project, index)
    number = index + 1
    # Replay public parameters with the original absolute date window, not today's defaults.
    options, replay = retrieval.replay_topic(
        project, plan, hit, as_of=date.fromisoformat(hit["date_to"])
    )
    if (
        datetime.fromisoformat(hit["time"]).isoformat(timespec="milliseconds") != hit["time"]
        or not hit["time"].endswith("+00:00")
        or type(hit["return_count"]) is not int
        or type(hit["return_occurrences"]) is not int
        or hit.get("journal_issn") != replay.get("journal_issn")
    ):
        raise Conflict(_STALE)
    for term in hit["terms"]:
        _public(term)
    if any(not i["doi"] and not re.fullmatch("[a-f0-9]{64}", i["source_sha256"]) for i in items):
        raise Conflict(_STALE)
    return public_round(hit, number, items, options)


def public_round(hit, number, items, options):
    """Shared projection. Local fingerprints and query URLs do not travel with a ZIP."""
    providers = []
    for row, query in zip(hit["providers"], hit["queries"], strict=True):
        retrieval.check_outcome(hit, query)
        source = row["source"]
        positions = [item for item in items if item["source"] == source]
        selected = [item["doi"] for item in positions]
        known = [item["position"] for item in positions if item["position"] is not None]
        if (
            type(row["count"]) is not int
            or (row["status"] == "ok" and not selected)
            or len(set(known)) != len(known)
        ):
            raise Conflict(_STALE)
        topics = query.get("topics", hit["terms"])
        for term in topics:
            _public(term)
        providers.append(
            {
                "source": source,
                "upstream": UPSTREAMS[source],
                "status": row["status"],
                "count": len(selected),
                "doi_count": len(set(selected) - {""}),
                "uncertain": selected.count(""),
                "topics": topics,
            }
        )
    summary = {
        "history_number": number,
        "time": hit["time"],
        **options.model_dump(
            include={
                "terms",
                "date_from",
                "date_to",
                "page",
                "limit",
                "include_partial_dates",
                "openalex_journals_only",
                "wait_seconds",
            }
        ),
        "journal_issn": options.journal_issn or "",
        "providers": providers,
        "occurrences": len(items),
        "uncertain": sum(not item["doi"] for item in items),
    }
    return summary, items


def _by_source(rounds, rows, key):
    # Provider statuses describe independent requests. Only the rounds and DOIs
    # are deduplicated when two requests use the same upstream in one round.
    requests = defaultdict(list)
    dois = defaultdict(set)
    for page in rounds:
        for p in page["providers"]:
            requests[p[key]].append((page["history_number"], p))
    for row in rows:
        if row["doi"]:
            for item in row["occurrences"]:
                dois[item[key]].add(row["doi"])
    result = []
    for name, entries in requests.items():
        providers = [p for _, p in entries]
        labels = (
            {"source": name, "upstream": UPSTREAMS[name]}
            if key == "source"
            else {"upstream": name, "sources": list(dict.fromkeys(p["source"] for p in providers))}
        )
        result.append(
            {
                **labels,
                "round_count": len({n for n, _ in entries}),
                "occurrences": sum(p["count"] for p in providers),
                "doi_count": len(dois[name]),
                "uncertain": sum(p["uncertain"] for p in providers),
                "statuses": dict(Counter(p["status"] for p in providers)),
            }
        )
    return result


def summarize(project, plan, keys):
    """Keep local navigation identifiers separate from the shareable projection."""
    index = search_returns.index_by_id(project)
    if not set(keys) <= index.keys():
        raise Conflict(_STALE)
    ordered = sorted(keys, key=index.get)
    summary, originals = aggregate(_round(project, plan, index[key]) for key in ordered)
    return summary, ordered, originals


def aggregate(pages):
    """Group ordered public positions and recompute every derived statistic."""
    groups = {}
    originals = []
    rounds = []
    frequency = Counter()
    for page, items in pages:
        number = page["history_number"]
        present = set()
        for ordinal, item in enumerate(items):
            doi = item["doi"]
            identity = doi or (number, ordinal)
            if identity not in groups:
                groups[identity] = {
                    "identity": "doi" if doi else "uncertain",
                    "doi": doi,
                    "history_numbers": [],
                    "occurrences": [],
                }
                originals.append(item)
            row = groups[identity]
            row["occurrences"].append(_occurrence(item, page, number))
            if not doi or doi not in present:
                row["history_numbers"].append(number)
            if doi:
                present.add(doi)
        page["doi_count"] = len(present)
        page["new_dois"] = len(present - frequency.keys())
        frequency.update(present)
        page["cumulative_dois"] = len(frequency)
        page["unique_dois"] = 0
        rounds.append(page)

    pages = {page["history_number"]: page for page in rounds}
    rows = list(groups.values())
    for row in rows:
        row["round_count"] = len(row["history_numbers"])
        titles = {x["title"] for x in row["occurrences"] if x["title"]}
        row["title_conflict"] = len(titles) > 1
        if row["doi"] and row["round_count"] == 1:
            pages[row["history_numbers"][0]]["unique_dois"] += 1
    counts = {
        "round_count": len(rounds),
        "occurrences": sum(page["occurrences"] for page in rounds),
        "doi_count": len(frequency),
        "unique_dois": sum(n == 1 for n in frequency.values()),
        "shared_dois": sum(n >= 2 for n in frequency.values()),
        "all_dois": sum(n == len(rounds) for n in frequency.values()),
        "uncertain": len(rows) - len(frequency),
        "title_conflicts": sum(row["title_conflict"] for row in rows),
    }
    warnings = list(_WARNINGS)
    if any(p["status"] not in {"ok", "empty"} for page in rounds for p in page["providers"]):
        warnings.append(
            "部分返回只计保留位置。超时、限流、授权不足、失败或未发送均不能当作有效未命中。"
        )
    if counts["uncertain"]:
        warnings.append("无 DOI 按每个保留位置单列待核，不凭相同题名合并，也不计入独有和共有 DOI。")
    return (
        {
            "counts": counts,
            "rounds": rounds,
            "sources": _by_source(rounds, rows, "source"),
            "upstreams": _by_source(rounds, rows, "upstream"),
            "rows": rows,
            "warnings": warnings,
        },
        originals,
    )


def _navigation(project, data, originals, ordered):
    """Attach only local selectors to preview copies. No links in the public document."""
    links = search_returns.current_links(project)
    rows = []
    for row, item in zip(data["rows"], originals, strict=True):
        target = search_returns.link(item, *links)
        for field in ("reference_id", "bibliography_id"):
            identifier = target[field]
            if identifier is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", identifier):
                raise Conflict(_STALE)
        rows.append({**row, **target})
    rounds = [dict(page, return_id=key) for page, key in zip(data["rounds"], ordered, strict=True)]
    return {**data, "rows": rows, "rounds": rounds}


@dataclass(frozen=True, repr=False)
class ReviewedPages:
    """The public bytes and their local evidence, decoded from a single project snapshot."""

    public: bytes
    ordered: list[str]
    data: dict
    hashes: list[str]
    project: dict
    originals: list[dict]


def read_selection(raw, key, selection, *, navigation=False):
    """Keep the existing four-part interface free of project and original record objects."""
    pages = review_pages(raw, key, selection, navigation=navigation)
    return pages.public, pages.ordered, pages.data, pages.hashes


def review_pages(raw, key, selection, *, navigation=False) -> ReviewedPages:
    """Check original receipts once. Public data never contains local navigation or receipt IDs."""
    try:
        project = decode(raw.decode("utf-8"))
        if (
            project["id"] != key.id
            or project["selected_plan_id"] != key.plan_id
            or project["updated_at"] != key.updated_at
            or project["version"] not in project_indexes.VERSIONS
            or type(project["schema_version"]) is not int
            or project["schema_version"] != 1
        ):
            raise Conflict(_STALE)
        (plan,) = (p for p in project["plans"] if p["id"] == key.plan_id)
        data, ordered, originals = summarize(project, plan, selection.return_ids)
        public = search_summary_export.document(data)
        if navigation:
            data = _navigation(project, data, originals, ordered)
        hashes = [project["search_returns"][k]["sha256"] for k in ordered]
        return ReviewedPages(public, ordered, data, hashes, project, originals)
    except (ValueError, TypeError, IndexError, AttributeError, KeyError, OverflowError, RecursionError):
        raise Conflict(_STALE) from None


def register(app, route, store, jobs, previews):
    def review(pid, query, scope):
        key = project_indexes.Project(id=pid, plan_id=query.plan_id, updated_at=query.updated_at)
        project = {"id": pid, "selected_plan_id": key.plan_id, "updated_at": key.updated_at}
        if isinstance(query, Download) and not query.confirm_public:
            raise ValueError(INVALID)
        raw = project_indexes.read_index(store, pid, project_indexes.MAX_PROJECT)
        digest = sha256(raw).digest()
        if isinstance(query, Download):
            # Reject an obsolete or changed ticket before redoing any grouping.
            expected = {
                "snapshot": digest.hex(),
                "return_ids": query.return_ids,
                "summary_sha256": query.summary_sha256,
            }
            previews.verify(KIND, project, expected, query.preview_id)
        document, ordered, data, _ = read_selection(
            raw, key, query, navigation=not isinstance(query, Download)
        )
        checksum = sha256(document).hexdigest()
        binding = {"snapshot": digest.hex(), "return_ids": ordered, "summary_sha256": checksum}
        if isinstance(query, Download):
            if binding != expected:
                raise Conflict(_STALE)
            result = search_summary_export.download(data, document)
            project_indexes.recheck(store, [key], [digest])
            previews.consume(KIND, project, binding, query.preview_id)
            return Response(
                result,
                media_type="application/zip",
                headers={
                    "Content-Disposition": 'attachment; filename="MolWeave-Search-Summary.zip"',
                },
            )
        project_indexes.recheck(store, [key], [digest])
        receipt = previews.issue(KIND, project, binding, scope=scope)
        return {
            **data,
            "project_id": pid,
            "plan_id": key.plan_id,
            "updated_at": key.updated_at,
            "return_ids": ordered,
            "summary_sha256": checksum,
            "preview_id": receipt["preview_id"],
            "expires_in": previews.TTL,
        }

    def handle(pid, query):
        check_id(pid)
        scope = (KIND, pid)
        if isinstance(query, Revoke):
            previews.revoke(query.preview_id, scope=scope)
            return {"revoked": True}
        with project_indexes.claim(jobs, [pid]):
            if not isinstance(query, Download):
                previews.discard_scope(scope)
            try:
                if len(set(query.return_ids)) != len(query.return_ids):
                    raise ValueError(INVALID)
                return review(pid, query, scope)
            finally:
                if isinstance(query, Download):
                    previews.discard(query.preview_id, scope=scope)

    def endpoint(model):
        async def respond(pid: str, request: Request):
            body = await request.body()
            try:
                if len(body) > MAX_BYTES:
                    raise ValueError
                query = model.model_validate(decode(body.decode("utf-8")))
            except (ValueError, TypeError, RecursionError, OverflowError):
                raise ValueError(INVALID) from None
            return await run_in_threadpool(handle, pid, query)

        return respond

    for path, model in zip(ACTIONS, (Selection, Download, Revoke), strict=True):
        app.post(route + path)(endpoint(model))
