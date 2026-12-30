"""Surface intent changes the study design, never the submitted chemistry."""

from copy import deepcopy

import pytest

from molweave import chemistry, literature, solid, workflow
from molweave.literature.plan_terms import guide
from molweave.models import NewProject

IDS = ["cp2k-pbe-d3", "cp2k-pbe", "pw-pbe"]


def text(name, direction):
    return workflow.prepare(NewProject(name=name, direction=direction))


@pytest.mark.parametrize(
    "name, direction, topics",
    [
        ("二氧化钛锐钛矿表面和水", "比较不同位点的吸附能与表面羟基化", ["TiO2", "anatase", "water"]),
        ("铂 (111) 表面的 CO", "不同吸附位点的吸附能和红外频移", ["Pt(111)", "carbon monoxide"]),
        ("铂（１ １ １）", "CO 的吸附能与红外吸收光谱", ["Pt(111)", "carbon monoxide"]),
        ("Pt(111) 与 CO", "比较气相分子参照下的吸附能", ["Pt(111)", "carbon monoxide"]),
        ("Au(111)", "adsorbed water dimer", ["Au(111)", "water"]),
        ("位点选择", "CO分子对Pt(111)表面的吸附", ["Pt(111)", "carbon monoxide"]),
        ("TiO2 表面", "水吸附和分子表面静电势", ["TiO2", "water"]),
        ("CO adsorption", "compare sites on platinum (111)", ["Pt(111)", "carbon monoxide"]),
        ("CO on Pt(111)", "Compare IR frequency shifts", ["Pt(111)", "carbon monoxide"]),
        ("水分子", "锐钛矿 TiO₂（101）上水的解离吸附", ["TiO2(101)", "anatase", "water"]),
        ("Anatase (101)", "Adsorption and dissociation of H₂O", ["anatase(101)", "water"]),
        ("water / titanium dioxide", "adsorption energy", ["TiO2", "water"]),
        ("水与氧化锌", "表面羟基化", ["ZnO", "water"]),
        ("Co on Pt(111)", "adsorption of cobalt", ["Pt(111)", "Co"]),
        ("Co(111) + CO₂", "CO₂ adsorption sites", ["Co(111)", "carbon dioxide"]),
        ("Co（111）", "一氧化碳的吸附", ["Co(111)", "carbon monoxide"]),
        ("Cu(111) / co", "adsorption", ["Cu(111)"]),
        ("Pt(111) 与 Co₂", "吸附能", ["Pt(111)"]),
        ("Pt(111) 与 CO⁺", "吸附能", ["Pt(111)"]),
        ("Pt(111) 与 CO²", "吸附能", ["Pt(111)"]),
        ("Pt(111) 与 CO₂", "吸附能", ["Pt(111)", "carbon dioxide"]),
        ("固体表面", "比较吸附前后能量", []),
        ("sample-Xx(321)", "表面吸附能", []),
        ("Pt(111) 和 (100)", "比较 CO 吸附能", ["Pt", "carbon monoxide"]),
        ("Pt(111) 与 Pt(100)", "CO 吸附的晶面差异", ["Pt", "carbon monoxide"]),
    ],
)
def test_public_labels_and_planning_only(name, direction, topics):
    p = text(name, direction)
    before = deepcopy(p)
    options = chemistry.project_plans(p)
    assert [plan["id"] for plan in options] == IDS
    for plan in options:
        assert not plan["ready"] and not plan["engines"]
        assert plan["direction"] == "表面吸附与界面能"
        missing = str(plan["blockers"])
        assert all(s in missing for s in ("自旋", "周期晶胞", "三维几何", "覆盖度"))
        assert "可下载输入" not in str(plan) and "仅生成起始输入" not in str(plan)
        card = plan["surface_study"]
        assert [r["label"] for r in card["references"]] == ["吸附态", "清洁表面", "孤立吸附物"]
        assert "负值" in card["comparison"] and "nE(孤立客体)" in card["comparison"]
        assert "自由能" in card["limit"] and "BSSE" in card["limit"]
        view = literature.preview_search(p, plan)
        method = "PBE" if plan["id"] == IDS[1] else "PBE-D3"
        assert view["terms"] == [*topics, "adsorption", method]
        assert view["systems"] == topics and view["method"] == method
        advice = guide(p, plan)
        groups = {t for group in advice["groups"] for t in group["terms"]}
        selected = {f["id"]: f["terms"] for f in advice["focuses"]}
        assert selected["topic"] == [*topics, "adsorption"]
        assert selected["zh"][-1] == "吸附" and method in selected["goal"]
        assert len(selected) <= 5 and all(set(terms) <= groups for terms in selected.values())
        assert "sample-Xx" not in str(advice) and "wB97XD" not in str(view)
    assert p == before


@pytest.mark.parametrize(
    "name, direction, first",
    [
        ("水与乙醇", "比较气相氢键与相互作用能", "binding-wb97xd"),
        ("水二聚体", "比较分子表面吸附能与结合能", "binding-wb97xd"),
        ("吸附位点", "Pt(111) 非周期截断簇吸附 CO", "binding-wb97xd"),
        ("Pt(111) finite cluster", "CO adsorption on this cluster", "binding-wb97xd"),
        ("乙腈分子", "分子表面静电势", "electronic-pbe1pbe"),
        ("ethanol", "UV absorption spectrum", "td-b3lyp"),
        ("聚乙烯薄膜", "表面水吸附和构象变化", "ensemble-ff"),
        ("聚合物薄膜与氧化物", "界面吸附与链构象", "ensemble-ff"),
        ("CO 的 Pt(II) 配合物", "配位与红外频移", "metal-dft"),
        ("晶体硅", "体相能带与态密度", "cp2k-pbe"),
        ("晶体硅", "光吸收光谱", "cp2k-pbe"),
        ("金红石", "表面能，不涉及吸附", "cp2k-pbe-d3"),
        ("Pt(111) CO", "考察吸收光谱", "cp2k-pbe-d3"),
        ("二氧化钛", "体相电子结构", "cp2k-pbe"),
        ("水", "表面张力", "clarify-observable"),
        ("甲醇", "表面频移", "clarify-observable"),
        ("材料 (111)", "氢键相互作用", "binding-wb97xd"),
    ],
)
def test_model_boundaries(name, direction, first):
    plans = chemistry.project_plans(text(name, direction))
    assert plans[0]["id"] == first
    assert not any("surface_study" in p for p in plans)
    assert all(not p["ready"] for p in plans)


@pytest.mark.parametrize("name", ["MOF-5", "金属有机框架", "沸石"])
def test_pore_keeps_empty_host_reference(name):
    plans = chemistry.project_plans(text(name, "孔内表面吸附水与 CO"))
    assert plans[-1]["id"] == "porous-gcmc"
    assert "空骨架" in str(plans[0]["steps"]) and "真空法向" not in str(plans[0])
    assert all("surface_study" not in p for p in plans)


def test_structure_roles_never_read_xyz_comments_as_labels(build, make_system):
    p = build(
        "比较不同位置",
        make_system("2\nPRIVATE Pt(111) TiO2\nCo 0 0 0\nCo 0 0 2", role="surface"),
        make_system("2\nPRIVATE carbon dioxide\nC 0 0 0\nO 0 0 1.1", role="adsorbate", name="CO"),
    )
    plan = chemistry.project_plans(p)[0]
    assert not plan["ready"] and "自动组装" in str(plan["blockers"])
    assert "指定晶相" in plan["surface_study"]["reason"]
    assert literature.preview_search(p, plan)["systems"] == ["Co", "carbon monoxide"]
    assert "PRIVATE" not in str(plan) and "Pt" not in str(plan)
    assert "TiO2" not in str(guide(p, plan))


def test_new_labels_do_not_license_unchanged_cell_or_alter_old_recipes(silicon, tmp_path):
    silicon.update(name="晶体硅", direction="表面吸附能", version="0.90.0")
    old = chemistry.project_plans(silicon)[0]
    assert old["ready"] and "surface_study" not in old
    silicon["selected_plan_id"] = old["id"]
    chemistry.write_periodic_inputs(silicon, old, tmp_path)
    original = next(tmp_path.glob("*.inp")).read_bytes()
    for name in ("Pt(111)", "TiO₂ 锐钛矿", "有限截断簇"):
        current = dict(silicon, name=name, version="0.91.0")
        assert all(not p["ready"] for p in chemistry.project_plans(current))
        with pytest.raises(ValueError):
            chemistry.write_periodic_inputs(current, old, tmp_path)
    assert next(tmp_path.glob("*.inp")).read_bytes() == original


def test_no_invented_face_or_implicit_identity_from_untrusted_tokens():
    p = text("PRIVATE-NAME Pt", "在 (111) 比较吸附能 LABEL-TAG")
    plan = chemistry.project_plans(p)[0]
    # No splicing the plane from an unrelated field, even with one metal in the title.
    assert literature.preview_search(p, plan)["systems"] == ["Pt"]
    plan["keywords"].extend(["Xx(999)", "PRIVATE-NAME", "hidden key"])
    plan["surface_study"]["reason"] = "SECRET"
    preview = literature.preview_search(p, plan)
    assert preview["terms"] == ["Pt", "adsorption", "PBE-D3"]
    for value in ("LABEL", "PRIVATE", "SECRET", "Xx(999)", "hidden"):
        assert value not in str(preview)


def test_one_material_is_not_a_cell_or_a_cp2k_license(silicon):
    heavy, _, external = chemistry.project_plans(text("Pt(111) 表面", "吸附能和一氧化碳的红外频移"))
    assert "模板未覆盖 Pt" in str(heavy["blockers"])
    assert "整数占据模板" not in str(external["blockers"]) and "UPF" in str(external["blockers"])
    assert "模板未覆盖 Ti" not in str(chemistry.project_plans(text("金红石型氧化物", "水的吸附")))
    silicon.update(direction="比较表面吸附", name="硅与水", version="0.91.0")
    assert "坐标元素不符" in str(chemistry.project_plans(silicon)[0]["blockers"])
    silicon.update(name="硅 (111)", direction="对比不同位点")
    plan = chemistry.project_plans(silicon)[0]
    assert plan["ready"] and "surface_study" in plan
    silicon["selected_plan_id"] = plan["id"]
    with pytest.raises(ValueError, match="板层吸附"):
        solid.grid_inputs(silicon, plan)


def test_goals_do_not_leak_across_surface_questions():
    p = text("锐钛矿与水", "初始红外实验")
    questions = ["比较水的吸附和表面羟基化", "不同吸附位点的红外频移"]
    terms = []
    for row in chemistry.plan_questions(p, questions):
        q = dict(p, direction=row["direction"])
        terms.append({w for g in guide(q, row["plans"][0])["groups"] for w in g["terms"]})
    assert "surface hydroxylation" in terms[0] - terms[1]
    assert "infrared spectroscopy" in terms[1] - terms[0]


@pytest.mark.parametrize(
    "name, expected, chinese",
    [
        ("晶体硅 (100) 面", "Si(100)", "硅(100)"),
        ("单晶硅表面", "silicon", "硅"),
        ("silicon (1 0 0)", "Si(100)", "硅(100)"),
        ("Si(111) 与 (100)", "silicon", "硅"),
        ("silicon dioxide (100)", "SiO2(100)", "二氧化硅(100)"),
        ("二氧化硅表面", "SiO2", "二氧化硅"),
        ("CaCO3 方解石 (104) 表面", "calcite(104)", "方解石(104)"),
        ("Calcite (104)", "calcite(104)", "方解石(104)"),
        ("CaCO₃（104）", "CaCO3(104)", "碳酸钙(104)"),
        ("CaCO3 表面", "calcium carbonate", "碳酸钙"),
        ("calcium carbonate surface", "calcium carbonate", "碳酸钙"),
        ("方解石 (100) 和 (104)", "calcite", "方解石"),
        ("Pt(111) Co‐adsorption", "Pt(111)", "铂(111)"),
    ],
)
def test_only_explicit_substrates_and_unambiguous_adjacent_facets(name, expected, chinese):
    p = text(name, "水的吸附能及解离后羟基稳定性")
    plan = chemistry.project_plans(p)[0]
    assert literature.preview_search(p, plan)["terms"] == [expected, "water", "adsorption", "PBE-D3"]
    choices = {choice["id"]: choice["terms"] for choice in guide(p, plan)["focuses"]}
    assert choices["zh"] == [chinese, "水", "吸附"]
    assert not plan["ready"]


def test_no_new_surface_terms_in_existing_recipes_or_unrelated_substances():
    for name in ("晶体硅(100)面", "CaCO3 方解石 (104) 表面"):
        p = text(name, "考察水的电荷转移和吸附能")
        for version in ("0.91.0", "0.92.0"):
            old = dict(p, version=version)
            plan = chemistry.project_plans(old)[0]
            assert literature.preview_search(old, plan)["systems"] == ["water"]
    for name in ("碳化硅 (100)", "silicon carbide surface", "CaCo3 (104)", "硅酸盐表面", "有机硅表面"):
        p = text(name, "水吸附能")
        plan = chemistry.project_plans(p)[0]
        assert literature.preview_search(p, plan)["systems"] == ["water"]
