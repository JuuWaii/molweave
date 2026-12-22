import pytest

from molweave.chemistry import propose_plans, write_gaussian_inputs


@pytest.mark.parametrize(
    ("name", "query", "target", "keyword"),
    [
        ("聚甲基丙烯酸甲酯", "玻璃化转变温度和模量", "md-glass", "glass transition"),
        ("氧化硅", "water contact angle and wetting", "md-wet", "contact angle"),
        ("电解液", "离子扩散、去溶剂化和电导率", "md-ion", "ionic conductivity"),
        ("液相", "液相分子动力学和径向分布函数", "md-liquid", "radial distribution function"),
        ("二聚体", "比较NBO轨道", "bond-nbo", "NBO"),
        ("小分子", "QTAIM成键分析", "bond-qtaim", "QTAIM"),
        ("小分子", "比较NCI作用", "bond-nci", "NCI"),
        ("分子", "氧化还原电位", "redox-cycle", "redox potential"),
        ("分子", "去质子化与pKa", "pka-relative", "pKa"),
        ("分子", "Kinetic isotope effect", "ts-wb97xd", "kinetic isotope effect"),
        ("分子", "荧光与激发态弛豫", "td-b3lyp", "fluorescence"),
        ("薄膜", "激子与电荷转移", "exciton-dimer", "exciton"),
        ("MOF", "孔道气体吸附和扩散路径", "cp2k-pbe-d3", "adsorption"),
    ],
)
def test_method_specificity(name, query, target, keyword):
    plans = propose_plans(
        {"name": name, "direction": query, "systems": [{"format": "description", "name": name}]}
    )
    assert 2 <= len(plans) <= 3 and plans[0]["id"] == target
    assert keyword in plans[0]["keywords"] and all(not p["ready"] for p in plans)
    if name == "MOF":
        assert "真空法向" not in str(plans) and "空骨架" in str(plans)


def test_nbo_and_density_sources(build, render):
    project = build("NBO / QTAIM / NCI")
    _, files, _ = render(project, "bond-nbo")
    assert "Pop=NBO " in files["s1-nbo.gjf"]
    for plan in ["bond-qtaim", "bond-nci"]:
        p, files, _ = render(project, plan)
        assert "%chk=" in files["s1-sp.gjf"] and "密度来源" in str(p["tradeoffs"])


def test_unknown_asks_for_observable(build):
    plans = propose_plans(build("想看看是什么机理"))
    assert all(p["id"].startswith("clarify-") and not p["keywords"] for p in plans)
    assert "可测量" in str(plans[0]["warnings"])


def test_rdkit_butane_and_alternatives(build, make_system, tmp_path):
    project = build("气相构象布居", make_system("CCCC", "smiles"))
    first, *dft = propose_plans(project)
    assert first["engines"] == ["rdkit"] and first["ready"] and first["id"] == "rdkit-conformers"
    assert (first["method"], first["basis"]) == ("ETKDGv3 + MMFF94s", "分子力场，无轨道基组")
    assert "不能当平衡布居" in str(first["tradeoffs"])
    assert all("gaussian" in x["engines"] for x in dft)
    with pytest.raises(ValueError):
        write_gaussian_inputs(dict(project, selected_plan_id=first["id"]), first, tmp_path)
    project["structures"] = []
    assert all(not p["ready"] for p in propose_plans(project))


@pytest.mark.parametrize(
    ("smiles", "charge", "multiplicity"),
    [("CC(O)Cl", 0, 1), ("FC=CF", 0, 1), ("O.O", 0, 1), ("[CH3]", 0, 2), ("C[NH3+]", 1, 1)],
)
def test_rdkit_rejects_unsupported_stereo_and_state(build, make_system, smiles, charge, multiplicity):
    p = build("构象", make_system(smiles, "smiles", charge=charge, multiplicity=multiplicity))
    assert all("rdkit" not in plan["engines"] for plan in propose_plans(p))


def test_pka_and_redox_pair_requirements(build, make_system, render):
    acetic = make_system("CC(=O)O", "smiles")
    acetate = make_system("CC(=O)[O-]", "smiles", charge=-1)
    assert all(not x["ready"] for x in propose_plans(build("pKa", acetic, solvent="水")))
    pair = build("pKa", acetic, acetate, solvent="水")
    p, files, _ = render(pair, "pka-cycle")
    assert "SMD,Solvent=Water" in files["s2-solution.gjf"] and "\n-1 1\n" in files["s2-gas.gjf"]
    assert "参照" in str(p["warnings"])
    redox = build("redox potential", acetic, acetate, solvent="水")
    assert all(not x["ready"] for x in propose_plans(redox))
    assert all(
        not x["ready"]
        for x in propose_plans(
            build("反应自由能", dict(acetic, role="reactant"), dict(acetate, role="product"))
        )
    )


def test_kinetics_needs_additional_references(build, ammonia, make_system):
    plan = propose_plans(build("速率常数与动力学同位素效应", make_system(ammonia, role="ts")))[0]
    assert plan["ready"] and "k轻/k重" in str(plan["steps"]) and "位点" in str(plan["warnings"])


def test_trajectory_import_and_limits(water, tmp_path):
    from molweave.ensemble import analyze_trajectory

    water["direction"] = "多帧 XYZ 轨迹分析"
    p = propose_plans(water)[0]
    assert p["id"] == "trajectory-alignment" and not p["ready"]
    raw = water["systems"][0]["text"]
    water["selected_plan_id"] = p["id"]
    text = raw + "\n" + raw.replace("2.9 0 0", "3.1 0 0") + "\n"
    (tmp_path / "trajectory.xyz").write_text(text, encoding="utf8")
    result = analyze_trajectory(water, p, tmp_path, system_id="s1", text=text)["results"][0]
    assert result["engine"] == "trajectory" and result["status"] == "success"
    assert result["values"][0]["value"] == 2 and result["values"][2]["value"] > 0
