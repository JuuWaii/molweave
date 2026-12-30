"""Compare a user-selected subset of one archived periodic ENERGY_FORCE batch."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import Literal

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import force_records, forces, site_energy_export
from ._report_zip import Archive
from .assistant._protocol import decode
from .models import Payload
from .sdf_group import fingerprint
from .solid._grid_report import EV_PER_EH
from .storage import Conflict, Missing

ACTIONS = ("/site-energy/preview", "/site-energy/download", "/site-energy/revoke")
MAX_BYTES = 4096
INVALID = "请从同一运行依次选择 A、B，可再选 S 或 S、A′、B′。各体系只用一次，请勿传能量或坐标。"
_SCOPE = "site-energy"
_ROLES = ("A", "B", "S", "GA", "GB")
_KJ_PER_EH = Decimal("2625.49964")
# CP2K tokens have magnitude ≤ 1e10 and exponent ≥ −350. Include guard digits for unit conversions.
ENERGY_PRECISION = 400
_BAD = (
    KeyError,
    TypeError,
    ValueError,
    IndexError,
    AttributeError,
    OSError,
    ArithmeticError,
    RuntimeError,
    StopIteration,
    Missing,
)


class Selection(Payload):
    system_id: str = Field(pattern=r"^s[1-8]$")
    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Query(Payload):
    updated_at: str = Field(min_length=1, max_length=64)
    plan_id: Literal["cp2k-pbe", "cp2k-pbe-d3"]
    run_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    records: list[Selection] = Field(min_length=2, max_length=5)


class Revoke(Payload):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Download(Query, Revoke):
    pass


@dataclass
class _Point:
    # The keys use all 12 decimal places in the actual deck, never the rounded
    # position echoed by the log. Dict order is the 1-based original atom order.
    sites: dict[tuple, int]
    common: dict
    lattice: list
    record: dict
    binding: str

    @property
    def energy(self):
        return Decimal(self.record["energy_printed"])


def _point(store, p, q, role, selection):
    request = forces.Query(
        updated_at=q.updated_at,
        plan_id=q.plan_id,
        engine="cp2k",
        run_id=q.run_id,
        **selection.model_dump(),
    )
    try:
        data, digest, proof = force_records.crystal_point(store, p, request)
        source = data["source"]
        sid = selection.system_id
        (st,) = (s for s in p["structures"] if s["id"] == sid)
        if not (
            source["charge"] == st["charge"] == 0
            and source["multiplicity"] == st["multiplicity"] == 1
            and len(source["version"]) <= 32
            and len(proof["dispersion"] or "") <= 80
        ):
            raise ValueError
        sites = {
            (element, *map(Decimal, pos)): i for i, (element, *pos) in enumerate(proof["points"], 1)
        }
        if len({xyz[1:] for xyz in sites}) != source["atom_count"]:
            raise ValueError
        common = {
            k: source[k] for k in ("plan_id", "run_id", "project_version", "method", "basis", "version")
        }
        common.update(
            {k: proof[k] for k in ("controls", "k_mesh", "cutoff_ry", "rel_cutoff_ry", "dispersion")}
        )
        common["cell"] = data["cell"]
        record = {
            "role": role,
            **{
                k: source[k]
                for k in (
                    "system_id",
                    "input_sha256",
                    "output_sha256",
                    "structure_sha256",
                    "result_sha256",
                    "atom_count",
                    "charge",
                    "multiplicity",
                    "scf_steps",
                )
            },
            "elements": dict(sorted(Counter(site[0] for site in sites).items())),
            "source_format": st["format"],
            "source_sha256": sha256(st["original"].encode("utf-8")).hexdigest(),
            "energy_printed": proof["energy_printed"],
            "energy_eh": data["energy_eh"],
            "max_force": data["max_force"],
            "max_atoms": data["max_atoms"],
            "evidence_lines": proof["lines"],
        }
        return _Point(sites, common, [list(map(Decimal, v)) for v in proof["lattice"]], record, digest)
    except (*_BAD, Conflict):
        raise Conflict(
            f"{role}（{selection.system_id}）的同批单点无法复核。请检查是否已选同次成功的 CP2K "
            "ENERGY_FORCE，原结构、输入、收敛日志、结果与完整力表须一致。"
        ) from None


def energy_units(value):
    # No epsilon, clamping or arithmetic with rounded energy_eh values.
    values = {"eh": float(value), "ev": float(value * EV_PER_EH), "kj_mol": float(value * _KJ_PER_EH)}
    if not all(math.isfinite(v) and (v or not value) for v in values.values()):
        raise Conflict("打印能量之差超出可表示范围，请直接核对原日志。")
    return {**values, "exact_eh": str(value)}


def _partition(whole, substrate, guest):
    label = whole.record["role"]
    if not substrate.sites.keys() < whole.sites.keys():
        raise Conflict(
            f"S 必须是 {label} 中严格较小的一组原子。请按同一晶胞中的元素和原位输入坐标核对共有基底。"
        )
    remaining = whole.sites.keys() - substrate.sites.keys()
    if guest is not None and guest.sites.keys() != remaining:
        raise Conflict(
            f"{label}′ 与 {label} 扣除 S 的剩余原子不一致。请核对客体选择、元素和原位坐标，不要平移、"
            "弛豫或重复计入基底原子。"
        )
    return {
        "substrate_indices": [whole.sites[s] for s in substrate.sites],
        "guest_indices": [whole.sites[s] for s in guest.sites]
        if guest
        else sorted(whole.sites[s] for s in remaining),
    }


def _compare(points):
    a, b = points[:2]
    for other in points[1:]:
        if a.lattice != other.lattice or a.common != other.common:
            raise Conflict(
                "晶格、CP2K 版本、方法、基组、k 点或网格不一致。请选择同一批次和相同晶胞的成功单点。"
            )
    if a.record["elements"] != b.record["elements"]:
        raise Conflict("A 与 B 的原子数或元素计量不同。请先选同组成的两份完整计算胞。")
    warnings = [
        "B−A 为整胞电子能差，正值表示 B 的数值较高。未按分子数折算。微小差异请复查打印精度、SCF、网格和 k 点收敛。",
        "固定晶胞和坐标，力是未弛豫线索。未消除周期镜像或 BSSE，不代表吸附自由能、活化能或稳定性。",
    ]
    if a.sites.keys() == b.sites.keys():
        warnings.insert(0, "A、B 的元素与位置集合相同。只可核对数值一致性，不能视为不同位点。")
    substrate = frozen = None
    if len(points) == 2:
        warnings.append("只核对晶胞、组成与计算设置。未证明两者使用同一基底或存在吸附。")
    else:
        s = points[2]
        n = len(s.sites)
        substrate = {
            "atom_count": n,
            "guest_count": len(a.sites) - n,
            "a": _partition(a, s, points[3] if len(points) == 5 else None),
            "b": _partition(b, s, points[4] if len(points) == 5 else None),
        }
        if len(points) == 3:
            warnings.append("S 的元素和坐标在两侧均能逐一定位。余下原子仅核对计量，未扣除客体能量。")
        else:
            ga, gb = points[3:]
            left = a.energy - s.energy - ga.energy
            right = b.energy - s.energy - gb.energy
            frozen = {
                "a": energy_units(left),
                "b": energy_units(right),
                "guest_delta": energy_units(gb.energy - ga.energy),
                "delta": energy_units(right - left),
            }
            warnings.append(
                "S、A′、B′ 均为同盒冻结参照。客体自身的周期能量差可能非零，不能当作孤立气相或单分子吸附能。"
            )
    return {
        **a.common,
        "records": [point.record for point in points],
        "delta": energy_units(b.energy - a.energy),
        "substrate": substrate,
        "frozen": frozen,
        "units": {"cell": "Å", "energy": "Eh", "force": "Eh/bohr", "delta": ["Eh", "eV", "kJ/mol"]},
        "ev_per_eh": str(EV_PER_EH),
        "kj_mol_per_eh": str(_KJ_PER_EH),
        "warnings": warnings,
    }


def _batch(p, q, *, from_report):
    # A complete original registration is required. The selected systems may
    # differ in size, but not in the batch that produced their outputs.
    chosen = {s.system_id for s in q.records}
    files = [f for f in p["files"] if f.get("system_id") in chosen]
    if len({f["id"] for f in files}) != len(files):
        raise Conflict("所选体系的原始文件登记有重复，请检查项目。")
    for members in (
        [f for f in files if f["scope"] == "plan" and f["kind"] == "inp"],
        [f for f in files if f.get("run_id") == q.run_id and f["kind"] == "log"],
    ):
        if (
            len(members) != len(chosen)
            or {f["system_id"] for f in members} != chosen
            or (not from_report and len({f["bundle"] for f in members}) != 1)
        ):
            raise Conflict("输入或输出的批次登记不一致，请选择同一项目、方案和运行的完整原件。")


def _registration(p, q, points):
    # No storage key, title, export date, bibliography or global project revision.
    # Bind selected public provenance and the same per-point receipt as the project.
    ids = {s.system_id for s in q.records}
    (event,) = (e for e in p["events"] if e.get("run_id") == q.run_id)
    times = {
        r["system_id"]: r["recorded_at"]
        for r in p["results"]
        if r["run_id"] == q.run_id and r["system_id"] in ids
    }
    entries = sorted(
        (
            f["path"],
            f["id"],
            f["system_id"],
            f["scope"],
            f.get("run_id"),
            f["kind"],
            f["size"],
            f["sha256"],
        )
        for f in p["files"]
        if f.get("system_id") in ids
        and (
            (f["scope"] == "plan" and f["kind"] == "inp")
            or (f["scope"] == "result" and f.get("run_id") == q.run_id and "/output/" in f["path"])
            or (f["scope"] == "structure" and f["kind"] in {"xyz", "csv", "poscar", "cif"})
        )
    )
    return fingerprint(
        [
            "site-records-v1",
            p["id"],
            p["version"],
            q.plan_id,
            q.run_id,
            event["time"],
            times,
            [[point.record["system_id"], point.binding] for point in points],
            entries,
        ]
    )


def inspect_points(store, p, q):
    if p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
        raise Conflict("项目或方案已变化，请重新打开结果并选择同批体系。")
    _batch(p, q, from_report=isinstance(store, Archive))
    points = [_point(store, p, q, role, selection) for role, selection in zip(_ROLES, q.records)]
    with localcontext() as ctx:
        ctx.prec = ENERGY_PRECISION
        data = _compare(points)
    data["registration_sha256"] = _registration(p, q, points)
    return data, {"binding": fingerprint([[point.binding for point in points], data])}, points


def register(app, route, store, jobs, previews):
    def respond(pid, q):
        scope = (_SCOPE, pid)
        if type(q) is Revoke:
            previews.revoke(q.preview_id, scope=scope)
            return {"revoked": True}
        download = isinstance(q, Download)
        claim = jobs.writing if download else jobs.reading_sites
        with claim(pid) as p:
            if not download:
                previews.discard_scope(scope)
            try:
                data, proof, _ = inspect_points(store, p, q)
                if download:
                    previews.consume(_SCOPE, p, proof, q.preview_id)
                else:
                    ticket = previews.issue(_SCOPE, p, proof, scope=scope)
                    return dict(data, preview_id=ticket["preview_id"], expires_in=previews.TTL)
            except _BAD:
                raise Conflict("无法复核原项目中的周期记录和文件，请检查原件。") from None
            finally:
                if download:
                    previews.discard(q.preview_id, scope=scope)
        return Response(
            site_energy_export.archive(data),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-site-energy.zip"'},
        )

    async def read(pid, req, model):
        try:
            raw = await req.body()
            if len(raw) > MAX_BYTES:
                raise ValueError
            q = model.model_validate(decode(raw.decode("utf-8")))
            if isinstance(q, Query) and (
                len(q.records) not in (2, 3, 5)
                or len({r.system_id for r in q.records}) != len(q.records)
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise ValueError(INVALID) from None
        return await run_in_threadpool(respond, pid, q)

    @app.post(route + ACTIONS[0])
    async def preview(pid: str, request: Request):
        return await read(pid, request, Query)

    @app.post(route + ACTIONS[1])
    async def download(pid: str, request: Request):
        return await read(pid, request, Download)

    @app.post(route + ACTIONS[2])
    async def revoke(pid: str, request: Request):
        return await read(pid, request, Revoke)
