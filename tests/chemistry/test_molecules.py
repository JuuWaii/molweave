import copy
import json
import math
import re

import pytest

from molweave.chemistry import propose_plans, write_gaussian_inputs


def test_dimer_comparison_and_cp(water, render):
    original = copy.deepcopy(water)
    plans = propose_plans(water)
    assert len(plans) == 3
    assert all(p["ready"] and "hydrogen bond" in p["keywords"] for p in plans)
    assert {p["id"] for p in plans} >= {"hf-sto3g", "pbe0-svp"}
    p = next(p for p in plans if p["id"] == "pbe0-svp")
    assert (p["method"], p["basis"], p["engines"]) == ("PBE0", "def2-SVP", ["pyscf"])
    assert "色散" in str(p["tradeoffs"]) and "BSSE" in str(p["steps"])
    hf, files, info = render(water, "hf-sto3g")
    assert set(hf["engines"]) == {"pyscf", "gaussian"} and "教学" in hf["title"]
    assert sum(f["kind"] == "gjf" for f in info["files"]) == 4
    assert all(t.isascii() and t.endswith("\n\n") for name, t in files.items() if name.endswith(".gjf"))
    cp = files["s1-cp.gjf"]
    assert "HF/STO-3G" in cp and "Counterpoise=2" in cp and "\n0 1 0 1 0 1\n" in cp
    assert re.findall(r"Fragment=(\d)", cp) == list("121212")
    assert "0.9572000000" in files["s1-fragment-1.gjf"]
    assert "2.9000000000" not in files["s1-fragment-1.gjf"]
    assert "BSSE" in files["instructions.txt"]
    _, dft, _ = render(water, "binding-wb97xd")
    assert "wB97XD/6-31++G(d,p)" in dft["s1-opt.gjf"]
    assert "Opt=Tight Freq" in dft["s1-opt.gjf"] and "GD3" not in str(dft)
    assert water == original
    json.dumps(plans, allow_nan=False)


def test_mp2_explicit(water, render):
    water["direction"] = "water dimer MP2 counterpoise"
    _, files, _ = render(water, "mp2-cp")
    assert "MP2/aug-cc-pVDZ" in files["s1-cp.gjf"]


def test_ionic_pair(build, make_system, render):
    ammonium = "N 3 0 0\nH 2 0 0\nH 3.33 .94 0\nH 3.33 -.47 .82\nH 3.33 -.47 -.82"
    complex_ = make_system(
        "6\ntest\nCl 0 0 0\n" + ammonium, role="complex", fragments=[[1], [2, 3, 4, 5, 6]]
    )
    pair = build("noncovalent interaction", complex_)
    cp = next(p for p in propose_plans(pair) if p["id"] == "mp2-cp")
    assert not cp["ready"] and "片段" in str(cp["warnings"])
    refs = [
        make_system("1\ntest\nCl 0 0 0", role="fragment", charge=-1),
        make_system("5\ntest\n" + ammonium, role="fragment", charge=1),
    ]
    full = build("noncovalent interaction", complex_, *refs)
    plan, files, _ = render(full, "mp2-cp")
    assert plan["system_ids"] == ["s1"]
    assert "\n0 1 -1 1 1 1\n" in files["s1-cp.gjf"]
    assert "\n-1 1\n" in files["s1-fragment-1.gjf"]


def test_no_invented_states_or_geometry(water):
    water["systems"][0]["fragments"] = water["structures"][0]["fragments"] = [[1, 3, 6], [2, 4, 5]]
    assert all("pyscf" not in p["engines"] for p in propose_plans(water))
    water["structures"][0]["fragments"] = [[1, 2], [3, 4, 4]]
    assert not any(p["ready"] for p in propose_plans(water))


def test_smiles_water_dimer(build, make_system):
    project = build("hydrogen bonding", make_system("O.O", "smiles", fragments=[[1, 2, 3], [4, 5, 6]]))
    assert any(p["ready"] and p["id"] == "pbe0-svp" for p in propose_plans(project))


@pytest.mark.parametrize(
    ("direction", "keyword"),
    [
        ("UV-vis excited states", "TD=(Singlets,NStates=10)"),
        ("化学位移", "NMR=GIAO"),
        ("红外与拉曼", "Freq=Raman"),
        ("infrared spectrum", "Opt=Tight Freq"),
        ("极化率", "Polar"),
        ("HOMO LUMO", "Pop=Full"),
        ("构象布居", "Opt=Tight Freq"),
        ("thermochemistry", "Opt=Tight Freq"),
        ("结构优化", "Opt=Tight Freq"),
    ],
)
def test_bilingual_routing(direction, keyword, build, make_system, render):
    project = build(direction, make_system("CCO", "smiles"))
    plan = next(p for p in propose_plans(project) if "gaussian" in p["engines"])
    p, files, _ = render(project, plan["id"])
    assert keyword in next(t for f, t in files.items() if f.endswith(".gjf"))
    assert p["rationale"] and p["steps"] and p["tradeoffs"]


def test_pcm_and_smd(build, render):
    project = build("溶剂化自由能", solvent="乙腈")
    for i in [0, 1]:
        p, files, _ = render(project, i)
        assert "SCRF" not in files["s1-gas.gjf"]
        assert f"SCRF=({p['continuum']},Solvent=Acetonitrile)" in files["s1-solution.gjf"]
        assert files["s1-gas.gjf"].split("\n0 1\n")[1] == files["s1-solution.gjf"].split("\n0 1\n")[1]
    assert not any(p["ready"] for p in propose_plans(build("solvation free energy")))


def test_radical_and_anion(build, render, make_system):
    project = build("radical spin density", make_system("[CH3]", "smiles", multiplicity=2))
    _, files, _ = render(project)
    assert "UPBE1PBE/" in files["s1-population.gjf"] and "\n0 2\n" in files["s1-population.gjf"]
    project = build("阴离子几何优化", make_system("[OH-]", "smiles", charge=-1))
    assert all("++" in p["basis"] and "负离子" in str(p["warnings"]) for p in propose_plans(project))
    project = build("自由基过渡态", make_system("O", "smiles", role="ts"))
    assert not any(p["ready"] for p in propose_plans(project))


def test_explicit_ts_and_irc(build, render, ammonia, make_system):
    p, files, info = render(build("氨反转的能垒与 IRC", make_system(ammonia, role="ts")))
    assert "Opt=(TS,CalcFC,Tight) Freq" in files["s1-ts.gjf"]
    assert sum(f["kind"] == "gjf" for f in info["files"]) == 1
    assert sum(f["kind"] == "gjf_manual" for f in info["files"]) == 2
    for way in ("Forward", "Reverse"):
        deck = files[f"s1-irc-{way.lower()}.gjf"]
        assert f"IRC=(RCFC,{way}," in deck and "Geom=AllCheck" in deck and "\n0 1" not in deck
    assert "s1-ts.chk" in files["instructions.txt"] and "一个虚频" in str(p["steps"])


def test_qst2_and_imbalance(build, ammonia, make_system, render):
    a = make_system(ammonia.replace("N 0 0 0", "N 0 0 .38"), role="reactant")
    b = make_system(ammonia.replace("N 0 0 0", "N 0 0 -.38"), role="product")
    project = build("inversion barrier", a, b)
    assert all(not p["ready"] for p in propose_plans(project) if p["task"] == "ts")
    _, files, _ = render(project, "ts-qst2")
    data = files["s1-qst2.gjf"]
    assert data.count("\n0 1\n") == 2 and "QST2" in data and "Opt=(TS" not in data
    project = build("reaction barrier", a, make_system("O", "smiles", role="product"))
    assert all(not p["ready"] and "守恒" in str(p["warnings"]) for p in propose_plans(project))


def test_selection_and_route_injection(build, tmp_path):
    project = build("结构优化\n%chk=evil.chk\n--Link1--")
    project["systems"][0]["name"] = "%mem=9999GB"
    plan = propose_plans(project)[0]
    with pytest.raises(ValueError, match="选择"):
        write_gaussian_inputs(project, plan, tmp_path)
    project["selected_plan_id"] = plan["id"]
    with pytest.raises(ValueError, match="不一致"):
        write_gaussian_inputs(project, dict(plan, method="HF\n--Link1--"), tmp_path)
    info = write_gaussian_inputs(project, plan, tmp_path)
    out = "".join((tmp_path / f["path"]).read_text(encoding="utf8") for f in info["files"])
    assert "evil" not in out and "9999GB" not in out and "--Link1--" not in out
    with pytest.raises(ValueError):
        write_gaussian_inputs(project, plan, tmp_path)
    project["structures"][0]["atoms"][0]["x"] = math.inf
    with pytest.raises(ValueError):
        propose_plans(project)
