"""Fill one saved description in a fresh project, preserving the other exact inputs."""

from __future__ import annotations

import re
import threading
import unicodedata
from functools import cache
from hashlib import sha256
from typing import Literal

from fastapi import Request
from pydantic import Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import chemistry, examples, schema_versions, visual, workflow
from .assistant._protocol import decode
from .chemistry.context import context
from .chemistry.questions import question_inputs
from .frame_project import check_header_state
from .models import Molecule, Payload
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden, Missing, public_project

KIND = "complete-model"
MAX_BYTES = 4 * 1024**2
MAX_TEXT = 1024**2
INVALID = "请选择原项目的文字体系，提交一份结构和电荷、多重度（可留空），不要附加路径、方案或凭据。"
STALE = "原项目、方案或结构已变化，请重新打开原项目并预览。"
RETAIN = "其它体系的原件或坐标无法原样保留。请核对原件，或从原项目另建草稿逐项编辑。"
BROKEN = "补充结构的本机来源与保存的模型不一致，请核对本机项目备份。"
EXAMPLE = "内置教学水分子初猜，未优化。仅供练习，请勿当作自己的真实样品。"
Format = Literal["xyz", "poscar", "cif"]
Source = Literal["text", "example"]


class Target(Payload):
    system_id: str = Field(pattern=r"^s[1-8]$")
    source: Source
    format: Format


class Origin(Target):
    source_project_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    structure_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Query(Target):
    plan_id: str | None = Field(min_length=1, max_length=128)
    updated_at: str = Field(min_length=1, max_length=64)
    text: str
    charge: int | None = Field(ge=-999, le=999)
    multiplicity: int | None = Field(ge=1, le=999)

    @model_validator(mode="after")
    def one_source(self):
        if self.source == "example":
            if self.format != "xyz" or self.text:
                raise ValueError
        elif not self.text.strip():
            raise ValueError
        return self


class Ticket(Payload):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Create(Query, Ticket):
    confirmed: bool


_MODELS = {"preview": Query, "create": Create, "revoke": Ticket}
ACTIONS = tuple(f"/{KIND}/{name}" for name in _MODELS)


@cache
def _water():
    # Use the existing example's positions, never its project name, goal or state.
    water = visual.prepare_structure({"id": "s1", "format": "pdb", "text": examples.WATER_PDB})
    return water["xyz"].replace("MolWeave Angstrom", "MolWeave teaching example H2O (Angstrom)", 1)


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def question_binding(parent):
    """The scientific input is immutable. Plan, reading and calculation choices are not."""
    return fingerprint(
        [
            parent["id"],
            parent["created_at"],
            parent["name"],
            parent["direction"],
            parent.get("solvent", ""),
            parent["systems"],
        ]
    )


def binding(p):
    """Local receipt, independent of subsequent plan selection, evidence and parent availability."""
    return fingerprint(
        [
            p[k]
            for k in (
                "id",
                "version",
                "name",
                "direction",
                "solvent",
                "systems",
                "structures",
                "model_origin",
                *(("model_question_sha256",) if "model_question_sha256" in p else ()),
            )
        ]
    )


def verify(p):
    """A linked child must remain self-contained. Never dereference user-supplied IDs."""
    try:
        markers = [e for e in p.get("events", []) if "model_origin_sha256" in e]
        if not markers and "model_origin" not in p and "model_question_sha256" not in p:
            return
        (event,) = markers
        o = Origin.model_validate(p["model_origin"])
        (system,) = [s for s in p["systems"] if s["id"] == o.system_id]
        (structure,) = [s for s in p["structures"] if s["id"] == o.system_id]
        if not (
            (
                (p["version"] not in schema_versions(105) and "model_question_sha256" not in p)
                or re.fullmatch("[0-9a-f]{64}", p.get("model_question_sha256", ""))
            )
            and event["action"] == "create"
            and event["model_origin_sha256"] == binding(p)
            and o.source_project_id != p["id"]
            and o.format == system["format"] == structure["format"]
            and structure["original"] == system["text"]
            and _digest(system["text"]) == o.structure_sha256
            and (o.source == "text" or o.format == "xyz" and system["text"] == _water())
            and not system["fragments"]
        ):
            raise Conflict(BROKEN)
    except (KeyError, TypeError, ValueError, RecursionError, ArithmeticError):
        raise Conflict(BROKEN) from None


def _retained_files(store, p):
    """Check only the coordinates being copied. Do not open results or literature files."""
    try:
        _check_coordinates(store, p)
    except (KeyError, Missing, OSError, ValueError, TypeError, IndexError):
        raise Conflict(RETAIN) from None


def _check_coordinates(store, p):
    for st in p["structures"]:
        sid = st["id"]
        for suffix, key in ((".xyz", "xyz"), ("-original." + st["format"], "original")):
            path = f"structures/{sid}/{sid}{suffix}"
            (item,) = [f for f in p["files"] if f["path"] == path]
            if (
                item["scope"] != "structure"
                or item["system_id"] != sid
                or item["sha256"] != _digest(st[key])
            ):
                raise Conflict(RETAIN)
            store.file(p, item)


def _inputs(p, q):
    if p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
        raise Conflict(STALE)
    if not any(s["id"] == q.system_id and s["format"] == "description" for s in p["systems"]):
        raise Conflict("只能补充当前项目中尚为文字描述的体系，已有结构请另建草稿修改。")
    if any(s["format"] == "smiles" for s in p["systems"]):
        raise Conflict("同项目含 SMILES 初猜，重新生成可能改变坐标。请另建草稿并逐项核对。")
    # A name or a removed description may itself have put the old question outside scope.
    try:
        context(p)
        question_inputs(p)
    except ValueError:
        raise ValueError("请核对原问题与体系。补充结构仅适用于常规非生物物化和无害材料。") from None
    try:
        data = workflow.original_input(p, p["name"])
        if data.direction != p["direction"] or data.solvent != p.get("solvent", ""):
            raise Conflict(RETAIN)
        for i, system in enumerate(data.systems, 1):
            if dict(system.model_dump(), id=f"s{i}") != p["systems"][i - 1]:
                raise Conflict(RETAIN)
    except (KeyError, ValueError, TypeError, IndexError):
        raise Conflict(RETAIN) from None
    return data


def _notes(p, new, q):
    old = p["systems"][int(q.system_id[1]) - 1]
    notes = ["请确认结构、氢、单位和电子态与原问题及体系角色相符。名称不能验证模型身份。"]
    if EXAMPLE in new["warnings"]:
        notes.insert(0, EXAMPLE)
    if old["fragments"]:
        notes.append("已清除该文字体系的旧片段编号。若需分片，请另建草稿按新原子顺序核对。")
    if old["charge"] is not None or old["multiplicity"] is not None:
        notes.append("原描述的电子态未沿用，以本次手填或留空为准。")
    remaining = [s["id"] for s in new["systems"] if s["format"] == "description"]
    if remaining:
        notes.append("仍为文字的体系有 " + "、".join(remaining) + "。可在新项目中继续逐项补充。")
    if q.plan_id:
        plan = next((r for r in new["plans"] if r["id"] == q.plan_id), None)
        if not plan:
            notes.append(
                "按原问题和新输入重新规划后不再列出原方案。请检查组成、周期性、角色和方法适用范围。"
            )
        elif not plan["ready"]:
            notes.append("原方案仍仅供规划，请检查方案所列缺项。")
        else:
            notes.append("新模型可准备原方案，需在新项目中重新选择。引擎与运行授权仍需另行核对。")
    for key in ("li_cp_reason", "li_pbe0_reason"):
        if new.get(key):
            notes.append(new[key])
    return notes


def prepare(p, q):
    """Reconstruct the proposal in memory. The API also checks archived originals before issue."""
    data = _inputs(p, q)
    index = int(q.system_id[1]) - 1
    old = data.systems[index]
    sample = q.source == "example"
    text = _water() if sample else q.text.removeprefix("\ufeff")
    if not text.strip() or "\ufeff" in text:
        raise ValueError("请提供非空 UTF-8 结构文本，BOM 只能出现在开头一次。")
    # Never duplicate a private project title into a newly shareable document.
    suffix = " · 教学模型" if sample else " · 补充结构"
    data.name = old.name[: 128 - len(suffix)] + suffix
    data.systems[index] = Molecule(
        name=old.name,
        role=old.role,
        format=q.format,
        text=text,
        charge=q.charge,
        multiplicity=q.multiplicity,
    )
    new = workflow.prepare(data, required_system=q.system_id)
    structures = [s for s in new["structures"] if s["id"] != q.system_id]
    if len(structures) != sum(s["format"] != "description" for s in p["systems"]) or fingerprint(
        structures
    ) != fingerprint(p["structures"]):
        raise Conflict(RETAIN)
    st = workflow.find(new["structures"], q.system_id)
    if q.format == "xyz":
        header = unicodedata.normalize("NFKC", text.strip("\r\n").splitlines()[1]).replace("−", "-")
        check_header_state(header, q.charge, q.multiplicity, allow_unknown=True)
    if sample or any(s.get("original") == _water() for s in new["structures"]):
        new["warnings"].append(EXAMPLE)
    new["plans"] = chemistry.project_plans(new)
    origin = Origin(
        source_project_id=p["id"],
        system_id=q.system_id,
        source=q.source,
        format=q.format,
        structure_sha256=_digest(text),
    ).model_dump()
    new["model_origin"] = origin
    new["model_question_sha256"] = question_binding(p)
    view = {
        **{k: origin[k] for k in ("system_id", "source", "format", "structure_sha256")},
        "project_name": new["name"],
        "structure": st,
        "plans": new["plans"],
        "warnings": _notes(p, new, q),
        "previous_plan_id": q.plan_id,
    }
    return new, view


def _respond(store, p, q, previews):
    creating = isinstance(q, Create)
    if creating and not q.confirmed:
        raise Forbidden("请核对问题、结构、电子态和方案后再确认另建独立项目。")
    new, view = prepare(p, q)
    _retained_files(store, p)
    proof = {
        "project": fingerprint(p),
        "query": fingerprint(q.model_dump(include=set(Query.model_fields))),
        "view": fingerprint(view),
    }
    if not creating:
        issued = previews.issue(KIND, p, proof, scope=(KIND, p["id"]))
        return {**view, "expires_in": previews.TTL, "preview_id": issued["preview_id"]}
    # Revocation remains effective even during image generation. Consume only
    # inside the staging transaction, immediately before atomic publication.
    previews.verify(KIND, p, proof, q.preview_id)
    with store.staging_project(new["id"]) as staged:
        workflow.save_new(staged, new)
        child = staged.load(new["id"])
        _retained_files(staged, child)
        if child != new or fingerprint(view) != proof["view"]:
            raise Conflict(STALE)
        result = public_project(child)
        current = store.load(p["id"])
        if fingerprint(current) != proof["project"]:
            raise Conflict(STALE)
        _retained_files(store, current)
        previews.consume(KIND, current, proof, q.preview_id)
    return result


def register(app, route, store, jobs, previews):
    capacity = threading.BoundedSemaphore(2)

    def respond(pid, action, body):
        args = None
        scope = KIND, pid
        try:
            args = decode(body.decode("utf-8"))
            q = _MODELS[action].model_validate(args)
        except (ValueError, TypeError, RecursionError, OverflowError):
            if (
                action == "create"
                and isinstance(args, dict)
                and isinstance(args.get("preview_id"), str)
            ):
                previews.discard(args["preview_id"], scope=scope)
            raise ValueError(INVALID) from None
        if action == "revoke":
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        with jobs.writing(pid) as p:
            try:
                if len(q.text.encode()) > MAX_TEXT:
                    return JSONResponse({"error": "单份结构文本请控制在 1 MiB 以内。"}, status_code=413)
                return _respond(store, p, q, previews)
            except (ValidationError, RecursionError, IndexError, KeyError, TypeError, ArithmeticError):
                raise Conflict(STALE) from None
            except OSError:
                raise Conflict("无法保存独立项目。请核对原件、磁盘空间和写入权限后再预览。") from None
            finally:
                if isinstance(q, Create):
                    previews.discard(q.preview_id, scope=scope)

    def endpoint(action):
        async def post(pid: str, request: Request):
            heavy = action != "revoke"
            if heavy and not capacity.acquire(blocking=False):
                raise Conflict("本机正在准备其它结构，请稍后重新预览。")
            try:
                return await run_in_threadpool(respond, pid, action, await request.body())
            finally:
                if heavy:
                    capacity.release()

        return post

    for name, suffix in zip(_MODELS, ACTIONS, strict=True):
        app.post(route + suffix)(endpoint(name))
