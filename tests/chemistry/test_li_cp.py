"""Physical scope of the opt-in Li⁺ | neutral closed-shell ligand reference."""

from copy import deepcopy

import pytest

from molweave import chemistry, visual
from molweave.examples import EXAMPLES

MONO = "4\nwater\nO 0 0 0\nLi 0 -1.95 0\nH 0.757 0.586 0\nH -0.757 0.586 0\n"
TWO = "7\nsynthetic\nLi 0 0 0\nO 1.95 0 0\nO -1.95 0 0\nH 2.536 0.757 0\nH -2.536 0 0.757\nH -2.536 0 -0.757\nH 2.536 -0.757 0\n"
GOAL = "Li⁺ 与配体的固定几何相互作用能、BSSE 和差分电子密度"


def model(coords=MONO, direction=GOAL):
    p = deepcopy(next(x for x in EXAMPLES if x["name"] == "二甘醇二甲醚与锂离子"))
    (s,) = p["systems"]
    if coords is not None:
        p["name"] = s["name"] = "合成单锂簇"
        s["text"] = coords
    s.update(id="s1", fragments=[])
    p.update(direction=direction, structures=[visual.prepare_structure(s)])
    return p


@pytest.mark.parametrize("coords,i,n", [(MONO, 2, 10), (TWO, 1, 20), (None, 24, 74)])
def test_proposes_two_references_without_modifying_input(coords, i, n):
    p = model(coords)
    saved = deepcopy(p)
    plan = chemistry.li_cp_plan(p)
    assert p == saved and p["structures"][0]["fragments"] == []
    assert plan["id"] == "li-cp-pbe0-svp" and plan["task"] == "pyscf-li-cp"
    assert plan["engines"] == ["pyscf"] and plan["ready"] and "solvent_model" not in plan
    assert plan["cp_fragments"] == [
        {"label": "Li⁺", "atoms": [i], "charge": 1, "multiplicity": 1, "electrons": 2},
        {
            "label": "其余全部",
            "atoms": [j + 1 for j in range(len(p["structures"][0]["atoms"])) if j + 1 != i],
            "charge": 0,
            "multiplicity": 1,
            "electrons": n,
        },
    ]
    assert not any(plan["id"] == x["id"] for x in chemistry.propose_plans(p))
    with pytest.raises(ValueError):
        chemistry.li_pbe0_plan(p)


@pytest.mark.parametrize(
    "goal",
    [
        "PBE0/def2-SVP 气相相互作用能",
        "气相固定几何 RKS-PBE0 / def2-SVP 的 CP",
        "Li⁺ 水合 CP/BSSE",
        "PBE0 / def2-SVP 反平衡，气相",
        "PBE0/def2SVP CP",
        "RKS PBE0 反平衡",
        "PBE1PBE/def2-SVP，气相 BSSE",
        "gas-phase Li+ water interaction at PBE0/def2-SVP",
        "Counterpoise after GFN2-xTB optimized geometry, RKS-PBE0",
        "Li⁺·H₂O 气相差分密度",
        "CP",
        "BSSE",
        "反平衡校正",
        "配位区域差分电子密度",
        "气相 Li⁺ 水合相互作用",
        "Li-O 固定几何",
        "Li-ion hydration, counterpoise correction",
        "Li+ ether density difference",
    ],
)
def test_explicit_requests(goal):
    assert chemistry.li_cp_plan(model(None if "ether" in goal else MONO, goal))["ready"]


@pytest.mark.parametrize(
    "direction",
    [
        "自由基的相互作用能",
        "单重态氧气与 Li 的 CP",
        "金属锂表面 CP",
        "Li(0) 的差分电子密度",
        "离子对反平衡",
        "阴离子配体相互作用",
        "氢氧化锂 CP",
        "中性锂 CP",
        "溶液 CP",
        "ALPB CP",
        "热力学相互作用",
        "结合自由能 CP",
        "隐式溶剂反平衡",
        "质子转移 CP",
        "Li⁺ 解离能 CP",
        "聚醚电解液体相配位",
        "气相反应能垒 CP",
        "分步去溶剂化相互作用",
        "盐类 CP",
        "CP2K 周期表面",
        "interaction energy in water",
        "Li2+ interaction",
        "CP with MP2",
        "TD-DFT density difference",
        "counterpoise with def2-TZVP",
        "counterpoise open shell",
        "Li anion CP",
        "CP with an excited electronic state",
        "配位数变化",
        "研究方向未定",
        "未知",
        "二甘醇二甲醚差分密度",
        "四水合锂气相单点",
    ],
)
def test_excluded_scopes(direction):
    with pytest.raises(ValueError):
        chemistry.li_cp_plan(model(direction=direction))


@pytest.mark.parametrize(
    "constraint",
    [
        "M06-2X/6-31G(d) 方法",
        "water oxidation",
        "solid phase",
        "水氧化",
        "水还原",
        "氧还原",
        "电化学电位",
        "晶格固相",
        "熔融材料",
        "凝聚相",
        "solid-phase reaction",
        "the solid",
        "crystalline Li",
        "crystal lattice",
        "thin film",
        "electrochemical reduction",
        "oxidative stability",
        "reductive stability",
        "water splitting",
        "M06‑2X",
        "M06L",
        "6–31+G(d,p)",
        "6-311++G**",
        "cc-pVTZ",
        "aug-cc-pVDZ",
        "PBE",
        "PBE-D3",
        "PBE0-D3(BJ)",
        "PBE0 + D4",
        "ωB97X-D",
        "B3LYP",
        "CAM-B3LYP",
        "def2-TZVPP",
        "def2-SVPD",
        "ma-def2-SVP",
        "def2-SVP(D)",
        "PBE0/def2-QZVP",
        "PBE0/customBasis",
        "otherDFT/def2-SVP",
        "UKS PBE0",
        "UHF",
        "HF/3-21G",
        "DLPNO-CCSD(T)",
        "SCS-MP2",
        "平面波赝势",
        "用 GFN2-xTB 单点",
        "using xTB",
        "DFTB",
        "AM1",
    ],
)
def test_do_not_replace_an_explicit_goal_or_method(constraint):
    with pytest.raises(ValueError):
        chemistry.li_cp_plan(model(direction="Li+ 固定几何相互作用能，用于 " + constraint))


@pytest.mark.parametrize(
    "change",
    [
        {"charge": 0},
        {"charge": True},
        {"charge": None},
        {"multiplicity": None},
        {"multiplicity": True},
        {"multiplicity": 3},
        {"role": "fragment"},
        {"fragments": [[2], [1, 3, 4]]},
        {"format": "pdb"},
        {"solvent": "乙腈"},
        {"solvent_model": "SMD"},
        {"cell": [1]},
        {"periodic": True},
        {"pbc": [True] * 3},
    ],
)
@pytest.mark.parametrize("key", ["systems", "structures"])
def test_no_defaults_or_conflicting_state(key, change):
    p = model()
    p[key][0].update(change)
    with pytest.raises(ValueError):
        chemistry.li_cp_plan(p)


@pytest.mark.parametrize(
    "coords",
    [
        MONO.replace("water", "q=0"),
        MONO.replace("water", "water, spin=1"),
        MONO.replace("water", "water, units=bohr"),
        MONO.replace("water", "water, doublet"),
        MONO.replace("-1.95", "-1.49"),
        MONO.replace("-1.95", "-3.01"),
        MONO.replace("0.757", "0.745").replace("0.586", "0.12"),
        MONO.replace("0.757", "0.95").replace("0.586", "0"),
        MONO.replace("-0.757", "-1.07"),
        MONO.replace("-0.757", "-1.4"),
        MONO.replace("O 0", "S 0"),
        MONO.replace("H -0.757", "Li -0.757"),
        MONO.replace("4\n", "3\n").rsplit("H ", 1)[0],
        TWO.replace("-1.95", "-4.1").replace("-2.536", "-4.686"),
        TWO.replace("H 2.536 0.757 0", "H -1.95 0.95 0"),
        "5\nsynthetic\nLi 0 -1.95 0\nO 0 0 0\nO 0 1.48 0\nH 0.93 -0.16 0\nH -0.93 1.64 0\n",
        "7\nsynthetic\nLi 0 -1.95 0\nO 0 0 0\nC 0 1.43 0\nH .91 -.28 0\nH 0 1.82 1.0\nH .86 1.82 -.5\nH -.86 1.82 -.5\n",
    ],
)
def test_bad_geometry_incomplete_or_nonether_ligand(coords):
    with pytest.raises(ValueError):
        chemistry.li_cp_plan(model(coords))


def test_unchanged_legacy_single_does_not_borrow_physical_partition():
    p = model(MONO, "气相单点")
    p["systems"][0]["text"] = MONO.replace("1.95", "1.96")
    with pytest.raises(ValueError):
        chemistry.li_cp_plan(p)
    p = model(None, "气相单点")
    old = chemistry.li_pbe0_plan(p)
    assert "cp_fragments" not in old and old["id"] == "li-pbe0-svp"
    p["structures"] *= 2
    p["systems"] *= 2
    with pytest.raises(ValueError):
        chemistry.li_cp_plan(p)
