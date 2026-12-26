"""Deterministic tables and the numerical record shared by execution and replay."""

import csv
import io
import json
from decimal import Decimal, localcontext
from hashlib import sha256

from ._grid_log import UNVERIFIED, check_point
from ._grid_replay import check_sample
from ._grid_setup import EDGES, POINTS, fingerprint_of
from ._kpoints import K_FIELDS, K_FORMAT, PAIRS, TARGETS

# CODATA 2022. The same bohr is used in MolWeave's xTB workers.
EV_PER_EH = Decimal("27.211386245981")
A_PER_BOHR = Decimal("0.529177210544")
FAILURES = {
    "cancelled": "用户取消了本批计算。",
    "skipped": "前一点未通过，本点未启动。",
    "timeout": "超过单点或批次时间限制。",
    "quota": "引擎输出或临时文件超过限制，日志可能截断。",
    "process": "本机 CP2K 启动失败或未正常退出，请查看程序输出及诊断。",
    "changed": "CP2K 程序、数据或工作输入与本批配置不一致。",
}


def _csv(header, rows):
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(header.split())
    writer.writerows(rows)
    return text.getvalue().encode("utf-8")


def evaluate(
    point,
    payload,
    log,
    diag,
    outcome,
    previous,
    *,
    preserve_cell_failure=False,
    sample=None,
    history=None,
):
    """A failed run stays failed even if the engine printed apparent final values."""
    if (outcome == "skipped") != bool(previous and previous[-1]["status"] != "success"):
        raise ValueError("网格实验运行顺序异常。")
    if outcome == "skipped" and (log or diag):
        raise ValueError("未执行点不应有日志。")
    if outcome == "exited":
        version = previous[0]["version"] if previous else None
        data, reason = check_point(payload, log, diag, version)
        if data and sample is not None:
            try:
                check_sample(data, payload, log, diag, sample, history)
            except (ValueError, IndexError, KeyError, ArithmeticError):
                data, reason = None, "k 点采样、电子数、程序来源或串行日志与本批次不符。"
                if "volume_percent" in sample:
                    reason = "晶胞体积、固定 k 网格、电子数、程序来源或串行日志与本批次不符。"
        # v0.19 misread B/C atoms as duplicate lattice axes and stopped at a.
        # Keep that exact *failed* local receipt inspectable. This never upgrades
        # a point, changes a new run, or authorizes an external batch.
        if preserve_cell_failure and data and point == "a":
            coords = payload.split(b"UNIT angstrom\n", 1)[1].split(b"&END COORD", 1)[0]
            if any(row.strip().startswith((b"B ", b"C ")) for row in coords.splitlines()):
                data, reason = None, UNVERIFIED
    else:
        data, reason = None, FAILURES[outcome]
    status = "success"
    if reason:
        status = outcome if outcome in ("cancelled", "skipped") else "failed"
    cut, rel = (500, 60) if sample is not None else POINTS[point]
    return {
        "id": point,
        "cutoff_ry": cut,
        "rel_cutoff_ry": rel,
        **(sample or {}),
        "status": status,
        "energy_eh": float(data["energy_eh_printed"]) if data else None,
        "message": reason or "SCF 已收敛，正常结束，原子顺序与力表已核对。",
        "execution": outcome,
        "input_sha256": sha256(payload).hexdigest(),
        "output_sha256": sha256(log).hexdigest() if log else None,
        "stderr_sha256": sha256(diag).hexdigest() if diag else None,
        **(data or {}),
    }


def _forces_csv(elements, record):
    vectors = record["force_vectors_eh_per_bohr"]
    rows = ((i, el, *xyz) for i, (el, xyz) in enumerate(zip(elements, vectors, strict=True), 1))
    return _csv("atom element fx_eh_per_bohr fy_eh_per_bohr fz_eh_per_bohr", rows)


def _differences(records, elements, *, sampling):
    # Subtract the decimal digits printed by CP2K before rounding summary fields to JSON floats.
    by_id = {r["id"]: r for r in records}
    comparisons, details = [], []
    with localcontext() as ctx:
        ctx.prec = 60
        for src, dst in PAIRS if sampling else EDGES:
            a, b = by_id[src], by_id[dst]
            delta = Decimal(b["energy_eh_printed"]) - Decimal(a["energy_eh_printed"])
            mev = delta * EV_PER_EH * 1000 / len(elements)
            vectors = zip(
                elements, a["force_vectors_eh_per_bohr"], b["force_vectors_eh_per_bohr"], strict=True
            )
            maximum = Decimal(-1)
            for i, (el, x, y) in enumerate(vectors, 1):
                diff = [
                    (Decimal(v) - Decimal(u)) * EV_PER_EH / A_PER_BOHR
                    for u, v in zip(x, y, strict=True)
                ]
                norm = sum(d * d for d in diff).sqrt()
                details.append([src, dst, i, el, *map(float, diff), float(norm)])
                if norm > maximum:
                    maximum, atom = norm, i
            comparisons.append(
                {
                    "from": src,
                    "to": dst,
                    "parameter": "KPOINTS"
                    if sampling
                    else ("CUTOFF" if a["cutoff_ry"] != b["cutoff_ry"] else "REL_CUTOFF"),
                    "delta_mev_per_atom": float(mev),
                    "max_force_delta_ev_a": float(maximum),
                    "atom": atom,
                    "element": elements[atom - 1],
                }
            )
    return comparisons, details


def _sample_row(r):
    return [
        r["id"],
        r["cutoff_ry"],
        r["rel_cutoff_ry"],
        *r["k_mesh"],
        r["target_spacing_inv_a"],
        *r["spacing_inv_a"],
        r["nominal_points"],
        r["status"],
        r.get("energy_eh_printed"),
        r.get("scf_steps"),
    ]


def report(plan, decks, records, hashes, timeout, sampling=False):
    """Build derived files from checked inputs, actual process outcomes and reparsed logs."""
    if [r["id"] for r in records] != list(TARGETS if sampling else POINTS):
        raise ValueError("网格实验须按顺序提供全部记录。")
    deck = decks["b" if sampling else "a"].decode().splitlines()
    elements = [
        s.split()[0] for s in deck[deck.index("      UNIT angstrom") + 1 : deck.index("    &END COORD")]
    ]
    files, comparisons = {}, []
    status = next((r["status"] for r in records if r["status"] != "success"), "success")
    messages = {
        "success": "四点均通过核验。差值仅描述本晶胞在这四组辅助网格设置下的变化。",
        "failed": "本批未通过四点核验，不计算网格差值。请核对失败点的诊断与日志。",
        "cancelled": "本批已取消，不计算网格差值。",
    }
    warnings = [
        "本实验固定几何、晶胞、基组、赝势、泛函与 k 点。不能据此确认基组或 k 点收敛、结构稳定性与机理。",
        "仅适用于非磁性、非金属和整数占据假设。高对称晶胞的力可能接近零，仍需检查能量及目标性质。",
    ]
    if sampling:
        messages = {
            "success": "三档 k 点采样均通过核验。差值只反映本晶胞在三档取样下的变化。",
            "failed": "三档 k 点采样未完整通过核验，不计算差值。请检查失败档的日志。",
            "cancelled": "本批 k 点采样已取消，不计算差值。",
        }
        warnings = [
            "固定几何、晶胞、基组、赝势、泛函与 500/60 Ry 实空间网格。仅适用于非磁性、非金属、整数占据体相。",
            "名义点数是三方向网格的乘积。程序实际使用的不可约点数可能不同。三方向均为奇数时网格包含 Γ 点。",
            "变化可能非单调。细档仅作对照，不能据此判定 k 点、实空间网格或基组收敛、相稳定性或机理。",
        ]
    if any(r["stderr_sha256"] for r in records):
        warnings.append("程序有标准错误输出，请查看对应点的 stderr.txt。")
    if sampling:
        fields = (
            "id cutoff_ry rel_cutoff_ry k_a k_b k_c target_spacing_inv_a "
            "spacing_a_inv_a spacing_b_inv_a spacing_c_inv_a nominal_points status energy_eh scf_steps"
        )
        files["points.csv"] = _csv(fields, map(_sample_row, records))
    else:
        fields = "id cutoff_ry rel_cutoff_ry status energy_eh scf_steps"
        files["points.csv"] = _csv(
            fields,
            (
                [
                    r["id"],
                    r["cutoff_ry"],
                    r["rel_cutoff_ry"],
                    r["status"],
                    r.get("energy_eh_printed"),
                    r.get("scf_steps"),
                ]
                for r in records
            ),
        )
    for r in records:
        if r["status"] == "success":
            files[r["id"] + "/forces.csv"] = _forces_csv(elements, r)
    if status == "success":
        comparisons, details = _differences(records, elements, sampling=sampling)
        cols = "from to parameter delta_mev_per_atom max_force_delta_ev_a atom element"
        files["comparisons.csv"] = _csv(cols, ([c[k] for k in cols.split()] for c in comparisons))
        files["force-deltas.csv"] = _csv(
            "from to atom element dfx_ev_a dfy_ev_a dfz_ev_a norm_ev_a", details
        )
    summary = {
        "status": status,
        "message": messages[status],
        "warnings": warnings,
        "points": [
            {
                k: r.get(k)
                for k in (
                    "id",
                    "cutoff_ry",
                    "rel_cutoff_ry",
                    *(K_FIELDS if sampling else ()),
                    "status",
                    "energy_eh",
                    "energy_eh_printed",
                    "scf_steps",
                    "message",
                )
            }
            for r in records
        ],
        "comparisons": comparisons,
    }
    document = _document(plan, deck, elements, records, summary, hashes, timeout)
    document["format"] = K_FORMAT if sampling else "molweave-cp2k-grid-v1"
    document["directions"] = (
        "ΔE = (E_to − E_from) × eV/Eh × 1000 / N，单位 meV/原子。力差 = max_i ‖F_to,i − F_from,i‖₂ × (eV/Eh) / (Å/bohr)，单位 eV/Å。原子从 1 编号，并列取首个。"
    )
    files["kpoints.json" if sampling else "grid.json"] = _serialize(document)
    return summary, files


def _document(plan, deck, elements, records, summary, hashes, timeout):
    # Numeric arrays in the JSON, original decimal precision retained in each force CSV.
    exported = []
    for r in records:
        point = r.copy()
        if "force_vectors_eh_per_bohr" in r:
            point["force_vectors_eh_per_bohr"] = [
                list(map(float, xyz)) for xyz in r["force_vectors_eh_per_bohr"]
            ]
        exported.append(point)
    return {
        **summary,
        "points": exported,
        "plan_id": plan["id"],
        "system_id": "s1",
        "method": plan["method"],
        "basis": plan["basis"],
        "run_type": "ENERGY_FORCE",
        "charge": 0,
        "multiplicity": 1,
        "eps_scf": 1e-7,
        "max_scf": 120,
        "elements": elements,
        "atom_count": len(elements),
        "k_mesh": list(map(int, next(s for s in deck if "SCHEME MONKHORST-PACK" in s).split()[-3:])),
        "timeout_s": timeout,
        "point_timeout_s": min(300, timeout),
        "engine_sha256": hashes,
        "fingerprint": fingerprint_of(hashes),
        "units": {
            "ev_per_eh": str(EV_PER_EH),
            "angstrom_per_bohr": str(A_PER_BOHR),
            "constants": "CODATA 2022",
        },
    }


def _serialize(document):
    # Include the execution-only fields (e.g. deadline) in local consistency checks.
    # The host also pins the complete file bytes in a separate project receipt.
    document["record_sha256"] = sha256(
        json.dumps(document, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()
    return (
        json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n"
    ).encode()
