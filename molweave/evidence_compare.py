"""Read-only, same-day comparison of independently saved literature checklists."""

from __future__ import annotations

from hashlib import sha256

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import checklist, project_indexes, reference_day, workflow
from .assistant._protocol import decode
from .literature import comparison, doi
from .literature.checklist import issue
from .literature.rankings import TableIndex
from .models import Payload
from .storage import Conflict, Forbidden, Missing

KIND = "evidence-compare"
ACTIONS = ("/references/compare", "/references/compare/download")
INVALID = "请以当前项目为首，选 2–6 个不同且已有方案的项目。下载请确认整份清单。"
MAX_BYTES = 8192
MAX_RECORDS = 3000
MAX_VIEW = 12 * 1024**2
_STALE = "项目、方案、文献或核对日已变更，请刷新项目列表并重新预览。"
_TOO_LARGE = "合计最多 3000 条清单记录，核对数据最多 12 MiB。请少选几个项目，分批对照。"


class Source(project_indexes.Project):
    plan_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")


class Preview(Payload):
    projects: list[Source] = Field(min_length=2, max_length=6)


class Download(Preview):
    preview_id: str = Field(pattern="^[A-Za-z0-9_-]{32}$")
    confirmed: bool


def _budget(refs, tables):
    # One journal may occur on thousands of papers. Bound the multiplicative
    # work *before* apply_rankings expands user-supplied rows onto each record.
    remaining = 18000
    for scheme in ("jcr", "cas"):
        rows = tables.get(scheme, [])
        if not isinstance(rows, list):
            raise TypeError
        if rows:
            index = TableIndex(rows)
            for ref in refs:
                remaining -= sum(1 for _ in index.candidates(ref))
                if remaining < 0:
                    raise Conflict("所列题录涉及过多分区表记录，请分批核对。")


def _check_identity(ref, source):
    # Missing DOI in an older secondary snapshot is not a new identity. A
    # contradictory nonempty DOI or attestation, however, cannot be reassigned.
    if any(type(ref[k]) is not bool for k in ("method_verified", "metadata_verified") if k in ref):
        raise TypeError
    raw = ref.get("doi")
    key = doi._normalize(raw)
    for item in ref.get("source_records", ()):
        other = item.get("doi")
        if other and key and doi._normalize(other) != key:
            raise Conflict(f"P{source} 的题录和来源 DOI 不一致，请在原项目核对后再试。")
    review = ref.get("user_review")
    if review and (
        not key
        or doi._normalize(review["doi"]) != key
        or review["reference_id"] != ref["id"]
        or review["plan_id"] != ref["plan_id"]
        or review["confirmed"] is not True
        or review["method"] != ref["cited_method"]
        or review["basis"] != ref["cited_basis"]
    ):
        raise ValueError


def _read(raw, key, index, today, remaining):
    try:
        data = decode(raw.decode("utf-8"))
        if (
            data["id"] != key.id
            or data["selected_plan_id"] != key.plan_id
            or data["updated_at"] != key.updated_at
            or data["version"] not in project_indexes.VERSIONS
            or type(data["schema_version"]) is not int
            or data["schema_version"] != 1
        ):
            raise Conflict(f"P{index} 的项目版本或当前方案不符。{_STALE}")
        (plan,) = (p for p in data["plans"] if p["id"] == key.plan_id)
        # The manifest also contains the original input. Never traverse linked
        # files, compute jobs, provenance parents, private notes or search history.
        refs = [r for r in data["literature"] if r["plan_id"] == key.plan_id]
        curated = [r for r in data.get("curated", []) if r["plan_id"] == key.plan_id]
        if len(refs) > remaining or len(curated) > MAX_RECORDS:
            raise Conflict(_TOO_LARGE)
        for r in refs:
            _check_identity(r, index)
        p = {
            "plans": [plan],
            "selected_plan_id": key.plan_id,
            "selected_literature_ids": data["selected_literature_ids"],
            "reference_filter": data["reference_filter"],
            "literature": refs,
            "curated": curated,
            "rankings": data["rankings"],
        }
        del data
        _budget(refs, p["rankings"])
        # Exactly the same recency check, coverage, exceptions (including Li)
        # and three export gates as the single-project checklist.
        current = workflow.reference_state(p, as_of=today)
        view = checklist.evaluated(current, today)
        if len(view["rows"]) > remaining:
            raise Conflict(_TOO_LARGE)
        # Verify the original spelling before using a lower-cased checklist key.
        # For example a Unicode Kelvin sign lower-cases to ASCII k.
        keys = {r["id"]: doi._normalize(r.get("doi")) for r in (*refs, *curated)}
        for row in view["rows"]:
            if row["doi"] and row["doi"] != keys[row["id"]]:
                row["doi"] = ""
                row["issues"].append(issue("missing_doi"))
            if any(row["eligible"].values()) and (
                not row["doi"] or row["evidence_type"] == "unverified"
            ):
                raise ValueError
        return comparison.column(index, plan, view)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        ArithmeticError,
        Missing,
    ) as exc:
        raise Conflict(
            f"P{index} 的当前方案、题录或证据不完整。请在原项目复查文献核对清单及已保存选择。"
        ) from exc


def _snapshot(store, choices, today):
    remaining = project_indexes.MAX_TOTAL
    capacity, size = MAX_RECORDS, MAX_VIEW
    columns, hashes = [], []
    for index, key in enumerate(choices, 1):
        raw = project_indexes.read_index(store, key.id, remaining)
        remaining -= len(raw)
        hashes.append(sha256(raw).digest())
        column = _read(raw, key, index, today, capacity)
        del raw
        capacity -= len(column["rows"])
        size -= len(comparison.json_bytes(column))
        if size < 0:
            raise Conflict(_TOO_LARGE)
        columns.append(column)
    result = comparison.matrix(columns)
    payload = comparison.json_bytes(result)
    if len(payload) > MAX_VIEW:
        raise Conflict(_TOO_LARGE)
    binding = {
        "date": today.isoformat(),
        "sources": [h.hex() for h in hashes],
        "evidence": sha256(payload).hexdigest(),
    }
    return result, hashes, binding


def register(app, route, store, jobs, previews):
    def handle(pid, query):
        ids = [p.id for p in query.projects]
        if ids[0] != pid or len(ids) != len(set(ids)):
            raise ValueError(INVALID)
        download = isinstance(query, Download)
        if download and not query.confirmed:
            raise Forbidden("请先核对分享范围，再确认下载全部项目的完整对照。")
        with project_indexes.claim(jobs, ids):
            today = reference_day.current()
            result, hashes, binding = _snapshot(store, query.projects, today)
            anchor = {
                "id": pid,
                "selected_plan_id": query.projects[0].plan_id,
                "updated_at": query.projects[0].updated_at,
            }
            if download:
                previews.verify(KIND, anchor, binding, query.preview_id)
                if not result["groups"]:
                    raise Missing("这些方案还没有可对照的题录，请先检索或导入。")
                archive = comparison.download(result)
            project_indexes.recheck(store, query.projects, hashes)
            if reference_day.local_day() != today:
                raise Conflict(_STALE)
            if download:
                previews.verify(KIND, anchor, binding, query.preview_id)
                return Response(
                    archive,
                    media_type="application/zip",
                    headers={
                        "Content-Disposition": 'attachment; filename="MolWeave-evidence-compare.zip"'
                    },
                )
            scope = (KIND, pid)
            previews.discard_scope(scope)
            ticket = previews.issue(KIND, anchor, binding, scope=scope)
            # The client verifies these local handles. They never enter the archive.
            for project, key in zip(result["projects"], query.projects, strict=True):
                project.update(id=key.id, updated_at=key.updated_at)
            return dict(result, preview_id=ticket["preview_id"], expires_in=previews.TTL)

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
