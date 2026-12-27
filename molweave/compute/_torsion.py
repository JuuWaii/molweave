"""Rigid rotations of one audited RDKit representative, in original atom order and Å."""

import math
from hashlib import sha256
from itertools import combinations, product

from . import _run, _xtb
from ._conformer import validated_representative
from ._conformer_worker import RADII

TARGETS = tuple(range(-180, 180, 30))
INVALID = "请选择候选中的四个连续重原子，中心轴须按 B < C 排列且为非环、非共轭单键。"


def _side(neighbors, start, stop):
    """Reachable set after deleting the central edge. Never infer bonds from a distance."""
    reached = {start}
    todo = [start]
    while todo:
        i = todo.pop()
        for j in neighbors[i]:
            if j not in reached and (i, j) != (start, stop):
                reached.add(j)
                todo.append(j)
    return sorted(reached)


def _angle(coords, atoms):
    import numpy as np

    from molweave.ensemble._measurements import _series

    a, b, c, d = (coords[i - 1] for i in atoms)
    # Exclude even nearly collinear arms: numerical existence alone does not make
    # setting this torsion a well-conditioned operation.
    axis = c - b
    for arm in (a - b, d - c):
        if np.linalg.norm(np.cross(axis, arm)) <= 0.1 * np.linalg.norm(axis) * np.linalg.norm(arm):
            return None
    return _series(coords[None, :, :], atoms)[0]


def _options(mol, coords):
    from rdkit import Chem

    neighbors = {
        a.GetIdx() + 1: sorted(n.GetIdx() + 1 for n in a.GetNeighbors()) for a in mol.GetAtoms()
    }
    heavy = {a.GetIdx() + 1 for a in mol.GetAtoms() if a.GetAtomicNum() > 1}
    options = []
    for bond in mol.GetBonds():
        b, c = sorted([bond.GetBeginAtomIdx() + 1, bond.GetEndAtomIdx() + 1])
        if (
            b not in heavy
            or c not in heavy
            or bond.GetBondType() != Chem.BondType.SINGLE
            or bond.IsInRing()
            or bond.GetIsAromatic()
            or bond.GetIsConjugated()
            or bond.GetBondDir() == Chem.BondDir.UNKNOWN
            or bond.GetStereo() != Chem.BondStereo.STEREONONE
        ):
            continue
        hyb = {atom.GetHybridization() for atom in (bond.GetBeginAtom(), bond.GetEndAtom())}
        if Chem.HybridizationType.SP3 not in hyb or not hyb <= {
            Chem.HybridizationType.SP2,
            Chem.HybridizationType.SP3,
        }:
            continue
        left = [i for i in neighbors[b] if i != c and i in heavy]
        right = [i for i in neighbors[c] if i != b and i in heavy]
        if not left or not right:
            continue
        fixed = _side(neighbors, b, c)
        rotating = _side(neighbors, c, b)
        if set(fixed).intersection(rotating) or set(fixed + rotating) != neighbors.keys():
            continue
        for a, d in product(left, right):
            atoms = [a, b, c, d]
            initial = _angle(coords, atoms)
            if initial is not None and math.isfinite(initial):
                options.append(
                    {
                        "atoms": atoms,
                        "initial_deg": round(initial, 10),
                        "fixed_atoms": fixed.copy(),
                        "rotating_atoms": rotating.copy(),
                    }
                )
    return sorted(options, key=lambda o: (o["atoms"][1:3], o["atoms"]))


def _source(project, plan, source):
    import numpy as np

    mol, data = validated_representative(project, plan, source)
    if data["position"] != 1:
        raise ValueError("扭转扫描只接受一个已选的 RDKit 代表。")
    # The host verifies every representative against the original multi-frame XYZ,
    # SDF and audit. Rank 1 also has an independently indexed single-frame copy.
    if data["rank"] == 1:
        path = f"results/{data['source_run_id']}/output/s1-conformers-lowest.xyz"
        lowest = [f.get("sha256") for f in project["files"] if f.get("path") == path]
        if lowest != [data["xyz_sha256"]]:
            raise ValueError("代表 1 与原筛查保留的单帧 XYZ 不符。")
    coords = np.array([position for _, position in data["atoms"]], dtype=float)
    return mol, data, coords, _options(mol, coords)


def torsion_options(project: dict, plan: dict, source: dict) -> list[dict]:
    """Return one canonical axis direction and every well-defined heavy-atom endpoint pair."""
    return _source(project, plan, source)[3]


def _rotate(coords, option, target):
    import numpy as np

    # Independent Rodrigues rotation about the directed B→C axis, never a
    # cumulative rotation from the previous target. The pivot C is copied.
    _, b, c, _ = option["atoms"]
    axis = coords[c - 1] - coords[b - 1]
    axis = axis / np.linalg.norm(axis)
    theta = math.radians(math.remainder(target - option["initial_deg"], 360.0))
    cosine, sine = math.cos(theta), math.sin(theta)
    moving = [i - 1 for i in option["rotating_atoms"] if i != c]
    vectors = coords[moving] - coords[c - 1]
    parallel = np.sum(vectors * axis, axis=1, keepdims=True) * axis
    result = coords.copy()
    result[moving] = (
        coords[c - 1] + parallel + cosine * (vectors - parallel) + sine * np.cross(axis, vectors)
    )
    return result


def _verify_geometry(before, after, elements, option, target):
    import numpy as np

    _, b, c, _ = option["atoms"]
    fixed, rotating = option["fixed_atoms"], option["rotating_atoms"]
    if not np.isfinite(after).all() or np.any(np.abs(after) >= 1e5):
        raise ValueError("旋转后的坐标超出允许范围。")
    if any(not np.array_equal(before[i - 1], after[i - 1]) for i in [*fixed, c]):
        raise ValueError("固定侧或轴端发生位移。")
    # Include the opposite pivot in each rigid body, so distances to *both*
    # ends of the axis must be preserved, including those of every hydrogen.
    for group in ([*fixed, c], [*rotating, b]):
        for i, j in combinations(group, 2):
            first = math.dist(before[i - 1], before[j - 1])
            second = math.dist(after[i - 1], after[j - 1])
            if abs(first - second) > 2e-10:
                raise ValueError("片内或到轴端的距离发生变化。")
    for i, j in product(fixed, rotating):
        if (i, j) == (b, c):
            continue
        minimum = max(1.0, 1.15 * (RADII[elements[i - 1]] + RADII[elements[j - 1]]))
        dist = math.dist(after[i - 1], after[j - 1])
        if dist < minimum:
            raise ValueError(f"原子 {i} 与 {j} 相距 {dist:.4f} Å，低于近接触下限 {minimum:.4f} Å。")
    actual = _angle(after, option["atoms"])
    if (
        actual is None
        or not math.isfinite(actual)
        or abs(math.remainder(actual - target, 360.0)) > 1e-7
    ):
        raise ValueError("输出坐标的二面角不可定义或与目标不一致。")
    # A measurement either side of the branch cut represents the same -180° point.
    return -180.0 if target == -180 else round(actual, 9)


def _point(project, mol, data, coords, option, position, target):
    import numpy as np

    from molweave.ensemble import _conformers, _sample

    elements = [a[0] for a in data["atoms"]]
    rotated = _rotate(coords, option, target)
    lines = [
        str(len(elements)),
        f"MolWeave GFN2-xTB Angstrom charge=0 multiplicity=1 torsion_deg={target}",
    ]
    lines.extend(
        f"{el} {x:.10f} {y:.10f} {z:.10f}" for el, (x, y, z) in zip(elements, rotated, strict=True)
    )
    text = "\n".join(lines) + "\n"
    # Feed and validate the exported decimal positions, not the internal rotation array.
    after = np.array([[float(v) for v in row.split()[1:]] for row in lines[2:]])
    actual = _verify_geometry(coords, after, elements, option, target)
    if not _sample.stereo_matches(mol, _conformers._conformer(after)):
        raise ValueError("输出坐标与原分子立体化学不符。")
    sites = list(zip(elements, after.tolist(), strict=True))
    params = _xtb.settings(project, {"s1": (sites, 0, 1, [])})
    digest = sha256(text.encode()).hexdigest()
    params.update(
        schema="molweave.xtb-torsion.v1",
        batch_source="torsion",
        torsion_position=position,
        plan_id="rdkit-conformers",
        system_id="s1",
        source_run_id=data["source_run_id"],
        source_digest=data["source_digest"],
        source_status=data["source_status"],
        source_xyz_sha256=data["xyz_sha256"],
        rank=data["rank"],
        rdkit_id=data["rdkit_id"],
        rdkit_version=data["rdkit_version"],
        bonds=data["bonds"],
        xyz_sha256=digest,
        **option,
        target_deg=target,
        actual_deg=actual,
        angle_unit="degree",
        threads=1,
        max_seconds=60,
        batch_max_seconds=300,
    )
    return {
        "position": position,
        "target_deg": target,
        "actual_deg": actual,
        "xyz": text,
        "xyz_sha256": digest,
        "input_json": _run._json(params).decode(),
    }


def torsion_frames(project: dict, plan: dict, source: dict, atoms: list[int]) -> list[dict]:
    """Preflight every point before returning any frame, with no solver dependency."""
    if type(atoms) is not list or len(atoms) != 4 or any(type(i) is not int for i in atoms):
        raise ValueError(INVALID)
    mol, data, coords, options = _source(project, plan, source)
    option = next((opt for opt in options if opt["atoms"] == atoms), None)
    if option is None:
        raise ValueError(INVALID)
    frames = []
    for position, target in enumerate(TARGETS, 1):
        try:
            frames.append(_point(project, mol, data, coords, option, position, target))
        except ValueError as exc:
            raise ValueError(
                f"第 {position} 点（{target}°）不可用。{exc} 请更换代表或扭转轴。"
            ) from None
        except (RuntimeError, ArithmeticError):
            raise ValueError(f"第 {position} 点（{target}°）未通过几何与立体化学复核。") from None
    return frames
