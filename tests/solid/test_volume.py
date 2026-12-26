"""Volume scan contract, isolated execution, scientific failures and offline replay."""

import csv
import io
import json
import math
import subprocess
import sys
import time
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pytest

from molweave import chemistry, solid, visual
from molweave.chemistry.periodic import mesh
from molweave.solid import _grid, _process
from molweave.solid._volume import volume_recipe
from tests.solid.test_grid_cell import compound
from tests.solid.test_kpoints import contents, never, silicon
from tests.solid.volume_fixture import output

PCTS = [94, 96, 98, 100, 102, 104, 106]
FIXTURE = Path(__file__).with_name("volume_fixture.py").resolve()


def _run(p, plan, folder, **kw):
    kw.setdefault("cancelled", lambda: False)
    if "fingerprint" not in kw:
        kw["fingerprint"] = solid.grid_capability(d3=plan["id"].endswith("-d3"))["fingerprint"]
    return solid.run_volume(p, plan, folder, **kw)


@pytest.fixture
def local(tmp_path, configured, monkeypatch):
    folder = tmp_path / "volume"
    folder.mkdir()
    calls = []

    def execute(exe, data, work, deadline, *, cancelled):
        deck = (work / "input.inp").read_bytes()
        calls.append((work, deck, deadline))
        return output(deck), b"", ""

    monkeypatch.setattr(_process, "execute", execute)
    return folder, calls


def _read(deck):
    lines = deck.decode("ascii").splitlines()
    axes = lines[lines.index("      PERIODIC XYZ") + 1 : lines.index("    &END CELL")]
    atoms = lines[lines.index("      UNIT angstrom") + 1 : lines.index("    &END COORD")]

    def read(rows):
        return np.asarray([list(map(float, s.split()[1:])) for s in rows])

    return read(axes), read(atoms), [s.split()[0] for s in atoms]


@pytest.mark.parametrize("d3", [False, True])
@pytest.mark.parametrize(
    "cell", [None, ["5.14693276521457 0.2 -0.1", "-0.25 5.26391 0.8", "0.9 0.1 4.799"]]
)
def test_offline_isotropic_strain_fixed_mesh_and_exact_reference(cell, d3, tmp_path, monkeypatch):
    p, plan = silicon(length=4.9, cell=cell, d3=d3)
    info = chemistry.write_periodic_inputs(p, plan, tmp_path)
    original = next((tmp_path / f["path"]).read_bytes() for f in info["files"] if f["kind"] == "inp")
    monkeypatch.setattr(_process, "configuration", never)
    monkeypatch.setattr(subprocess, "Popen", never)
    decks, points = volume_recipe(p, plan)
    assert decks == solid.volume_inputs(p, plan)
    assert list(decks) == list("abcdefg") and len(set(decks.values())) == 7
    assert decks["d"] == original
    structure = p["structures"][0]
    ref = np.array(structure["cell"])
    positions = np.array([[a[axis] for axis in "xyz"] for a in structure["atoms"]])
    frac = positions @ np.linalg.inv(ref)
    nominal = mesh(ref)
    if not cell:
        assert nominal == [5] * 3 and mesh(ref * (1.06 ** (1 / 3))) == [4] * 3
    name = b"  PROJECT mw_s1_" + (b"d3" if d3 else b"pbe")
    for (key, deck), pct in zip(decks.items(), PCTS, strict=True):
        scale = (pct / 100) ** (1 / 3)
        x, xyz, elements = _read(deck)
        np.testing.assert_allclose(x, ref * scale, rtol=0, atol=5.1e-13)
        np.testing.assert_allclose(xyz, positions * scale, rtol=0, atol=5.1e-13)
        np.testing.assert_allclose(xyz @ np.linalg.inv(x), frac, rtol=0, atol=1e-12)
        assert elements == [a["element"] for a in structure["atoms"]]
        assert np.linalg.det(x) / np.linalg.det(ref) == pytest.approx(pct / 100, abs=1e-12)
        level = points[key]
        assert level["volume_a3"] == pytest.approx(np.linalg.det(ref) * pct / 100, abs=2e-12)
        assert level["scale"] == scale and level["volume_percent"] == pct
        assert level["k_mesh"] == nominal and level["nominal_points"] == math.prod(nominal)
        spacings = 2 * math.pi * np.linalg.norm(np.linalg.inv(ref).T, axis=1) / nominal / scale
        assert level["spacing_inv_a"] == pytest.approx(spacings, abs=5.01e-13)
        expected = name if key == "d" else name + b"_v_" + key.encode()
        assert deck.splitlines()[1] == expected
        assert deck.replace(expected, name).split(b"    &CELL")[0] == original.split(b"    &CELL")[0]
        assert deck.partition(b"    &END COORD")[2] == original.partition(b"    &END COORD")[2]
        assert (b"TYPE DFTD3" in deck) is d3


def _custom(title, cell, atoms):
    p, _ = silicon()
    source = p["systems"][0]
    source["text"] = "\n".join((title, "1", *cell, "Si", "2", "Cartesian", *atoms)) + "\n"
    p["structures"] = [visual.prepare_structure(source)]
    p["plans"] = chemistry.propose_plans(p)
    plan = next(q for q in p["plans"] if q["id"] == p["selected_plan_id"])
    assert plan["ready"]
    return p, plan


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("size", "106%"),
        ("mesh", "512"),
        ("too-close", "94%"),
        ("gap", "102%"),
        ("diagonal", "6 Å"),
        ("title", "真空"),
    ],
)
def test_any_invalid_point_rejects_the_whole_batch_before_start(local, case, reason):
    folder, calls = local
    if case in ("size", "mesh"):
        p, plan = silicon(length=9.84 if case == "size" else 2.4)
    elif case == "diagonal":
        p, plan = _custom("test", ("9 0 0", "0 9 0", "0 0 5.43"), ("0 0 0", "4.5 4.5 0"))
    else:
        p, plan = _custom(
            "silicon vacuum" if case == "title" else "test",
            ("5.43 0 0", "0 5.43 0", "0 0 5.97"),
            ("0 0 0", "0 0 0.352" if case == "too-close" else "2 2 0"),
        )
    with pytest.raises(ValueError, match=reason):
        solid.volume_inputs(p, plan)
    with pytest.raises(ValueError, match=reason):
        _run(p, plan, folder)
    assert not calls and not list(folder.iterdir())


@pytest.mark.parametrize(
    "bad", ["role", "charged", "spin", "two", "legacy", "wrong-plan", "pbc", "frag"]
)
def test_input_requires_one_eligible_three_dimensional_closed_shell_plan(bad):
    p, plan = silicon()
    source = p["systems"][0]
    if bad == "role":
        source["role"] = "surface"
    if bad == "charged":
        source["charge"] = 1
    if bad == "spin":
        source["multiplicity"] = 3
    if bad == "two":
        p["systems"].append(dict(source, id="s2"))
    if bad == "legacy":
        p["version"] = "0.1.0"
        for old in p["plans"]:
            old.pop("recipe_version", None)
        p["direction"] = "晶体硅 铁磁"
    if bad == "wrong-plan":
        plan = {**plan, "basis": "other"}
    if bad == "pbc":
        p["structures"][0]["pbc"][-1] = False
    if bad == "frag":
        source["fragments"] = [[1, 2]]
    with pytest.raises(ValueError):
        solid.volume_inputs(p, plan)


@pytest.mark.parametrize(
    ("model", "d3"), [("silicon", False), ("silicon", True), ("Si C", False), ("B N", True)]
)
def test_success_files_and_offline_reproduction(model, d3, local, monkeypatch):
    p, plan = silicon(d3=d3) if model == "silicon" else compound(model, d3=d3)
    folder, calls = local
    before = time.monotonic()
    summary = _run(p, plan, folder)
    assert summary["status"] == "success"
    assert [deck for _, deck, _ in calls] == list(solid.volume_inputs(p, plan).values())
    assert all(
        not work.exists() and before < deadline <= time.monotonic() + 300 for work, _, deadline in calls
    )
    assert len({root for root, _, _ in calls}) == 7
    assert summary["minimum_ids"] == ["d"] and "comparisons" not in summary
    assert summary["fit"]["valid"] and summary["central_fit"]["valid"]
    data = contents(folder)
    assert len(data) == 24
    report = json.loads(data["volume.json"])
    assert report["format"] == "molweave-cp2k-volume-v1"
    assert report["timeout_s"] == 2100 and report["point_timeout_s"] == 300
    assert report["fingerprint"] == solid.grid_capability(d3=d3)["fingerprint"]
    assert ("dftd3.dat" in report["engine_sha256"]) is d3
    assert report["reference_id"] == "d"
    assert report["fit_windows"] == {"fit": list("abcdefg"), "central_fit": list("bcdef")}
    table = list(csv.DictReader(io.StringIO(data["points.csv"].decode())))
    assert len(table) == 7
    for record, raw, csvrow in zip(summary["points"], report["points"], table, strict=True):
        assert all(raw[key] == value for key, value in record.items())
        assert record["status"] == "success" and raw["version"] == "2025.1"
        assert csvrow["energy_eh"] == raw["energy_eh_printed"]
        assert len(raw["force_vectors_eh_per_bohr"]) == 8
        assert raw["max_force_atom"] == 1
        assert raw["max_force_ev_a"] == pytest.approx(
            5e-9 * 27.211386245981 / 0.529177210544, rel=1e-12
        )
        delta = Decimal(csvrow["energy_eh"]) + 8
        mev = delta * Decimal("27211.386245981") / 8
        assert raw["relative_mev_per_atom"] == float(mev) == float(csvrow["relative_mev_per_atom"])
        assert csvrow["sampled_minimum"] == ("1" if record["id"] == "d" else "0")
        assert len(data[record["id"] + "/forces.csv"].splitlines()) == 9
    chart = data["volume.svg"]
    root = ElementTree.fromstring(chart)
    assert len(root.findall(".//{*}circle")) == 6 and len(root.findall(".//{*}path")) == 1
    assert not any(k in chart for k in (b"href=", b"<script", b"<image", b"SYNTHETIC"))
    assert "Birch" in chart.decode() and "meV/原子" in chart.decode()
    monkeypatch.setattr(_process, "configuration", never)
    monkeypatch.setattr(_process, "execute", never)
    monkeypatch.setattr(subprocess, "Popen", never)
    assert solid.verify_volume(p, plan, folder) == summary
    assert solid.replay_volume(p, plan, data) == (summary, data)
    for other in (solid.replay_grid, solid.replay_kpoints):
        with pytest.raises(ValueError):
            other(p, plan, data)
    p2, q2 = silicon(d3=not d3)
    with pytest.raises(ValueError):
        solid.replay_volume(p2, q2, data)


def test_real_serial_python_children_are_isolated_and_cleaned(
    configured, tmp_path, monkeypatch, project
):
    p, plan, folder, inputs = project(d3=True)
    original = subprocess.Popen
    children, workdirs = [], []

    def spawn(command, **kw):
        if command[0].lower().endswith("taskkill.exe"):
            return original(command, **kw)
        assert command == [str(Path(sys.executable).resolve()), "-i", "input.inp"]
        assert not kw["shell"] and all(c.poll() is not None for c in children)
        workdirs.append(kw["cwd"])
        child = original([sys.executable, "-I", "-B", str(FIXTURE), *command[1:]], **kw)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", spawn)
    summary = _run(p, plan, folder)
    assert summary["status"] == "success"
    assert (folder / "d/input.inp").read_bytes() == inputs[0].read_bytes()
    assert len(children) == len(set(workdirs)) == 7
    assert all(c.poll() == 0 for c in children) and all(not d.exists() for d in workdirs)
    assert solid.replay_volume(p, plan, contents(folder))[0] == summary


@pytest.mark.parametrize(
    "case",
    [
        "failure",
        "changed",
        "quota",
        "timeout",
        "cancel",
        "diag",
        "unconverged",
        "truncated",
        "overlap",
        "volume",
        "axis",
        "coordinate",
        "wrong-grid",
        "force",
        "nonfinite",
        "cutoff",
        "no-d3",
        "version",
        "k-weight",
        "duplicate-volume",
        "wrong-unit",
        "electron-count",
        "wrong-job",
    ],
)
def test_failure_stops_remaining_points_without_comparing_successes(case, local, monkeypatch):
    folder, calls = local
    p, plan = silicon(d3=True)
    original = _process.execute
    stop = False

    def execute(exe, data, work, deadline, *, cancelled):
        nonlocal stop
        log, diag, failure = original(exe, data, work, deadline, cancelled=cancelled)
        if len(calls) == 3:
            if case == "failure":
                failure = "异常退出"
            elif case == "quota":
                failure = "超限"
            elif case == "timeout":
                failure = "计算超时"
            elif case == "cancel":
                stop = True
            elif case == "changed":
                (work / "input.inp").write_bytes(calls[0][1])
            elif case == "diag":
                diag = b"SCF run NOT converged"
            elif case == "truncated":
                log = log[: log.index(b"PROGRAM ENDED AT")]
            else:
                mutations = {
                    "volume": (b"156.900947", b"160.103007"),
                    "duplicate-volume": (
                        b"CELL| Vector a",
                        b"CELL| Volume [angstrom^3]: 156.900947\nCELL| Vector a",
                    ),
                    "wrong-unit": (b"[angstrom^3]", b"[bohr^3]"),
                    "axis": (b"Vector a [angstrom]:", b"Vector c [angstrom]:"),
                    "coordinate": (b"Si 14 0.000000", b"Si 14 1.000000"),
                    "wrong-grid": (b"grid 4 4 4", b"grid 4 5 4"),
                    "overlap": (b"00:00:02.000", b"00:00:01.000"),
                    "unconverged": (b"SCF run converged", b"SCF run NOT converged"),
                    "force": (b"FORCES| 3 ", b"FORCES| 2 "),
                    "nonfinite": (
                        b"ENERGY| Total FORCE_EVAL ( QS ) energy [hartree] ",
                        b"ENERGY| Total FORCE_EVAL ( QS ) energy [hartree] NaN ",
                    ),
                    "cutoff": (b"cutoff [a.u.]: 250.0", b"cutoff [a.u.]: 300.0"),
                    "no-d3": (b"vdW POTENTIAL| DFT-D3", b"other"),
                    "version": (b"2025.1", b"2025.2"),
                    "k-weight": (b"BRILLOUIN| 1 0.03125", b"BRILLOUIN| 1 0.12345"),
                    "electron-count": (b"Number of electrons: 32", b"Number of electrons: 34"),
                    "wrong-job": (b"mw_s1_d3_v_c", b"mw_s1_d3_v_b"),
                }
                old, new = mutations[case]
                assert old in log
                log = log.replace(old, new, 1)
        return log, diag, failure

    monkeypatch.setattr(_process, "execute", execute)
    summary = _run(p, plan, folder, cancelled=lambda: stop)
    status = "cancelled" if case == "cancel" else "failed"
    assert summary["status"] == status and len(calls) == 3
    assert [r["status"] for r in summary["points"]] == ["success"] * 2 + [status] + ["skipped"] * 4
    assert not summary["minimum_ids"] and summary["fit"] is summary["central_fit"] is None
    for i, r in enumerate(summary["points"]):
        assert r["relative_mev_per_atom"] is None
        assert (r["energy_eh"] is not None) == (r["max_force_ev_a"] is not None) == (i < 2)
        assert (r["max_force_atom"] == 1) == (i < 2)
    data = contents(folder)
    assert "volume.svg" not in data and "c/forces.csv" not in data and "d/output.out" not in data
    assert all(
        not row["relative_mev_per_atom"] and not row["sampled_minimum"]
        for row in csv.DictReader(io.StringIO(data["points.csv"].decode()))
    )
    assert solid.verify_volume(p, plan, folder) == summary
    with pytest.raises(ValueError):
        solid.replay_volume(p, plan, data)


def test_gate_confirmation_prestart_cancel_and_expired_fingerprint(local, configured):
    folder, calls = local
    p, plan = silicon()
    for options in [
        {"fingerprint": None},
        {"fingerprint": "invalid"},
        {"fingerprint": "a" * 64},
        {"timeout": 2101},
        {"timeout": True},
        {"timeout": 0},
        {"cancelled": False},
    ]:
        with pytest.raises(ValueError):
            _run(p, plan, folder, **options)
    fp = solid.grid_capability(d3=False)["fingerprint"]
    (configured / "BASIS_MOLOPT").write_bytes(b"changed")
    with pytest.raises(ValueError, match="改变"):
        _run(p, plan, folder, fingerprint=fp)
    with _grid._GATE, pytest.raises(RuntimeError):
        _run(p, plan, folder)
    assert not list(folder.iterdir())
    result = _run(p, plan, folder, cancelled=lambda: True)
    assert not calls and result["status"] == "cancelled" and not result["minimum_ids"]
    with pytest.raises(ValueError):
        _run(p, plan, folder)


def test_reject_missing_modified_extra_and_rehashed_scientific_data(local, monkeypatch):
    folder, _ = local
    p, plan = silicon()
    original = _run(p, plan, folder)
    files = contents(folder)
    monkeypatch.setattr(_process, "execute", never)
    for name, value in files.items():
        incomplete = files.copy()
        del incomplete[name]
        with pytest.raises(ValueError):
            solid.replay_volume(p, plan, incomplete)
        changed = {**files, name: value + b"\n"}
        with pytest.raises(ValueError):
            solid.replay_volume(p, plan, changed)
    for key, value in (
        ("../d/input.inp", b"extra"),
        ("volume.svg", b"<svg><script/></svg>"),
        ("d/stderr.txt", b"\x00"),
        ("points.csv", b"x" * (256 * 1024 + 1)),
        ("comparisons.csv", b"n/a"),
        ("d/output.out", bytearray(files["d/output.out"])),
    ):
        with pytest.raises(ValueError):
            solid.replay_volume(p, plan, {**files, key: value})
    for case in ("energy", "force", "fit", "switch-and-rename", "axis"):
        replaced = files.copy()
        obj = json.loads(files["volume.json"])
        if case == "fit":
            obj["fit"]["bulk_modulus_gpa"] += 0.001
        elif case == "energy":
            obj["points"][3]["energy_eh"] = -10
        elif case == "force":
            obj["points"][3]["force_vectors_eh_per_bohr"][0][1] = 0.0
        elif case == "axis":
            log = files["a/output.out"]
            before = next(x for x in log.splitlines() if x.startswith(b"CELL| Vector a "))
            after = next(
                x for x in files["b/output.out"].splitlines() if x.startswith(b"CELL| Vector a ")
            )
            replaced["a/output.out"] = log.replace(before, after)
        else:
            for src, dst in [("a", "b"), ("b", "a")]:
                replaced[f"{dst}/output.out"] = files[f"{src}/output.out"].replace(
                    b"_v_" + src.encode(), b"_v_" + dst.encode()
                )
        for row in obj["points"]:
            row["output_sha256"] = sha256(replaced[row["id"] + "/output.out"]).hexdigest()
        del obj["record_sha256"]
        obj["record_sha256"] = sha256(
            json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        replaced["volume.json"] = (
            json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode()
        with pytest.raises(ValueError):
            solid.replay_volume(p, plan, replaced)
    for key in (
        "d/output.out",
        "b/input.inp",
        "volume.svg",
        "points.csv",
        "volume.json",
        "c/forces.csv",
    ):
        (folder / key).write_bytes(files[key] + b"\n")
        with pytest.raises(ValueError):
            solid.verify_volume(p, plan, folder)
        (folder / key).write_bytes(files[key])
    assert solid.verify_volume(p, plan, folder) == original
    for other in (silicon(length=5.431), compound()):
        with pytest.raises(ValueError):
            solid.replay_volume(*other, files)


@pytest.mark.parametrize(
    ("numbers", "ids"),
    [
        ([1, 2, 3, 4, 5, 6, 7], ["a"]),
        ([4, 2, 1, 0, 0, 2, 4], ["d", "e"]),
        ([2] * 7, list("abcdefg")),
        ([5, 3, 4, 1, 2, 3, 7], ["d"]),
    ],
)
def test_keep_samples_and_chart_but_no_invented_fit(local, monkeypatch, numbers, ids):
    folder, _ = local
    p, plan = silicon()
    energies = iter(numbers)

    def execute(exe, data, work, deadline, *, cancelled):
        token = f"-7.99999999999999999{9 - next(energies)}"
        return output((work / "input.inp").read_bytes(), energy=token), b"", ""

    monkeypatch.setattr(_process, "execute", execute)
    result = _run(p, plan, folder)
    assert result["status"] == "success" and result["minimum_ids"] == ids
    data = contents(folder)
    assert "volume.svg" in data and "GPa" not in data["volume.svg"].decode()
    for key in ("fit", "central_fit"):
        fit = result[key]
        assert fit["reason"] and not fit["valid"]
        assert fit["volume0_a3"] is fit["bulk_modulus_gpa"] is None
    assert all(row["energy_eh"] == -8 for row in result["points"])
    for number, row in zip(numbers, result["points"], strict=True):
        expected = (number - min(numbers)) * 1e-18 * 27211.386245981 / 8
        assert row["relative_mev_per_atom"] == pytest.approx(expected, abs=1e-27)
    assert solid.replay_volume(p, plan, data)[0] == result


def test_failure_during_final_readback_leaves_no_apparent_result(local, monkeypatch):
    folder, _ = local
    p, plan = silicon()

    def reject(*args, **kwargs):
        raise ValueError("readback failure")

    monkeypatch.setattr(_grid, "_verify", reject)
    with pytest.raises(ValueError, match="readback failure"):
        _run(p, plan, folder)
    assert not list(folder.iterdir())
