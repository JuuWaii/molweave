"""Read-only snapshots of explicitly selected, already saved ordinary bibliographies."""

from __future__ import annotations

from contextlib import ExitStack
from hashlib import sha256
from typing import Annotated

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import records, schema_versions
from .assistant._protocol import decode
from .literature.merged import Library
from .models import Payload
from .storage import Conflict, Missing, safe_path

KIND = "merged-library"
ACTIONS = ("/merged-library/preview", "/merged-library/download")
INVALID = "请从当前项目开始选择 2–8 个不同项目。下载时只提交预览编号与所选版本号。"
MAX_BYTES = 32 * 1024
MAX_ROWS = 2000
MAX_LIBRARY = 5 * 1024**2
MAX_PROJECT = 32 * 1024**2
MAX_TOTAL = 96 * 1024**2
VERSIONS = {*schema_versions(1), "0.8.1"}
_STALE = "项目、方案或已保存的书目已变化，请刷新项目列表，重新预览并核对。"


class Project(Payload):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    plan_id: str | None = Field(min_length=1, max_length=128)
    updated_at: str = Field(min_length=1, max_length=64)


class Preview(Payload):
    projects: list[Project] = Field(min_length=2, max_length=8)


class Download(Preview):
    preview_id: str = Field(pattern="^[A-Za-z0-9_-]{32}$")
    variant_ids: list[Annotated[int, Field(ge=1, le=MAX_ROWS)]] = Field(
        min_length=1, max_length=MAX_ROWS
    )


def _manifest(store, pid, remaining):
    # Only the manifest is needed. Do not open a project's molecular structures or
    # logs, or follow its parent/copy provenance to projects outside the selection.
    try:
        path = safe_path(store.project_dir(pid), "project.json")
        limit = min(MAX_PROJECT, remaining)
        if path.stat().st_size <= limit:
            with path.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) <= limit:
                return raw
    except (Missing, ValueError, OSError) as exc:
        raise Conflict("项目已移除或无法安全读取，请刷新项目列表并重新选择。") from exc
    raise Conflict("项目索引超过限制（每项 32 MiB、合计 96 MiB），请减少项目或分开导出。")


def _read(raw, key, index, library):
    try:
        p = decode(raw.decode("utf-8"))
        if (
            p["id"] != key.id
            or p["selected_plan_id"] != key.plan_id
            or p["updated_at"] != key.updated_at
            or p["version"] not in VERSIONS
            or type(p["schema_version"]) is not int
            or p["schema_version"] != 1
            or not isinstance(p["name"], str)
            or not p["name"].strip()
            or len(p["name"]) > 128
            or "\x00" in p["name"]
            or (key.plan_id and sum(plan["id"] == key.plan_id for plan in p["plans"]) != 1)
        ):
            raise Conflict(f"来源 {index} 的版本或当前方案不符。{_STALE}")
        p["name"].encode("utf-8")  # Reject isolated surrogates before returning local labels.
        ids = p.get("selected_bibliography_ids", [])
        if (
            not isinstance(ids, list)
            or (ids and not key.plan_id)
            or any(not isinstance(v, str) or not 1 <= len(v) <= 128 for v in ids)
        ):
            raise ValueError
        if library.count + len(ids) > MAX_ROWS:
            raise Conflict("合计最多读取 2000 条已选普通书目，请减少项目或分批导出。")
        if ids:
            selected = set(ids)
            if sum(
                row["id"] in selected
                for section in ("literature", "curated")
                for row in p.get(section, [])
            ) != len(ids):
                raise ValueError
            try:
                rows = records.selected_bibliography(p)
            except Conflict as exc:
                raise ValueError from exc
            for position, row in enumerate(rows, 1):
                try:
                    library.add(row, index, position)
                except (ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
                    raise Conflict(
                        f"来源 {index} 已保存书目第 {position} 条缺少完整安全的公开字段，"
                        "请回原项目检查作者、题名、刊名、日期、标识或校补后再预览。"
                    ) from exc
                if library.size > MAX_LIBRARY:
                    raise Conflict("所选普通书目的公开字段超过 5 MiB，请分批导出。")
        reason = ""
        if not key.plan_id:
            reason = "未选方案，没有可读取的普通书目。"
        elif not ids:
            reason = "当前方案未保存普通书目勾选。严格文献、候选和草稿不会自动加入。"
        return dict(key.model_dump(), index=index, name=p["name"], count=len(ids), reason=reason)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        OverflowError,
    ) as exc:
        raise Conflict(f"来源 {index} 无法核对保存的普通选集。请在原项目检查并重新保存勾选。") from exc


def _snapshot(store, request):
    library, projects, hashes = Library(), [], []
    remaining = MAX_TOTAL
    for index, key in enumerate(request.projects, 1):
        raw = _manifest(store, key.id, remaining)
        remaining -= len(raw)
        projects.append(_read(raw, key, index, library))
        hashes.append(sha256(raw).digest())
    return library, projects, hashes


def _recheck(store, projects, hashes):
    # Detect even an out-of-band atomic replacement during processing. These
    # digests bind the ticket only and are never included in the shared archive.
    for key, expected in zip(projects, hashes, strict=True):
        if sha256(_manifest(store, key.id, MAX_PROJECT)).digest() != expected:
            raise Conflict(_STALE)


def register(app, route, store, jobs, previews):
    def handle(pid, query):
        ids = [key.id for key in query.projects]
        if pid != ids[0] or len(set(ids)) != len(ids) or not query.projects[0].plan_id:
            raise ValueError(INVALID)
        with ExitStack() as locks:
            # Claim all participating projects or fail without waiting. No global lock over IO.
            for project_id in sorted(ids):
                jobs.claim(project_id)
                locks.callback(jobs.release, project_id)
            library, projects, hashes = _snapshot(store, query)
            current = {**projects[0], "selected_plan_id": projects[0]["plan_id"]}
            binding = {"snapshots": [value.hex() for value in hashes]}
            if isinstance(query, Download):
                previews.verify(KIND, current, binding, query.preview_id)
                data = library.download(query.variant_ids)
                _recheck(store, query.projects, hashes)
                previews.verify(KIND, current, binding, query.preview_id)
                return Response(
                    data,
                    media_type="application/zip",
                    headers={
                        "Content-Disposition": 'attachment; filename="MolWeave-merged-library.zip"',
                    },
                )
            data = library.preview()
            _recheck(store, query.projects, hashes)
            scope = (KIND, pid)
            previews.discard_scope(scope)
            receipt = previews.issue(KIND, current, binding, scope=scope)
            return dict(
                data, projects=projects, preview_id=receipt["preview_id"], expires_in=previews.TTL
            )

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

    for path, model in zip(ACTIONS, (Preview, Download), strict=True):
        app.post(route + path)(endpoint(model))
