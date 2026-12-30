"""Small illustrative inputs for local use. None represents a computed result."""

from hashlib import sha256

from .chemistry import xtb_alpb_example, xtb_distance_example, xtb_frequency_example, xtb_relax_example

JOURNAL_EXAMPLE = """[2] 示例甲, 示例乙. 水二聚体的几何测量（虚构示例，请勿引用）[J].
示例学刊, 1997, 2(1): 4-9.
[5] 示例丙，等．锂离子与醚的相互作用（虚构示例，请勿引用）［J］．示例学刊，1998，3（2）：10-15．
[8] EXAMPLE A. Reading molecular geometries (synthetic example, do not cite)[J]. Synthetic Examples, 1999, 4(3): 21-25.
[9] 示例丁. 材料练习手册（虚构示例，请勿引用）[M]. 示例出版社, 2000."""

CSL_EXAMPLE = """[
  {
    "id": "example-zh",
    "type": "article-journal",
    "title": "配位结构的测量练习（虚构示例，请勿引用）",
    "author": [{"literal": "示例甲"}, {"literal": "示例测量小组"}],
    "container-title": "示例学刊",
    "issued": {"date-parts": [[1998, 5]]},
    "volume": "2",
    "issue": "1",
    "page": "4-9",
    "language": "zh"
  },
  {
    "id": "example-en",
    "type": "article-journal",
    "title": "Comparing molecular shapes (synthetic example, do not cite)",
    "author": [{"family": "Example", "given": "Alex"}],
    "container-title": "Synthetic Examples",
    "issued": {"date-parts": [[1999]]},
    "number": "e001",
    "language": "en"
  }
]"""

WATER_DIMER = """6
Water dimer, illustrative initial coordinates in angstrom
O    0.0000  0.0000  0.0000
H    0.9572  0.0000  0.0000
H   -0.2390  0.9270  0.0000
O    2.9000  0.0000  0.0000
H    3.4860  0.7570  0.0000
H    3.4860 -0.7570  0.0000"""

SILICON = """Silicon diamond structure - illustrative cubic cell
1.0
5.43 0 0
0 5.43 0
0 0 5.43
Si
8
Direct
0 0 0
0 0.5 0.5
0.5 0 0.5
0.5 0.5 0
0.25 0.25 0.25
0.25 0.75 0.75
0.75 0.25 0.75
0.75 0.75 0.25"""

WATER_PDB = """HETATM    1  O   HOH A   1       0.000   0.000   0.000  1.00  0.00           O
HETATM    2  H1  HOH A   1       0.957   0.000   0.000  1.00  0.00           H
HETATM    3  H2  HOH A   1      -0.239   0.927   0.000  1.00  0.00           H
CONECT    1    2    3
END"""


KETO = """10
RDKit ETKDGv3 + UFF, mapped keto guess (angstrom)
C  1.308691 -0.077337  0.064149
C -0.029296  0.568511 -0.132121
O -0.096901  1.756331 -0.408393
C -1.289160 -0.229778  0.007355
H  1.437474 -0.898858 -0.671245
H  1.375083 -0.492400  1.091573
H  2.126092  0.661728 -0.077330
H -1.916673  0.202698  0.814573
H -1.061038 -1.287188  0.259269
H -1.854273 -0.203707 -0.947829"""

ENOL = """10
RDKit ETKDGv3 + UFF, mapped enol, hydroxyl rotated guess (angstrom)
C  1.277234 -0.143940  0.077244
C -0.060073  0.506799 -0.115295
O -0.145984  1.860271 -0.435489
C -1.177843 -0.205404  0.004530
H  1.457013 -0.878489 -0.735849
H  1.309495 -0.666399  1.057016
H  2.087382  0.614455  0.057405
H -1.040392  2.316007 -0.571036
H -1.142635 -1.260652  0.246263
H -2.142725  0.263684 -0.139681"""


def system(name, text, fmt="smiles", role="primary", **kwargs):
    return dict(name=name, text=text, format=fmt, role=role, charge=0, multiplicity=1, **kwargs)


def example(name, direction, description, *systems, solvent=""):
    return {
        "name": name,
        "direction": direction,
        "description": description,
        "solvent": solvent,
        "systems": list(systems),
    }


DIGLYME_LI = """24
Diglyme + Li(+), illustrative initial geometry, angstrom
C 2.64706715 0.40541009 -1.28380932
O 1.27840057 0.70185093 -1.51099214
C 0.67434567 -0.09551769 -2.52907126
C 0.64509372 -1.60034476 -2.23190356
O 0.17504744 -1.88110906 -0.91694444
C -1.17402772 -2.34051131 -0.82847531
C -2.22126633 -1.29774648 -1.21726575
O -2.05609420 -0.13799435 -0.40426995
C -2.95621858 0.89890735 -0.76328862
H 3.21143771 0.42729558 -2.22100374
H 2.75900424 -0.56619346 -0.79519370
H 3.05505322 1.16857367 -0.61524490
H -0.34487988 0.28208639 -2.63931106
H 1.18154915 0.08977096 -3.48313601
H 0.06360486 -2.13516553 -2.99188271
H 1.66569310 -1.99396325 -2.28209961
H -1.32725496 -2.61899490 0.21987847
H -1.28992629 -3.24940782 -1.42942375
H -2.12233872 -1.02653369 -2.27288028
H -3.22362878 -1.71140235 -1.05877288
H -2.78496607 1.75012546 -0.09901152
H -3.99162742 0.56534727 -0.64509860
H -2.77969036 1.21991912 -1.79435030
Li 0.00000000 0.00000000 0.00000000"""


def _site_example():
    """Manually placed slab and two guests. Build all references from the same positions."""
    lo, hi = 1.06, 3.18
    up, down = 12.26, 10.14
    slab = [
        (lo, lo, up),
        (hi, hi, up),
        (lo, hi, down),
        (hi, lo, down),  # Mg
        (lo, hi, up),
        (hi, lo, up),
        (lo, lo, down),
        (hi, hi, down),  # O
    ]

    def guests(y):
        return [
            (lo, y, 14.56),
            (hi, y, 7.84),  # O
            (0.30305, y, 15.14588),
            (1.81695, y, 15.14588),
            (2.42305, y, 7.25412),
            (3.93695, y, 7.25412),  # H
        ]

    def member(name, counts, atoms, role="surface"):
        lines = [
            "Manual periodic example",
            "1.0",
            "4.24 0 0",
            "0 4.24 0",
            "0 0 22.4",
            *counts,
            "Cartesian",
            *(f"{x:.10f} {y:.10f} {z:.10f}" for x, y, z in atoms),
        ]
        return system(name, "\n".join(lines) + "\n", "poscar", role, fragments=[])

    a, b = guests(lo), guests(2.12)
    return example(
        "MgO(001) 与水的双面位点对照",
        "比较两种固定晶面吸附位点的电子能，使用同一三维周期盒的单点能对照",
        "同盒五份教学几何，A 和 B 各含两份水。选择 CP2K 单点并授权运行后，可在结果图谱对照 B−A 与扣除冻结参照后的差。",
        member("A · 位点甲与两份水", ("Mg O H", "4 6 4"), slab + a),
        member("B · 位点乙与两份水", ("Mg O H", "4 6 4"), slab + b),
        member("S · 共有基底", ("Mg O", "4 4"), slab),
        member("A′ · 甲的同盒客体", ("O H", "2 4"), a, "reference"),
        member("B′ · 乙的同盒客体", ("O H", "2 4"), b, "reference"),
    )


# Original unoptimized teaching coordinates. Six waters along the Cartesian axes.
AQUA_IRON = """19
Original model 1, idealized six waters around Fe, coordinates in Angstrom
Fe  0.0000000000  0.0000000000  0.0000000000
O   2.1350000000  0.0000000000  0.0000000000
H   2.7227285888  0.7177072123  0.2471264115
H   2.7227285888 -0.7177072123 -0.2471264115
O  -2.1120000000  0.0000000000  0.0000000000
H  -2.6997285888  0.6140940503  0.4461654438
H  -2.6997285888 -0.6140940503 -0.4461654438
O   0.0000000000  2.1260000000  0.0000000000
H   0.6437210762  2.7137285888  0.4022415717
H  -0.6437210762  2.7137285888 -0.4022415717
O   0.0000000000 -2.1060000000  0.0000000000
H   0.1448358559 -2.6937285888  0.7451158841
H  -0.1448358559 -2.6937285888 -0.7451158841
O   0.0000000000  0.0000000000  2.1550000000
H   0.6506431177  0.3909458265  2.7427285888
H  -0.6506431177 -0.3909458265  2.7427285888
O   0.0000000000  0.0000000000 -2.1025000000
H   0.5272887656  0.5460235009 -2.6902285888
H  -0.5272887656 -0.5460235009 -2.6902285888
"""


EXAMPLES = [
    example(
        "水二聚体",
        "氢键结合能与几何、频率",
        "两组冻结片段，用初始几何比较方法与基组。",
        system("水二聚体", WATER_DIMER, "xyz", "complex", fragments=[[1, 2, 3], [4, 5, 6]]),
    ),
    example(
        "乙醇", "红外与拉曼光谱", "从 SMILES 建立三维初猜，规划优化和振动分析。", system("乙醇", "CCO")
    ),
    example(
        "丙酮",
        "溶剂效应与溶剂化自由能",
        "比较气相与水溶液中的性质。",
        system("丙酮", "CC(=O)C"),
        solvent="水",
    ),
    example(
        "丁烷",
        "构象热力学与布居",
        "用内置 RDKit 筛查构象，比较力场势能与后续量化路线。",
        system("正丁烷", "CCCC"),
    ),
    example(
        "丙酮的酮烯醇互变",
        "异构化反应的过渡态与 IRC",
        "同序 XYZ 端点初猜。第 8 号氢由 C4 转向 O3，QST2 插值前请复核。",
        system("丙酮", KETO, "xyz", role="reactant"),
        system("丙-1-烯-2-醇", ENOL, "xyz", role="product"),
    ),
    example(
        "晶体硅",
        "周期材料结构与电子性质",
        "可离线预览粉末衍射，查 111、220 和相消的 200。也可试用 CP2K 七点体积扫描、实空间网格和 k 点实验。",
        system("金刚石型硅", SILICON, "poscar", "bulk"),
    ),
    example(
        "水分子",
        "几何优化与振动频率",
        "读取 PDB 中的完整分子坐标。选 PBE0 或 HF 后，可单独计算并旋转查看分子表面静电势。",
        system("水分子", WATER_PDB, "pdb"),
    ),
    example(
        "聚乙烯薄膜",
        "聚合物表面吸附与构象采样",
        "先比较路线，确定建模要求后再补充几何与晶胞。",
        {
            "name": "聚乙烯薄膜",
            "text": "聚乙烯薄膜与水的界面",
            "format": "description",
            "role": "polymer",
            "charge": None,
            "multiplicity": None,
        },
    ),
    example(
        "甲基自由基",
        "开壳层电子结构与自旋密度",
        "双重态的理想平面初猜，需核验自旋和电子态。",
        {
            "name": "甲基自由基",
            "format": "xyz",
            "role": "primary",
            "charge": 0,
            "multiplicity": 2,
            "text": "4\nIdealized methyl radical guess in angstrom\nC 0 0 0\nH 1.08 0 0\nH -0.54 0.9353 0\nH -0.54 -0.9353 0",
        },
    ),
    example(
        "铁配合物",
        "过渡金属配位场与自旋态比较",
        "先确认氧化态、配体和备选自旋，再准备几何。",
        {
            "name": "铁配合物",
            "text": "六配位铁的低自旋与高自旋比较",
            "format": "description",
            "role": "complex",
            "charge": None,
            "multiplicity": None,
        },
    ),
    example(
        "二甘醇二甲醚与锂离子",
        "聚醚对锂离子的配位，比较 GFN2-xTB 固定几何单点能量与原子力的初筛方案",
        "醚氧配位 Li⁺ 初猜。配体经距离约束松弛，再将锂置于距三个醚氧各约 2.10 Å 处。整体尚未优化。",
        {
            "name": "二甘醇二甲醚与锂离子",
            "format": "xyz",
            "role": "complex",
            "charge": 1,
            "multiplicity": 1,
            "text": DIGLYME_LI,
        },
    ),
    xtb_relax_example(),
    xtb_frequency_example(),
    xtb_distance_example(),
    xtb_alpb_example(),
    example(
        "单水合锂",
        "Li⁺ 水合固定几何相互作用能与反平衡校正，比较基组影响",
        "四原子教学初猜。选 Li⁺ 相互作用能与差分密度，在计算页另选换基组复算。未优化。",
        {
            "name": "单水合锂",
            "format": "xyz",
            "role": "complex",
            "charge": 1,
            "multiplicity": 1,
            "text": "4\nLi water teaching guess\nO 0 0 0\nLi 0 -1.95 0\nH 0.757 0.586 0\nH -0.757 0.586 0\n",
        },
    ),
    _site_example(),
    example(
        "六水合铁(II)",
        "同一几何下，六水合铁(II)的单重态和五重态电子能怎样比较？",
        "机理谱原创气相教学初猜 [Fe(H₂O)₆]²⁺，未优化、非实测。Fe 1，O 2、5、8、11、14、17。"
        "在配位与自旋准备单中试填氧化数 +2，假设六个水配体闭壳层，比较 M=1 和 5。原单重态仅作候选。",
        {
            "name": "六水合铁(II) · Hexaaquairon(II)",
            "format": "xyz",
            "role": "complex",
            "charge": 2,
            "multiplicity": 1,
            "text": AQUA_IRON,
        },
        solvent="气相",
    ),
]


def illustrative_frames():
    """Four manually displaced structures, with no times, energies or simulation claims."""
    frames = []
    for i, shift in enumerate((0.0, 0.08, 0.20, 0.32), 1):
        lines = ["6", f"Illustrative geometry {i} - manual displacement, not MD"]
        for j, line in enumerate(WATER_DIMER.splitlines()[2:]):
            symbol, x, y, z = line.split()
            x = float(x) + (shift if j >= 3 else 0)
            lines.append(f"{symbol} {x:.6f} {float(y):.6f} {float(z):.6f}")
        frames.append("\n".join(lines))
    return "\n".join(frames) + "\n"


TRAJECTORY = {
    "name": "水二聚体 · 四帧几何演示",
    "description": "与水二聚体示例配套，手动平移第二个水分子。只演示帧统计，未进行分子动力学计算。",
    "system_id": "s1",
    "text": illustrative_frames(),
    "measurements": [{"atoms": [1, 4]}, {"atoms": [2, 1, 3]}, {"atoms": [3, 1, 4, 5]}],
}


def glyme_trajectory(text):
    return {
        "name": "diglyme-li.xyz",
        "system_id": "s1",
        "text": text,
        "measurements": [{"atoms": [24, oxygen]} for oxygen in (2, 5, 8)],
        "neighbors": {
            "trajectory_sha256": sha256(text.encode()).hexdigest(),
            "center": 24,
            "element": "O",
            "cutoffs": [2.1, 2.3, 2.5],
        },
        "description": (
            "三帧手工初猜，仅移动 Li24。可追踪它到 O2、O5 和 O8 的距离，"
            "在结果中按距离统计近邻，或按 3、1、2 的顺序预览固定几何单点。未做动力学模拟或优化。"
        ),
    }
