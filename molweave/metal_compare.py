"""Read-only comparison of one or two independently verified vertical spin pairs."""

from __future__ import annotations

import json
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Annotated

import numpy as np
from pydantic import Field, field_validator
from starlette.responses import Response

from . import __version__, complete_model, metal_compare_files, metal_pair, metal_spin
from . import metal_pair_store as records
from . import metal_spin_api as sheet
from .compute import _metal_pair as calc
from .compute._metal_worker import digest, encode, require
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden

KIND = "metal-review"


class Compare(sheet.Inspect):
    run_ids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{12}$")]] = Field(min_length=1, max_length=2)

    @field_validator("run_ids")
    @classmethod
    def distinct(cls, value):
        require(len(set(value)) == len(value))
        return value


class Export(Compare, complete_model.Ticket):
    confirmed: bool


MODELS = {"compare": Compare, "compare-export": Export, "compare-revoke": complete_model.Ticket}


@dataclass
class Evidence:
    view: dict
    job: dict
    done: dict
    hashes: dict

    def common(self):
        # Do not drop future controls silently. Only the XC choice, run identity
        # and ordering of the two explicit selections can differ between jobs.
        selection = self.view["selection"]
        return {
            "job": {k: v for k, v in self.job.items() if k not in ("run_id", "method", "settings")},
            "settings": {k: v for k, v in self.job["settings"].items() if k != "xc"},
            "selection": {
                **selection,
                "donors": sorted(selection["donors"]),
                "multiplicities": sorted(selection["multiplicities"]),
            },
            "waters": self.view["waters"],
            "grids": [s["grid_points"] for s in self.view["states"]],
        }


def _read(store, p, q, key):
    request = metal_pair.Result(plan_id=q.plan_id, updated_at=q.updated_at, run_id=key)
    view, row, files = metal_pair.validated(store, p, request)
    done = json.loads(files["done.json"])
    counts = []
    for state in done["states"]:
        occ = state["occupations"]
        # The replay checked the integer occupation weights (2 for RKS, 1 for UKS).
        alpha, beta = (sum(x != 0 for x in arr) for arr in (occ[0], occ[-1]))
        require((alpha, beta) == (state["n_alpha"], state["n_beta"]))
        counts.append(
            {
                "multiplicity": state["multiplicity"],
                "alpha": alpha,
                "beta": beta,
                "orbitals": len(occ[0]),
            }
        )
    view.update(producer_version=row["version"], occupations=counts)
    return Evidence(view, json.loads(files["job.json"]), done, row["files"])


def _compatible(a, b):
    if a.view["method"] == b.view["method"]:
        raise Conflict("两份记录的方法相同。请各选一份 PBE 和 PBE0，或单独复核。")
    if a.view["versions"] != b.view["versions"]:
        raise Conflict("两次计算的 PySCF 或数值库版本不同。可分别复核，请勿直接相减。")
    if encode(a.common()) != encode(b.common()):
        raise Conflict("两次计算的原件、配位、电子态或数值设置不一致。请分别核对坐标和网格。")
    # An additional basis/geometry check. Do not require bitwise equality
    # of overlap integrals across different processors.
    if not np.allclose(
        calc._unpack(a.done["overlap"], 175), calc._unpack(b.done["overlap"], 175), rtol=0, atol=1e-10
    ):
        raise Conflict("两次计算的原子轨道重叠矩阵不一致。请分别核对原件。")


def review(store, p, q):
    metal_pair.current(p, q)
    evidence = sorted(
        (_read(store, p, q, k) for k in q.run_ids),
        key=lambda item: ("pbe", "pbe0").index(item.view["method"]),
    )
    change = flipped = None
    if len(evidence) == 2:
        pbe, hybrid = evidence
        _compatible(pbe, hybrid)
        first, second = pbe.view["delta_eh"], hybrid.view["delta_eh"]
        change = second - first
        flipped = first < 0 < second or second < 0 < first
    view = {
        "version": __version__,
        "records": [r.view for r in evidence],
        "change_eh": change,
        "change_kj_mol": None if change is None else change * calc.EH_KJ,
        "sign_changed": flipped,
        "files": list(metal_compare_files.FILES),
        "warnings": [
            "只比较同一气相几何的垂直电子能差。初猜、占据、自旋污染和有限基组均可能影响结果。",
            "不能据此认定基态、热力学稳定性、实验自旋或方法精度。未计入溶剂、结构弛豫和热修正。",
            "离线复核包包含实际坐标和计算诊断。分享前请核实权限，原项目与原始记录请另行保留。",
        ],
    }
    return view, evidence


def _unchanged(store, p, snapshot, evidence):
    # Catch replacement during replay, plotting or packaging. load checks every
    # member against the same digest-bound header, including the source geometry.
    for item in evidence:
        row, _ = records.load(store, p, item.view["run_id"])
        if digest(encode(row)) != item.view["record_sha256"]:
            raise Conflict(sheet.STALE)
    metal_spin.verify_files(store, p)
    if fingerprint(store.load(p["id"])) != snapshot:
        raise Conflict(sheet.STALE)


def respond(pid, action, q, store, jobs, previews):
    scope = (KIND, pid)
    if action == "compare-revoke":
        previews.revoke(q.preview_id, scope=scope)
        return {"revoked": True}
    exporting = isinstance(q, Export)
    with ExitStack() as stack:
        # A concurrent duplicate must not retire the lock holder's ticket.
        p = stack.enter_context(jobs.writing(pid))
        if exporting:
            stack.callback(previews.discard, q.preview_id, scope=scope)
            if not q.confirmed:
                raise Forbidden("请明确确认下载包含实际坐标、计算轨迹与来源摘要的复核包。")
        if p["id"] != pid:
            raise Conflict(sheet.STALE)
        snapshot = fingerprint(p)
        view, evidence = review(store, p, q)
        proof = {"snapshot": snapshot, "run_ids": q.run_ids, "view": fingerprint(view)}
        if exporting:
            previews.verify(KIND, p, proof, q.preview_id)
            blob = metal_compare_files.archive(view, evidence)
        _unchanged(store, p, snapshot, evidence)
        if exporting:
            previews.consume(KIND, p, proof, q.preview_id)
            return Response(
                blob,
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="MolWeave-metal-review.zip"'},
            )
        key = previews.issue(KIND, p, proof, scope=scope)["preview_id"]
        return {**view, "preview_id": key, "expires_in": previews.TTL}
