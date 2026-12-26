"""Integration tests. Real PySCF is opt-in. Gaussian is never invoked."""

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from molweave import chemistry
from molweave.compute import _process, _run, capabilities, run_calculation

EVIDENCE = Path(__file__).parent / "evidence"


def load(root, name):
    return json.loads((root / name).read_bytes())


def folder(ident, i):
    return EVIDENCE / ident / ("water" if i == 1 else "dimer")


def sample(ident="hf-sto3g", *, both=False):
    systems, structures = [], []
    for i in [1, 2] if both else [2]:
        job = load(folder(ident, i), "s1-pyscf-job.json")
        sid = f"s{len(systems) + 1}"
        base = {
            "id": sid,
            "name": "水",
            "charge": 0,
            "multiplicity": 1,
            "fragments": job["fragments"],
            "role": "primary" if i == 1 else "complex",
        }
        atoms = [{"element": el, "x": x, "y": y, "z": z} for el, (x, y, z) in job["atoms"]]
        xyz = f"{len(atoms)}\nwater\n" + "\n".join(
            f"{el} {x} {y} {z}" for el, (x, y, z) in job["atoms"]
        )
        systems.append(dict(base, text=xyz, format="xyz"))
        structures.append(dict(base, atoms=atoms, xyz=xyz))
    project = {
        "name": "水二聚体",
        "direction": "氢键结合能与几何、频率",
        "selected_plan_id": ident,
        "solvent": "",
        "systems": systems,
        "structures": structures,
    }
    plan = None if both else next(m for m in chemistry.propose_plans(project) if m["id"] == ident)
    return project, plan


def gaussian_plan(tmp_path):
    p, _ = sample()
    plan = next(j for j in chemistry.propose_plans(p) if j["id"] == "hf-sto3g")
    info = chemistry.write_gaussian_inputs(p, plan, tmp_path)
    paths = [tmp_path / f["path"] for f in info["files"] if f["kind"] == "gjf"]
    return p, plan, paths


def test_capability_no_probe(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected subprocess"))
    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", "python3 -c unsafe")
    monkeypatch.delenv("MOLWEAVE_GAUSSIAN_EXE", raising=False)
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON", raising=False)
    assert all(not item["available"] for item in capabilities().values())
    monkeypatch.setenv("MOLWEAVE_PYSCF_PYTHON", sys.executable)
    assert capabilities()["pyscf"]["available"]
    assert sys.executable not in str(capabilities())


def test_no_implicit_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    p, plan = sample()
    with pytest.raises(RuntimeError, match="MOLWEAVE_PYSCF_PYTHON"):
        run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "case",
    [
        "plan",
        "unready",
        "method",
        "basis",
        "missing",
        "bad_id",
        "duplicate",
        "unknown_spin",
        "parity",
        "periodic",
        "description",
        "solvent",
        "symbol",
        "overlap",
        "infinite",
        "too_big",
        "alien_engine",
        "bad_fragment",
        "nonwater",
        "invalid_timeout",
        "oversize_pbe0",
    ],
)
def test_invalid_projects_never_launch(tmp_path, monkeypatch, case):
    monkeypatch.setattr(_run, "executable", lambda _: pytest.fail("unexpected executable"))
    p, plan = sample("pbe0-svp" if case == "oversize_pbe0" else "hf-sto3g")
    st, src = p["structures"][0], p["systems"][0]
    if case == "plan":
        p["selected_plan_id"] = None
    elif case == "unready":
        plan["ready"] = False
    elif case == "method":
        plan["method"] = "MP2"
    elif case == "basis":
        plan["basis"] = "def2-TZVP"
    elif case == "missing":
        p["structures"] = []
    elif case == "bad_id":
        plan["system_ids"] = ["../s1"]
    elif case == "duplicate":
        p["structures"].append(st)
    elif case == "unknown_spin":
        st["multiplicity"] = None
    elif case == "parity":
        st["multiplicity"] = src["multiplicity"] = 2
    elif case == "periodic":
        st["periodic"] = True
    elif case == "description":
        src["format"] = "description"
    elif case == "solvent":
        p["solvent"] = "水"
    elif case == "symbol":
        st["atoms"][0]["element"] = "O; H 1 2 3"
    elif case == "overlap":
        st["atoms"][0] = st["atoms"][1]
    elif case == "infinite":
        st["atoms"][0]["x"] = float("nan")
    elif case in ("too_big", "oversize_pbe0"):
        st["atoms"] = [{"element": "H", "x": i, "y": 0, "z": 0} for i in range(26)]
        src["fragments"] = st["fragments"] = []
    elif case == "bad_fragment":
        src["fragments"] = st["fragments"] = [[1, 2, 3], [3, 4, 5]]
    elif case == "nonwater":
        st["atoms"][0]["element"] = "C"
    with pytest.raises(ValueError):
        run_calculation(
            p,
            plan,
            tmp_path,
            engine="cp2k" if case == "alien_engine" else "pyscf",
            inputs=[],
            timeout=0 if case == "invalid_timeout" else 10,
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "case", ["wrong", "extra", "missing", "relative", "link", "parent", "directory"]
)
def test_replays_canonical_gaussian_inputs(tmp_path, monkeypatch, case):
    monkeypatch.setattr(_run, "executable", lambda _: pytest.fail("unexpected executable"))
    p, plan, inputs = gaussian_plan(tmp_path)
    if case == "wrong":
        inputs[0].write_bytes(b"%chk=../unsafe.chk\n" + inputs[0].read_bytes())
    elif case == "extra":
        inputs.append(inputs[0])
    elif case == "missing":
        inputs.pop()
    elif case == "relative":
        inputs[0] = Path(inputs[0].name)
    elif case == "link":
        link = tmp_path / "link.gjf"
        try:
            link.symlink_to(inputs[0])
        except OSError:
            pytest.skip("本机不支持创建符号链接")
        inputs[0] = link
    elif case == "parent":
        inputs[0] = tmp_path / ".." / tmp_path.name / inputs[0].name
    elif case == "directory":
        inputs[0] = tmp_path
    with pytest.raises(ValueError):
        run_calculation(p, plan, tmp_path, engine="gaussian", inputs=inputs)


@pytest.mark.parametrize(
    "deck",
    [
        b"%chk=../../x.chk",
        b"%OldChk=foo.chk",
        b"%Mem=999GB",
        b"%NProcShared=50",
        b"# External=program",
        b"@file",
        b"--Link1--",
        b"%rwf=X",
        b"%Substitute 1 test",
    ],
)
def test_unsafe_deck(deck):
    with pytest.raises(ValueError):
        _run._check_deck(deck)


@pytest.mark.parametrize("windows", [True, False])
def test_cli_does_not_use_shell_or_secrets(tmp_path, monkeypatch, windows):
    p, plan, inputs = gaussian_plan(tmp_path)
    monkeypatch.setattr(_process, "_WINDOWS", windows)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(_run, "executable", lambda _: Path(sys.executable))
    monkeypatch.setenv("SECRET_FOR_TEST", "private")
    monkeypatch.setenv("PYSCF_CONFIG_FILE", "unsafe")
    visited = []

    def stub(command, *, cwd, stdin, stdout, env, shell, **kwargs):
        assert not shell and command[0] == sys.executable
        assert "SECRET_FOR_TEST" not in env and "PYSCF_CONFIG_FILE" not in env
        assert str(cwd) == env["GAUSS_SCRDIR"] and cwd not in visited and cwd != tmp_path
        visited.append(cwd)
        deck = (cwd / "input.gjf").read_bytes()
        assert deck in [f.read_bytes() for f in inputs]
        if windows:
            assert command[1:] == ["input.gjf", "output.log"]
            (cwd / "output.log").write_bytes(b"Error termination\n")
        else:
            assert len(command) == 1 and stdin.read() == deck
            stdout.write(b"Error termination\n")
        return subprocess.CompletedProcess(command, 1)

    def launch(*args, **kwargs):
        child = stub(*args, **kwargs)
        child.poll = lambda: 1
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)
    r = run_calculation(p, plan, tmp_path, engine="gaussian", inputs=inputs[::-1])
    assert len(r["results"]) == len(inputs) == len(visited) and all(not d.exists() for d in visited)
    assert all(item["status"] == "failed" for item in r["results"])
    assert all((tmp_path / item["path"]).is_file() for item in r["files"])


@pytest.mark.parametrize("engine, script", [("pyscf", "_worker.py"), ("xtb", "_xtb_worker.py")])
def test_stop_on_timeout(tmp_path, monkeypatch, engine, script):
    # Run a local sleep fixture as Python's worker, no user executable.
    worker_root = tmp_path / "fixture with spaces"
    worker_root.mkdir()
    (worker_root / script).write_text("import time\nprint('started')\ntime.sleep(20)\n")
    monkeypatch.setattr(_process, "__file__", str(worker_root / "_process.py"))
    start = time.monotonic()
    log, _, failure = _process.execute(engine, Path(sys.executable), tmp_path, start + 1.0)
    assert "超时" in failure and time.monotonic() - start < 10 and b"started" in log


@pytest.mark.parametrize("ident", ["pbe0-svp", "hf-sto3g"])
def test_archived_raw_energies(ident):
    for i in [1, 2]:
        r = load(folder(ident, i), "s1-pyscf-result.json")
        job = load(folder(ident, i), "s1-pyscf-job.json")
        assert job["basis"] == r["basis"] and r["method"] == job["method"]
        assert r["threads"] == 1 and r["status"] == "success"
        assert r["energy_eh"] == pytest.approx(r["scf_history_eh"][-1], abs=1e-8)
        for key, ext in (("input", "-job.json"), ("output", ".out")):
            raw = (folder(ident, i) / f"s1-pyscf{ext}").read_bytes().replace(b"\r\n", b"\n")
            assert hashlib.sha256(raw).hexdigest() == r[key + "_sha256"]
        energies = [float(v) for v in re.findall(r"converged SCF energy = ([-.0-9]+)", raw.decode())]
        assert energies == pytest.approx([s["energy_eh"] for s in r["steps"]], abs=1e-10)
        if i == 1:
            assert len(energies) == 1 and "interaction_cp_kj_mol" not in r
            mono = energies[0]
        else:
            total, a, ag, b, bg = energies
            assert mono == pytest.approx(a, abs=1e-10)
            assert (total - a - b) * 2625.49964 == pytest.approx(r["interaction_kj_mol"], abs=1e-6)
            assert (total - ag - bg) * 2625.49964 == pytest.approx(r["interaction_cp_kj_mol"], abs=1e-6)
            assert r["interaction_cp_kj_mol"] - r["interaction_kj_mol"] == pytest.approx(
                r["bsse_kj_mol"]
            )
            assert [s["electrons"] for s in r["steps"]] == [20, 10, 10, 10, 10]
            assert r["steps"][0]["basis_functions"] == r["steps"][2]["basis_functions"]
            assert r["steps"][1]["basis_functions"] < r["steps"][2]["basis_functions"]


@pytest.mark.parametrize("ident", ["hf-sto3g", "pbe0-svp"])
def test_real_pyscf(ident, tmp_path):
    if os.getenv("MOLWEAVE_TEST_PYSCF") != "1":
        pytest.skip("需单独授权运行 PySCF，按模块 README 设置")
    for i in [1, 2]:
        p, plan = actual_case(ident, i)
        original = copy.deepcopy((p, plan))
        out = tmp_path / str(i)
        out.mkdir()
        info = run_calculation(p, plan, out, engine="pyscf", inputs=[])
        assert original == (p, plan) and not info["warnings"]
        [r] = info["results"]
        expected = {"density", "orbital"} | ({"difference"} if i == 2 else set())
        assert {f["quantity"] for f in info["files"] if f["kind"] == "cube"} == expected
        assert r["cube_fields"].keys() == {"density", "homo"}
        assert ("density_difference" in r) == (i == 2)
        assert r["cube_fields"]["homo"]["orbital"] == 5 * i
        assert r["cube_fields"]["density"]["shape"] == [49, 49, 49]
        for name in ("density", "homo"):
            lines = (out / f"s1-pyscf-{name}.cube").read_text().splitlines()
            entries = " ".join(lines[6 + 3 * i :]).split()
            assert len(entries) == 49**3
            if name == "density":
                assert min(map(float, entries)) >= 0
        archived = load(folder(ident, i), "s1-pyscf-result.json")
        assert (
            r["status"] == "success" and r["basis"] == plan["basis"] and r["method"] == plan["method"]
        )
        assert r["energy_eh"] == pytest.approx(archived["energy_eh"], abs=1e-7)
        if i == 2:
            assert r["interaction_cp_kj_mol"] == pytest.approx(
                archived["interaction_cp_kj_mol"], abs=1e-3
            )
        assert json.loads((out / "s1-pyscf-result.json").read_bytes()) == r


def actual_case(ident, i):
    project, _ = sample(ident, both=True)
    if i == 1:
        project.update(name="水", direction="几何与频率")
    for key in ("systems", "structures"):
        project[key] = [project[key][i - 1]]
        project[key][0]["id"] = "s1"
    plan = next(m for m in chemistry.propose_plans(project) if m["id"] == ident)
    return project, plan


@pytest.mark.parametrize("name", ["g09w.exe", "g16w.exe", "test.cmd", "test.bat", "test.ps1"])
def test_windows_rejects_script_or_gui(name, tmp_path, monkeypatch):
    program = tmp_path / name
    program.touch(mode=0o700)
    monkeypatch.setattr(_process, "_WINDOWS", True)
    monkeypatch.setenv("MOLWEAVE_GAUSSIAN_EXE", str(program))
    assert not capabilities()["gaussian"]["available"]


def test_real_doublet(tmp_path):
    if os.getenv("MOLWEAVE_TEST_PYSCF") != "1":
        pytest.skip("需单独授权运行 PySCF，按模块 README 设置")
    p, _ = actual_case("pbe0-svp", 1)
    for key in ("systems", "structures"):
        p[key][0].update(charge=1, multiplicity=2)
    p.update(name="阳离子", direction="自由基电子结构")
    plan = next(m for m in chemistry.propose_plans(p) if m["id"] == "pbe0-svp")
    [r] = run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])["results"]
    archive = load(EVIDENCE / "pbe0-cation", "s1-pyscf-result.json")
    assert r["status"] == "success" and r["steps"][0]["reference"] == "UKS"
    assert r["steps"][0]["electrons"] == 9
    assert list(r["cube_fields"]) == ["density"]
    assert r["steps"][0]["s2"] == pytest.approx(archive["steps"][0]["s2"], abs=1e-5)
    assert r["energy_eh"] == pytest.approx(archive["energy_eh"], abs=1e-7)


@pytest.mark.parametrize("field", ["wrong_method", "missing_modes", "wrong_stationary_point"])
def test_gaussian_result_against_plan(tmp_path, field):
    from molweave.compute import parse_gaussian_log

    text = (
        "#p HF/STO-3G SP\nSCF Done: E(RHF) = -75 A.U. after 1 cycles\nNormal termination of Gaussian 09"
    )
    plan = {"method": "HF", "basis": "STO-3G", "task": "opt"}
    r = parse_gaussian_log(text)
    if field == "wrong_method":
        plan.update(method="B3LYP", task="sp")
    if field == "wrong_stationary_point":
        r.update(optimization_converged=True, imaginary_count=1, frequencies=[-123])
    _run._check_gaussian_run(r, plan, "s1-opt", tmp_path, tmp_path, [])
    assert r["status"] == "partial"


def test_output_link_not_followed(tmp_path):
    target = tmp_path / "original"
    target.write_bytes(b"keep")
    try:
        (tmp_path / "r.out").symlink_to(target)
    except OSError:
        pytest.skip("本机不支持创建符号链接")
    with pytest.raises(ValueError):
        _run._save(tmp_path, "s1", "r.out", b"replace", "log", "log")
    assert target.read_bytes() == b"keep"


def test_oversize_capture(tmp_path, monkeypatch):
    worker = tmp_path / "_worker.py"
    worker.write_text("print('x'*10000)\n", encoding="utf8")
    monkeypatch.setattr(_process, "__file__", str(tmp_path / "_process.py"))
    monkeypatch.setattr(_process, "MAX_LOG", 128)
    log, _, failure = _process.execute("pyscf", Path(sys.executable), tmp_path, time.monotonic() + 10)
    assert len(log) == 128 and failure


def test_failure_keeps_output_no_numeric_acceptance(tmp_path, monkeypatch):
    p, plan = sample()
    monkeypatch.setattr(_run, "executable", lambda _: Path(sys.executable))
    monkeypatch.setattr(_run, "execute", lambda *args: (b"trial energy", b"error", "SCF 未收敛"))
    response = run_calculation(p, plan, tmp_path, engine="pyscf", inputs=[])
    [result] = response["results"]
    assert result["status"] == "failed" and not result["values"]
    assert response["warnings"] and (tmp_path / "s1-pyscf.out").read_bytes() == b"trial energy"
    assert (tmp_path / "s1-pyscf-stderr.txt").read_bytes() == b"error"
