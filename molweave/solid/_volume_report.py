"""Derive the seven-point summary, reversible data tables and chart from checked logs."""

from decimal import Decimal, localcontext

from ._grid_report import A_PER_BOHR, EV_PER_EH, _csv, _document, _forces_csv, _serialize
from ._volume import PERCENT, V_FIELDS, V_FORMAT
from ._volume_fit import GPA_PER_EV_A3, GUARDS, METHOD, estimates
from ._volume_plot import volume_svg

_FIELDS = (
    "id",
    "cutoff_ry",
    "rel_cutoff_ry",
    *V_FIELDS,
    "status",
    "energy_eh",
    "energy_eh_printed",
    "scf_steps",
    "message",
    "relative_mev_per_atom",
    "max_force_ev_a",
    "max_force_atom",
)
_MESSAGE = {
    "success": "七个体积点均通过核验。相对能以本次最低采样能量为零。",
    "failed": "七点未全部通过核验，保留已核验单点，不比较能量或拟合。请检查失败点的日志。",
    "cancelled": "已取消体积扫描，保留已核验单点，不比较能量或拟合。",
}


def _table(rows, minima):
    header = (
        "id volume_percent scale volume_a3 status energy_eh relative_mev_per_atom "
        "sampled_minimum max_force_ev_a max_force_atom scf_steps cutoff_ry rel_cutoff_ry "
        "k_a k_b k_c spacing_a_inv_a spacing_b_inv_a spacing_c_inv_a nominal_points"
    )
    return _csv(
        header,
        (
            [
                r["id"],
                r["volume_percent"],
                r["scale"],
                r["volume_a3"],
                r["status"],
                r["energy_eh_printed"],
                r["relative_mev_per_atom"],
                int(r["id"] in minima) if minima else None,
                r["max_force_ev_a"],
                r["max_force_atom"],
                r["scf_steps"],
                r["cutoff_ry"],
                r["rel_cutoff_ry"],
                *r["k_mesh"],
                *r["spacing_inv_a"],
                r["nominal_points"],
            ]
            for r in rows
        ),
    )


def _measures(rows, count, complete):
    minima = []
    with localcontext() as ctx:
        ctx.prec = 60
        if complete:
            low = min(Decimal(r["energy_eh_printed"]) for r in rows)
        for r in rows:
            r.setdefault("energy_eh_printed", None)
            r.setdefault("scf_steps", None)
            r.update(relative_mev_per_atom=None, max_force_ev_a=None, max_force_atom=None)
            if r["status"] != "success":
                continue
            if complete:
                delta = Decimal(r["energy_eh_printed"]) - low
                r["relative_mev_per_atom"] = float(delta * EV_PER_EH * 1000 / count)
                if not delta:
                    minima.append(r["id"])
            squares = [sum(Decimal(v) ** 2 for v in xyz) for xyz in r["force_vectors_eh_per_bohr"]]
            maximum = max(squares)
            r["max_force_ev_a"] = float(maximum.sqrt() * EV_PER_EH / A_PER_BOHR)
            r["max_force_atom"] = squares.index(maximum) + 1
    return minima


def volume_report(plan, decks, records, hashes, timeout):
    if [r["id"] for r in records] != list(PERCENT):
        raise ValueError("体积扫描须按序记录全部七点。")
    deck = decks["d"].decode("ascii").splitlines()
    elements = [
        s.split()[0] for s in deck[deck.index("      UNIT angstrom") + 1 : deck.index("    &END COORD")]
    ]
    status = next((r["status"] for r in records if r["status"] != "success"), "success")
    rows = [r.copy() for r in records]
    minima = _measures(rows, len(elements), status == "success")
    fit = inner = None
    warnings = [
        "等比缩放晶胞和坐标，固定形状与分数坐标，未做内部松弛。只适用于三维非磁性、非金属、整数占据体相。",
        "固定参考晶胞的整数 k 网格，实际间距随体积改变。需另查基组、实空间网格和 k 点收敛及温度影响。",
        "曲率估计不代表实验体积模量、弹性张量、热力学稳定性、相变或机理证据。",
    ]
    if status == "success":
        fit, inner = estimates(rows, len(elements))
        if not fit["valid"]:
            warnings.append("七点未给出体积与模量估计。" + fit["reason"])
        elif not inner["valid"]:
            warnings.append("中央五点不能独立复核窗口敏感性。" + inner["reason"])
        else:
            warnings.append("对照七点与中央五点可观察估计对窗口的敏感性。残差不代表实验误差。")
    if any(r["stderr_sha256"] for r in rows):
        warnings.append("程序有标准错误输出，请查看对应点的 stderr.txt。")
    summary = {
        "status": status,
        "message": _MESSAGE[status],
        "warnings": warnings,
        "points": [{k: r[k] for k in _FIELDS} for r in rows],
        "minimum_ids": minima,
        "fit": fit,
        "central_fit": inner,
    }
    document = _document(plan, deck, elements, rows, summary, hashes, timeout)
    document["units"]["gpa_per_ev_a3"] = str(GPA_PER_EV_A3)
    document.update(
        format=V_FORMAT,
        reference_id="d",
        directions=(
            "体积为晶格行列式，单位 Å³/胞。标称体积比的立方根为三轴线性缩放系数。"
            "ΔE=(E−最低采样 E)×(eV/Eh)×1000/N，原始能量 Eh/胞，相对能 meV/原子。"
            "最大原子力=maxᵢ ‖Fᵢ‖₂ × (eV/Eh)/(Å/bohr)，单位 eV/Å。原子从 1 编号，并列取首个。"
        ),
        fit_method=METHOD,
        fit_screening=GUARDS,
        fit_windows={"fit": list(PERCENT), "central_fit": list(PERCENT)[1:-1]},
    )
    files = {"points.csv": _table(rows, minima), "volume.json": _serialize(document)}
    for row in rows:
        if row["status"] == "success":
            files[row["id"] + "/forces.csv"] = _forces_csv(elements, row)
    if status == "success":
        files["volume.svg"] = volume_svg(document)
    return summary, files
