"""Coordinate-bearing reproducibility files for the independent Li⁺ basis comparison."""

import csv
import io
import json

from .compute._frontier_worker import encode, xyz
from .frontier_export import _zip
from .frontier_records import LI_BASIS, describe

_GUIDE = """机理谱 · 单锂反平衡换基组复算
含原子坐标。geometry.xyz 为同序的计算几何（Å），第一号为首个原子。核对 job.json 中的 cp_fragments 及 geometry_sha256。
source_sha256 指向未打包的项目原 XYZ 字节，parent_input_sha256 指向原方案的输入。复算不读取旧能量或旧密度。
如有机理谱，可用 geometry.xyz 新建气相固定几何 Li⁺ 相互作用能项目，设总电荷 +1、单重态，选 Li⁺ 与配体反平衡方案。
在计算页单独打开换基组复算，核对原子编号和参考态后授权。项目和原文不同，来源摘要与运行号也会不同。
复算条件
PySCF 2.15.0，dft.rks.RKS，PBE0，spin=0，球谐基函数，grids.level=3，direct_scf，无密度拟合。
对 def2-SVP 和 def2-TZVP 分别顺序做下列 5 次独立单点，按输入顺序保留各自中心，片段均不弛豫。
AB 复合物 +1，A 仅 Li⁺，B 其余全部中性，A_ghost_B 在 A 上借用 B 基函数，B_ghost_A 在 B 上借用 A 基函数。
ghost-元素只保留该中心的基函数，不带核电荷和电子。各片段电子数和电荷与独立参考态相同。
conv_tol=1e-10，max_cycle=80，1 线程，PySCF max_memory=1024 MB（并非进程硬上限），整批最多 5400 秒。
raw = E(AB) − E(A) − E(B)
CP = E(AB) − E(A_ghost_B) − E(B_ghost_A)
BSSE 校正量 = [E(A) − E(A_ghost_B)] + [E(B) − E(B_ghost_A)]，CP = raw + BSSE。
能量由原始 Eh 计算后换算为 kJ/mol。相互作用能为负表示相对于本档冻结片段参考态降低。
方法依据（不作近期研究或分区证明）
Weigend & Ahlrichs · https://doi.org/10.1039/B508541A
Boys & Bernardi · https://doi.org/10.1080/00268977000101561
PySCF · https://pyscf.org/user/gto.html
"""
_RESULT = """复查
points.csv 列出两档的 10 个 SCF。comparison.csv 用未舍入 Eh 先在各档求差，最后一行是 TZVP 减 SVP 的相互作用能或校正量变化，不比较跨基组的总能。
summary.json 含换算系数和两档结果。done.json 含环境、片段、基函数指纹、迭代能、电子数核验 Tr(DS) 和收敛数据。
output.log 只含各点绑定行和 PySCF 设置、迭代及收敛行摘录。receipt.json 列出原件摘要。核对内部一致性不能认证来源或代替独立复算。
"""
_METRICS = ("raw_eh", "cp_eh", "bsse_eh", "raw_kj_mol", "cp_kj_mol", "bsse_kj_mol")
_POINT = (
    "basis",
    "key",
    "charge",
    "multiplicity",
    "electrons",
    "basis_functions",
    "converged",
    "cycles",
    "grid_points",
    "trace_ds",
    "energy_eh",
)


def _guide(extra):
    return (_GUIDE + extra + "\n".join(LI_BASIS.limitations) + "\n").encode()


def _csv(fields, rows):
    output = io.StringIO(newline="")
    table = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    table.writeheader()
    table.writerows(rows)
    return output.getvalue().encode("utf-8-sig")


def inputs(data):
    view = describe(data, LI_BASIS)
    return _zip(
        "li_basis-inputs",
        view,
        {
            "geometry.xyz": xyz(data["atoms"]),
            "job.json": encode(data),
            "README.txt": _guide("本包只有复算输入，未执行计算。\n"),
        },
    )


def files(view, originals):
    summary = {k: v for k, v in view.items() if k not in ("project_id", "name", "xyz")}
    levels = view["levels"]
    return {
        **originals,
        "README.txt": _guide(_RESULT),
        "summary.json": json.dumps(
            summary, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False
        ).encode(),
        "points.csv": _csv(_POINT, (p for level in levels for p in level["points"])),
        "comparison.csv": _csv(
            ("basis", *_METRICS), [*levels, dict(view["delta"], basis="TZVP minus SVP")]
        ),
    }


def archive(view, originals):
    return _zip("li_basis", view, files(view, originals))


def section(doc, runs):
    for v in runs:
        root = f"li_basis/{v['run_id']}/"
        doc.line(f"Li⁺ 换基组复算 · {v['run_id']} · {v['created_at']}", "h3")
        doc.line(
            f"PySCF {v['pyscf_version']} · RKS PBE0 · 气相固定几何 · 积分网格 3 · 10 次独立 SCF 均收敛。单位 kJ/mol。"
        )
        doc.table(
            ["基组或差值", "未校正 raw", "BSSE 校正量", "反平衡 CP"],
            [
                [row["basis"], *(f"{row[k + '_kj_mol']:+.4f}" for k in ("raw", "bsse", "cp"))]
                for row in [*v["levels"], dict(v["delta"], basis="TZVP − SVP")]
            ],
            readings=True,
        )
        doc.line("CP = raw + BSSE。负值表示相对于本档冻结片段降低。末行比较相互作用能或校正量的变化。")
        doc.items(LI_BASIS.limitations)
        doc.links(
            [
                (root + path, title)
                for path, title in (
                    ("points.csv", "10 个单点"),
                    ("comparison.csv", "相互作用能"),
                    ("summary.json", "换算与分片"),
                    ("job.json", "复算输入"),
                    ("geometry.xyz", "共同构型"),
                    ("output.log", "迭代与收敛"),
                    ("done.json", "原始读数"),
                    ("receipt.json", "原件摘要"),
                    ("README.txt", "复核说明与方法依据"),
                )
            ]
        )
