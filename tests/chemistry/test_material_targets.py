"""A named target may determine the model, but it cannot supply missing geometry."""

import pytest

from molweave.chemistry import propose_plans, xtb_ready


def named_project(name, direction):
    p = {
        "name": name,
        "direction": direction,
        "systems": [{"name": name, "format": "description", "text": name}],
    }
    plans = propose_plans(p)
    assert 2 <= len(plans) <= 3
    assert all(not plan["ready"] and not plan["engines"] and plan["blockers"] for plan in plans)
    assert not xtb_ready(p)
    return plans


@pytest.mark.parametrize(
    ("name", "direction"),
    [
        ("铝掺杂氧化锌纳米薄膜", "氧空位电子结构与载流子浓度变化"),
        ("Al-doped ZnO thin film", "oxygen vacancies and carrier concentration"),
        ("aluminum doped zinc oxide film", "electronic structure and oxygen vacancy concentrations"),
    ],
)
def test_vacancy_film_and_statistics(name, direction):
    hybrid, screen, carriers = named_project(name, direction)
    assert hybrid["id"] == "defect-hse06" and hybrid["method"] == "HSE06"
    assert {"periodic DFT", "zinc oxide", "oxygen vacancy", "defect formation energy"} <= set(
        hybrid["keywords"]
    )
    assert screen["id"].startswith("cp2k-") and "固定非磁性" in str(screen["tradeoffs"])
    assert "晶胞" in str(hybrid["blockers"])
    for item in (
        "薄膜",
        "真空层",
        "超胞",
        "施主",
        "Zn 3d",
        "Al 替位",
        "电荷态",
        "带隙",
        "电势",
        "参照",
        "化学势",
    ):
        assert item in str(hybrid)
    assert carriers["id"] == "defect-neutrality"
    assert "p − n" in str(carriers) and "面密度" in str(carriers)
    assert all(
        "gas" not in a["engines"] and "gaussian" not in a["engines"] for a in (hybrid, screen, carriers)
    )


def test_crystal_defects_need_periodic_match(silicon):
    silicon.update(name="铝掺杂氧化锌纳米薄膜", direction="氧空位与载流子浓度")
    assert all(not p["ready"] and "坐标组成" in str(p["blockers"]) for p in propose_plans(silicon))
    bulk = named_project("氧化物晶体", "氧空位与载流子浓度")
    assert "介电屏蔽" in str(bulk[0]["steps"])
    assert "真空层" not in str(bulk[0]["steps"]) and "面密度" not in str(bulk[2]["steps"])


@pytest.mark.parametrize(
    ("name", "direction"),
    [
        ("发光共轭高分子", "共轭长度对吸收、发射和激发态结构的影响"),
        ("conjugated polymer", "absorption and emission as a function of conjugation length"),
        ("聚噻吩", "比较共轭长度对紫外吸收的影响"),
    ],
)
def test_conjugation_series(name, direction):
    long_range, global_hybrid, film = named_project(name, direction)
    assert [a["id"] for a in (long_range, global_hybrid, film)] == [
        "oligomer-wb97xd",
        "oligomer-b3lyp",
        "exciton-bse",
    ]
    assert {"TD-DFT", "UV-Vis", "conjugated polymer", "fluorescence"} <= set(long_range["keywords"])
    assert long_range["basis"] == global_hybrid["basis"] == "6-31++G(d,p)"
    for term in (
        "封端寡聚体",
        "链长序列",
        "振子强度",
        "自然跃迁轨道",
        "垂直吸收",
        "激发态极小值",
        "垂直发射",
        "Stokes",
        "饱和",
    ):
        assert term in str(long_range["steps"])
    assert "量子产率" in str(long_range["warnings"])


def test_finite_oligomers_only_export_vertical_absorption(build, make_system, render):
    chain = build(
        "共轭高分子链长与吸收、发射",
        make_system("C=CC=C", "smiles"),
        make_system("C=CC=CC=C", "smiles"),
    )
    for pid, method in [("oligomer-wb97xd", "wB97XD"), ("oligomer-b3lyp", "B3LYP")]:
        plan, files, info = render(chain, pid)
        assert plan["engines"] == ["gaussian"] and plan["task"] == "td"
        assert len([f for f in info["files"] if f["kind"] == "gjf"]) == 2
        for name in ("s1-td.gjf", "s2-td.gjf"):
            assert f"{method}/6-31++G(d,p) TD=(Singlets,NStates=10)" in files[name]
            assert "Opt=" not in files[name]
    assert not xtb_ready(chain)


def test_absorption_rejects_full_cell_and_open_shell(silicon, build, make_system):
    silicon.update(direction="共轭高分子激发态吸收与发射")
    assert all(not p["ready"] for p in propose_plans(silicon))
    radical = build("共轭高分子激发态吸收与发射", make_system("[CH3]", "smiles", multiplicity=2))
    assert all(not p["ready"] for p in propose_plans(radical))
    assert "自旋" in str(propose_plans(radical)[0]["blockers"])


@pytest.mark.parametrize(
    ("name", "direction"),
    [
        ("铜锌双核配合物", "桥联配体改变磁交换耦合与电荷转移"),
        ("Cu(II) Zn(II) binuclear complex", "exchange coupling and charge transfer"),
    ],
)
def test_cu_zn_not_automatically_two_spins(name, direction):
    bs, multi = named_project(name, direction)
    assert bs["id"] == "metal-dft" and multi["id"] == "metal-casscf"
    for p in (bs, multi):
        assert "magnetic exchange" in p["keywords"]
        assert "Zn(II)" in str(p["warnings"]) and "S = 0" in str(p["warnings"])
        assert "不能拟合" in str(p["warnings"])
    assert "H = −2J" in str(bs["steps"]) and "破缺对称" in str(bs["steps"])
    assert "磁化率" in str(bs["steps"]) and "电荷转移" in str(bs["steps"])


def test_distinguish_other_material_goals():
    assert named_project("聚乙烯薄膜", "表面水吸附和构象变化")[0]["id"] == "ensemble-ff"
    assert named_project("有机薄膜", "光诱导电荷转移和激子效应")[0]["id"] == "exciton-dimer"
    assert named_project("石墨烯", "缺陷形成能和弹性常数")[0]["id"] == "cp2k-pbe"
    assert (
        named_project("铁(II)六配位络合物", "高自旋低自旋态能差与光谱变化")[0]["direction"]
        == "配位结构与自旋态"
    )


def test_undoped_oxide_is_a_slab_without_implying_a_specific_defect():
    options = named_project("zinc oxide thin film", "electronic structure")
    assert options[0]["id"] == "cp2k-pbe-d3"
    assert "真空法向" in str(options[0]["steps"])
    assert "氧空位" not in str(options)


def test_distinct_exchange_estimators():
    bs, correlated = named_project("双核配合物", "桥联配体的磁交换耦合")
    assert "broken symmetry" in bs["keywords"]
    assert "broken symmetry" not in correlated["keywords"]
    assert "本征态能差" in str(correlated["steps"]) and "配体轨道" in str(correlated["steps"])
