"""Ordered A/B arithmetic for two independently replayed Li⁺ basis results."""

import math
from itertools import combinations

from . import __version__
from ._report_zip import require
from .compute._common import EH_KJ
from .compute._worker import li_ligand_edges

# Every job and every point has already been rebuilt against its versioned worker.
# Grid size after pruning and iteration counts are observations, not SCF settings.
_SETTINGS = (
    "schema",
    "task",
    "plan_id",
    "system_id",
    "charge",
    "multiplicity",
    "electrons",
    "method",
    "reference",
    "bases",
    "medium",
    "unit",
    "pyscf_version",
    "scf_count",
    "grid_level",
    "conv_tol",
    "max_cycle",
    "threads",
    "max_memory_mb",
    "density_fitting",
    "timeout_seconds",
    "eh_to_kj_mol",
)
_POINT = (
    "key",
    "basis",
    "active",
    "ghost",
    "charge",
    "multiplicity",
    "electrons",
    "basis_functions",
    "converged",
)
_STATUS = {
    "same_file": "A、B 是同一份结果原件。这里只能核对重复数据，不能称为两个构型。",
    "same_coordinates": "两份原件的同号原子坐标完全相同。只看计算一致性，不把读数差异解释成构型效应。",
    "same_distances": "同号原子间的距离变化均不超过 1×10⁻¹⁰ Å。仅核对一致性，不能分辨镜像或判定构型变化。",
    "different": "同号原子间距有变化。差值描述这两份输入，不能仅从数值变化判断其物理意义。",
}
_NOTES = (
    "结果包 A、B 的顺序决定 B−A 的符号。正值指 B 的相互作用能或校正量更高。换基组一律取 TZVP−SVP。",
    "系统仅按原编号和配体距离规则检查，不能证明化学身份、等价原子或手性对应。多氧按原号核对，未按远近重排。",
    "两图是各自输入取向的正交投影，未叠合。Li–O 三维距离不能确定成键或配位数，整簇能量不能分摊给某个氧。",
    "气相固定几何反平衡相互作用能不含片段形变、热或溶剂效应。差值不证明构型稳定性、基组收敛或溶液结合自由能。",
    "只核对包内数据及两侧可见的设置，未重跑 SCF，不能认证来源、实际执行或科学结论。",
)


def _coordinates(view):
    return [(row["element"], (row["x"], row["y"], row["z"])) for row in view["atoms"]]


def _compatible(a, b, left, right):
    require(len(left) == len(right), "两包原子数不同。请核对是否为同一配体和相同的分子组成。")
    require(
        [e for e, _ in left] == [e for e, _ in right],
        "两包元素顺序不同。只按原编号对照，请取同一配体、顺序一致的原包。",
    )
    require(
        list(li_ligand_edges(left)) == list(li_ligand_edges(right)),
        "按原配体距离规则，两包的同号邻接关系不同。请检查配体、取代位置和原子顺序。",
    )
    require(a["cp_fragments"] == b["cp_fragments"], "两包的分片、编号、电子态或电荷不一致。")
    require(
        a["versions"] == b["versions"],
        "两包的计算环境版本不同。请分别查看并核对 PySCF、Libxc、NumPy 和 SciPy。",
    )
    require(
        all(a[k] == b[k] for k in _SETTINGS) and a["eh_to_kj_mol"] == EH_KJ,
        "两包的电子态、计算设置或能量换算不一致，不能作同口径对照。",
    )
    for x, y in zip(a["levels"], b["levels"], strict=True):
        for p, q in zip(x["points"], y["points"], strict=True):
            require(
                all(p[k] == q[k] for k in _POINT) and p["converged"] is True,
                "两包的 SCF 点、片段、借用基函数或收敛状态不一致。",
            )


def _terms(level):
    ab, a, b, ag, bg = (p["energy_eh"] for p in level["points"])
    return {"raw": (ab, -a, -b), "cp": (ab, -ag, -bg), "bsse": (a, -ag, b, -bg)}


def _difference(*terms):
    """Sum signed electronic energies once for each contrast, then convert to kJ/mol."""
    out = {}
    for metric in ("raw", "cp", "bsse"):
        eh = math.fsum(sign * e for sign, group in terms for e in group[metric])
        out[metric + "_eh"] = eh
        out[metric + "_kj_mol"] = eh * EH_KJ
    return out


def compare(a, b):
    """Only receives output of the bounded standalone reader, never client tables."""
    left, right = _coordinates(a), _coordinates(b)
    _compatible(a["result"], b["result"], left, right)
    change = max(
        abs(math.dist(left[i][1], left[j][1]) - math.dist(right[i][1], right[j][1]))
        for i, j in combinations(range(len(left)), 2)
    )
    status = "different"
    if a["sha256"] == b["sha256"]:
        status = "same_file"
    elif left == right:
        status = "same_coordinates"
    elif change <= 1e-10:
        status = "same_distances"
    li = a["lithium"] - 1
    distances = []
    for i, (element, xyz) in enumerate(left):
        if element == "O":
            da = math.dist(left[li][1], xyz)
            db = math.dist(right[li][1], right[i][1])
            distances.append(
                {"oxygen": i + 1, "a_angstrom": da, "b_angstrom": db, "delta_angstrom": db - da}
            )
    sa, ta = map(_terms, a["result"]["levels"])
    sb, tb = map(_terms, b["result"]["levels"])
    return {
        "kind": "li_basis_pair",
        "version": __version__,
        "a_sha256": a["sha256"],
        "b_sha256": b["sha256"],
        "mapping_confirmed": True,
        "geometry_status": status,
        "max_pair_distance_change_angstrom": change,
        "lithium": li + 1,
        "distances": distances,
        "svp": _difference((1, sb), (-1, sa)),
        "tzvp": _difference((1, tb), (-1, ta)),
        "a_delta": _difference((1, ta), (-1, sa)),
        "b_delta": _difference((1, tb), (-1, sb)),
        "contrast": _difference((1, tb), (-1, ta), (-1, sb), (1, sa)),
        "warnings": [_STATUS[status], *_NOTES],
    }
