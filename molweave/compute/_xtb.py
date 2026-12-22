"""GFN2-xTB gas-phase single points. No native libraries in the web process."""

import csv
import io
import json
import math
import re
from hashlib import sha256

from ._common import ELEMENTS, value

METHOD = "GFN2-xTB"
BASIS = "内置参数化原子轨道"
VERSION = "0.8.0"
VALENCE = {
    symbol: count
    for count, group in enumerate(
        ("H Li Na K", "Be Mg Ca", "B Al Ga", "C Si Ge", "N P As", "O S Se", "F Cl Br I"), 1
    )
    for symbol in group.split()
}
NOTES = [
    "GFN2-xTB 半经验气相单点，几何未经本次计算优化。显式溶剂仅代表给定有限簇。",
    "只比较组成、电荷、电子态、介质及计算设置相同的构型。单个总能不能给出结合能或溶剂化自由能。",
    "力为能量梯度的负值。部分电荷依赖模型，不能据此指定氧化态。",
]


def job(project, plan, structures):
    """Build from checked coordinates, never from browser-supplied worker parameters."""
    from molweave.chemistry import xtb_ready

    expected = {
        "id": "xtb-gfn2",
        "task": "xtb-sp",
        "method": METHOD,
        "basis": BASIS,
        "system_ids": ["s1"],
        "engines": ["xtb"],
        "solvent_model": "",
    }
    if any(plan.get(k) != v for k, v in expected.items()) or not xtb_ready(project):
        raise ValueError("当前体系与 GFN2-xTB 固定几何方案不匹配，请核对准入条件并重新选择。")
    sites, q, m, groups = structures["s1"]
    original = project["systems"][0]
    if type(original.get("charge")) is not int or type(original.get("multiplicity")) is not int:
        raise ValueError("原始体系须明确总电荷和多重度。")
    if original.get("format") in ("xyz", "pdb"):
        # Reject stale edited coordinates or mixed source / structure pairs.
        from molweave.visual import prepare_structure

        fresh = prepare_structure(original)
        if (
            fresh["cell"]
            or any(fresh["pbc"])
            or sites != [(a["element"], [a[k] for k in "xyz"]) for a in fresh["atoms"]]
        ):
            raise ValueError("坐标或边界与原始输入不符，请重新准备结构。")
    elements = [el for el, _ in sites]
    n = len(elements)
    if not 2 <= n <= 256 or any(el not in VALENCE for el in elements) or abs(q) > 6 or m != 1:
        raise ValueError("GFN2-xTB 需 2–256 个已支持的主族原子，总电荷 −6 至 +6，闭壳层单重态。")
    electrons = sum(VALENCE[el] for el in elements) - q
    # Number of spatial valence orbitals in the pinned GFN2 parameterization.
    numbers = [ELEMENTS.index(el) for el in elements]
    orbitals = sum(1 if z == 1 else 4 if z <= 11 or z == 19 else 9 for z in numbers)
    if electrons % 2 or not 0 < electrons <= 2 * orbitals:
        raise ValueError("价电子数与 GFN2-xTB 闭壳层轨道容量不相容。")
    if not isinstance(groups, list) or (
        groups
        and (
            not 2 <= len(groups) <= 128
            or not all(isinstance(g, list) and g and all(type(i) is int for i in g) for g in groups)
            or sorted(i for g in groups for i in g) != list(range(1, n + 1))
        )
    ):
        raise ValueError("如需片段电荷，须按原子序号分成 2–128 组，完整覆盖且无重叠。")
    return {
        "method": METHOD,
        "basis": BASIS,
        "medium": "gas",
        "task": "singlepoint",
        "tblite": VERSION,
        "charge": q,
        "multiplicity": m,
        "uhf": 0,
        "elements": elements,
        "numbers": numbers,
        "positions_angstrom": [xyz for _, xyz in sites],
        "fragments": groups,
        "valence_electrons": electrons,
        "spatial_orbitals": orbitals,
        "bohr_angstrom": 0.529177210544,  # CODATA 2022
        "electronic_temperature_k": 300,
        "electronic_kbt_eh": 300 * 1.380649e-23 / 4.3597447222060e-18,
        "accuracy": 0.1,
        "max_iter": 250,
    }


def xyz(job):
    title = f"{METHOD} Angstrom charge={job['charge']} multiplicity=1 fixed geometry"
    rows = [str(len(job["numbers"])), title]
    for el, coords in zip(job["elements"], job["positions_angstrom"], strict=True):
        rows.append(el + " " + " ".join(str(x) for x in coords))
    return "\n".join(rows) + "\n"


def instructions(stem):
    return (
        "GFN2-xTB 固定几何复算说明\n"
        f"{stem}.xyz 为 Å 坐标。请核对电荷和多重度，普通 XYZ 无法可靠传递这些设置。\n"
        f"在空目录中将 {stem}-job.json 复制为 job.json。使用已安装 tblite {VERSION} 的独立 Python，"
        "从可信 MolWeave 源码中找到 molweave/compute/_xtb_worker.py，"
        "在该空目录执行 Python -I -B -u 加该脚本绝对路径。请勿运行来历不明的脚本。\n"
        "也可通过 tblite.interface.Calculator 单独复算。按 numbers 和 positions_angstrom 顺序输入，"
        "将 Å 坐标除以 bohr_angstrom 得到 bohr，设 charge 和 uhf。"
        "按 JSON 设置 accuracy、max-iter 和 temperature（electronic_kbt_eh，单位 Eh），调用 singlepoint()。\n"
        "核对正常退出、收敛及 done.json。总能用 Eh，梯度用 Eh/bohr，部分电荷用 e。"
        "片段序号从 1 开始，仅用于部分电荷求和。电子温度 300 K 只用于轨道占据。\n"
        + "\n".join(NOTES)
        + "\n"
    ).encode()


def _numeric(x):
    # Reject nonfinite or pathological values before computing sums and norms.
    return type(x) in (int, float) and -1e8 < x < 1e8


def _vector(v, n):
    return isinstance(v, list) and len(v) == n and all(_numeric(x) for x in v)


def _cycles(log, energy, max_iter):
    """Accept only a complete matching SCC table for optional plotting."""
    history = []
    for row in log.splitlines():
        parts = row.split()
        if len(parts) != 4 or not parts[0].isdigit():
            continue
        if parts[0] != str(len(history) + 1).encode() or len(history) >= max_iter:
            return []
        try:
            current, de, drho = map(float, parts[1:])
        except ValueError:
            return []
        if not all(map(_numeric, (current, de, drho))):
            return []
        history.append(current)
    if not history or abs(history[-1] - energy) > 1e-8:
        return []
    return history


def result(payload, data, log):
    """Accept only a complete worker result, never a last unconverged SCC iterate."""
    params = json.loads(payload)
    raw = json.loads(data)
    n = len(params["numbers"])
    versions = raw["versions"]
    energy = raw["energy_eh"]
    gradient = raw["gradient_eh_bohr"]
    charges = raw["atomic_charges_e"]
    occupations = raw["orbital_occupations_e"]
    if (
        set(raw)
        != {
            "input_sha256",
            "method",
            "converged",
            "versions",
            "energy_eh",
            "gradient_eh_bohr",
            "atomic_charges_e",
            "orbital_occupations_e",
        }
        or set(versions) != {"tblite", "python", "numpy"}
        or raw["input_sha256"] != sha256(payload).hexdigest()
        or raw["method"] != METHOD
        or raw["converged"] is not True
        or versions["tblite"] != VERSION
        or not all(
            re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", versions[k]) for k in ("numpy", "python")
        )
        or not _numeric(energy)
        or f"GFN2-xTB energy (Eh) = {energy:.16g}".encode() not in log.splitlines()
        or not isinstance(gradient, list)
        or len(gradient) != n
        or not all(_vector(row, 3) for row in gradient)
        or not _vector(charges, n)
        or abs(math.fsum(charges) - params["charge"]) > 1e-5
        or not _vector(occupations, params["spatial_orbitals"])
        or not all(-1e-8 <= x <= 2 + 1e-8 for x in occupations)
        or abs(math.fsum(occupations) - params["valence_electrons"]) > 1e-5
    ):
        raise ValueError("GFN2-xTB 输出未通过完整性与电荷守恒检查。")

    forces = [[-g for g in row] for row in gradient]
    norms = [math.hypot(*v) for v in forces]
    peak = norms.index(max(norms))
    rms = math.sqrt(math.fsum(v**2 for v in norms) / (3 * n))
    elements = params["elements"]
    low, high = charges.index(min(charges)), charges.index(max(charges))
    values = [
        value("GFN2-xTB 总能", energy),
        value(f"最大原子力模长（{elements[peak]}{peak + 1}）", norms[peak], "Eh/bohr"),
        value("梯度分量均方根", rms, "Eh/bohr"),
        value(f"最小部分电荷（{elements[low]}{low + 1}）", charges[low], "e"),
        value(f"最大部分电荷（{elements[high]}{high + 1}）", charges[high], "e"),
        value("部分电荷总和", math.fsum(charges), "e"),
    ]
    notes = NOTES.copy()
    groups = params["fragments"]
    totals = [math.fsum(charges[i - 1] for i in g) for g in groups]
    if groups:
        notes.append("按输入分组汇总完整簇的部分电荷，未单独计算片段或校正基组重叠误差。")
        values.extend(value(f"片段 {i} 部分电荷和", q, "e") for i, q in enumerate(totals, 1))
    if any(1e-3 < x < 2 - 1e-3 for x in occupations):
        notes.append("300 K 电子温度下存在分数占据，请用更高水平方法核对近简并与自旋。")
    history = _cycles(log, energy, params["max_iter"])
    return dict(
        engine="xtb",
        system_id="s1",
        method=METHOD,
        basis=BASIS,
        versions=versions,
        status="success",
        converged=True,
        medium="gas",
        electronic_temperature_k=params["electronic_temperature_k"],
        summary=f"GFN2-xTB 固定几何单点收敛。共 {n} 个原子，最大力出现在 {elements[peak]}{peak + 1}。",
        values=values,
        warnings=notes,
        energy_eh=energy,
        atom_count=n,
        xyz=xyz(params),
        charge=params["charge"],
        multiplicity=params["multiplicity"],
        gradient_eh_bohr=gradient,
        force_vectors_au=forces,
        atomic_charges_e=charges,
        max_force_eh_bohr=norms[peak],
        max_force_atom=peak + 1,
        rms_gradient_eh_bohr=rms,
        fragments=groups,
        fragment_charges_e=totals,
        raw_sha256=sha256(data).hexdigest(),
        **({"scf_history_eh": history, "scf_steps": len(history)} if history else {}),
    )


def atom_table(payload, result):
    params = json.loads(payload)
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(
        [
            "atom",
            "element",
            "fragment",
            "x_angstrom",
            "y_angstrom",
            "z_angstrom",
            "gradient_x_eh_bohr",
            "gradient_y_eh_bohr",
            "gradient_z_eh_bohr",
            "force_x_eh_bohr",
            "force_y_eh_bohr",
            "force_z_eh_bohr",
            "charge_e",
        ]
    )
    group = {j: i for i, g in enumerate(params["fragments"], 1) for j in g}
    for i, (el, pos, grad, force, q) in enumerate(
        zip(
            params["elements"],
            params["positions_angstrom"],
            result["gradient_eh_bohr"],
            result["force_vectors_au"],
            result["atomic_charges_e"],
            strict=True,
        ),
        1,
    ):
        writer.writerow([i, el, group.get(i, ""), *pos, *grad, *force, q])
    return table.getvalue().encode()
