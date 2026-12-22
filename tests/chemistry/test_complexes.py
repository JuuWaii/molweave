"""Model-specific comparison controls and fractional-/multi-system boundaries."""

import copy
import re

import pytest

from molweave.chemistry import propose_plans, write_periodic_inputs, xtb_ready

TRIMER = """9
three illustrative waters, deliberately interleaved
O 0 0 0
O 2.95 0 0
O 0 2.95 0
H .96 0 0
H 3.91 0 0
H .96 2.95 0
H -.239 .927 0
H 2.711 .927 0
H -.239 3.877 0"""
FRAGMENTS = [[1, 4, 7], [2, 5, 8], [3, 6, 9]]


@pytest.fixture
def trimer(build, make_system):
    return build("水三聚体的三体非加和作用", make_system(TRIMER, role="complex", fragments=FRAGMENTS))


def test_trimer_gaussian_common_basis_and_complement(trimer, render):
    before = copy.deepcopy(trimer)
    plans = propose_plans(trimer)
    assert [p["id"] for p in plans] == ["mp2-cp", "pbe0-svp", "xtb-gfn2"]
    assert all(p["ready"] for p in plans)
    assert "3 个片段" in str(plans[0]["warnings"]) and "1–2 组 1.98" in str(plans[0]["warnings"])
    plan, files, info = render(trimer, "mp2-cp")
    assert plan["three_body_manual"] and "ΔE₃" in files["instructions.txt"]
    assert "E(ABC) − E(AB) − E(AC) − E(BC) + E(A) + E(B) + E(C)" in files["instructions.txt"]
    assert "Counterpoise=3" in files["s1-cp.gjf"]
    assert re.findall(r"Fragment=(\d)", files["s1-cp.gjf"]) == list("123123123")
    assert sum(f["kind"] == "gjf_manual" for f in info["files"]) == 6
    assert sum(f["kind"] == "gjf" for f in info["files"]) == 5
    expected = files["s1-complex.gjf"].split("\n0 1\n")[1].strip().splitlines()
    for chosen in ("a", "b", "c", "ab", "ac", "bc"):
        body = files[f"s1-three-body-{chosen}.gjf"]
        assert "MP2/aug-cc-pVDZ SP" in body
        assert "Counterpoise=" not in body
        rows = body.split("\n0 1\n")[1].strip().splitlines()
        assert len(rows) == len(expected) == 9
        for i, row in enumerate(rows):
            ghost = "abc"[i % 3] not in chosen
            assert row.split()[0].endswith("-Bq") is ghost
            assert row.replace("-Bq", "") == expected[i]
    assert trimer == before


def test_charged_fragments_require_separate_states(build, make_system, render):
    clusters = [
        ("Cl 0 0 0", -1),
        ("N 3 0 0\nH 2 0 0\nH 3.33 .94 0\nH 3.33 -.47 .82\nH 3.33 -.47 -.82", 1),
        ("O -3 0 0\nH -2.04 0 0\nH -3.239 .927 0", 0),
    ]
    main = make_system(
        "9\ncluster\n" + "\n".join(part for part, _ in clusters),
        role="complex",
        fragments=[[1], [2, 3, 4, 5, 6], [7, 8, 9]],
    )
    p = build("三聚体非共价能", main)
    plans = propose_plans(p)
    assert plans[0]["id"] == "xtb-gfn2" and xtb_ready(p)
    assert not next(plan["ready"] for plan in plans if plan["id"] == "mp2-cp")
    refs = [
        make_system(f"{len(s.splitlines())}\nref\n{s}", role="fragment", charge=q) for s, q in clusters
    ]
    p = build("三聚体非共价能", main, *refs)
    assert not xtb_ready(p)
    plan, files, _ = render(p, "mp2-cp")
    assert plan["system_ids"] == ["s1"]
    assert "\n0 1 -1 1 1 1 0 1\n" in files["s1-cp.gjf"]
    assert "\n-1 1\nCl " in files["s1-three-body-ac.gjf"]
    assert "\n1 1\nCl-Bq " in files["s1-three-body-bc.gjf"]
    assert "\n0 1\nCl " in files["s1-three-body-ab.gjf"]


def test_no_automatic_trimer_decomposition(trimer, render):
    trimer["direction"] = "GFN2-xTB 多体非共价"
    p = propose_plans(trimer)[0]
    assert p["id"] == "xtb-gfn2" and "未拆分" in str(p["warnings"])
    trimer["solvent"] = "水"
    assert not xtb_ready(trimer)
    assert not next(p["ready"] for p in propose_plans(trimer) if p["id"] == "mp2-cp")
    with pytest.raises(ValueError):
        render(trimer, "mp2-cp")


def test_no_ghost_inputs_for_old_projects(trimer, render):
    trimer.update(version="0.1.0", plans=[{"id": "mp2-cp"}])
    trimer["plans"] = propose_plans(trimer)
    assert "recipe_version" not in trimer["plans"][0]
    _, files, _ = render(trimer, "mp2-cp")
    assert not any("three-body" in name for name in files)


def test_binuclear_metal_spin_plan(build, make_system):
    p = build(
        "双核铁配位反应与自旋交换 xTB",
        make_system("4\ntrial centers\nFe 0 0 0\nFe 3 0 0\nO 1.5 1 0\nO 1.5 -1 0"),
    )
    low, high, xtb = propose_plans(p)
    assert [low["id"], high["id"], xtb["id"]] == ["metal-dft", "metal-casscf", "xtb-gfn2"]
    assert not xtb_ready(p) and not any(x["ready"] for x in (low, high, xtb))
    assert "Fe1" in str(low["warnings"]) and "O3 1.80" in str(low["warnings"])
    assert "magnetic exchange" in low["keywords"]
    assert "破缺对称" in str(low["steps"]) and "交叉点" in str(low["steps"])
    assert "活性电子数" in str(high["steps"])


def test_periodic_materials_convergence_and_legacy(silicon, tmp_path):
    silicon["direction"] = "非磁性晶体硅缺陷形成能"
    first, second, qe = propose_plans(silicon)
    assert first["ready"] and second["ready"] and not qe["ready"]
    assert "4×4×4" in str(first["warnings"]) and "5×5×5" in str(first["warnings"])
    assert "160.10 Å³" in str(first["warnings"])
    assert "ΔNᵢ" in str(qe["steps"]) and "REL_CUTOFF" not in str(qe["steps"])
    assert "REL_CUTOFF" in str(first["steps"])
    silicon.update(version="0.1.0", plans=[{"id": "cp2k-pbe"}], selected_plan_id="cp2k-pbe")
    silicon["direction"] = "晶体硅周期电子结构"
    legacy = propose_plans(silicon)[0]
    assert legacy["ready"] and "recipe_version" not in legacy
    write_periodic_inputs(silicon, legacy, tmp_path)
    assert "MONKHORST-PACK 4 4 4" in next(tmp_path.glob("*.inp")).read_text(encoding="utf8")


def test_adsorption_reference_controls_and_no_molecular_substitution(silicon):
    silicon["direction"] = "表面吸附能 xTB"
    first, second, last = propose_plans(silicon)
    assert first["id"] == "cp2k-pbe-d3" and second["id"] == "cp2k-pbe"
    assert "真空法向" in str(first["warnings"])
    assert "nE(孤立客体)" in str(first["steps"])
    assert last["id"] == "xtb-gfn2" and not xtb_ready(silicon)
    silicon["direction"] = "金属态与费米面"
    assert all(not p["ready"] for p in propose_plans(silicon))


def test_periodic_barrier_distinct_from_transport(build, make_system):
    data = "LiF\n1\n4 0 0\n0 4 0\n0 0 4\nLi F\n1 1\nDirect\n0 0 0\n.5 .5 .5"
    p = build("晶体锂离子迁移势垒与路径", make_system(data, "poscar", "bulk"))
    first = propose_plans(p)[0]
    assert first["id"] == "cp2k-pbe" and "迁移" in first["direction"]
    assert "CI-NEB" in str(first["steps"]) and "不包含路径" in str(first["warnings"])
    assert "nudged elastic band" in first["keywords"]
    p["direction"] = "锂离子扩散与电导率"
    assert propose_plans(p)[0]["id"] == "md-ion"
