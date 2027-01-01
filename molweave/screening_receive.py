"""Inspect native public search / private screening ZIPs without a project or a cache."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, datetime

from starlette.responses import JSONResponse

from . import (
    __version__,
    attribution,
    literature,
    report_check,
    screening_export,
    search_summary,
    search_summary_export,
    storage,
)
from ._report_zip import MIB, Archive, Invalid, Limit, digest, require
from .literature.online import DOMESTIC_SOURCES, UPSTREAMS, doi_key
from .models import SearchOptions
from .screening_store import Decision

ROUTE = "/api/screening/check"
MAX_UPLOAD = 32 * MIB
MAX_TOTAL = 64 * MIB
PUBLIC = (
    "0.80.0",
    "0.81.0",
    "0.82.0",
    "0.83.0",
    "0.84.0",
    "0.85.0",
    "0.86.0",
    "0.87.0",
    "0.88.0",
    "0.89.0",
    "0.90.0",
    "0.91.0",
    "0.92.0",
    "0.93.0",
    "0.94.0",
    "0.95.0",
    "0.96.0",
    "0.97.0",
    "0.98.0",
    "0.99.0",
    "0.100.0",
    "0.101.0",
    "0.102.0",
    "0.103.0",
    "0.104.0",
    "0.105.0",
    "0.106.0",
    "0.107.0",
    "0.108.0",
    "0.109.0",
    "0.110.0",
    "0.111.0",
    "0.112.0",
    "0.113.0",
    "0.114.0",
    "0.115.0",
    "0.116.0",
    "0.117.0",
    "0.118.0",
    "0.119.0",
    "0.120.0",
    "0.121.0",
    "0.122.0",
    "0.123.0",
    "0.124.0",
    "0.125.0",
    "0.126.0",
    "0.127.0",
    "0.128.0",
    "0.129.0",
    "0.130.0",
)
PRIVATE = PUBLIC[1:]
_LIMIT = "检索或筛读包过大。ZIP 限 32 MiB、展开限 64 MiB，请联系发送者减少轮次。"
_INVALID = "无法核对检索或筛读 ZIP。请索取工作台原包，不要重存、编辑或重新压缩。"
_LAYOUT = "请选择多轮汇总或本机筛读原始 ZIP，不能包含其他资料。完整报告请到「核对报告 ZIP」。"
_CONSENT = "此包包含私人筛读决定。请先取得查看许可，再单独勾选私人授权并重新核对。"
_SUMMARY = "公开汇总的条件、来源、位置或统计无法相互核对，请索取原包。"
_SCREEN = "私人决定、理由、行序或对应的公开汇总不一致，请索取原筛读包。"
_MISMATCH = "对照须使用相同公开汇总的两份私人筛读包。请核对版本、轮次及汇总摘要。"
_FILES = {
    "summary.json",
    "rounds.csv",
    "sources.csv",
    "occurrences.csv",
    "README.txt",
    "LICENSE",
    "NOTICE",
    "manifest.json",
    "SHA256SUMS",
    "software/ATTRIBUTION.txt",
    "software/CITATION.cff",
    "software/MolWeave.ris",
    "software/MolWeave.enw",
    "software/MolWeave.bib",
}
_DECISIONS = {"screening.json", "screening.csv"}


class _Review(Archive):
    def __init__(self, source, raw, authorized):
        self.authorized = authorized
        super().__init__(source, raw)

    def check_layout(self):
        names = self.entries.keys()
        self.private = names == _FILES | _DECISIONS
        require(self.private or names == _FILES, _LAYOUT)
        # Directory only until the recipient explicitly permits private content.
        require(not self.private or self.authorized, _CONSENT)
        if self.total > MAX_TOTAL:
            raise Limit(_LIMIT)
        for name in names:
            limit = {
                "summary.json": 16 * MIB,
                "screening.json": 18 * MIB,
                "occurrences.csv": 12 * MIB,
                "screening.csv": 12 * MIB,
            }.get(name, MIB if name in ("rounds.csv", "sources.csv") else 65536)
            if self.size(name) > limit:
                raise Limit(_LIMIT)

    def match(self, name, content):
        if digest(content) != self.hashes[name]:
            if name.endswith(".csv"):
                raise Invalid("CSV 的行序、单元格或编码与核对数据不符。请使用未编辑的原包。")
            if name == "screening.json":
                raise Invalid(_SCREEN)
            if name == "summary.json":
                raise Invalid(_SUMMARY)
            raise Invalid("包内清单、版本、说明或统计不一致，请重新取得原包。")


def _positions(rows):
    """Collect individual hits without relying on row identities or declared totals."""
    require(isinstance(rows, list) and len(rows) <= 4200, _SUMMARY)
    by_route = defaultdict(list)
    count = 0
    for row in rows:
        doi = row["doi"]
        require(isinstance(doi, str) and len(doi) <= 243 and doi == doi_key(doi), _SUMMARY)
        hits = row["occurrences"]
        require(isinstance(hits, list) and hits and (doi or len(hits) == 1), _SUMMARY)
        count += len(hits)
        require(count <= 4200, _SUMMARY)
        # The sender sets a single conflict flag per DOI in one search, not
        # one per route. Different rounds can legitimately have different flags.
        conflicts = {}
        for hit in hits:
            number, source = hit["history_number"], hit["source"]
            require(type(number) is int and source in UPSTREAMS, _SUMMARY)
            require(hit["title"] and hit["journal"] or hit["metadata_incomplete"] is True, _SUMMARY)
            flag = hit["metadata_conflict"]
            require(flag is (conflicts.setdefault(number, flag) if doi else False), _SUMMARY)
            by_route[number, source].append({**hit, "doi": doi})
    return by_route


def _options(page, sources):
    # Use only the original absolute public parameters. No local project,
    # defaults based on today's date, credentials, saved URLs or HTTP requests.
    options = SearchOptions.model_validate(
        {
            **{k: page[k] for k in SearchOptions.model_fields if k not in ("sources", "journal_issn")},
            "sources": sources,
            "journal_issn": page["journal_issn"] or None,
        }
    )
    require(options.terms and options.date_from and options.date_to, _SUMMARY)
    value = literature.preview_search(
        {}, {}, **options.options(), as_of=date.fromisoformat(options.date_to)
    )
    require(
        value["terms"] == options.terms and value.get("journal_issn", "") == page["journal_issn"],
        _SUMMARY,
    )
    for term in options.terms:
        search_summary._public(term)
    return options, value["queries"]


def _pages(data):
    rounds = data["rounds"]
    require(isinstance(rounds, list) and 2 <= len(rounds) <= 12, _SUMMARY)
    routes = _positions(data["rows"])
    last = 0
    for page in rounds:
        n, time = page["history_number"], page["time"]
        require(type(n) is int and last < n <= 2**31 - 1, _SUMMARY)
        last = n
        require(
            len(time) == 29
            and time.endswith("+00:00")
            and datetime.fromisoformat(time).isoformat(timespec="milliseconds") == time,
            _SUMMARY,
        )
        providers = page["providers"]
        require(isinstance(providers, list) and 1 <= len(providers) <= 7, _SUMMARY)
        options, queries = _options(page, [p["source"] for p in providers])
        items = []
        stopped = set()
        for p in providers:
            source, status = p["source"], p["status"]
            upstream = UPSTREAMS[source]
            hits = routes.pop((n, source), [])
            require(
                status in search_summary_export._STATES
                and (upstream not in stopped or status == "skipped")
                and p["count"] == len(hits) <= options.limit,
                _SUMMARY,
            )
            if status in ("auth_error", "rate_limited"):
                stopped.add(upstream)
            if status in ("empty", "error", "skipped", "auth_error"):
                require(not hits, _SUMMARY)
            if status in ("ok", "partial"):
                require(hits, _SUMMARY)
            for item in hits:
                pos = item["position"]
                require(pos is None or type(pos) is int and 1 <= pos <= options.limit, _SUMMARY)
                require(not item["partial_date"] or options.include_partial_dates, _SUMMARY)
                require(status != "ok" or len(item["date"]) == 10, _SUMMARY)
            # Domestic adapters may return relevance-sorted records while still
            # preserving the original server positions. Never renumber them.
            if source not in DOMESTIC_SOURCES and all(h["position"] is not None for h in hits):
                hits.sort(key=lambda h: h["position"])
            items.extend(hits)
        yield search_summary.public_round({**page, "queries": queries}, n, items, options)
    require(not routes, _SUMMARY)


def _screening(z, summary, document, version):
    raw = z.json("screening.json", 18 * MIB)
    rows = raw["rows"]
    require(isinstance(rows, list) and len(rows) == len(summary["rows"]), _SCREEN)
    entries = []
    for n, row in enumerate(rows, 1):
        choice = Decision(status=row["status"], reason=row["reason"])
        entries.append({"row_number": n, **choice.model_dump()})
    totals = Counter(entry["status"] for entry in entries)
    require(totals["unread"] < len(entries), _SCREEN)
    counts = {k: totals[k] for k in screening_export.STATES}
    files = screening_export.files_for_review(summary, document, entries, counts, version=version)
    return files, {
        "counts": counts,
        "status_labels": screening_export.STATES,
        "reason_labels": screening_export.REASONS,
        "entries": entries,
    }


def _inspect(z, comparing):
    manifest = z.json("manifest.json", 65536)
    version = manifest["version"]
    require(
        version in (PRIVATE if z.private else PUBLIC),
        "不支持该版本。可核对 0.80.0 至 0.130.0 的汇总，以及 0.81.0 至 0.130.0 的私人筛读原包。",
    )
    kind = screening_export.FORMAT if z.private else search_summary_export._FORMAT
    require(manifest["kind"] == kind, _LAYOUT)
    checksum = z.hashes["summary.json"]
    require(checksum == manifest["summary_sha256"], _SUMMARY)
    if comparing and (not z.private or checksum != comparing.lower()):
        raise report_check.Mismatch(_MISMATCH)
    report_check.check_software(z, version)
    public = z.json("summary.json", search_summary_export.MAX_DOCUMENT)
    # Regenerate the writer's full canonical bytes, including types, ordering,
    # titles, position flags, per-route and upstream counts and fixed warnings.
    summary, _ = search_summary.aggregate(_pages(public))
    document = search_summary_export.document(summary, version=version)
    z.match("summary.json", document)
    if z.private:
        files, decisions = _screening(z, summary, document, version)
    else:
        files = search_summary_export.files_for_review(summary, document)
        decisions = None
    for name, payload in files.items():
        z.match(name, payload)
    z.match(
        "manifest.json",
        storage.encode(
            {
                "kind": kind,
                "version": version,
                "software": attribution.ATTRIBUTION,
                "summary_sha256": checksum,
                "counts": (decisions or summary)["counts"],
                "files": sorted(z.entries),
            }
        ),
    )
    return {
        "version": __version__,
        "package_version": version,
        "kind": "screening" if z.private else "summary",
        "file_count": len(z.entries),
        "summary_sha256": checksum,
        "summary": public,
        "screening": decisions,
    }


def check(source, *, expected=None, authorized=False, comparing=None):
    with source.getbuffer() as raw:
        if len(raw) > MAX_UPLOAD:
            raise Limit(_LIMIT)
        actual = digest(raw)
        if expected is not None and actual != expected.lower():
            raise report_check.Mismatch("整包 SHA-256 与另行提供的值不符。请核对所选文件和摘要。")
        try:
            result = _inspect(_Review(source, raw, authorized is True), comparing)
        except Limit as exc:
            raise Limit(_LIMIT) from exc
        result.update(sha256=actual, compared=expected is not None, bytes=len(raw))
        return result


def headers(req, error):
    h = req.headers
    if h.getlist("content-type") != ["application/zip"]:
        return error(415, "请选择原始汇总或筛读 ZIP。")
    if (
        req.scope["query_string"]
        or any(k in h for k in ("authorization", "x-api-key", "content-disposition"))
        or len(h.getlist("x-molweave-token")) != 1
        or h.getlist("x-molweave-check") != ["confirm"]
        or h.getlist("x-molweave-private") not in ([], ["confirm"])
    ):
        return error(422, "请单独确认只在本机核对一份 ZIP，无需附加参数或凭据。")
    for key in ("x-molweave-sha256", "x-molweave-summary"):
        values = h.getlist(key)
        if values and (len(values) != 1 or not re.fullmatch("[0-9a-fA-F]{64}", values[0])):
            return error(422, "摘要应为 64 位十六进制，未提供时请留空。")
    if "x-molweave-summary" in h and "x-molweave-private" not in h:
        return error(422, _CONSENT)
    return None


def register(app, error):
    def receive(source, h):
        # Encode possibly thousands of occurrences in the reader thread, while
        # the one-at-a-time guard is still held, not on the app event loop.
        result = check(
            source,
            expected=h.get("x-molweave-sha256"),
            authorized="x-molweave-private" in h,
            comparing=h.get("x-molweave-summary"),
        )
        return JSONResponse(result)

    report_check.register_reader(app, error, ROUTE, receive, _INVALID)
