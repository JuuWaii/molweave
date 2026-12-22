"""Offline checks with illustrative geometries. No simulation program is started."""

import copy
import json

import pytest

from molweave.chemistry import propose_plans, xtb_ready

HYDRATE = """7
illustrative finite ion cluster
Li 0 0 0
O 2 0 0
H 2.6 .75 0
H 2.6 -.75 0
O -2 0 0
H -2.6 -.75 0
H -2.6 .75 0"""
GROUPS = [[1], [2, 3, 4], [5, 6, 7]]


@pytest.fixture
def hydrate(build, make_system):
    return build(
        "Li+ solvation and ion pairing",
        make_system(HYDRATE, charge=1, role="complex", fragments=copy.deepcopy(GROUPS)),
    )


def test_ion_controls_and_same_geometry_reference(hydrate, render):
    before = copy.deepcopy(hydrate)
    first, dft, md = propose_plans(hydrate)
    assert xtb_ready(hydrate) and hydrate == before
    assert first["id"] == "xtb-gfn2" and first["task"] == "xtb-sp"
    assert first["method"] == "GFN2-xTB" and first["basis"] == "内置参数化原子轨道"
    assert first["engines"] == ["xtb"] and first["system_ids"] == ["s1"]
    assert first["solvent_model"] == "" and first["ready"] and not first["blockers"]
    assert {"lithium ion", "ion solvation", "GFN2-xTB"} <= set(first["keywords"])
    assert "D4" in first["rationale"] and "力 F = −∇E" in str(first["steps"])
    assert "不能给出结合能" in str(first["tradeoffs"])
    assert "O2 2.00" in str(first["warnings"]) and "未拆分" in str(first["warnings"])
    assert md["id"] == "ion-shell-md" and "4πρ" in str(md["steps"]) and not md["ready"]
    assert dft["ready"] and dft["task"] == "sp"
    _plan, files, _info = render(hydrate, dft["id"])
    data = files["s1-sp.gjf"]
    assert "wB97XD/6-31++G(d,p) SP" in data and "\n1 1\nLi " in data
    assert "Opt=" not in data and "SCRF" not in data
    parsed = data.split("\n1 1\n")[1].strip().splitlines()
    assert [row.split()[0] for row in parsed] == ["Li", "O", "H", "H", "O", "H", "H"]
    assert [float(row.split()[1]) for row in parsed] == [0, 2, 2.6, 2.6, -2, -2.6, -2.6]
    json.dumps([first, dft, md], allow_nan=False)


@pytest.mark.parametrize("text", ["xTB", "半经验原子力", "GFN2-xTB single point", "紧束缚初筛"])
def test_xtb_explicit(text, build, make_system):
    project = build(text, make_system("CCO", "smiles"))
    assert xtb_ready(project)
    assert propose_plans(project)[0]["id"] == "xtb-gfn2"


@pytest.mark.parametrize(
    ("case", "why"),
    [
        ("charge", "−6"),
        ("missing", "电荷"),
        ("mult", "单重态"),
        ("spin", "自旋"),
        ("odd", "奇偶"),
        ("implicit", "隐式"),
        ("unknown-medium", "溶剂"),
        ("pbc", "周期"),
        ("surface", "周期"),
        ("partial", "片段"),
        ("target", "过渡态"),
        ("excited", "激发"),
        ("overlap", "间距"),
        ("deleted", "几何"),
        ("state-mismatch", "不一致"),
        ("unsupported", "未覆盖"),
        ("multi", "一个独立"),
        ("stale", "重新解析"),
    ],
)
def test_block_before_execution(hydrate, case, why):
    p = hydrate
    p["direction"] += " xTB"
    raw, st = p["systems"][0], p["structures"][0]
    p["plans"] = propose_plans(p)
    assert p["plans"][0]["ready"]
    if case == "charge":
        raw["charge"] = st["charge"] = 7
    elif case == "missing":
        del st["charge"]
    elif case == "mult":
        raw["multiplicity"] = st["multiplicity"] = 3
    elif case == "spin":
        p["direction"] += " 开壳层单重态"
    elif case == "odd":
        raw["charge"] = st["charge"] = 0
    elif case == "implicit":
        p["solvent"] = "水"
    elif case == "unknown-medium":
        p["solvent"] = "unlisted"
    elif case == "pbc":
        st["pbc"] = [True, True, False]
    elif case == "surface":
        raw["role"] = st["role"] = "surface"
    elif case == "partial":
        raw["fragments"] = st["fragments"] = [[1, 2], [3, 4]]
    elif case == "target":
        raw["role"] = st["role"] = "ts"
    elif case == "excited":
        p["direction"] += " excited state"
    elif case == "overlap":
        st["atoms"][1].update(x=0.44, y=0, z=0)
    elif case == "deleted":
        p["structures"] = []
    elif case == "state-mismatch":
        st["multiplicity"] = 2
    elif case == "unsupported":
        st["atoms"][1]["element"] = "Xe"
    elif case == "multi":
        p["systems"].append(dict(raw, id="s2"))
        p["structures"].append(dict(st, id="s2"))
    elif case == "stale":
        raw["text"] = raw["text"].replace("Li 0", "Li 1")
    assert xtb_ready(p) is False
    blocked = next(x for x in propose_plans(p) if x["id"] == "xtb-gfn2")
    assert not blocked["ready"] and not blocked["engines"] and why in str(blocked["blockers"])


def test_forbidden_and_missing_data(build, make_system):
    assert not xtb_ready(None)
    assert not xtb_ready({})
    assert not xtb_ready(build("xTB 蛋白质"))
    assert not xtb_ready(build("xTB", make_system("CCO", "smiles", role="macromolecule")))
    assert not xtb_ready(build("化学武器 xTB"))
    assert not xtb_ready(build("xTB", make_system("O.O", "smiles")))
    assert not xtb_ready(build("xTB", make_system("[CH2][CH2]", "smiles")))
    assert not xtb_ready(build("xTB", make_system("1\natom\nO 0 0 0")))
    assert not xtb_ready(build("xTB", make_system("2\nmodel\nF 0 0 0\nF 1.4 0 0", charge=-4)))
    assert not xtb_ready(build("xTB", make_system("2\nmodel\nLi 0 0 0\nLi 2.5 0 0", charge=2)))
    assert not xtb_ready(build("聚醚与锂离子配位 xTB", make_system("COCCOC", "smiles")))
    assert not xtb_ready(build("xTB", make_system("聚醚离子簇", "description")))


@pytest.mark.parametrize("n", [88, 256, 258])
def test_size_budget_and_overlap(n, build, make_system):
    # Even hydrogen count as a cheap dimensional boundary fixture only.
    text = f"{n}\nsize check\n" + "\n".join(f"H {i * 1.4} 0 0" for i in range(n))
    p = build("非周期大体系分子初筛", make_system(text))
    assert xtb_ready(p) is (n <= 256)
    assert propose_plans(p)[0]["ready"] is (n <= 256)
    p["structures"][0]["atoms"][-1]["x"] = 0.001
    assert not xtb_ready(p)


def test_finite_chain_and_ion_assignment(build, make_system):
    chain = build("PEO 链段与端基影响", make_system("COCCOCCOC", "smiles", role="polymer"))
    plans = propose_plans(chain)
    assert [a["id"] for a in plans] == ["xtb-gfn2", "ensemble-ff", "ensemble-qm"]
    assert xtb_ready(chain) and "同链长" in str(plans[0]["steps"])
    assert "QM" in str(plans[-1]) and "立构" in str(plans[1])
    chain["direction"] = "聚醚对锂离子的配位"
    assert not xtb_ready(chain)
    assert "锂" in str(propose_plans(chain)[0]["blockers"])


def test_real_example_contract(build, render):
    from molweave.examples import EXAMPLES

    example = next(a for a in EXAMPLES if a["name"] == "二甘醇二甲醚与锂离子")
    p = build(example["direction"], *example["systems"])
    assert xtb_ready(p) and len(p["structures"][0]["atoms"]) == 24
    first, second, _ = propose_plans(p)
    assert "polyether" in first["keywords"] and first["id"] == "xtb-gfn2"
    assert "Li24" in str(first["warnings"]) and str(first["warnings"]).count("2.10") == 3
    _, files, _ = render(p, second["id"])
    assert "Li 0.0000000000 0.0000000000 0.0000000000" in files["s1-sp.gjf"]
    p["systems"][0]["charge"] = p["structures"][0]["charge"] = -1
    assert not xtb_ready(p)
    assert all(not a["ready"] for a in propose_plans(p))


def test_export_without_execution(hydrate, tmp_path):
    from molweave import compute

    plan = propose_plans(hydrate)[0]
    hydrate["selected_plan_id"] = plan["id"]
    result = compute.write_xtb_inputs(hydrate, plan, tmp_path)
    assert len(result["files"]) == 3 and not result.get("results")
    data = json.loads((tmp_path / "s1-xtb-job.json").read_text(encoding="utf8"))
    assert data["charge"] == 1 and data["multiplicity"] == 1
    assert data["method"] == plan["method"] and data["basis"] == plan["basis"]
    assert data["fragments"] == GROUPS and data["valence_electrons"] == 16
    assert data["electronic_temperature_k"] == 300 and data["accuracy"] == 0.1


def test_named_method_and_state_are_not_swapped(build, make_system):
    assert not xtb_ready(build("GFN1-xTB single point"))
    assert not xtb_ready(build("spGFN2-xTB single point"))
    assert not xtb_ready(build("xTB", make_system("2\noxygen\nO 0 0 0\nO 1.21 0 0")))
    assert not xtb_ready(build("Na+ solvation xTB"))
    p = build("GFN2-xTB single point", make_system("CCO", "smiles"))
    assert [a["engines"] for a in propose_plans(p)] == [["xtb"], ["gaussian"], ["pyscf"]]
    p["structures"][0]["atoms"][0]["x"] += 0.02
    assert not xtb_ready(p)
