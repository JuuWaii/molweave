"""Strict input validation for local, gas-phase GFN2-xTB batches. No calculation or file access."""

from __future__ import annotations

import math
import re
import unicodedata

import numpy as np

from . import _sample, _trajectory
from ._common import selected_structure
from ._conformers import _conformer

METHOD = "GFN2-xTB"
BASIS = "内置参数化原子轨道"
MAX_FRAMES = 8
MAX_POSITIONS = 1024
MAX_TEXT = 1_000_000
_PLAN = {
    "id": "xtb-gfn2",
    "task": "xtb-sp",
    "method": METHOD,
    "basis": BASIS,
    "engines": ["xtb"],
    "system_ids": ["s1"],
    "solvent_model": "",
}
_REPRESENTATIVE = re.compile(r"Representative ([1-9]\d?) MMFF94s relative \d+\.\d{8} kcal/mol")
# Header metadata may contradict the project. Do not extract or forward any instructions.
_KEY = re.compile(
    r"(?<![a-z])(?P<q>(?:total[_ -]?)?charge|chg|q|(?:总|净)?电荷(?:数)?)"
    r"(?![a-z])|(?<![a-z])(?P<m>(?:spin[_ -]?)?multiplicity|mult|multip|m|(?:自旋)?多重度)(?![a-z])"
    r"|(?<![a-z])(?P<spin>spin|uhf|unpaired|自旋|(?:m?s)(?=\s*[:=]))(?![a-z])",
    re.IGNORECASE,
)
_INT = re.compile(r"\s*(?:[=:为是]\s*)?['\"]?([+-]?[0-9]{1,3})['\"]?(?=$|[\s,;，；)\]}])")
_PAIR = re.compile(r"([+-]?\d{1,3})[\s,]+(\d{1,3})")
_CONFLICT = re.compile(
    r"(?i)\b(?:lattice|box|cell|properties|pbc|extxyz|magmoms?|initial_magmoms?|"
    r"doublet|triplet|quartet|quintet|sextet|"
    r"septet|octet|nonet|radical|open[-_ ]?shell|excited[-_ ]?state)\b"
    r"|周期性?边界|晶格|晶胞|分数坐标|自由基|开壳层|激发态|[二三四五六七八九双]重态"
)
_UNITS = re.compile(r"(?i)\b(?:length[_ -]?)?units?\s*[:=]\s*[\"']?([^\s\"',;]+)")


def context(project, source, plan=None):
    # Lazy import keeps the chemistry planner free to call ensemble.rdkit_ready.
    from ..chemistry import batch_xtb_plan

    if not isinstance(project, dict) or source not in ("xyz", "rdkit", "distance", "trajectory"):
        raise ValueError("批次只支持多帧 XYZ、已存轨迹、项目内 RDKit 代表构象或片段间距离序列。")
    expected = "rdkit-conformers" if source == "rdkit" else "xtb-gfn2"
    if project.get("selected_plan_id") != expected:
        raise ValueError("批次来源与已选方案不匹配，请重新选择并预览。")
    if source == "distance":
        from ..chemistry import distance_xtb_plan

        checked = distance_xtb_plan(project)
    else:
        checked = batch_xtb_plan(project)
    for candidate in (checked,) if plan is None else (checked, plan):
        if (
            not isinstance(candidate, dict)
            or candidate.get("ready") is not True
            or (candidate.get("batch_source") == "distance") != (source == "distance")
            or (source == "trajectory" and candidate.get("batch_source", source) != source)
            or any(candidate.get(k) != v for k, v in _PLAN.items())
        ):
            raise ValueError("批次必须使用已核准的气相 GFN2-xTB 固定几何单点方案。")
    system, structure, elements = selected_structure(
        project, {"id": expected, "system_ids": ["s1"]}, "s1"
    )
    charge = system.get("charge")
    if (
        len(project.get("systems", [])) != 1
        or len(project.get("structures", [])) != 1
        or not 2 <= len(elements) <= 256
        or any(
            type(item.get("charge")) is not int
            or item["charge"] != charge
            or type(item.get("multiplicity")) is not int
            or item["multiplicity"] != 1
            for item in (system, structure)
        )
    ):
        raise ValueError("批次需单体系、2–256 个原子，已准备结构与原输入的明确电荷和单重态须一致。")
    if system["format"] == "xyz":
        check_header(None, system["text"].strip("\r\n").splitlines()[1], charge)
    if source == "trajectory":
        from ..visual.formats import xyz_text

        if structure.get("original") != system["text"] or structure.get("xyz") != xyz_text(structure):
            raise ValueError("当前已准备结构与原输入不符，请重新核对轨迹来源。")
    return system, elements


def check_header(index, header, charge):
    text = unicodedata.normalize("NFKC", header).replace("−", "-")
    which = f"第 {index} 帧" if index else "原体系"
    if (
        any(unicodedata.category(ch) == "Cf" for ch in text)
        or _trajectory.UNSUPPORTED.search(text)
        or _CONFLICT.search(text)
        or any(
            m[1].casefold() not in {"å", "a", "angstrom", "angstroms", "埃"}
            for m in _UNITS.finditer(text)
        )
    ):
        raise ValueError(f"{which}仅支持 Å 单位、非周期、闭壳层单重态的标准 XYZ。")
    pair = _PAIR.fullmatch(text)
    if pair and (int(pair[1]), int(pair[2])) != (charge, 1):
        raise ValueError(f"{which}注释中的电荷和多重度与项目不符。")
    for m in _KEY.finditer(text):
        value = _INT.match(text, m.end())
        required = {"q": charge, "m": 1, "spin": 0}[m.lastgroup]
        if not value or int(value[1]) != required:
            raise ValueError(f"{which}注释含冲突或不明确的电子态。请核实电荷 {charge:+d}、多重度 1。")


def validate_positions(pos, index):
    if not np.isfinite(pos).all() or np.any(np.abs(pos) >= 1e5):
        raise ValueError(f"第 {index} 帧坐标须为有限数，绝对值必须小于 100000 Å。")
    coords = pos.tolist()
    if any(math.dist(a, b) < 0.5 for i, a in enumerate(coords) for b in coords[:i]):
        raise ValueError(f"第 {index} 帧存在小于 0.50 Å 的原子间距，请检查单位和重叠原子。")


def frame_text(elements, points, charge):
    # str(float) round-trips the parsed double. No rounding, alignment or unit conversion.
    lines = [str(len(elements)), f"MolWeave GFN2-xTB Angstrom charge={charge} multiplicity=1"]
    lines.extend(
        symbol + " " + " ".join(str(float(v)) for v in row)
        for symbol, row in zip(elements, points, strict=True)
    )
    return "\n".join(lines) + "\n"


def validate_indices(indices, available, n_atoms):
    if (
        not isinstance(indices, list)
        or not 2 <= len(indices) <= MAX_FRAMES
        or any(type(i) is not int or not 1 <= i <= available for i in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError(f"请按所需次序提供 2–8 个不重复的整数序号，范围 1–{available}。")
    if len(indices) * n_atoms > MAX_POSITIONS:
        raise ValueError("批次总原子数不得超过 1024，请减少帧数。")


def validate_mapping(source, indices, count, n_atoms, *, available=None):
    """The host checks the archive. A comparison may know only its selected frame numbers."""
    limit = count
    if source == "trajectory":
        limit = min(_trajectory.MAX_FRAMES, _trajectory.MAX_POSITIONS // n_atoms)
        if available is not None:
            if type(available) is not int or not count <= available <= limit:
                raise ValueError("原始轨迹帧数与批次或轨迹上限不符。")
            limit = available
    elif source == "rdkit":
        limit = _sample.COUNT
    validate_indices(indices, limit, n_atoms)
    if len(indices) != count or (
        source not in ("rdkit", "trajectory") and indices != list(range(1, count + 1))
    ):
        raise ValueError("批次输入与来源序号不一致。")


def prepare_xtb_frames(
    project: dict, *, text: str, source: str = "xyz", indices: list[int] | None = None
) -> dict:
    """The host resolves the original trajectory or RDKit run and verifies the file digest."""
    if source == "distance":
        raise ValueError("距离序列须从项目原始两片段几何生成，不接收多帧文本。")
    from_trajectory = source == "trajectory"
    limit = _trajectory.MAX_BYTES if from_trajectory else MAX_TEXT
    if not isinstance(text, str) or not 1 <= len(text) <= limit or re.search(r"[\ud800-\udfff]", text):
        if from_trajectory:
            raise ValueError("请核对已存原始轨迹，须为不超过 16 MiB 的 UTF-8 多帧 XYZ。")
        raise ValueError("请输入非空的标准 XYZ 文本，限 100 万字符。")
    system, elements = context(project, source)
    n = len(elements)
    from_rdkit = source == "rdkit"
    if not from_trajectory and not from_rdkit and indices is not None:
        raise ValueError("普通 XYZ 按全体原始帧顺序计算，请勿另外指定序号。")
    mol = _sample.validated_molecule(system) if from_rdkit else None
    if mol is not None and [a.GetSymbol() for a in mol.GetAtoms()] != elements:
        raise ValueError("当前 SMILES 的补氢顺序与已准备结构不一致。")

    def header(index, title):
        if from_rdkit:
            marker = _REPRESENTATIVE.fullmatch(title)
            if not marker or int(marker[1]) != index:
                raise ValueError(f"第 {index} 个代表构象的原始序号或格式不符，请重做 RDKit 筛查。")
        else:
            if from_trajectory and re.fullmatch(r"Frame \d+ aligned to frame 1 \(angstrom\)", title):
                raise ValueError(f"第 {index} 帧含工作台对齐标记，请使用原始轨迹。")
            check_header(index, title, system["charge"])

    frame_limit = _sample.COUNT if from_rdkit else MAX_FRAMES
    positions, _ = _trajectory._read(
        text, elements, limit=None if from_trajectory else frame_limit, check_header=header
    )
    available = len(positions)
    # All original frames passed the parser and state checks above. Only selected
    # trajectory frames count against the xTB budget and stricter geometry checks.
    if from_trajectory:
        validate_indices(indices, available, n)
    checked = indices if from_trajectory else range(1, available + 1)
    for number in checked:
        coords = positions[number - 1]
        validate_positions(coords, number)
        if mol is not None and not _sample.stereo_matches(mol, _conformer(coords)):
            raise ValueError(f"第 {number} 个代表与 SMILES 的立体化学不一致。")
    warnings = [
        "已核对元素序列，无法辨别同元素原子互换、断键或未声明的电子态变化。请确认编号、总电荷和单重态相同，并已展开周期边界。",
    ]
    if from_trajectory:
        warnings.append(
            "批内序号从 1 开始，原始轨迹帧号保留所选顺序。仅所选帧检查 0.50 Å 最小间距并计入计算预算。"
        )
    elif from_rdkit:
        warnings.append("仅复用 RDKit 代表构象的几何与编号。重新计算 GFN2-xTB 单点，不使用力场能量。")
        if indices is None:
            count = min(MAX_FRAMES, available, MAX_POSITIONS // n)
            indices = list(range(1, count + 1))
            warnings.append(
                f"未指定代表序号，默认选取 {available} 个已保留代表中的前 {count} 个（1–{count}）。"
            )
    else:
        indices = list(range(1, available + 1))
    if not from_trajectory:
        validate_indices(indices, available, n)
    frames = [frame_text(elements, positions[i - 1], system["charge"]) for i in indices]
    if len(set(frames)) < len(frames):
        warnings.append("所选帧含完全相同的坐标，请核实是否需要重复计算。")
    return {
        "frames": frames,
        "indices": indices.copy(),
        "frame_count": len(indices),
        "available_count": available,
        "atom_count": n,
        "warnings": warnings,
    }
