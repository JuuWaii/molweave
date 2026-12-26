"""Three controlled k meshes; all output is synthetic, including the child process test."""

import csv
import io
import itertools
import json
import math
import runpy
import subprocess
import sys
import time
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import chemistry, solid, visual
from molweave.examples import EXAMPLES
from molweave.solid import _process, _run
from molweave.solid._kpoints import check_sampling

FIXTURE = Path(__file__).with_name("kpoint_fixture.py").resolve()
output = runpy.run_path(str(FIXTURE))["output"]
EV = 27.211386245981
BOHR = 0.529177210544


def silicon(*, length=5.43, d3=False, cell=None):
    source = dict(next(e for e in EXAMPLES if e["name"] == "晶体硅")["systems"][0], id="s1")
    lines = source["text"].splitlines()
    if cell:
        lines[2:5] = cell
    else:
        lines[2:5] = [f"{length} 0 0", f"0 {length} 0", f"0 0 {length}"]
    source["text"] = "\n".join(lines) + "\n"
    project = {
        "systems": [source],
        "structures": [visual.prepare_structure(source)],
        "direction": "体相周期单点",
        "selected_plan_id": "cp2k-pbe-d3" if d3 else "cp2k-pbe",
    }
    project["plans"] = chemistry.propose_plans(project)
    plan = next(q for q in project["plans"] if q["id"] == project["selected_plan_id"])
    assert plan["ready"]
    return project, plan


def never(*args, **kwargs):
    pytest.fail("unexpected file access, engine probe or execution")


def contents(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def run(project, plan, folder, **kwargs):
    kwargs.setdefault("cancelled", lambda: False)
    if "fingerprint" not in kwargs:
        kwargs["fingerprint"] = solid.grid_capability(d3=plan["id"].endswith("-d3"))["fingerprint"]
    return solid.run_kpoints(project, plan, folder, **kwargs)


@pytest.fixture
def local(configured, monkeypatch):
    calls = []

    def execute(exe, data, work, deadline, *, cancelled):
        deck = (work / "input.inp").read_bytes()
        calls.append((work, deck, deadline))
        return output(deck), b"", ""

    monkeypatch.setattr(_process, "execute", execute)
    return calls


@pytest.mark.parametrize("d3", [False, True])
def test_offline_inputs_only_change_project_and_sampling(tmp_path, monkeypatch, d3):
    p, plan = silicon(d3=d3)
    info = chemistry.write_periodic_inputs(p, plan, tmp_path)
    original = next((tmp_path / f["path"]).read_bytes() for f in info["files"] if f["kind"] == "inp")
    monkeypatch.setattr(_process, "configuration", never)
    monkeypatch.setattr(subprocess, "Popen", never)
    decks = solid.kpoint_inputs(p, plan)
    assert list(decks) == list("abc")
    name = b"PROJECT mw_s1_d3" if d3 else b"PROJECT mw_s1_pbe"
    for i, (label, deck) in enumerate(decks.items(), 3):
        expected = original.replace(name, name + b"_k_" + label.encode())
        expected = expected.replace(b"PACK 4 4 4", f"PACK {i} {i} {i}".encode())
        assert deck == expected and b"CUTOFF 500\n      REL_CUTOFF 60" in deck
        assert deck != solid.grid_inputs(p, plan)[label]
        assert (b"TYPE DFTD3" in deck) is d3
    assert len(set(decks.values())) == 3


@pytest.mark.parametrize(
    "length,reason",
    [
        (10, "a、b.*2×2×2"),
        (9, "b、c.*3×3×3"),
        (3.25, "9×9×9.*729.*512"),
        (2.4, "9×9×9.*729.*512"),
        (10.1, "1000"),
    ],
)
def test_no_rounded_duplicates_or_silent_reduction(length, reason, local, tmp_path):
    p, plan = silicon(length=length)
    folder = tmp_path / "no-run"
    folder.mkdir()
    with pytest.raises(ValueError, match=reason):
        solid.kpoint_inputs(p, plan)
    with pytest.raises(ValueError, match=reason):
        run(p, plan, folder)
    assert not list(folder.iterdir()) and not local
    if length in (10, 9, 3.25):
        assert len(solid.grid_inputs(p, plan)) == 4


@pytest.mark.parametrize("length", [3.3, 5.43])
def test_mesh_and_signed_deltas_and_local_external_replay(length, local, tmp_path, monkeypatch):
    p, plan = silicon(length=length)
    before = deepcopy(p)
    folder = tmp_path / "three"
    folder.mkdir()
    start = time.monotonic()
    summary = run(p, plan, folder)
    assert p == before and summary["status"] == "success"
    assert len({d for d, _, _ in local}) == 3
    assert all(not d.exists() and start < end <= time.monotonic() + 300 for d, _, end in local)
    assert [b for _, b, _ in local] == list(solid.kpoint_inputs(p, plan).values())
    data = contents(folder)
    assert len(data) == 13 and "grid.json" not in data
    report = json.loads(data["kpoints.json"])
    assert report["format"] == "molweave-cp2k-kpoints-v1"
    assert report["timeout_s"] == 900 and report["point_timeout_s"] == 300
    assert report["k_mesh"] == summary["points"][1]["k_mesh"]
    assert report["fingerprint"] == solid.grid_capability(d3=False)["fingerprint"]
    assert [r["id"] for r in summary["points"]] == list("abc")
    counts = [5, 6, 8] if length == 3.3 else [3, 4, 5]
    for pt, goal, n in zip(summary["points"], (0.40, 0.32, 0.24), counts, strict=True):
        assert pt["status"] == "success" and pt["scf_steps"] == 2
        assert pt["k_mesh"] == [n] * 3 and pt["nominal_points"] == n**3
        assert pt["target_spacing_inv_a"] == goal
        assert pt["spacing_inv_a"] == [round(math.tau / length / n, 12)] * 3
        assert (pt["cutoff_ry"], pt["rel_cutoff_ry"]) == (500, 60)
        assert pt["energy_eh"] == float(pt["energy_eh_printed"])
        assert len(data[pt["id"] + "/forces.csv"].splitlines()) == 9
    edges = summary["comparisons"]
    assert [(e["from"], e["to"]) for e in edges] == [("a", "b"), ("b", "c"), ("a", "c")]
    for e, de, norm in zip(edges, [-2, 3, 1], [10, math.sqrt(98), math.sqrt(2)], strict=True):
        assert e["parameter"] == "KPOINTS" and e["atom"] == 1 and e["element"] == "Si"
        assert e["delta_mev_per_atom"] == pytest.approx(de * 1e-6 * EV * 1000 / 8, abs=1e-16)
        assert e["max_force_delta_ev_a"] == pytest.approx(norm * 1e-9 * EV / BOHR, abs=1e-21)
    table = list(csv.DictReader(io.StringIO(data["points.csv"].decode())))
    assert [int(row["nominal_points"]) for row in table] == [n**3 for n in counts]
    assert table[2]["energy_eh"] == "-8.000000"
    rows = list(csv.DictReader(io.StringIO(data["force-deltas.csv"].decode())))
    assert len(rows) == 24 and float(rows[0]["dfx_ev_a"]) == pytest.approx(-6e-9 * EV / BOHR, abs=1e-20)
    assert float(rows[1]["dfy_ev_a"]) == pytest.approx(8e-9 * EV / BOHR, abs=1e-20)
    assert len(data["comparisons.csv"].splitlines()) == 4
    for key in ("MOLWEAVE_CP2K_DATA", "MOLWEAVE_CP2K_EXE"):
        monkeypatch.delenv(key)
    monkeypatch.setattr(_process, "configuration", never)
    monkeypatch.setattr(_process, "execute", never)
    assert solid.verify_kpoints(p, plan, folder) == summary
    with monkeypatch.context() as m:
        m.setattr(io, "open", never)
        assert solid.replay_kpoints(p, plan, data) == (summary, data)
    assert contents(folder) == data


def test_oblique_reciprocal_rows_and_directional_rounding(tmp_path, local):
    # b1 = 2pi*(1/5,-1/10,0), b2 = 2pi*(0,1/6,0), b3 = 2pi*(0,0,1/8).
    p, plan = silicon(cell=["5 0 0", "3 6 0", "0 0 8"], d3=True)
    folder = tmp_path / "tilted"
    folder.mkdir()
    summary = run(p, plan, folder)
    assert summary["status"] == "success"
    norms = [math.tau * math.hypot(0.2, 0.1), math.tau / 6, math.tau / 8]
    for pt, counts in zip(summary["points"], ([4, 3, 2], [5, 4, 3], [6, 5, 4]), strict=True):
        assert pt["k_mesh"] == counts
        assert pt["spacing_inv_a"] == [round(x / n, 12) for x, n in zip(norms, counts, strict=True)]
        assert all(s <= pt["target_spacing_inv_a"] for s in pt["spacing_inv_a"])
    assert solid.replay_kpoints(p, plan, contents(folder))[0] == summary


def test_no_unapproved_scope_inputs_gate_or_changed_installation(local, tmp_path, configured):
    p, plan = silicon(d3=True)
    folder = tmp_path / "empty"
    folder.mkdir()
    allowed = solid.grid_capability(d3=True)["fingerprint"]
    with _run._GATE, pytest.raises(RuntimeError):
        run(p, plan, folder)
    for value in (None, "invalid", "1" * 64):
        with pytest.raises(ValueError):
            run(p, plan, folder, fingerprint=value)
    for timeout in (True, 0, 901, 900.0):
        with pytest.raises(ValueError):
            run(p, plan, folder, timeout=timeout)
    for change in ({"direction": "表面薄膜"}, {"systems": p["systems"] * 2}):
        with pytest.raises(ValueError):
            run({**p, **change}, plan, folder)
    with pytest.raises(TypeError):
        run(p, plan, folder, inputs=[])
    with pytest.raises(ValueError):
        run(p, {**plan, "method": "PBE"}, folder)
    (configured / "dftd3.dat").write_bytes(b"changed")
    with pytest.raises(ValueError, match="预览"):
        run(p, plan, folder, fingerprint=allowed)
    assert not local and not list(folder.iterdir())


@pytest.mark.parametrize(
    "before,after",
    [
        (b"mw_s1_pbe_k_b", b"mw_s1_pbe_b"),
        (b"K-Point grid 4 4 4", b"K-Point grid 4 4 3"),
        (b"K-point scheme Monkhorst-Pack", b"K-point scheme GAMMA"),
        (b"1 0.03125 -0.37500", b"1 0.03125 -0.33333"),
        (b"1 0.03125 -0.37500", b"1 0.01562 -0.37500"),
        (b"2 0.03125", b"1 0.03125"),
        (b"List of Kpoints [B Vector Units] 32", b"List of Kpoints [B Vector Units] 33"),
        (b"2 0.03125 -0.37500 -0.37500 -0.12500", b"2 0.03125 0.37500 0.37500 0.37500"),
        (b"Number Weight X Y Z", b"Number Weight X Y Z\nBRILLOUIN| Number Weight X Y Z"),
        (b"SYNTHETIC TEST ONLY", b"BRILLOUIN| K-Point point group symmetrization ON"),
        (b"SYNTHETIC TEST ONLY", b"Number of electrons: 31"),
        (b"SYNTHETIC TEST ONLY", b"Number of occupied orbitals: 17"),
        (b"SYNTHETIC TEST ONLY", b"CP2K| cp2kflags: different-build"),
        (b"cutoff [a.u.]: 250.0", b"cutoff [a.u.]: 325.0"),
        (b"cutoff [a.u.]: 30.0", b"cutoff [a.u.]: 40.0"),
        (b"eps_scf: 1.00E-07", b"eps_scf: 1.00E-05"),
        (b"DFT| Charge 0", b"DFT| Charge 1"),
        (b"FUNCTIONAL| PBE:", b"FUNCTIONAL| PBE:\nvdW POTENTIAL| DFT-D3"),
        (b"SCF run converged", b"SCF run NOT converged"),
        (b"1 1 Si 14", b"1 1 Ge 32"),
        (b"CP2K version 2025.1", b"CP2K version 2025.2"),
        (b"00:00:00.500", b"00:00:00.300"),
        (b"PROGRAM ENDED AT", b"TRUNCATED"),
        (b"FORCES| 1 -3.", b"FORCES| 1 -4."),
        (b"FORCES| 2 ", b"FORCES| 1 "),
        (b"FORCES| Sum 0.", b"FORCES| Sum 1."),
        (b"energy [hartree] -8.000003", b"energy [hartree] NaN"),
        (b"energy [hartree] -8.000003", b"energy [hartree] -8.000008"),
    ],
)
def test_inconsistent_middle_log_stops_before_fine_mesh(local, monkeypatch, tmp_path, before, after):
    original = _process.execute

    def changed(*args, **kwargs):
        log, diag, reason = original(*args, **kwargs)
        if len(local) == 2:
            assert before in log
            log = log.replace(before, after, 1)
        return log, diag, reason

    monkeypatch.setattr(_process, "execute", changed)
    p, plan = silicon()
    folder = tmp_path / "fail"
    folder.mkdir()
    summary = run(p, plan, folder)
    assert summary["status"] == "failed" and not summary["comparisons"]
    assert [pt["status"] for pt in summary["points"]] == ["success", "failed", "skipped"]
    assert all(pt["energy_eh"] is None for pt in summary["points"][1:])
    assert len(local) == 2 and all(not work.exists() for work, _, _ in local)
    data = contents(folder)
    assert "b/output.out" in data and "c/input.inp" in data
    assert not {"b/forces.csv", "c/output.out", "comparisons.csv", "force-deltas.csv"}.intersection(
        data
    )
    assert solid.verify_kpoints(p, plan, folder) == summary
    with pytest.raises(ValueError):
        solid.replay_kpoints(p, plan, data)


@pytest.mark.parametrize(
    "case", ["diagnostic", "cancel", "timeout", "changed_data", "changed_input", "quota"]
)
def test_process_errors_are_retained_without_comparisons(
    local, monkeypatch, configured, tmp_path, case
):
    original = _process.execute
    stop = False

    def alter(*args, **kwargs):
        nonlocal stop
        log, diag, reason = original(*args, **kwargs)
        if case == "cancel":
            stop = True
        if case == "timeout":
            reason = "超时"
        if case == "quota":
            reason = "输出超过预算"
        if case == "diagnostic":
            diag = b"ERROR STOP private"
        if case == "changed_data":
            (configured / "dftd3.dat").write_bytes(b"other")
        if case == "changed_input":
            (local[-1][0] / "input.inp").write_bytes(b"other")
        return log, diag, reason

    monkeypatch.setattr(_process, "execute", alter)
    p, plan = silicon(d3=True)
    folder = tmp_path / "fail"
    folder.mkdir()
    result = run(p, plan, folder, cancelled=lambda: stop)
    assert len(local) == 1 and not local[0][0].exists()
    assert result["status"] == ("cancelled" if case == "cancel" else "failed")
    assert not result["comparisons"] and "private" not in str(result)
    assert all(pt["energy_eh"] is None for pt in result["points"])
    assert solid.verify_kpoints(p, plan, folder) == result
    with pytest.raises(ValueError):
        solid.replay_kpoints(p, plan, contents(folder))


@pytest.mark.parametrize(
    "kind",
    [
        "wrong_plan",
        "wrong_structure",
        "extra",
        "missing",
        "aliased",
        "unsafe",
        "table",
        "huge",
        "json",
        "cross_grid",
        "wrong_timeout",
    ],
)
def test_mismatched_external_receipts_never_replay(local, tmp_path, kind):
    p, plan = silicon()
    folder = tmp_path / "triple"
    folder.mkdir()
    result = run(p, plan, folder, timeout=899 if kind == "wrong_timeout" else 900)
    files = contents(folder)
    assert result["status"] == "success" and solid.verify_kpoints(p, plan, folder) == result
    if kind == "wrong_plan":
        p, plan = silicon(d3=True)
    if kind == "wrong_structure":
        p, plan = silicon(length=5.44)
    if kind == "extra":
        files["d/input.inp"] = b"private"
    if kind == "missing":
        del files["b/forces.csv"]
    if kind == "aliased":
        files["b/output.out"] = files["a/output.out"]
    if kind == "unsafe":
        files["../private"] = b"private"
    if kind == "table":
        files["force-deltas.csv"] += b"private"
    if kind == "huge":
        files["b/stderr.txt"] = b"a" * (1024**2 + 1)
    if kind == "json":
        files["kpoints.json"] = b"[" * 4096
    if kind == "cross_grid":
        with pytest.raises(ValueError):
            solid.replay_grid(p, plan, files)
        with pytest.raises(ValueError):
            solid.verify_grid(p, plan, folder)
        grid = tmp_path / "four"
        grid.mkdir()
        other = solid.run_grid(p, plan, grid, cancelled=lambda: False)
        assert solid.replay_grid(p, plan, contents(grid))[0] == other
        with pytest.raises(ValueError):
            solid.verify_kpoints(p, plan, grid)
        files = contents(grid)
    with pytest.raises(ValueError, match="三档") as failure:
        solid.replay_kpoints(p, plan, files)
    assert "private" not in str(failure.value)


@pytest.mark.parametrize(
    "kind",
    [
        "mesh",
        "spacing",
        "nominal",
        "order",
        "log",
        "published",
        "version",
        "forces",
        "edges",
        "inverse-pair",
        "count",
        "missing-table",
    ],
)
def test_rehashing_does_not_bypass_fresh_k_mesh_or_scientific_recomputation(local, tmp_path, kind):
    p, plan = silicon()
    folder = tmp_path / "triple"
    folder.mkdir()
    run(p, plan, folder)
    data = contents(folder)
    doc = json.loads(data["kpoints.json"])
    second = doc["points"][1]
    if kind == "mesh":
        second["k_mesh"] = [5, 5, 5]
    if kind == "spacing":
        second["spacing_inv_a"][0] += 1e-8
    if kind == "nominal":
        second["nominal_points"] = 32
    if kind == "order":
        doc["points"].reverse()
    if kind == "log":
        data["b/output.out"] = data["b/output.out"].replace(b"grid 4 4 4", b"grid 4 4 5")
        second["output_sha256"] = sha256(data["b/output.out"]).hexdigest()
    if kind in {"inverse-pair", "count", "missing-table"}:
        original = data["b/output.out"]
        if kind == "inverse-pair":
            altered = original.replace(
                b"2 0.03125 -0.37500 -0.37500 -0.12500", b"2 0.03125 0.37500 0.37500 0.37500"
            )
        elif kind == "count":
            altered = original.replace(
                b"List of Kpoints [B Vector Units] 32", b"List of Kpoints [B Vector Units] 36"
            )
        else:
            lines = original.splitlines(keepends=True)
            start = lines.index(b"BRILLOUIN| Number Weight X Y Z\n")
            del lines[start : start + 33]
            altered = b"".join(lines)
        assert altered != original
        data["b/output.out"] = altered
        second["output_sha256"] = sha256(altered).hexdigest()
    if kind == "published":
        second["energy_eh_printed"] = "-8.0000031"
    if kind == "version":
        doc["format"] = "molweave-cp2k-grid-v1"
    if kind == "forces":
        second["force_vectors_eh_per_bohr"][0][1] = 0
    if kind == "edges":
        doc["comparisons"][1]["max_force_delta_ev_a"] = 0
    doc.pop("record_sha256")
    doc["record_sha256"] = sha256(
        json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    data["kpoints.json"] = (
        json.dumps(doc, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    ).encode()
    with pytest.raises(ValueError):
        solid.replay_kpoints(p, plan, data)
    (folder / "b/output.out").write_bytes(data["b/output.out"])
    (folder / "kpoints.json").write_bytes(data["kpoints.json"])
    with pytest.raises(ValueError):
        solid.verify_kpoints(p, plan, folder)


def test_python_children_use_isolated_serial_processes(configured, tmp_path, monkeypatch):
    """Real process management, synthetic numerical values only."""
    p, plan = silicon(d3=True)
    original = subprocess.Popen
    children = []
    workdirs = []
    monkeypatch.setenv("TEST_ONLY_KPOINTS", "not-for-child")

    def spawn(command, **kw):
        if command[0].lower().endswith("taskkill.exe"):
            return original(command, **kw)
        assert command == [str(Path(sys.executable).resolve()), "-i", "input.inp"]
        assert not kw["shell"] and "TEST_ONLY_KPOINTS" not in kw["env"]
        assert all(c.poll() is not None for c in children)
        workdirs.append(kw["cwd"])
        child = original([sys.executable, "-I", "-B", str(FIXTURE), *command[1:]], **kw)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", spawn)
    folder = tmp_path / "child"
    folder.mkdir()
    result = run(p, plan, folder)
    assert len(children) == len(set(workdirs)) == 3
    assert all(c.poll() == 0 for c in children) and all(not root.exists() for root in workdirs)
    assert result["status"] == "success"
    assert solid.replay_kpoints(p, plan, contents(folder))[0] == result


def test_shifted_sic_printed_digits_and_nonleading_carbon_force(local, tmp_path, monkeypatch):
    p, _ = silicon(length=4.36, d3=True)
    src = p["systems"][0]
    src["text"] = (
        src["text"].replace("Si\n8\n", "Si C\n4 4\n").replace("0.25 0.25 0.25", "0.255 0.25 0.2475")
    )
    p["structures"] = [visual.prepare_structure(src)]
    p["plans"] = chemistry.propose_plans(p)
    plan = next(pl for pl in p["plans"] if pl["id"] == p["selected_plan_id"])
    original = _process.execute

    def carbon(*args, **kwargs):
        raw, _, _ = original(*args, **kwargs)
        index = len(local)
        energy = (b"-8.000001", b"-8.000003", b"-8.000000")[index - 1]
        rows = raw.replace(energy, f"-80.00000000000000{index}".encode()).splitlines()
        first = rows.index(b"FORCES| Atom x y z |f|")
        for i in range(1, 9):
            value = {1: -1, 5: 4, 6: -3}.get(i, 0) * 1e-5 if index == 2 else 0.0
            rows[first + i] = f"FORCES| {i} {value:.8E} 0 0 {abs(value):.8E}".encode()
        return b"\r\n".join(rows) + b"\r\n", b"synthetic note\r\n", ""

    monkeypatch.setattr(_process, "execute", carbon)
    folder = tmp_path / "sic"
    folder.mkdir()
    result = run(p, plan, folder)
    assert result["status"] == "success"
    assert [pt["k_mesh"] for pt in result["points"]] == [[4] * 3, [5] * 3, [7] * 3]
    assert [pt["energy_eh"] for pt in result["points"]] == [-80.0] * 3
    edge = result["comparisons"][0]
    assert edge["element"] == "C" and edge["atom"] == 5
    assert edge["delta_mev_per_atom"] == pytest.approx(-1e-15 * EV * 1000 / 8, abs=1e-25)
    assert edge["max_force_delta_ev_a"] == pytest.approx(4e-5 * EV / BOHR, abs=1e-18)
    assert result["comparisons"][2]["max_force_delta_ev_a"] == 0
    data = contents(folder)
    assert len(data) == 16 and solid.replay_kpoints(p, plan, data) == (result, data)


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "opposite",
        "gamma",
        "count",
        "extra-count",
        "missing-heading",
        "invalid-count",
        "zero",
        "no-count-opposite",
        "partial",
        "bad-count-position",
    ],
)
def test_declared_table_is_complete_and_each_orbit_has_the_required_weight(case):
    project, plan = silicon()
    deck = solid.kpoint_inputs(project, plan)["c"]
    sample = {"k_mesh": [5, 5, 5], "nominal_points": 125}
    lines = output(deck).decode().splitlines()
    check_sampling(lines, deck, sample)
    count = lines.index("BRILLOUIN| List of Kpoints [B Vector Units] 63")
    heading = count + 1
    first, last = heading + 1, heading + 63
    if case == "missing":
        del lines[heading : last + 1]
    elif case in ("opposite", "no-count-opposite"):
        lines[first + 1] = " BRILLOUIN|     2    0.01600   0.40000    0.40000    0.40000"
        if case == "no-count-opposite":
            del lines[count]
    elif case == "gamma":
        assert "0.00800" in lines[last]
        lines[first] = lines[first].replace("0.01600", "0.00800")
        lines[last] = lines[last].replace("0.00800", "0.01600")
    elif case == "count":
        lines[count] = lines[count].replace("63", "61")
    elif case == "extra-count":
        lines.insert(count, lines[count])
    elif case == "missing-heading":
        del lines[heading]
    elif case == "invalid-count":
        lines[count] += ".0"
    elif case == "zero":
        lines[count] = lines[count].replace("63", "0")
    elif case == "partial":
        lines[count] = lines[count].replace("63", "62")
        del lines[last]
    elif case == "bad-count-position":
        lines.insert(last + 1, lines.pop(count))
    with pytest.raises(ValueError):
        check_sampling(lines, deck, sample)


@pytest.mark.parametrize("mesh", [(1, 1, 1), (4, 4, 4), (5, 5, 5), (3, 4, 5), (7, 3, 1), (8, 8, 8)])
@pytest.mark.parametrize("listing", ["full", "partial", "merged"])
def test_kpoint_orbits_allow_full_lists_and_valid_representatives(mesh, listing):
    nominal = math.prod(mesh)
    sample = {"k_mesh": list(mesh), "nominal_points": nominal}
    rows = []
    for index in itertools.product(*(range(n) for n in mesh)):
        other = tuple(n - 1 - i for n, i in zip(mesh, index, strict=True))
        compress = listing == "merged" or (listing == "partial" and (sum(min(index, other)) % 2 == 0))
        if compress and index > other:
            continue
        weight = (2 if compress and index != other else 1) / nominal
        coords = " ".join(f"{(2 * i + 1 - n) / (2 * n):.5f}" for i, n in zip(index, mesh, strict=True))
        rows.append(f"BRILLOUIN| {len(rows) + 1} {weight:.5f} {coords}")
    header = [
        "BRILLOUIN| K-Point point group symmetrization OFF",
        f"BRILLOUIN| List of Kpoints {len(rows)}",
        "BRILLOUIN| Number Weight X Y Z",
    ]
    check_sampling(header + rows, b"", sample)
    check_sampling(header[2:] + rows, b"", sample)
    check_sampling(header[:1], b"", sample)
