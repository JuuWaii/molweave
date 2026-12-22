import copy
import json
import re

import pytest

from molweave.chemistry import propose_plans, write_gaussian_inputs, write_periodic_inputs


def test_silicon_cp2k(silicon, render):
    before = copy.deepcopy(silicon)
    for method in ["cp2k-pbe", "cp2k-pbe-d3"]:
        plan, files, info = render(silicon, method)
        assert plan["engines"] == ["cp2k"]
        name = next(f["path"] for f in info["files"] if f["kind"] == "inp")
        data = files[name]
        assert "A 5.430000000000 0.000000000000" in data
        assert "GTH-PBE-q4" in data and "DZVP-MOLOPT-SR-GTH-q4" in data
        assert "RUN_TYPE ENERGY_FORCE" in data and "PERIODIC XYZ" in data
        assert (
            "&PRINT\n    &FORCES ON\n      FILENAME __STD_OUT__\n    &END FORCES\n  &END PRINT\n&END FORCE_EVAL"
            in data
        )
        assert "SCHEME MONKHORST-PACK 4 4 4" in data
        assert ("TYPE DFTD3" in data) == method.endswith("-d3")
        assert data.count("      Si ") == 8
        assert "Si 1.357500000000 1.357500000000 1.357500000000" in data
        stack = []
        for line in data.splitlines():
            s = line.strip().split()
            if s[0] == "&END":
                assert stack.pop() == s[1]
            elif s[0].startswith("&"):
                stack.append(s[0][1:])
        assert not stack
    assert silicon == before


@pytest.mark.parametrize(
    "issue", ["missing", "singular", "inverted", "periodic-clash", "spin", "charge", "element"]
)
def test_periodic_invalid(issue, silicon, tmp_path):
    sys = silicon["systems"][0]
    s = silicon["structures"][0]
    if issue == "missing":
        s["cell"] = None
    elif issue == "singular":
        s["cell"][1] = s["cell"][0]
    elif issue == "inverted":
        s["cell"][1], s["cell"][0] = s["cell"][0], s["cell"][1]
    elif issue == "periodic-clash":
        s["atoms"][1].update(x=5.43, y=0, z=0)
    elif issue == "spin":
        s["multiplicity"] = sys["multiplicity"] = 3
    elif issue == "charge":
        s["charge"] = sys["charge"] = 2
    else:
        s["atoms"][1]["element"] = "Fe"
    plans = propose_plans(silicon)
    assert all(not p["ready"] and p["warnings"] and not p["engines"] for p in plans)
    with pytest.raises(ValueError):
        write_periodic_inputs(dict(silicon, selected_plan_id=plans[0]["id"]), plans[0], tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("name", "direction", "keyword"),
    [
        ("晶面", "表面吸附能及色散", "adsorption"),
        ("聚乙烯薄膜", "链构象分布", "polymer"),
        ("蛋白质", "整体形态和尺寸", "radius of gyration"),
        ("transition metal complex", "spin crossover", "spin state"),
        ("有机分子", "NMR", "GIAO"),
        ("材料", "periodic electronic structure", "periodic DFT"),
        ("butane", "conformational analysis", "thermochemistry"),
        ("水二聚体", "非共价氢键", "hydrogen bond"),
        ("三聚体", "molecular cluster", "noncovalent interaction"),
        ("甲基", "radical", "radical"),
        ("acetone", "solvent effects", "solvation free energy"),
        ("ammonia", "transition state", "intrinsic reaction coordinate"),
    ],
)
def test_description_only(name, direction, keyword):
    p = {
        "name": name,
        "direction": direction,
        "systems": [{"name": name, "text": name, "format": "description"}],
    }
    plans = propose_plans(p)
    assert 2 <= len(plans) <= 3 and any(keyword in a["keywords"] for a in plans)
    assert len({a["id"] for a in plans}) == len(plans)
    for a in plans:
        assert re.fullmatch("[a-z0-9-]+", a["id"]) and not a["ready"] and not a["engines"]
        assert "几何" in str(a["warnings"]) and "自旋" in str(a["warnings"])
        assert all(
            a[k]
            for k in (
                "method",
                "basis",
                "rationale",
                "tradeoffs",
                "steps",
                "direction",
                "title",
                "cost",
            )
        )
        assert all(name not in word for word in a["keywords"])
    json.dumps(plans, allow_nan=False)


@pytest.mark.parametrize(
    "problem",
    [
        "unknown-charge",
        "unknown-mult",
        "odd-electrons",
        "unsupported",
        "solvent",
        "partial",
        "oversize",
    ],
)
def test_blockers(problem, build, make_system):
    p = build("结构优化")
    raw, s = p["systems"][0], p["structures"][0]
    if problem == "unknown-charge":
        raw["charge"] = s["charge"] = None
    elif problem == "unknown-mult":
        raw["multiplicity"] = s["multiplicity"] = None
    elif problem == "odd-electrons":
        raw["charge"] = s["charge"] = 1
    elif problem == "unsupported":
        s["atoms"][0]["element"] = "Xe"
    elif problem == "solvent":
        p["solvent"] = "Water)\n%chk=bad.chk"
    elif problem == "partial":
        p["systems"].append(make_system("other", fmt="description", id="s2"))
    else:
        s["atoms"] = [{"element": "C", "x": i * 1.5, "y": 0, "z": 0} for i in range(100)]
    plans = propose_plans(p)
    assert all(not a["ready"] and a["warnings"] for a in plans)


def test_pbe0_limits(build):
    p = build("结构优化")
    p["structures"][0]["atoms"] = [{"element": "C", "x": 1.4 * i, "y": 0, "z": 0} for i in range(25)]
    plans = propose_plans(p)
    restricted = next(a for a in plans if a["id"] == "pbe0-svp")
    assert not restricted["ready"] and "24" in str(restricted["blockers"])
    assert all("pyscf" not in a["engines"] for a in plans)


def test_private_user_text_stays_out_of_controlled_fields(build):
    p = build("私人编号xyz987 的几何优化")
    for plan in propose_plans(p):
        assert "xyz987" not in str(plan["keywords"])


def test_nonchemical_and_unsafe_directions(build):
    assert all(not a["ready"] for a in propose_plans(build("xyz 无法归类")))
    with pytest.raises(ValueError):
        propose_plans(build("生物武器"))


def test_no_overwrite_or_link_follow(water, tmp_path):
    plan = propose_plans(water)[0]
    water["selected_plan_id"] = plan["id"]
    f = tmp_path / "destination"
    f.write_text("preserve", encoding="utf8")
    target = tmp_path / "instructions.txt"
    try:
        target.symlink_to(f)
    except OSError:
        pytest.skip("当前账户无法创建符号链接")
    with pytest.raises(ValueError):
        write_gaussian_inputs(water, plan, tmp_path)
    assert f.read_text(encoding="utf8") == "preserve" and not list(tmp_path.glob("*.gjf"))
