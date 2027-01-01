"""Local ordinary bibliography copies and short-lived, project-bound DOI comparisons."""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from hashlib import sha256

from . import curation, literature, records, retrieval, workflow
from .models import (
    ComparePreview,
    CompareSources,
    ComparisonRevoke,
    CurationPreview,
    CurationRemove,
    CurationSave,
    ReuseList,
    ReusePreview,
    ReuseSave,
    ReviewKey,
)
from .storage import Conflict, Forbidden, encode, public_project, timestamp

LIMIT = 500
COMPARISON_TTL = 600


class Comparisons:
    """Keep only the projected public citation fields, never a raw provider response."""

    def __init__(self):
        self.lock = threading.Lock()
        self.rows = OrderedDict()

    @staticmethod
    def binding(p, ref, *, stored):
        identity = (p["id"], p["selected_plan_id"], p["updated_at"], ref["id"])
        # Bind the full, unprojected candidate, including source order and completeness.
        return (*identity, stored, sha256(encode(ref)).digest())

    def put(self, p, ref, comparison, *, stored=False):
        if len(encode(comparison)) > 256 * 1024:
            raise ValueError("比对结果过大，请对照题录离线校补")
        key = secrets.token_hex(16) if stored else secrets.token_urlsafe(24)
        with self.lock:
            while len(self.rows) >= 48:
                self.rows.popitem(last=False)
            self.rows[key] = (
                time.monotonic() + COMPARISON_TTL,
                self.binding(p, ref, stored=stored),
                comparison,
            )
        if stored:
            return {**comparison, "snapshot_id": key, "expires_in": COMPARISON_TTL}
        return {**comparison, "comparison_id": key}

    def get(self, p, ref, key, *, stored=False):
        with self.lock:
            row = self.rows.get(key)
            if (
                not row
                or row[0] <= time.monotonic()
                or not ref
                or row[1] != self.binding(p, ref, stored=stored)
            ):
                if stored:
                    raise Conflict("已存来源快照已失效或与当前题录不符，请重新查看本机来源")
                raise Conflict("双源比对已失效或不属于本条题录，请重新比对")
            return row[2]

    def revoke(self, pid, plan_id, key):
        with self.lock:
            row = self.rows.get(key)
            if not row or row[0] <= time.monotonic() or row[1][:2] != (pid, plan_id) or row[1][4]:
                raise Conflict("该题录对照已失效或不属于本方案。")
            del self.rows[key]

    def discard(self, key):
        with self.lock:
            self.rows.pop(key, None)


def _candidate(p, request, *, include_books=False):
    workflow.same_plan(p, request)
    refs = p["literature"]
    if include_books:
        refs = [*refs, *p.get("curated", [])]
    ref = workflow.find(refs, request.reference_id)
    if ref.get("plan_id") != request.plan_id or any(
        r["curation"].get("reference_id") == ref["id"] for r in p.get("curated", [])
    ):
        raise Conflict("请选择当前方案未校补的候选，需重做时请先撤回普通副本")
    return ref


def doi_target(p, request):
    ref = _candidate(p, request, include_books=True)
    return ref, curation.doi_source(ref)


def comparison_preview(p, request):
    ref = _candidate(p, request)
    # Validate the original before offering a network confirmation.
    doi = curation.compare(ref, options={})["original"]["doi"]
    sources = ["crossref", request.secondary_source]
    views = [literature.preview_dois([doi], source=src) for src in sources]
    view = {
        "reference_id": ref["id"],
        "doi": doi,
        "sources": sources,
        "queries": [q for v in views for q in v["queries"]],
        "warnings": ["仅发送本条 DOI 至两个来源。作者姓名与排列顺序须对照原文，结果不会自动写入。"],
    }
    return retrieval.preview(view, request.use_openalex_key)


def compare(p, request, previews, cache):
    if not request.consent:
        raise Forbidden("请先预览并单独授权本条 DOI 的双源检索")
    scope = ("compare", p["id"], request.plan_id)
    view = comparison_preview(p, request)
    # Missing optional credentials may be corrected before a request is dispatched.
    key = retrieval.credential(request, view)
    grant = ("compare", p, view, request.preview_id)
    try:
        # One dispatch only. Keep it revocable while the first source is in flight.
        previews.use_view(*grant, used_message="这次对照已发出，请重新预览。")
        return _collect(p, request, previews, cache, key, grant)
    finally:
        previews.discard(request.preview_id, scope=scope)


def _collect(p, request, previews, cache, key, grant):
    ref = _candidate(p, request)
    view = grant[2]
    options, warnings, states = {}, [], {}
    blocked = False
    for src in view["sources"]:
        previews.verify(*grant)
        rows = retrieval.fetch(
            literature.lookup_dois, p, workflow.selected(p), key, dois=[view["doi"]], source=src
        )
        warnings.extend(getattr(rows, "warnings", []))
        blocked |= getattr(rows, "update_blocked", False)
        if len(rows) > 1:
            raise Conflict("来源返回多条不确定记录，未保存比对")
        options[src] = rows[0] if rows else None
        states[src] = (
            ("partial" if rows[0].get("metadata_incomplete") or not rows[0].get("authors") else "ok")
            if rows
            else "unavailable"
        )
    if blocked:
        warnings.append("同一 DOI 有更新风险，本次不从任一来源采纳字段。请先复查文献更新。")
        options = dict.fromkeys(options)
        states = dict.fromkeys(states, "unavailable")
    result = curation.compare(ref, options=options)
    result.update(compared_at=timestamp(), source_status=states)
    result["warnings"] = list(dict.fromkeys([*result["warnings"], *warnings]))
    previews.consume(*grant)
    return cache.put(p, ref, result)


class Identities:
    """A non-DOI fingerprint can match either side only when one DOI is absent."""

    def __init__(self, refs):
        self.dois = set()
        self.fingerprints = set()
        self.without_doi = set()
        for ref in refs:
            self.add(ref)

    def add(self, ref):
        doi = str(ref.get("doi") or "").strip().casefold()
        key = literature.reference_key({**ref, "doi": ""})
        duplicate = doi in self.dois or key in (self.without_doi if doi else self.fingerprints)
        if doi:
            self.dois.add(doi)
        else:
            self.without_doi.add(key)
        self.fingerprints.add(key)
        return not duplicate


def _check_size(p, rows):
    if len(p.get("curated", [])) + len(rows) > LIMIT:
        raise Conflict(f"当前方案最多保存 {LIMIT} 条独立普通书目，请分项目整理")
    if len(encode([*p.get("curated", []), *rows])) > 12 * 1024**2:
        raise Conflict("普通书目与核对记录合计超过 12 MiB，请分项目整理")


def _check_duplicates(p, rows, exclude=None):
    # An ordinary DOI completion supersedes its own prior copy. A correction may
    # itself have an underlying candidate; ignore only that exact no-DOI lineage.
    excluded = {exclude}
    if exclude and rows[0].get("doi"):
        for ref in p.get("curated", []):
            if ref["id"] == exclude and not ref.get("doi"):
                parent = ref["curation"].get("reference_id")
                if any(r["id"] == parent and not r.get("doi") for r in p["literature"]):
                    excluded.add(parent)
    keys = Identities(r for r in [*p["literature"], *p.get("curated", [])] if r["id"] not in excluded)
    if not all(keys.add(r) for r in rows):
        raise Conflict("项目中已有相同 DOI 或相同题录，请核对现有条目，不能覆盖或重复添加")
    _check_size(p, rows)


def edit_preview(p, request, cache):
    workflow.same_plan(p, request)
    ref = _candidate(p, request, include_books=True) if request.reference_id else None
    completing = bool(ref and "curation" in ref)
    if completing and (request.snapshot_id or request.comparison_id):
        raise Conflict("给普通副本补入 DOI 时不能混入其他查询的题录。")
    checked = cache.get(p, ref, request.comparison_id) if request.comparison_id else None
    snapshot = cache.get(p, ref, request.snapshot_id, stored=True) if request.snapshot_id else None
    row = curation.make_record(
        request.fields.model_dump(exclude_unset=True),
        plan_id=request.plan_id,
        reference=ref,
        comparison=checked,
        add_missing_doi=completing,
        basis=request.basis,
    )
    warnings = ["仅生成普通书目。请核对题名、作者姓名与顺序、出处和年份，保存后需另行勾选导出。"]
    if snapshot:
        warnings.extend(curation.apply_stored(row, snapshot, request.source_index))
        warnings.append("以一个已存来源为底稿，空白字段不会从原件补入。请核对日期精度和所有人工改动。")
        # The same DOI can be corrected again after removal. Stale remove/select operations
        # must not target the next copy. DOI deduplication remains in _check_duplicates.
        row["id"] = "bib-" + sha256(request.snapshot_id.encode()).hexdigest()[:20]
    if checked:
        row["curation"].update(
            compared_at=checked["compared_at"], source_status=checked["source_status"]
        )
    _check_duplicates(p, [row], exclude=request.reference_id)
    if request.reference_id in p.get("selected_bibliography_ids", []):
        warnings.append("原候选将保留，普通选集将取消原条目的勾选。")
    return {"record": row, "warnings": warnings}


def _save(store, p, rows):
    now = timestamp()
    selected = p.get("selected_bibliography_ids", [])
    for row in rows:
        row["curation"]["recorded_at"] = now
        replaced = row["curation"].get("reference_id")
        if replaced in selected:
            selected.remove(replaced)
        p.setdefault("curated", []).append(row)
    workflow.event(p, "curation", kind=rows[0]["curation"]["kind"], count=len(rows))
    store.save(p)
    return public_project(p)


def _reuse_list(store, p, request):
    workflow.same_plan(p, request)
    if request.source_project_id == p["id"]:
        raise Conflict("请选择另一个本机项目")
    source = store.load(request.source_project_id)
    # A 0.1 project predates the fields for author provenance and ordinary exports.
    # Populate the legacy view without using, saving or transferring its ranking tables.
    if any("bibliography_exportable" not in r for r in source["literature"]):
        source["literature"] = literature.apply_rankings(source["literature"], {})
    seen = Identities([*p["literature"], *p.get("curated", [])])
    rows, skipped, duplicates = [], 0, 0
    for ref in records.ordinary_rows(source):
        try:
            row = curation.reuse_record(ref, plan_id=request.plan_id)
        except ValueError:
            skipped += 1
            continue
        if not seen.add(row):
            duplicates += 1
            continue
        rows.append(row)
    warnings = ["只复用选中的公开或有权使用的普通题录。不会复制项目资料、个人核查说明或分区证据。"]
    if duplicates or skipped:
        warnings.append(f"已排除 {duplicates} 条重复题录和 {skipped} 条无法安全复制的题录。")
    return {"records": rows, "warnings": warnings}


def _reuse_preview(store, p, request):
    if len(set(request.ids)) != len(request.ids):
        raise ValueError("请移除重复选择")
    candidates = _reuse_list(store, p, request)
    available = {r["id"]: r for r in candidates["records"]}
    if not all(i in available for i in request.ids):
        raise Conflict("复用条目缺失、已重复或不可导出，请重新选择")
    rows = [available[i] for i in request.ids]
    _check_duplicates(p, rows)
    return {**candidates, "records": rows}


def register(app, base, store, jobs, previews):
    """Ordinary-library operations never call the strict reference or review writers."""
    route = base + "/curation"
    cache = Comparisons()

    @app.post(route + "/stored")
    def stored(pid: str, request: ReviewKey):
        p = store.load(pid)
        ref = _candidate(p, request)
        return cache.put(p, ref, curation.stored_view(ref), stored=True)

    @app.post(route + "/compare/preview")
    def compare_preview(pid: str, request: ComparePreview):
        p = store.load(pid)
        return previews.issue(
            "compare", p, comparison_preview(p, request), scope=("compare", pid, request.plan_id)
        )

    @app.post(route + "/compare/revoke")
    def revoke_compare(pid: str, request: ComparisonRevoke):
        if request.preview_id:
            previews.revoke(request.preview_id, scope=("compare", pid, request.plan_id))
        else:
            cache.revoke(pid, request.plan_id, request.comparison_id)
        return {"revoked": True}

    @app.post(route + "/compare")
    def compare_sources(pid: str, request: CompareSources):
        with jobs.writing(pid) as p:
            return compare(p, request, previews, cache)

    @app.post(route + "/preview")
    def preview(pid: str, request: CurationPreview):
        p = store.load(pid)
        scope = ("curate", pid, request.snapshot_id) if request.snapshot_id else None
        if scope:
            previews.discard_scope(scope)
        return previews.issue("curate", p, edit_preview(p, request, cache), scope=scope)

    @app.post(route + "/save")
    def save(pid: str, request: CurationSave):
        if not request.confirmed:
            if request.snapshot_id:
                previews.discard(request.preview_id)
            raise Forbidden("请确认已核对题录和署名顺序")
        with jobs.writing(pid) as p:
            try:
                view = edit_preview(p, request, cache)
                previews.consume("curate", p, view, request.preview_id)
            finally:
                if request.snapshot_id:
                    previews.discard(request.preview_id)
            result = _save(store, p, [view["record"]])
            cache.discard(request.snapshot_id or request.comparison_id)
            return result

    @app.post(route + "/remove")
    def remove(pid: str, request: CurationRemove):
        if not request.confirmed:
            raise Forbidden("请确认撤回普通书目副本")
        with jobs.writing(pid) as p:
            workflow.same_plan(p, request)
            row = workflow.find(p.get("curated", []), request.reference_id)
            if any(r["curation"].get("reference_id") == row["id"] for r in p["curated"]):
                raise Conflict("请先撤回补入 DOI 的副本，再撤回其原件。")
            p["curated"].remove(row)
            chosen = p.get("selected_bibliography_ids", [])
            if row["id"] in chosen:
                chosen.remove(row["id"])
            workflow.event(p, "curation", kind="remove", count=1)
            store.save(p)
            return public_project(p)

    @app.post(route + "/reuse/list")
    def available(pid: str, request: ReuseList):
        return _reuse_list(store, store.load(pid), request)

    @app.post(route + "/reuse/preview")
    def selected(pid: str, request: ReusePreview):
        p = store.load(pid)
        return previews.issue(
            "reuse-" + request.source_project_id, p, _reuse_preview(store, p, request)
        )

    @app.post(route + "/reuse")
    def reuse(pid: str, request: ReuseSave):
        if not request.confirmed:
            raise Forbidden("请确认这些题录已公开或已获得使用许可")
        with jobs.writing(pid) as p:
            view = _reuse_preview(store, p, request)
            previews.consume("reuse-" + request.source_project_id, p, view, request.preview_id)
            return _save(store, p, view["records"])
