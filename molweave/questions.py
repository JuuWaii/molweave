"""Read-only local planning with explicit, single-use creation of one independent project."""

from __future__ import annotations

import json
import re
import unicodedata
from hashlib import sha256

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import chemistry, literature, question_report, workflow
from .chemistry.context import context
from .models import Payload, PlanChoice
from .storage import Conflict, Forbidden, encode, public_project

ACTIONS = ("/questions/preview", "/questions/download", "/questions/create")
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


class Create(Download):
    question_id: str = Field(pattern=r"^q[1-4]$")
    plan_id: str | None = Field(default=None, min_length=1, max_length=128)
    confirmed: bool = False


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
        raise ValueError(INVALID) from None
    for n, question in enumerate(request.questions, 1):
        if len(question.strip()) > 1200:
            raise ValueError(INVALID)
        if _PRIVATE.search(unicodedata.normalize("NFKC", question)):
            raise ValueError(f"请检查第 {n} 问，只写研究目标，勿粘贴路径、链接、联系方式、凭据或坐标。")
    return request


def _terms(plans):
    # Only plan keywords enter the offline dictionary. Never use the description or question text.
    terms = {}
    for keyword in dict.fromkeys(word for plan in plans for word in plan["keywords"]):
        try:
            row = literature.suggest_terms([keyword])["rows"][0]
        except ValueError:
            continue
        terms[keyword] = None
        for item in row["suggestions"]:
            if item["kind"] == "equivalent":
                terms[item["text"]] = None
        if len(terms) >= 12:
            break
    return list(terms)[:12]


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
        row["public_terms"] = _terms(row["plans"])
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
    with store.staging_project(prepared["id"]) as staged:
        workflow.save_new(staged, prepared)
        if query.plan_id is not None:
            workflow.select(staged, prepared, PlanChoice(plan_id=query.plan_id))
        if store.load(source["id"]) != source:
            raise Conflict(_CHANGED)
        return public_project(prepared)


def register(app, route, store, jobs, previews):
    def respond(pid, query):
        with jobs.writing(pid) as source:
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

    @app.post(route + ACTIONS[1])
    async def download(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Download))

    @app.post(route + ACTIONS[2])
    async def create(pid: str, request: Request):
        return await run_in_threadpool(respond, pid, _parse(await request.body(), Create))
