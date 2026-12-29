"""Only the selected plan and citation cross loopback. The excerpt stays in the tab."""

from __future__ import annotations

import hmac
import re
import secrets
from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, reading, workflow
from .assistant._protocol import decode
from .literature.doi import _normalize
from .models import PlanChoice
from .storage import Conflict, encode

ACTIONS = ("/method-reader/context",)
MAX_BYTES = 2048
INVALID = "请只提交当前方案、项目修订时间与可选题录编号。方法段仅在浏览器内处理。"
STALE = "项目、方案或题录已变化。请刷新并重新选择阅读语境。"
MODULE = Path(__file__).parent / "literature" / "method_clues.mjs"

# Compare individual terms only. Never scan free-form project text for targets,
# extrapolate a recipe from its ID, or promote a title or a citation to evidence.
_METHODS = {
    "HF": "HF",
    "Hartree-Fock": "HF",
    "MP2": "MP2",
    "PBE": "PBE",
    "PBE-D3": "PBE",
    "PBE1PBE": "PBE0",
    "PBE0": "PBE0",
    "B3LYP": "B3LYP",
    "wB97XD": "ωB97X-D",
    "ωB97X-D": "ωB97X-D",
    "GFN2-xTB": "GFN2-xTB",
    "Quantum ESPRESSO · PBE": "PBE",
    "Quantum ESPRESSO · PBE + D3": "PBE",
    "HSE06": "HSE06",
    "M06-2X": "M06-2X",
    "CAM-B3LYP": "CAM-B3LYP",
    "TD-wB97XD": "TD-ωB97X-D",
}
_BASIS = {
    "STO-3G",
    "6-31G(d,p)",
    "6-31++G(d,p)",
    "6-311++G(d,p)",
    "6-31+G(d)",
    "6-31G(d)",
    "aug-cc-pVDZ",
    "cc-pVDZ",
    "def2-SVP",
    "def2-TZVP",
    "def2-TZVPP",
}
_CP2K = "DZVP-MOLOPT-SR-GTH / GTH-PBE"
_STEPS = {
    "opt": ("结构优化", "频率分析"),
    "raman": ("结构优化", "频率分析"),
    "ts": ("过渡态", "频率分析"),
    "qst2": ("过渡态", "频率分析"),
    "td": ("激发态",),
    "nmr": ("核磁屏蔽",),
    "conformers": ("构象采样",),
    **dict.fromkeys(("cp", "pyscf-cp", "pyscf-li-cp"), ("单点能", "反平衡校正")),
    **dict.fromkeys(("sp", "pyscf-sp", "xtb-sp", "xtb-alpb", "solvation", "periodic"), ("单点能",)),
}


class Context(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    reference_id: str | None = Field(pattern=r"^(?:ref|bib)-[0-9a-f]{20}$")


def _targets(plan):
    method, basis = plan.get("method"), plan.get("basis")
    task = plan.get("task")
    terms = []
    limits = []

    def add(kind, *labels):
        terms.extend({"kind": kind, "label": label} for label in labels)

    if method in _METHODS:
        add("method", _METHODS[method])
    elif method == "ETKDGv3 + MMFF94s":
        add("method", "ETKDGv3", "MMFF94s")
    else:
        method = "请对照方案原文"
        limits.append("此方案没有唯一受支持的方法标签，只列可辨认的线索。")
    if method in {"PBE-D3", "Quantum ESPRESSO · PBE + D3"}:
        add("dispersion", "D3")
    if basis in _BASIS:
        add("basis", basis)
    elif basis == _CP2K:
        add("basis", "DZVP-MOLOPT-SR-GTH")
        add("parameter", "GTH-PBE")
        if plan["id"] in ("cp2k-pbe", "cp2k-pbe-d3") and task == "periodic":
            add("software", "CP2K")
            add("parameter", "CUTOFF 500 Ry", "REL_CUTOFF 60 Ry")
            limits.append(
                "两项截断是当前模板的起测值。逐元素核对局域基组、赝势与价电子数，另查 k 点和网格收敛。"
            )
    elif basis in {"内置参数化原子轨道", "分子力场，无轨道基组"}:
        limits.append("该模型没有单独指定的高斯基组，不要借用其他步骤的基组。")
    else:
        basis = "请对照方案原文"
        limits.append("未指定可直接逐词对照的单一基组，需核对各组分及计算步骤。")
    add("step", *_STEPS.get(task, ()))
    if task == "xtb-alpb":
        add("medium", "气相", "ALPB")
        limits.append("须另查溶剂名称、标准态和同构型气相参照。")
    elif task == "solvation" and plan.get("continuum") in ("SMD", "IEFPCM"):
        add("medium", "气相", plan["continuum"])
    elif task in ("pyscf-cp", "pyscf-sp", "pyscf-li-cp", "xtb-sp"):
        add("medium", "气相")
    elif "gaussian" in plan.get("engines", []) and task != "solvation":
        add("medium", "IEFPCM" if plan.get("solvent_model") else "气相")
    if plan["id"] == "li-cp-pbe0-svp":
        limits.append("须人工核查 Li⁺ 与其余全部配体的分片、电荷、自旋、冻结几何及全簇基组反平衡计算。")
    elif plan["id"] == "li-pbe0-svp":
        limits.append("须另查是否为单锂、闭壳层、气相整簇的 RKS 单点。")
    if not plan.get("ready"):
        limits.append("当前方案仅供规划或尚缺输入。识别术语不能解除执行限制。")
    return {"method": method, "basis": basis, "targets": terms, "limitations": limits}


def register(app, route, jobs):
    # A server restart invalidates bindings. No excerpt, analysis, session entry
    # or capability is retained. Nothing from this endpoint authorizes a review.
    key = secrets.token_bytes(32)

    def respond(pid, query):
        with jobs.writing(pid) as project:
            plan = workflow.same_plan(project, query)
            if project["updated_at"] != query.updated_at:
                raise Conflict(STALE)
            if plan["id"].startswith("macro-") or any(
                row["role"] == "macromolecule" for row in project["systems"]
            ):
                raise ValueError("读方法段仅限常规非生物物化及材料方案。")
            ref = {}
            if query.reference_id is not None:
                rows = [r for r in reading._records(project) if r.get("id") == query.reference_id]
                if len(rows) != 1:
                    raise Conflict(STALE)
                ref = rows[0]
            year = str(ref.get("year", ""))
            return {
                **query.model_dump(),
                "version": __version__,
                "binding": hmac.digest(
                    key, encode([pid, project["updated_at"], plan, ref]), "sha256"
                ).hex(),
                "citation": {
                    "doi": _normalize(ref.get("doi")),
                    "year": year if re.fullmatch(r"[12][0-9]{3}", year) else "",
                },
                **_targets(plan),
            }

    @app.post(route + ACTIONS[0])
    async def context(pid: str, req: Request):
        try:
            body = await req.body()
            if len(body) > MAX_BYTES:
                raise ValueError
            query = Context.model_validate(decode(body.decode("utf-8")))
        except (TypeError, ValueError, RecursionError, OverflowError):
            raise ValueError(INVALID) from None
        return await run_in_threadpool(respond, pid, query)

    @app.get("/assets/method-clues.mjs")
    def reader_module():
        return FileResponse(MODULE, media_type="text/javascript")
