"""Re-read an archived coordination model and check two proposed total spin states.

The planner, a solver request and this read-only worksheet are separate. The
geometry and state checks can also be repeated before a future calculation.
"""

from __future__ import annotations

import math
import re
from hashlib import sha256
from itertools import combinations

import numpy as np
from pydantic import Field

from . import chemistry, complete_model, examples, schema_versions, visual
from .chemistry.context import GAS, MAIN, Z, position, valid_state
from .chemistry.questions import question_inputs
from .ensemble import _measurements
from .frame_project import check_header_state
from .models import Payload
from .sdf_group import fingerprint
from .storage import Conflict, Missing

PLANS = {"metal-dft", "metal-casscf"}
MAX_XYZ = 128 * 1024
MAX_ATOMS = 128
LIGANDS = MAIN | {"Br"}
SOURCE_ERROR = "原始 XYZ、整理坐标或项目登记无法核对，请先检查本机备份，或用可靠原件另建项目。"


class Invalid(ValueError):
    """A recoverable scope or selection problem. Never echo free-form input."""


class Selection(Payload):
    center: int
    donors: list[int] = Field(min_length=2, max_length=8)
    oxidation: int
    closed_shell_ligands: bool
    multiplicities: list[int] = Field(min_length=2, max_length=2)


def _metal(symbol):
    return 21 <= Z[symbol] <= 30


def geometry(atoms):
    """Number and measure every atom, without inferring bonds or ligand membership."""
    if not 3 <= len(atoms) <= MAX_ATOMS:
        raise Invalid("请用 3–128 原子的单中心配合物，保留完整配体。")
    centers = [i for i, atom in enumerate(atoms, 1) if _metal(atom["element"])]
    if len(centers) != 1:
        raise Invalid("仅支持恰好一个第一过渡系中心（Sc–Zn）。请核对元素和原件，多中心请沿用原规划。")
    if any(a["element"] not in LIGANDS and not _metal(a["element"]) for a in atoms):
        raise Invalid("除一个 Sc–Zn 中心外，配体仅支持 H、B、C、N、O、F、Si、P、S、Cl、Br。")
    center = centers[0]
    xyz = [position(a) for a in atoms]
    rows = []
    for i, (atom, point) in enumerate(zip(atoms, xyz, strict=True), 1):
        for j, previous in enumerate(xyz[: i - 1], 1):
            if math.dist(point, previous) < 0.35:
                raise Invalid(f"第 {j} 和 {i} 个原子重合或间距小于 0.35 Å。请核对单位和坐标后另建。")
        distance = math.dist(point, xyz[center - 1])
        rows.append(
            {
                "index": i,
                "element": atom["element"],
                "x": point[0],
                "y": point[1],
                "z": point[2],
                "distance": distance,
                "eligible": i != center and atom["element"] != "H" and 1.30 <= distance <= 3.50,
            }
        )
    return center, rows


def _read(system):
    text = system["text"]
    if not isinstance(text, str) or len(text.encode()) > MAX_XYZ:
        raise Invalid("普通单帧 XYZ 最大 128 KiB，请缩短注释，核实原子数后另建。")
    lines = text.strip("\r\n").splitlines()
    if not 5 <= len(lines) <= MAX_ATOMS + 2:
        raise Invalid("请提供 3–128 原子的普通单帧 XYZ。")
    if re.search(r"(?i)\b(?:lattice|pbc|properties|cell|tv)\s*(?:=|:)", lines[1]):
        raise Invalid("仅核对气相分子。请确认没有晶胞或周期边界，并使用普通 XYZ。")
    if any(
        not re.fullmatch(r"[ \t]*[a-zA-Z]{1,2}(?:[ \t]+[0-9.eEdD+\-]+){3}[ \t]*", line)
        for line in lines[2:]
    ):
        raise Invalid("请使用普通 XYZ 元素符号和三列 Å 数值，以空格或制表符分隔。")
    q, m = system["charge"], system["multiplicity"]
    if type(q) is not int or abs(q) > 6:
        raise Invalid("请按原体系明确填写 −6 至 +6 的分子总电荷，再另建项目。不要用金属氧化数代填。")
    try:
        check_header_state(lines[1], q, m, allow_unknown=True)
    except ValueError:
        raise Invalid(
            "XYZ 注释中的电子态不明确或与项目冲突。请核实电荷与多重度，另建后复核。"
        ) from None
    try:
        st = visual.prepare_structure(system)
    except ValueError as err:
        collision = re.match(r"原子 ([0-9]+)、([0-9]+) 间距小于", str(err))
        if collision:
            raise Invalid(
                f"原子 {collision[1]}、{collision[2]} 重合或间距小于 0.35 Å，请检查单位和原件。"
            ) from None
        raise Invalid(
            "无法核对 XYZ。请检查单位、坐标、电子数、总电荷与已填写多重度的奇偶性。"
        ) from None
    if st["periodic"] or st["cell"] or any(st["pbc"]):
        raise Invalid("仅支持非周期的普通 XYZ，请回规划核对模型边界。")
    return st


def model(project):
    """Check a planning model in memory. Use inspect for any saved project or export."""
    if len(project["systems"]) != 1:
        raise Invalid("请将一个完整配合物作为单一体系保存，多个体系请分开核对。")
    system = project["systems"][0]
    if (
        system["format"] != "xyz"
        or system["role"] not in ("primary", "complex")
        or system.get("fragments")
    ):
        raise Invalid("请用主要体系或复合物角色保存一份完整的 XYZ，不分片。仅有文字时可先补充结构。")
    if project.get("solvent", "").strip().casefold() not in GAS or project.get("solvent_model"):
        raise Invalid("仅支持气相。若研究问题允许，请另建气相模型。原溶剂项目仍按原规划使用。")
    st = _read(system)
    if len(project["structures"]) != 1:
        raise Invalid("没有可核对的单一三维结构。请查看原项目解析提示并另建完整的 XYZ。")
    saved = project["structures"][0]
    # Do not bind to optional drawing guesses or derived illustrations.
    keys = (
        "id",
        "format",
        "name",
        "role",
        "charge",
        "multiplicity",
        "fragments",
        "original",
        "xyz",
        "formula",
        "atoms",
        "periodic",
        "cell",
        "pbc",
    )
    if system["id"] != "s1" or fingerprint([st[k] for k in keys]) != fingerprint(
        [saved[k] for k in keys]
    ):
        raise Conflict(SOURCE_ERROR)
    center, rows = geometry(st["atoms"])
    try:
        inputs = question_inputs(project)
    except ValueError:
        raise Invalid("配位准备仅适用于常规非生物物化与无害材料。请回到规划核对体系。") from None
    inputs["direction"] = project["direction"]
    available = [a for a in project["plans"] if a["id"] in PLANS]
    choice = project["selected_plan_id"] or "metal-dft"
    if choice not in PLANS or choice not in {a["id"] for a in available}:
        raise Invalid("请从金属配位的方案对比或已选的金属规划进入，保留原项目。")
    # Only a genuine manual metal proposal can lead to this worksheet.
    rebuilt = [a for a in chemistry.project_plans(inputs) if a["id"] in PLANS]
    if (
        project["version"] not in schema_versions(1)
        or fingerprint(available) != fingerprint(rebuilt)
        or any(a["task"] != "manual" or a["ready"] is not False or a["engines"] for a in available)
    ):
        raise Conflict("配位规划无法按保存的体系复核。请核对版本与备份，或从原件另建。")
    original = st["original"]
    example = original.strip("\r\n").replace("\r\n", "\n") == examples.AQUA_IRON.strip("\r\n")
    warnings = [
        "限普通非生物单中心气相分子。请逐项核实配体、质子化、总电荷与原子顺序。",
        "距离按原件三维坐标计算。仅列 1.30–3.50 Å 内的非氢配体原子供选择，该窗口不判定成键或配位数。",
    ]
    if not project.get("solvent", "").strip():
        warnings.append("项目未填溶剂，本表沿用规划的气相约定。请核实这一边界适合你的模型。")
    if example:
        warnings.insert(
            0,
            "坐标来自机理谱原创教学模型，未优化、非实测。示例为 Fe(II) 配六个中性水，+2 电荷。请另核当前电子态。",
        )
    if st["multiplicity"] is None:
        warnings.append("原项目未填多重度。手选两种候选不会补写原项目。")
    if sum(r["eligible"] for r in rows) < 2:
        warnings.append("范围内不足两个候选供体。请检查模型单位和组成，本准备单不能继续。")
    return {
        "source_sha256": sha256(original.encode()).hexdigest(),
        "xyz_sha256": sha256(st["xyz"].encode()).hexdigest(),
        "example": example,
        "formula": st["formula"],
        "atom_count": len(rows),
        "charge": st["charge"],
        "multiplicity": st["multiplicity"],
        "electrons": sum(Z[r["element"]] for r in rows) - st["charge"],
        "metal_index": center,
        "atoms": rows,
        "warnings": warnings,
    }


def verify_files(store, project):
    """Recheck the two archived XYZ byte strings and both file registrations."""
    try:
        complete_model._check_coordinates(store, project)
    except (Conflict, Missing, OSError, ValueError, LookupError):
        raise Conflict(SOURCE_ERROR) from None


def inspect(store, project):
    """Verify saved input, source coordinates, identity and matching planning assumptions."""
    try:
        result = model(project)
        verify_files(store, project)
        return result
    except Invalid:
        raise
    except (OSError, TypeError, LookupError, AttributeError, ArithmeticError, ValueError, Missing):
        raise Conflict(SOURCE_ERROR) from None


def _spin_states(structure, selected):
    metal = structure["atoms"][selected.center - 1]["element"]
    group = Z[metal] - 18
    ox = selected.oxidation
    n = structure["electrons"]
    if not 0 <= ox <= min(group, 7):
        raise Invalid(
            f"请核对 {metal} 的形式氧化数。本准备单限 0 至 +{min(group, 7)}，不代表范围内各价态都存在。"
        )
    d = None
    if selected.closed_shell_ligands:
        d = group - ox
        if not 0 <= d <= 10:
            raise Invalid("族号减形式氧化数超出 d⁰–d¹⁰，不能使用简化离子计数。")
        if (n - (Z[metal] - ox)) % 2:
            raise Invalid(
                "按此氧化数，配体合计电子数为奇数，与闭壳层假设冲突。请复核价态、电荷和配体。"
            )
    if selected.multiplicities[0] == selected.multiplicities[1]:
        raise Invalid("请选择两种不同的候选总自旋多重度。")
    states = []
    for m in selected.multiplicities:
        if not 1 <= m <= 11 or not valid_state(n, m):
            parity = "奇" if n % 2 == 0 else "偶"
            raise Invalid(f"总电子数 {n}，M 须为 1–11 中的{parity}数，且不超过电子数加一。请核对两态。")
        if d is not None and m - 1 > min(d, 10 - d):
            raise Invalid(
                f"闭壳层配体和局部 d{d} 的简化模型下 M 最高为 {min(d, 10 - d) + 1}。请核实两态和配体假设。"
            )
        spin = (m - 1) / 2
        states.append(
            {
                "multiplicity": m,
                "spin": spin,
                "n_alpha": (n + m - 1) // 2,
                "n_beta": (n - m + 1) // 2,
                "s2": spin * (spin + 1),
            }
        )
    return states, d


def prepare(structure, selected):
    """Evaluate explicit choices on the output of inspect, never on a client-supplied structure."""
    if selected.center != structure["metal_index"]:
        raise Invalid("中心必须是原件中唯一的第一过渡系金属。请按原子编号选择。")
    ids = selected.donors
    rows = structure["atoms"]
    if len(set(ids)) != len(ids) or any(
        not 1 <= i <= len(rows) or not rows[i - 1]["eligible"] for i in ids
    ):
        raise Invalid("请选择 2–8 个不同供体，须在原件中，非中心、非氢且距中心 1.30–3.50 Å。")
    states, d = _spin_states(structure, selected)
    pairs = list(combinations(ids, 2))
    groups = [[a, selected.center, b] for a, b in pairs]
    coords = np.array([[position(row) for row in rows]], dtype=float)
    angles = _measurements.measure(coords, groups, [r["element"] for r in rows])
    warnings = [
        "两个候选沿用相同原件、总电荷和原子顺序。M = 2S + 1，按 Mₛ = S 分配 α、β 电子。S(S+1) 为目标值，不是已算的 ⟨S²⟩。",
        "形式氧化数不等于原子净电荷。配体合计形式电荷为分子总电荷减去金属形式氧化数，未给各配体分配电荷。",
        "只在闭壳层配体及单中心离子假设下，以族号减形式氧化数估计局部 d 计数。它不能确定基态。"
        if d is not None
        else "未采用闭壳层配体假设，仅核对总电子数和多重度。不推断局部 d 计数、配体自旋或耦合。",
        "只有几何与电子态准备信息，未计算能量。夹角和近邻不证明构型、成键或稳定性。",
    ]
    return {
        "structure": structure,
        "selection": selected.model_dump(),
        "ligand_charge": structure["charge"] - selected.oxidation,
        "d_electrons": d,
        "states": states,
        "distances": [{k: rows[i - 1][k] for k in ("index", "element", "distance")} for i in ids],
        "angles": [
            {"a": a, "b": b, "degrees": v["series"][0]} for (a, b), v in zip(pairs, angles, strict=True)
        ],
        "warnings": warnings,
    }
