"""Fixed-geometry ALPB pairs: integrity, signed contrasts and optional real calculations."""

import csv
import json
import math
import os
from copy import deepcopy
from hashlib import sha256

import pytest
from PIL import Image

from molweave import chemistry, compute, ensemble, visual
from molweave.examples import WATER_DIMER


def project(water=False):
    p = chemistry.xtb_alpb_example()
    system = p["systems"][0]
    system.update(id="s1")
    if water:
        p.update(name="水二聚体", direction="GFN2-xTB ALPB 溶剂效应", solvent="水")
        system.update(name="水二聚体", text=WATER_DIMER, charge=0, fragments=[[1, 2, 3], [4, 5, 6]])
    p.update(structures=[visual.prepare_structure(system)], selected_plan_id="xtb-alpb")
    p["plans"] = chemistry.propose_plans(p)
    return p, chemistry.alpb_xtb_plan(p)


def digest(s):
    return sha256(s.encode()).hexdigest()


def table(out, stem):
    with (out / f"s1-xtb-alpb-{stem}.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def point(p, plan, medium, success):
    """Synthetic records. The forces have equal magnitudes and unequal directions."""
    gas = medium == "gas"
    xyz = p["structures"][0]["xyz"]
    system = p["systems"][0]
    n = len(p["structures"][0]["atoms"])
    r = {
        "engine": "xtb",
        "system_id": "s1",
        "method": "GFN2-xTB",
        "basis": "内置参数化原子轨道",
        "job_label": "s1-xtb-" + medium,
        "medium": medium,
        "charge": 1,
        "multiplicity": 1,
        "atom_count": n,
        "xyz": xyz,
        "xyz_sha256": digest(xyz),
        "geometry_sha256": digest(xyz),
        "source_sha256": digest(system["text"]),
        "input_sha256": digest(medium + "input"),
        "accuracy": 0.1,
        "electronic_temperature_k": 300,
        "max_iter": 250,
        "threads": 1,
        "timeout_s": 600,
        "energy_unit": "Eh",
        "gradient_unit": "Eh/bohr",
        "force_unit": "Eh/bohr",
        "charge_unit": "e",
        "status": "success" if success else "failed",
        "converged": success,
        "warnings": [],
        "summary": "synthetic" if success else "未收敛 =HYPERLINK(untrusted)",
    }
    if not gas:
        r.update(solvent=plan["solvent"], convention="gsolv")
    if success:
        forces = [[0.0, 0.0, 0.0] for _ in range(n)]
        forces[0] = [0.003, 0.004 if gas else -0.004, 0.0]
        q = 0.1 if gas else -0.2
        energy = -20.0 if gas else -20.001
        r.update(
            energy_eh=energy,
            scf_history_eh=[energy + 1, energy],
            scf_steps=2,
            versions={"tblite": "0.8.0", "numpy": "2.4.0", "python": "3.11.0"},
            output_sha256=digest(medium + "log"),
            raw_sha256=digest(medium + "raw"),
            atomic_charges_e=[q] + [0.0] * (n - 2) + [1 - q],
            fragments=deepcopy(system["fragments"]),
            fragment_charges_e=[q, 1 - q],
            force_vectors_au=forces,
            gradient_eh_bohr=[[-v for v in row] for row in forces],
            rms_gradient_eh_bohr=0.005 / math.sqrt(3 * n),
            max_force_eh_bohr=0.005,
            max_force_atom=1,
        )
    return r


@pytest.fixture
def pair():
    p, plan = project()
    return p, plan, [point(p, plan, m, True) for m in ("gas", "alpb")]


@pytest.mark.parametrize("delta", [-0.001, 0.0, 0.003])
def test_signed_energy_and_vector_changes(tmp_path, pair, delta):
    p, plan, raw = pair
    raw[1]["energy_eh"] = raw[1]["scf_history_eh"][-1] = raw[0]["energy_eh"] + delta
    before = deepcopy(pair)
    data = ensemble.compare_alpb(p, plan, tmp_path, results=raw)
    assert pair == before and len(data["files"]) == 6 and len(data["figures"]) == 2
    (row,) = data["results"]
    assert row["status"] == "success" and row["complete"] and row["engine"] == "xtb-alpb"
    assert row["delta_eh"] == pytest.approx(delta) and row["delta_kj_mol"] == pytest.approx(
        delta * 2625.49963948
    )
    assert row["alpb"]["atomic_charges_e"] == raw[1]["atomic_charges_e"]
    gas, alpb = table(tmp_path, "comparison")
    assert not gas["delta_kj_mol"] and float(alpb["delta_kj_mol"]) == row["delta_kj_mol"]
    atoms = table(tmp_path, "atoms")
    assert len(atoms) == row["atom_count"] == 24
    first = atoms[0]
    assert first["atom_index"] == "1" and first["element"] == "C"
    assert first["gas_force_norm_eh_bohr"] == first["alpb_force_norm_eh_bohr"]
    assert float(first["delta_charge_e"]) == pytest.approx(-0.3)
    assert float(first["delta_force_y_eh_bohr"]) == pytest.approx(-0.008)
    assert float(first["norm_delta_force_eh_bohr"]) == pytest.approx(0.008)
    assert "ALPB 减气相" in row["summary"] and "部分电荷" in data["figures"][1]["caption"]
    for fig in data["figures"]:
        path = tmp_path / fig["path"]
        svg = path.with_suffix(".svg").read_text(encoding="utf-8")
        assert "ACETONITRILE" in svg and "gsolv" in svg and "Eh/bohr" in svg
        with Image.open(path) as image:
            assert image.size == (2880, 1680)
            image.verify()
    raw[1]["force_vectors_au"][0][0] = 1.0
    assert row["alpb"]["force_vectors_au"][0][0] == 0.003


def test_identical_atom_values_have_no_unique_maximum(tmp_path, pair):
    p, plan, raw = pair
    gas, alpb = raw
    for field in ("atomic_charges_e", "fragment_charges_e", "force_vectors_au", "gradient_eh_bohr"):
        alpb[field] = deepcopy(gas[field])
    data = ensemble.compare_alpb(p, plan, tmp_path, results=raw)
    note = data["figures"][1]["analysis"]
    assert "部分电荷相同" in note and "力矢量相同" in note and "最大者" not in note
    for t in table(tmp_path, "atoms"):
        assert float(t["delta_charge_e"]) == float(t["norm_delta_force_eh_bohr"]) == 0.0


@pytest.mark.parametrize("ok", [(True, False), (False, True), (False, False)])
def test_failed_slots_never_create_differences_or_curves(tmp_path, ok):
    p, plan = project()
    raw = [point(p, plan, m, success) for m, success in zip(("gas", "alpb"), ok, strict=True)]
    data = ensemble.compare_alpb(p, plan, tmp_path, results=raw)
    (row,) = data["results"]
    assert not row["complete"] and row["status"] == "failed" and not data["figures"]
    assert row["delta_eh"] is row["delta_kj_mol"] is None
    assert all(path.suffix == ".csv" for path in tmp_path.iterdir()) and len(data["files"]) == 2
    assert "HYPERLINK" not in json.dumps(data)
    for medium, success, t in zip(("gas", "alpb"), ok, table(tmp_path, "comparison"), strict=True):
        assert bool(t["energy_eh"]) == success
        assert not t["delta_eh"] and not t["delta_kj_mol"]
        assert (row[medium]["atomic_charges_e"] is not None) == success
    for t in table(tmp_path, "atoms"):
        assert not t["delta_force_x_eh_bohr"] and not t["norm_delta_force_eh_bohr"]
        assert bool(t["gas_charge_e"]) == ok[0] and bool(t["alpb_charge_e"]) == ok[1]


def test_reject_relabelled_or_malformed_pair_before_writing(tmp_path, pair):
    p, plan, raw = pair
    for records in (None, [], raw[:1], raw[::-1], raw * 2, [raw[0], raw[0]]):
        with pytest.raises(ValueError):
            ensemble.compare_alpb(p, plan, tmp_path, results=records)
    for unit in ("energy_unit", "gradient_unit", "force_unit", "charge_unit"):
        records = deepcopy(raw)
        del records[0][unit]
        with pytest.raises(ValueError, match="单位"):
            ensemble.compare_alpb(p, plan, tmp_path, results=records)
    for field, bad in (
        ("id", "xtb-gfn2"),
        ("solvent", "water"),
        ("convention", "reference"),
        ("ready", False),
    ):
        with pytest.raises(ValueError):
            ensemble.compare_alpb(p, dict(plan, **{field: bad}), tmp_path, results=raw)
    for change in (
        {"charge": True},
        {"multiplicity": 3},
        {"atom_count": 23},
        {"system_id": "s2"},
        {"electronic_temperature_k": 301},
        {"accuracy": 0.0001},
        {"threads": 2},
        {"timeout_s": 599},
        {"max_iter": 200},
        {"medium": "gas"},
        {"solvent": "water"},
        {"convention": "bar1mol"},
        {"method": "GFN1-xTB"},
        {"basis": "6-31G"},
        {"converged": False},
        {"status": "failed"},
        {"xyz": raw[1]["xyz"] + " "},
        {"geometry_sha256": digest("other")},
        {"xyz_sha256": digest("other")},
        {"source_sha256": digest("other")},
        {"input_sha256": raw[0]["input_sha256"]},
        {"raw_sha256": raw[0]["raw_sha256"]},
        {"output_sha256": "none"},
        {"versions": dict(raw[1]["versions"], numpy="3.0.0")},
        {"energy_eh": -20.0},
        {"energy_eh": math.nan},
        {"energy_unit": "kJ/mol"},
        {"force_unit": "eV/Angstrom"},
        {"atomic_charges_e": [0.0] * 24},
        {"fragment_charges_e": [1, 0]},
        {"fragments": []},
        {"scf_steps": True},
        {"scf_history_eh": [1.0, math.inf]},
        {"gradient_eh_bohr": raw[1]["force_vectors_au"]},
        {"force_vectors_au": []},
        {"max_force_atom": True},
        {"max_force_atom": 2},
        {"max_force_eh_bohr": 0.004},
        {"rms_gradient_eh_bohr": 0.005},
    ):
        with pytest.raises(ValueError):
            ensemble.compare_alpb(p, plan, tmp_path, results=[raw[0], dict(raw[1], **change)])
    with pytest.raises(ValueError):
        ensemble.compare_alpb(p, plan, tmp_path, results=[dict(raw[0], solvent="water"), raw[1]])
    bad = deepcopy(p)
    bad["structures"][0]["atoms"][0]["x"] += 0.0001
    with pytest.raises(ValueError):
        ensemble.compare_alpb(bad, plan, tmp_path, results=raw)
    assert not list(tmp_path.iterdir())


def test_stale_pair_artifacts_not_reused(tmp_path, pair):
    p, plan, raw = pair
    path = tmp_path / "s1-xtb-alpb-comparison.png"
    path.write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="空目录"):
        ensemble.compare_alpb(p, plan, tmp_path, results=raw)
    assert path.read_bytes() == b"unrelated" and list(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(os.getenv("MOLWEAVE_TEST_XTB") != "1", reason="需明确启用本机独立 tblite 环境")
@pytest.mark.parametrize("water", [True, False])
def test_real_pair_checks_persisted_points_and_all_exported_vectors(tmp_path, water):
    p, plan = project(water)
    work = tmp_path / "output"
    out = tmp_path / "comparison"
    work.mkdir()
    out.mkdir()
    points = compute.run_xtb_alpb(p, plan, work)["results"]

    def files(suffix):
        return [
            (work / f"s1-xtb-{name}{suffix}").read_bytes().decode("utf-8") for name in ("gas", "alpb")
        ]

    records = [json.loads(text) for text in files("-result.json")]
    assert points == records
    saved = {"jobs": files("-job.json"), "logs": files(".out"), "raw_outputs": files("-raw.json")}
    compute.verify_xtb_alpb(p, plan, results=records, **saved)
    for key in saved:
        edited = deepcopy(saved)
        edited[key][1] = edited[key][0]
        with pytest.raises(ValueError):
            compute.verify_xtb_alpb(p, plan, results=records, **edited)
    gas, alpb = [json.loads(text) for text in saved["jobs"]]
    assert (
        gas["positions_angstrom"]
        == alpb["positions_angstrom"]
        == [[a[c] for c in "xyz"] for a in p["structures"][0]["atoms"]]
    )
    assert "solvent" not in gas and alpb["solvent"] == plan["solvent"]
    report = ensemble.compare_alpb(p, plan, out, results=records)
    (row,) = report["results"]
    assert row["complete"] and row["status"] == "success"
    raw = [json.loads(text) for text in saved["raw_outputs"]]
    assert row["delta_eh"] == raw[1]["energy_eh"] - raw[0]["energy_eh"]
    assert row["delta_kj_mol"] == pytest.approx(row["delta_eh"] * 2625.49963948)
    atoms = table(out, "atoms")
    assert len(atoms) == row["atom_count"]
    for j, t in enumerate(atoms):
        assert int(t["atom_index"]) == j + 1 and t["element"] == gas["elements"][j]
        for name, record in zip(("gas", "alpb"), raw, strict=True):
            assert float(t[name + "_charge_e"]) == record["atomic_charges_e"][j]
            assert [float(t[f"{name}_force_{c}_eh_bohr"]) for c in "xyz"] == [
                -g for g in record["gradient_eh_bohr"][j]
            ]
        assert (
            float(t["delta_charge_e"]) == raw[1]["atomic_charges_e"][j] - raw[0]["atomic_charges_e"][j]
        )
        assert float(t["norm_delta_force_eh_bohr"]) == pytest.approx(
            math.dist(raw[1]["gradient_eh_bohr"][j], raw[0]["gradient_eh_bohr"][j])
        )
