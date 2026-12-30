"""Read-only coordination preparation files from server-derived fields only."""

from __future__ import annotations

import csv
from hashlib import sha256
from io import StringIO

from . import __version__, examples
from .review_archive import review_zip
from .storage import Conflict, encode


def _csv(columns, rows):
    table = StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(columns.split())
    writer.writerows(rows)
    return table.getvalue().encode("utf-8-sig")


def _clean_xyz(original):
    # Only a byte-identical bundled example has a trusted, distributable comment.
    # User atom lines have already passed a strict element + three numbers grammar.
    if original == examples.AQUA_IRON:
        return original.encode()
    lines = original.strip("\r\n").splitlines()
    return (
        "\n".join([str(len(lines) - 2), "MolWeave fixed coordinates (Angstrom)", *lines[2:]]) + "\n"
    ).encode()


def archive(data, original):
    from .metal_spin_plot import plot

    s = data["structure"]
    if sha256(original.encode()).hexdigest() != s["source_sha256"]:
        raise Conflict("原始 XYZ 已变化。")
    xyz = _clean_xyz(original)
    choice = data["selection"]
    center = choice["center"]
    site = s["atoms"][center - 1]["element"]
    source = (
        "机理谱原创六水合铁(II)教学坐标，未优化、非实测"
        if s["example"]
        else "本机已保存的单一 XYZ 模型，来源及使用权需自行核实"
    )
    record = {
        **data,
        "version": __version__,
        "kind": "metal-spin",
        "source": source,
        "coordinate_unit": "Å",
        "angle_unit": "degree",
        "structure_file_sha256": sha256(xyz).hexdigest(),
        "environment": "gas",
        "quantity": "preparation_only",
        "state_convention": "M=2S+1, Ms=S, N_alpha - N_beta=M-1",
    }
    notes = [
        f"MolWeave 机理谱 {__version__} · 配位与垂直自旋准备单 / Coordination and vertical spin preparation",
        source,
        f"气相 {s['formula']}，中心 {site}{center}，总电荷 {s['charge']:+d}，总电子数 {s['electrons']}。",
        f"用户指定形式氧化数 {choice['oxidation']:+d}，配体合计形式电荷 {data['ligand_charge']:+d}。",
        f"闭壳层配体假设下的局部计数 d{data['d_electrons']}（族号减氧化数）。"
        if data["d_electrons"] is not None
        else "未假设配体闭壳层，不列局部 d 计数。",
        *[
            f"M={r['multiplicity']}，S={r['spin']:g}，Nα={r['n_alpha']}，Nβ={r['n_beta']}，目标 S(S+1)={r['s2']:g}。"
            for r in data["states"]
        ],
        "原子按原 XYZ 顺序从 1 起编号。structure.xyz 保留原子行，用户注释已移除。结构图是正交投影，虚线只指所选距离。",
        "donors.csv 列中心到各供体的三维距离（Å），angles.csv 为供体–中心–供体夹角（°），states.csv 为两个候选的电子分配。",
        "preparation.json 保留原值和原始输入、整理后 XYZ、包内 structure.xyz 三项 SHA-256。原件请另行留存。校验和不认证来源。",
        "N = ΣZ − 总电荷。按 Mₛ=S，Nα=(N+M−1)/2，Nβ=(N−M+1)/2。S(S+1) 以 ℏ² 为单位。",
        *s["warnings"],
        *data["warnings"],
        "垂直比较要求两态共用同一几何、电荷、方法、基组、积分网格与介质。将来实算须另行确认，核查 SCF 收敛、占据和自旋污染。",
        "金属规划中的高级方法需独立验证。交换比例、基组、多参考特征和环境均可能改变排序。不得将垂直差当作绝热能隙或自由能。",
        "No energy or wavefunction was computed. This worksheet contains coordinates. Check permissions before sharing.",
        "背景阅读（不代表复现、近期检索或期刊分区）",
        "https://doi.org/10.1063/1.1710046",
        "https://doi.org/10.1063/1.2353829",
    ]
    return review_zip(
        {
            "structure.xyz": xyz,
            "preparation.json": encode(record),
            "donors.csv": _csv(
                "center center_element donor element distance_angstrom",
                [(center, site, r["index"], r["element"], r["distance"]) for r in data["distances"]],
            ),
            "angles.csv": _csv(
                "donor_a center donor_b angle_deg",
                [(r["a"], center, r["b"], r["degrees"]) for r in data["angles"]],
            ),
            "states.csv": _csv(
                "charge electrons multiplicity spin n_alpha n_beta target_s2",
                [
                    (
                        s["charge"],
                        s["electrons"],
                        r["multiplicity"],
                        r["spin"],
                        r["n_alpha"],
                        r["n_beta"],
                        r["s2"],
                    )
                    for r in data["states"]
                ],
            ),
            "structure.svg": plot(data),
            "README.txt": ("\n".join(notes) + "\n").encode(),
        },
        "metal-spin",
    )
