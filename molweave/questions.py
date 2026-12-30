"""Read-only local planning with explicit, single-use creation of one independent project."""

from __future__ import annotations

import json
import re
import unicodedata
from hashlib import sha256

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import chemistry, question_report, workflow
from .chemistry.context import context
from .chemistry.questions import question_inputs
from .literature.plan_terms import guide
from .models import Payload, PlanChoice
from .storage import Conflict, Forbidden, encode, public_project

ACTIONS = ("/questions/preview", "/questions/download", "/questions/create", "/literature/guide")
MAX_BYTES = 65536
INVALID = "请逐行填写 2–4 个不同的简短问题，每问最多 1200 字。只接受本次规划所需的字段。"
_CHANGED = "原项目、问题或方案已改变，请返回原问题组重新预览。"

# Avoid accidentally exporting pasted paths, credentials or atomic coordinates as a question.
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_PRIVATE = re.compile(
    r"\b(?:https?|file|ftp|javascript|data)\s*:|www\.|\\|(?:^|[\s=:'\"(])(?:\.{1,2}/|~/|//)|"
    r"/(?:users|home|tmp|private|opt|var|etc|volumes|mnt|root)/|"
    r"(?:^|[\s=:'\"(])/(?:[^/\s]+/|[^/\s]+\.[a-z0-9]{1,8}\b)|"
    r"/[^/\s]+\.(?:xyz|pdb|cif|mol2?|json|inp|out|log|gjf|com|zip|chk|py|sh|txt)\b|"
    r"\b[A-Za-z]:/|[\w.+-]+@[\w.-]+\.\w+|\bsk-[a-zA-Z0-9_-]{8,}|"
    r"\b(?:api[ _-]?key|password|access[ _-]?token|authorization|secret|token)\s*[:=]|"
    r"\bbearer\s+\S+|(?:密钥|密码|口令)\s*[:=]|"
    rf"(?<![a-z])[a-z]{{1,2}}(?:[\s,]+{_NUMBER}){{3}}(?![\w.])",
    re.IGNORECASE | re.ASCII,
)


class Questions(Payload):
    questions: list[str] = Field(min_length=2, max_length=4)


class Download(Questions):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class SearchChoice(Payload):
    guide_id: str = Field(pattern="^[a-f0-9]{64}$")
    focus_id: str = Field(pattern="^[a-z][a-z-]{0,23}$")


class Current(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)


class Create(Download):
    question_id: str = Field(pattern=r"^q[1-4]$")
    plan_id: str | None = Field(default=None, min_length=1, max_length=128)
    confirmed: bool = False
    search_choice: SearchChoice | None = None


def _parse(body, model):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        request = model.model_validate(json.loads(body.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, TypeError, OverflowError, RecursionError):
        if model is Current:
            raise ValueError("请从当前项目选择方案，只提交方案编号与项目更新时间。") from None
        raise ValueError(INVALID) from None
    if model is Current:
        return request
    for n, question in enumerate(request.questions, 1):
        if len(question.strip()) > 1200:
            raise ValueError(INVALID)
        if _PRIVATE.search(unicodedata.normalize("NFKC", question)):
            raise ValueError(f"请检查第 {n} 问，只写研究目标，勿粘贴路径、链接、联系方式、凭据或坐标。")
    return request


def _current(p, query):
    if query.updated_at != p["updated_at"] or query.plan_id != p["selected_plan_id"]:
        raise Conflict("项目或方案已变更，请重新打开并核对。")
    try:
        # Resolve from the versioned recipe, never interpolate words from a stored plan.
        model = dict(question_inputs(p), direction=p["direction"], plans=p["plans"])
        (saved,) = (x for x in p["plans"] if x["id"] == query.plan_id)
        (fresh,) = (x for x in chemistry.project_plans(model) if x["id"] == query.plan_id)
        if json.dumps(saved, sort_keys=True, allow_nan=False) != json.dumps(
            fresh, sort_keys=True, allow_nan=False
        ):
            raise ValueError
        advice = guide(model, fresh)
    except (KeyError, ValueError, TypeError, RecursionError, IndexError, ArithmeticError):
        raise Conflict(
            "无法按原输入核对这一方案。请确认属于常规非生物物化或无害材料，或手动编辑公开检索词。"
        ) from None
    return {
        "project_id": p["id"],
        "plan_id": query.plan_id,
        "updated_at": p["updated_at"],
        "guide": advice,
    }


def _profile(p):
    structures = {s["id"]: s for s in p["structures"]}
    return [
        {
            **{k: system[k] for k in ("id", "format", "role", "charge", "multiplicity")},
            "atom_count": len(structures.get(system["id"], {}).get("atoms", [])),
            "periodic": structures.get(system["id"], {}).get("periodic") is True,
            "fragment_count": len(system["fragments"]),
        }
        for system in p["systems"]
    ]


def overview(prepared, questions):
    context(prepared)  # Preserve the source input's scope checks, including old projects.
    rows = chemistry.plan_questions(prepared, questions)
    for row in rows:
        row["related"] = [
            other["id"]
            for other in rows
            if other is not row and other["plans"][0]["id"] == row["plans"][0]["id"]
        ]
        model = dict(prepared, direction=row["direction"])
        row["search_guides"] = [guide(model, plan) for plan in row["plans"]]
        # Keep a short list for old readers, now scoped to the first plan only.
        groups = row["search_guides"][0]["groups"]
        if row["plans"][0].get("surface_study"):
            groups = sorted(groups, key=lambda g: g["kind"] != "topic")
        row["public_terms"] = list(dict.fromkeys(t for g in groups for t in g["terms"]))[:12]
    warnings = [
        "请逐题核对目标、体系角色、介质及电子态。首选沿用单题排序，备选可能只回答部分问题。",
        "可准备仅表示当前输入符合该路线的准备条件。软件配置、计算授权、收敛与论文证据需另行核对。",
    ]
    if any(row["related"] for row in rows):
        warnings.append("多问指向相同的首选方案，请检查输出是否逐一覆盖所需观测量，必要时改写问题。")
    return {"systems": _profile(prepared), "rows": rows, "warnings": warnings}


def _create(store, source, prepared, rows, query):
    row = next((r for r in rows if r["id"] == query.question_id), None)
    if not row or (query.plan_id and not any(p["id"] == query.plan_id for p in row["plans"])):
        raise Conflict("请选择本次问题下的方案，或仅新建该问题的项目。")
    prepared["direction"] = row["direction"]
    prepared["plans"] = chemistry.project_plans(prepared)
    if prepared["plans"] != row["plans"]:
        raise Conflict(_CHANGED)
    choice = query.search_choice
    if choice is not None:
        chosen = next(
            (
                g
                for g in row["search_guides"]
                if g["plan_id"] == query.plan_id and g["guide_id"] == choice.guide_id
            ),
            None,
        )
        focus = (
            next((f for f in chosen["focuses"] if f["id"] == choice.focus_id), None) if chosen else None
        )
        if not focus:
            raise Conflict("所选问题、方案和检索重点不一致，请重新预览。")
    with store.staging_project(prepared["id"]) as staged:
        workflow.save_new(staged, prepared)
        if query.plan_id is not None:
            workflow.select(staged, prepared, PlanChoice(plan_id=query.plan_id))
        if store.load(source["id"]) != source:
            raise Conflict(_CHANGED)
        result = public_project(prepared)
        if choice is not None:
            # Ephemeral response only. Neither the editor nor any permission is persisted.
            result["search_draft"] = {
                **choice.model_dump(),
                "project_id": result["id"],
                "plan_id": query.plan_id,
                "updated_at": result["updated_at"],
                "question_id": row["id"],
                "terms": focus["terms"],
            }
        return result


def register(app, route, store, jobs, previews):
    def respond(pid, query):
        with jobs.writing(pid) as source:
            if isinstance(query, Current):
                return _current(source, query)
            if isinstance(query, Create) and not query.confirmed:
                raise Forbidden("请先核对问题和方案，确认仅新建一个独立项目。")
            try:
                data = workflow.original_input(source, source["name"])
            except (KeyError, TypeError, ValueError):
                raise Conflict("无法核对原始体系，请补全输入后再规划。") from None
            prepared = workflow.prepare(data)
            view = overview(prepared, query.questions)
            binding = {
                "input": sha256(encode([data.model_dump(), prepared["structures"]])).hexdigest(),
                "source_version": source.get("version"),
                "view": view,
            }
            if store.load(pid) != source:
                raise Conflict(_CHANGED)
            if isinstance(query, Create):
                previews.consume("questions", source, binding, query.preview_id)
                return _create(store, source, prepared, view["rows"], query)
            if isinstance(query, Download):
                previews.verify("questions", source, binding, query.preview_id)
                return Response(
                    question_report.archive(view),
                    media_type="application/zip",
                    headers={
                        "Content-Disposition": 'attachment; filename="MolWeave-research-plan.zip"'
                    },
                )
            ticket = previews.issue("questions", source, binding)
            return {**view, "preview_id": ticket["preview_id"], "expires_in": previews.TTL}

    @app.post(route + ACTIONS[0])
    async def preview(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Questions))

    @app.post(route + ACTIONS[3])
    async def current_guide(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Current))

    @app.post(route + ACTIONS[1])
    async def download(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Download))

    @app.post(route + ACTIONS[2])
    async def create(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Create))
