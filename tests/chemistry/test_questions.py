"""One set of public inputs, distinct in-memory plans. No engine, network or literature calls."""

import json
from copy import deepcopy

import pytest

from molweave import chemistry
from molweave.chemistry import plan_questions, project_plans, propose_plans
from molweave.examples import EXAMPLES

WATER = ["电荷分布", "氢键相互作用能", "振动光谱与红外频率"]
LI_CP = "Li⁺ 与配体的固定几何相互作用能和差分电子密度"
LI_SP = "气相固定几何单点复算"
GLYME = "二甘醇二甲醚与锂离子"


@pytest.fixture
def example(build):
    def prepared(name):
        data = deepcopy(next(item for item in EXAMPLES if item["name"] == name))
        p = build(data["direction"], *data["systems"], solvent=data["solvent"])
        return dict(p, name=name, version="0.28.0")

    return prepared


def test_three_questions_preserve_existing_single_goal_and_input(water, tmp_path):
    water["direction"] = "；".join(WATER)
    before = deepcopy(water)
    original = propose_plans(water)
    assert project_plans(water) == original
    rows = plan_questions(water, WATER)
    assert [r["id"] for r in rows] == ["q1", "q2", "q3"]
    assert [r["direction"] for r in rows] == WATER
    assert [r["plans"][0]["id"] for r in rows] == [
        "electronic-pbe1pbe",
        "binding-wb97xd",
        "vibration-b3lyp",
    ]
    assert "布居" in rows[0]["next_step"]
    assert "不能替代原子布居分析" in str(rows[0]["notes"])
    assert "反平衡" in rows[1]["next_step"] and rows[1]["plans"][1]["task"] == "pyscf-cp"
    assert "不另存输入文件" in str(rows[1]["notes"])
    assert "虚频" in rows[2]["next_step"]
    # Feed the preview plans to the actual input writer. It independently
    # reconstructs the requested direction and rejects mismatched recipes.
    assert not list(tmp_path.iterdir())
    for r, keyword in zip(rows, ("Pop=Full", "wB97XD", "B3LYP"), strict=True):
        assert set(r) == {"id", "direction", "plans", "notes", "next_step"}
        first = r["plans"][0]
        p = dict(water, direction=r["direction"], selected_plan_id=first["id"])
        assert r["plans"] == propose_plans(p)
        assert first["ready"] and "gaussian" in first["engines"]
        assert all(first[k] for k in ("method", "basis", "rationale", "tradeoffs", "cost", "keywords"))
        out = tmp_path / r["id"]
        out.mkdir()
        chemistry.write_gaussian_inputs(p, first, out)
        (deck,) = out.glob("*.gjf")
        assert keyword in deck.read_text(encoding="utf-8")
    assert water == before and propose_plans(water) == original


def test_li_cp_priority_and_independent_single_point(example):
    p = example(GLYME)
    original = deepcopy(p)
    normal = propose_plans(p)
    assert [plan["id"] for plan in normal] == ["xtb-gfn2", "cluster-wb97xd", "ion-shell-md"]
    assert project_plans(p) == [*normal, chemistry.li_cp_plan(p), chemistry.li_pbe0_plan(p)]
    assert p == original
    rows = plan_questions(p, [LI_CP, LI_SP, "红外振动光谱", LI_CP + "对照"])
    assert p == original
    cp, single, ir, again = rows
    explicit = dict(p, direction=LI_CP)
    assert cp["plans"] == [chemistry.li_cp_plan(explicit), *propose_plans(explicit)]
    assert "单重态" in cp["next_step"] and cp["plans"][0]["cp_fragments"][0]["atoms"] == [24]
    assert single["plans"] == project_plans(dict(p, direction=LI_SP))
    assert single["plans"][0]["id"] == "xtb-gfn2"
    assert single["plans"][-1]["id"] == "li-pbe0-svp"
    assert "总能" in str(single["notes"])
    assert not any(plan["ready"] for plan in ir["plans"])
    assert "首选" in str(ir["notes"]) and "Li" in str(ir["plans"][0]["blockers"])
    cp["plans"][0]["cp_fragments"][0]["atoms"].clear()
    assert again["plans"][0]["cp_fragments"][0]["atoms"] == [24]
    assert p == original


def test_li_reasons_match_both_independent_checks_and_stay_local(example):
    p = example("四水合锂离子")
    p["direction"] = LI_CP
    before = deepcopy(p)
    cp, sp = plan_questions(p, [LI_CP, LI_SP])
    assert p == before and "未通过单锂" in str(cp["notes"])
    assert "PBE0 复算暂不可用" in str(sp["notes"])
    assert cp["plans"] == project_plans(p) == propose_plans(p)
    for reason, fn in (
        ("li_cp_reason", chemistry.li_cp_plan),
        ("li_pbe0_reason", chemistry.li_pbe0_plan),
    ):
        with pytest.raises(ValueError) as error:
            fn(before)
        assert p.pop(reason) == str(error.value)
    assert p == before


def test_periodic_duplicate_primary_has_distinct_limits_and_usable_input(silicon, tmp_path):
    q = ["周期能带与电子结构", "声子色散", "迁移路径与势垒", "磁性与初始磁矩"]
    regular, phonons, migration, magnetic = plan_questions(silicon, q)
    for r in [regular, phonons, migration]:
        p = dict(silicon, direction=r["direction"])
        assert r["plans"] == propose_plans(p)
        first = r["plans"][0]
        assert first["id"] == "cp2k-pbe" and first["ready"]
        assert "能量和力" in str(r["notes"])
    assert "声子" in phonons["next_step"] and "NEB" in migration["next_step"]
    assert not any(p["ready"] for p in magnetic["plans"])
    assert "磁序" in str(magnetic["plans"][0]["blockers"])
    assert "首选" in str(magnetic["notes"])
    plan = regular["plans"][0]
    p = dict(silicon, direction=q[0], selected_plan_id=plan["id"])
    chemistry.write_periodic_inputs(p, plan, tmp_path)
    assert "ENERGY_FORCE" in (tmp_path / "s1-cp2k-pbe.inp").read_text(encoding="utf-8")


def test_blocked_primary_cannot_claim_alternative_as_primary(example):
    p = example("丙酮的酮烯醇互变")
    ts, _ = plan_questions(p, ["过渡态和 IRC", "反应热"])
    assert ts["plans"] == propose_plans(dict(p, direction=ts["direction"]))
    first, _, alternative = ts["plans"]
    assert not first["ready"] and first["blockers"]
    assert alternative["task"] == "qst2" and alternative["ready"]
    assert "首选" in str(ts["notes"]) and "备选" in str(ts["notes"])
    assert "QST2" in ts["next_step"] and "映射" in ts["next_step"]


def test_no_geometry_missing_states_unknown_goals_and_planning_only(build, make_system):
    raw = make_system("普通小分子", "description", charge=None, multiplicity=None)
    p = build("待定", raw)
    rows = plan_questions(p, ["红外振动光谱", "体相径向分布函数", "未知信号", "晶胞能量"])
    for row in rows:
        assert all(not p["ready"] and not p["engines"] and p["blockers"] for p in row["plans"])
        assert row["notes"] and row["next_step"]
    blocked = str(rows[0]["plans"][0]["blockers"])
    assert "几何" in blocked and "电荷" in blocked and "多重度" in blocked
    assert "研究设计" in str(rows[1]["notes"])
    assert "观测量" in rows[2]["next_step"] and not rows[2]["plans"][0]["keywords"]
    assert "晶胞" in str(rows[3]["plans"][0]["blockers"])


def test_preserve_explicit_medium_and_do_not_make_up_fragment_states(water):
    p = deepcopy(water)
    p["systems"][0]["fragments"] = []
    p["structures"][0]["fragments"] = []
    interaction, missed = plan_questions(p, ["氢键相互作用能", "溶液中的电荷分布"])
    assert "没有可直接准备的反平衡方案" in interaction["next_step"]
    assert not any(plan["ready"] for plan in missed["plans"])
    p["solvent"] = "乙腈"
    alpb, population = plan_questions(p, ["ALPB 配对单点", "电荷分布"])
    assert alpb["plans"][0]["solvent"] == "acetonitrile"
    assert population["plans"][0]["solvent_model"] == "Acetonitrile"
    assert all(
        r["plans"] == project_plans(dict(p, direction=r["direction"])) for r in (alpb, population)
    )


@pytest.mark.parametrize("version", ["0.1.0", "0.18.0", "0.27.0", "0.28.0"])
def test_ignore_history_without_migrating_or_leaking_it(silicon, version):
    clean = dict(silicon, version=version, name="示例标题不外带")
    saved = dict(
        clean,
        direction="旧的长方向不导出",
        plans=[{"id": "historic-only"}],
        selected_plan_id="historic-only",
        literature=[{"title": "题录不继承"}],
        results=[{"note": "历史计算不导出"}],
        files=[{"path": "private/record.log"}],
        events=[{"action": "审批不继承"}],
        li_cp_reason="旧拒绝不导出",
        warnings=["旧提示不导出"],
    )
    before = deepcopy(saved)
    q = ["晶胞总能", "周期声子"]
    rows = plan_questions(saved, q)
    assert rows == plan_questions(clean, q)
    assert all(row["plans"] == project_plans(dict(clean, direction=row["direction"])) for row in rows)
    assert ("四点网格" in str(rows[0]["plans"][0])) == (version in ("0.27.0", "0.28.0"))
    data = json.dumps(rows, ensure_ascii=False, allow_nan=False)
    assert not any(
        s in data
        for s in (
            "示例标题",
            "旧的长方向",
            "historic-only",
            "题录不继承",
            "历史计算",
            "private/",
            "审批不继承",
            "旧拒绝",
            "旧提示",
            ".5 .5",
            "5.43 0 0",
        )
    )
    assert saved == before


def test_keep_chemical_punctuation_and_matching_routes_separate(water):
    q = ["  1,2-二醇的电荷分布  ", "分子偶极矩", "振动光谱，比较峰位？", "电荷分布" + "甲" * 1196]
    rows = plan_questions(water, q)
    assert [r["direction"] for r in rows] == [s.strip() for s in q]
    assert rows[0]["plans"][0]["id"] == rows[1]["plans"][0]["id"]
    rows[0]["plans"][0]["keywords"].clear()
    assert rows[1]["plans"][0]["keywords"]


def test_normal_physical_chemistry_terms_survive_scope_filter(build):
    goals = ["苯衍生物分子的电荷分布", "太阳能电池的材料能带", "molecular electronic structure"]
    p = build("普通小分子")
    rows = plan_questions(p, goals)
    assert [r["direction"] for r in rows] == goals


@pytest.mark.parametrize(
    "questions",
    [
        None,
        "电荷分布；氢键",
        ("电荷", "频率"),
        [],
        ["电荷"],
        ["电荷", "频率", "吸收", "光谱", "氢键"],
        ["电荷", None],
        ["电荷", 7],
        ["电荷", "   "],
        ["电荷", "甲" * 1201],
        ["电荷", " 电 荷 "],
        ["电荷", "电\u200b荷"],
        ["电荷", "分\n布"],
        ["电荷", "分\u202e布"],
    ],
)
def test_invalid_group_is_not_silently_trimmed_or_split(water, questions):
    with pytest.raises(ValueError):
        plan_questions(water, questions)


@pytest.mark.parametrize(
    "label", ["生物操作", "蛋白", "生化武器", "化学武器", "ｐａｔｈｏｇｅｎ", "微生物"]
)
def test_unsupported_question_rejects_whole_group_without_echo(water, label):
    before = deepcopy(water)
    with pytest.raises(ValueError, match="第 2 问") as error:
        plan_questions(water, ["电荷分布", "普通电荷分布与" + label + "-不回显标记", "振动光谱"])
    assert "不回显标记" not in str(error.value)
    assert water == before


def test_effective_scope_includes_the_input_not_only_the_questions(water):
    with pytest.raises(ValueError, match="非生物"):
        plan_questions(dict(water, name="生物大分子"), WATER)
    water["systems"][0]["role"] = "macromolecule"
    with pytest.raises(ValueError, match="大分子"):
        plan_questions(water, WATER)
