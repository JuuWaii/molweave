"""Three independent single points, using the exact positions of the G09 handoff."""

from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations

from . import metal_pair, path_exchange, path_geometry
from ._report_zip import digest, require
from .compute import _conformer, _xtb_pbe0
from .compute import _conformer_worker as worker
from .compute._common import EH_KJ
from .storage import encode

ROLES = ("A", "peak", "B")
TOTAL_SECONDS = 3 * worker.PATH_SETTINGS["max_seconds"]
REASONS = {
    "engine": "请检查独立 Python 和 PySCF 2.15.0 的配置。也可使用原三点文件交接。",
    "timeout": "单帧或整批超过时限，未采纳数值。请检查本机负载。",
    "scf": "SCF 未收敛。请先核实几何与闭壳层假设。",
    "invalid": "无法重核三帧输入、收敛轨迹或单点输出。未采纳数值，请重新预览。",
    "changed": "预览时的 Python 环境已更改，请重新预览。",
    "cancelled": "已停止这次三点计算，未采纳数值。",
}


class Failed(Exception):
    """Only public, bounded messages cross the worker boundary."""


@dataclass(frozen=True)
class Plan:
    view: dict
    inputs: tuple[bytes, ...]
    geometries: tuple[bytes, ...]

    def digest(self):
        return digest(encode([self.view, *map(digest, self.inputs), *map(digest, self.geometries)]))


def plan(report):
    """Discard the original upload after the nested replay. Keep only a fixed projection."""
    exchange = report["exchange"]
    require(exchange["available"], "须先通过两侧正曲率核对，且落点唯一对应 A 和 B。")
    points = list(path_exchange._positions(report))
    elements = [a["element"] for a in points[0][1]]
    size = worker.path_size(elements)
    n, ne, nao = size
    config = dict(
        worker.PATH_SETTINGS,
        atoms_count=n,
        electrons=ne,
        basis_functions=nao,
        total_seconds=TOTAL_SECONDS,
    )
    view = {
        "sha256": report["sha256"],
        "package_version": report["package_version"],
        "descent_zip_sha256": report["descent"]["sha256"],
        "assignment": report["result"]["assignment"],
        "frames": exchange["frames"],
        "config": config,
    }
    require(
        ne % 2 == 0
        and ne == report["descent"]["seed"]["electrons"]
        and n == report["descent"]["seed"]["atoms_count"]
        and [r for r, _ in points] == exchange["frames"],
        "请重新核对原包的中性单重态与三帧指派。",
    )
    if any(x > limit for x, limit in zip(size, worker.PATH_LIMITS, strict=True)):
        reason = "三点试算限 4–12 原子、60 电子、144 个球基函数以内。仍可导出原三点文件。"
        return Plan(view, (), ()), reason
    inputs, geometries = [], []
    for row, atoms in points:
        coords = path_geometry._points(atoms)
        require(
            [a["element"] for a in atoms] == elements
            and [a["index"] for a in atoms] == list(range(1, n + 1))
            and path_geometry._bonds(elements, coords) == report["descent"]["seed"]["bonds"],
            "三帧的原子顺序或几何连接检查不一致，请先复查原包。",
        )
        geometry = path_geometry.coordinates(atoms).encode("ascii")
        sites = [[e, xyz] for e, xyz in zip(elements, coords.tolist(), strict=True)]
        job = worker.path_job(sites, row["role"], report["sha256"], digest(geometry))
        inputs.append(worker.encode(job))
        geometries.append(geometry)
    return Plan(view, tuple(inputs), tuple(geometries)), ""


def _read(payload, files):
    worker.validate_path(payload)
    data = _conformer.verify_transcript(payload, files)
    worker.require(data["grid_points"] <= 10_000_000)
    return data


def run(plan, environment, deadline, cancelled, phase):
    evidence = []
    for i, (role, payload) in enumerate(zip(ROLES, plan.inputs, strict=True)):
        phase(role, i)
        if cancelled():
            raise Failed(REASONS["cancelled"])
        if time.monotonic() >= deadline:
            raise Failed(REASONS["timeout"])
        if metal_pair.installation() != environment:
            raise Failed(REASONS["changed"])
        job = worker.validate_path(payload)
        worker.require(job["role"] == role and job["source_sha256"] == plan.view["sha256"])
        limit = min(deadline, time.monotonic() + job["max_seconds"])
        status, files = _xtb_pbe0.execute_point(
            "pyscf-path-pbe0", payload, environment[0], cancelled, limit
        )
        if status != "success":
            raise Failed(REASONS[status])
        _read(payload, files)
        evidence.append(files)
    phase("audit", 3)
    if metal_pair.installation() != environment:
        raise Failed(REASONS["changed"])
    return tuple(evidence)


def _difference(x, y):
    return (Decimal(str(x)) - Decimal(str(y))) * Decimal(str(EH_KJ))


def compare(frames):
    """A separate A zero for each model. Preserve differences before display rounding."""
    for f in frames:
        xtb = _difference(f["energy_eh"], frames[0]["energy_eh"])
        dft = _difference(f["pbe0_eh"], frames[0]["pbe0_eh"])
        f.update(xtb_kj_mol=float(xtb), pbe0_kj_mol=float(dft), shift_kj_mol=float(dft - xtb))
    summary = {"near_zero_kj_mol": 1, "warnings": []}
    for method, key, label in (("xtb", "energy_eh", "GFN2-xTB"), ("pbe0", "pbe0_eh", "PBE0")):
        summary[method + "_order"] = [f["role"] for f in sorted(frames, key=lambda f: f[key])]
        close = [
            f"{a['role']}/{b['role']}"
            for a, b in combinations(frames, 2)
            if abs(_difference(a[key], b[key])) < summary["near_zero_kj_mol"]
        ]
        if close:
            summary["warnings"].append(
                f"{label} 的 {'、'.join(close)} 相差不足 1 kJ/mol，接近或相同的读数不宜据此排序。"
            )
    return summary


def audit(plan, evidence):
    versions = None
    frames = []
    for role, row, payload, geometry, files in zip(
        ROLES, plan.view["frames"], plan.inputs, plan.geometries, evidence, strict=True
    ):
        point = _read(payload, files)
        worker.require(
            point["role"] == row["role"] == role
            and point["source_sha256"] == plan.view["sha256"]
            and point["xyz_sha256"] == digest(geometry)
        )
        worker.require(versions is None or versions == point["versions"])
        versions = point["versions"]
        frames.append(
            dict(
                row,
                pbe0_eh=point["energy_eh"],
                result_sha256=digest(files["result.json"]),
                output_sha256=digest(files["output.log"]),
                **{
                    k: point[k]
                    for k in (
                        "xyz_sha256",
                        "input_sha256",
                        "cycles",
                        "grid_points",
                        "trace_ds",
                        "converged",
                        "scf_history_eh",
                    )
                },
            )
        )
    return dict(plan.view, versions=versions, frames=frames, **compare(frames))
