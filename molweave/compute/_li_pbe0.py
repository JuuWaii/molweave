"""Separate whole-cluster and Li⁺ counterpoise inputs for gas-phase oxygen ligands."""

import json
import math
import re
from hashlib import sha256

from . import _run, _worker
from ._common import MAX_LOG

_ID = _worker.LI_ID
_ERRORS = (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, IndexError, RecursionError)


def _check(ok):
    if not ok:
        raise ValueError("单锂簇输入或单点记录不一致。")


def _same(a, b):
    # A JSON boolean must not substitute for 0 or 1, even inside a nested record.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


def li_pbe0_input(project: dict, plan: dict) -> bytes:
    """Rebuild the exact job before preview, execution and replay. No engine access."""
    return _li_input(project, plan, cp=False)


def li_cp_input(project: dict, plan: dict) -> bytes:
    """Prepare only the independently selected and validated Li⁺/remainder CP route."""
    return _li_input(project, plan, cp=True)


def _li_input(project, plan, *, cp):
    from molweave import chemistry, visual

    ident = _worker.LI_CP_ID if cp else _ID
    try:
        _check(
            isinstance(project, dict)
            and isinstance(plan, dict)
            and project.get("selected_plan_id") == ident
        )
        _check(
            plan.get("id") == ident
            and plan.get("task") == ("pyscf-li-cp" if cp else "pyscf-sp")
            and plan.get("engines") == ["pyscf"]
            and plan.get("system_ids") == ["s1"]
            and plan.get("method") == "PBE0"
            and plan.get("basis") == "def2-SVP"
            and plan.get("ready") is True
            and not plan.get("solvent_model")
            and _same(plan, chemistry.li_cp_plan(project) if cp else chemistry.li_pbe0_plan(project))
        )
        if "plans" in project:
            _check(isinstance(project["plans"], list))
            _check(_same([p for p in project["plans"] if p.get("id") == ident], [plan]))
        structures = _run._structures(project, plan, "pyscf")
        (original,) = project["systems"]
        (st,) = project["structures"]
        for item in (project, original, st):
            _check(
                item.get("solvent", "").strip().casefold()
                in ("", "气相", "真空", "无", "无溶剂", "gas", "vacuum", "gas phase", "none")
                and item.get("solvent_model") in (None, "")
                and item.get("periodic", False) is False
                and item.get("cell", []) == []
                and _same(item.get("pbc", [False] * 3), [False] * 3)
            )
        for s in (original, st):
            _check(
                s["format"] == "xyz"
                and s["role"] in ("primary", "complex")
                and type(s.get("charge")) is int
                and s["charge"] == 1
                and type(s.get("multiplicity")) is int
                and s["multiplicity"] == 1
                and s.get("fragments", []) == []
            )
        fresh = visual.prepare_structure(original)
        _check(
            st["role"] == original["role"]
            and st.get("original") == original["text"]
            and st["xyz"] == fresh["xyz"]
            and _same(st["atoms"], fresh["atoms"])
            and st["source"] == fresh["source"]
            and fresh["periodic"] is False
            and not fresh["cell"]
            and not any(fresh["pbc"])
        )
        source = sha256(original["text"].encode()).hexdigest()
        geometry = sha256(st["xyz"].encode()).hexdigest()
        if cp:
            atoms = [[e, pos] for e, pos in structures["s1"][0]]
            job = _worker.li_cp_job(atoms, source, geometry)
            _check(_same(plan["cp_fragments"], job["cp_fragments"]))
            payload = _run._json(job)
            _worker.validate_li_cp(json.loads(payload))
            return payload
        job = dict(
            _worker.LI_SETTINGS,
            atoms=structures["s1"][0],
            source_sha256=source,
            geometry_sha256=geometry,
        )
        payload = _run._json(job)
        _worker.validate_li(json.loads(payload))
        return payload
    except _ERRORS as exc:
        if cp:
            raise ValueError(
                "锂离子相互作用方案、原始 XYZ、电子态或 Li⁺ 与其余全部原子的分组未通过核对。"
            ) from exc
        raise ValueError(
            "单锂含氧簇须与已选气相方案、原始 XYZ 和准备结构一致。请核对坐标、电荷 +1、单重态及无分片条件。"
        ) from exc


def _number(x):
    return type(x) is float and math.isfinite(x)


def _close(printed, exact):
    # The native PySCF transcript prints fewer significant digits than done.json.
    return math.isclose(float(printed), exact, abs_tol=1e-11, rel_tol=1e-14)


def _fields(fields, electrons):
    _check(isinstance(fields, dict) and fields.keys() <= {"density", "homo"})
    for name, info in fields.items():
        expected = {"shape": [49, 49, 49], "sha256": info["sha256"], "unit": "e/bohr³"}
        if name == "homo":
            expected.update(unit="bohr^(-3/2)", orbital=electrons // 2)
        _check(_same(info, expected) and re.fullmatch("[a-f0-9]{64}", info["sha256"]))


def _iteration(line, index, energy, previous):
    match = re.fullmatch(
        r"(?:cycle=\s*(\d+)|Extra cycle)\s+E=\s*(\S+)\s+delta_E=\s*(\S+)"
        r"\s+\|g\|=\s*(\S+)\s+\|ddm\|=\s*(\S+)",
        line,
    )
    _check(match and match[1] == index and _close(match[2], energy))
    delta, gradient, change = map(float, match.groups()[2:])
    _check(all(map(math.isfinite, (delta, gradient, change))) and min(gradient, change) >= 0)
    if previous is not None:
        # The native log rounds delta_E to three significant figures.
        _check(math.isclose(delta, energy - previous, rel_tol=0.005, abs_tol=1e-13))
    return abs(delta), gradient


def _transcript(log, raw, header, step, history, scf_hash):
    parts = log.decode("utf-8").split("\n")
    _check(
        parts[:3]
        == [
            json.dumps(header),
            "",
            f"system def2-SVP active={step['active']} ghost=False charge=1 mult=1",
        ]
    )
    _check(parts[-3:] == [json.dumps(step), f"raw_sha256={sha256(raw).hexdigest()}", ""])
    lines = parts[3:-3]
    _check(sha256(("\n".join(lines) + "\n").encode()).hexdigest() == scf_hash)
    _native_scf(lines, header["versions"], step, history)


def _native_scf(lines, versions, step, history):
    """The same RKS convergence and frontier checks apply to neutral and Li⁺ single points."""
    _check(1 <= len(history) <= 80 and all(_number(x) for x in history))
    for key, value in (
        ("method", "RKS"),
        ("SCF conv_tol", "1e-10"),
        ("SCF max_cycles", "80"),
        ("direct_scf", "True"),
        ("XC functionals", "PBE0"),
    ):
        _check([line for line in lines if line.startswith(key + " = ")] == [f"{key} = {value}"])
    _check(lines.count("XC library pyscf.dft.libxc version " + versions["libxc"]) == 1)
    cycles = [line for line in lines if line.startswith("cycle=")]
    for i, (line, energy) in enumerate(zip(cycles, history, strict=True), 1):
        delta, gradient = _iteration(line, str(i), energy, history[i - 2] if i > 1 else None)
        if i == len(history):
            _check(delta <= 1e-10 and gradient <= 1e-5)
    # PySCF recomputes the orbitals and energy in a final check outside callback cycles.
    frontier = re.fullmatch(r"\s*HOMO = (\S+)\s+LUMO = (\S+).*", lines[-3])
    _check(sum(line.startswith("Extra cycle") for line in lines) == 1)
    _iteration(lines[-2], None, step["energy_eh"], history[-1])
    _check(frontier and _close(frontier[1], step["homo_eh"]) and _close(frontier[2], step["lumo_eh"]))
    final = [line for line in lines if "converged SCF energy" in line]
    _check(
        len(final) == 1
        and lines[-1] == final[0]
        and not any("not converged" in line.lower() for line in lines)
    )
    match = re.fullmatch(r"converged SCF energy = (\S+)", final[0])
    _check(match and _close(match[1], step["energy_eh"]))


def _validate(payload, raw, log):
    job = json.loads(payload)
    data = json.loads(raw)
    _check(
        isinstance(data, dict) and raw == (json.dumps(data, indent=2, allow_nan=False) + "\n").encode()
    )
    n = len(job["atoms"])
    ne, nao = _worker.li_counts(job["atoms"])
    versions = data["versions"]
    _check(
        isinstance(versions, dict)
        and versions.keys() == {"pyscf", "numpy", "scipy", "libxc"}
        and all(re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", v) for v in versions.values())
    )
    header = {
        "versions": versions,
        "threads": 1,
        "steps": [],
        "grid_level": 3,
        "xc": "PBE0",
        "input_sha256": sha256(payload).hexdigest(),
        "geometry_sha256": job["geometry_sha256"],
        "source_sha256": job["source_sha256"],
        "atom_count": n,
        "charge": 1,
        "multiplicity": 1,
        "conv_tol": 1e-10,
        "max_cycle": 80,
        "density_fitting": False,
    }
    _check(
        data.keys()
        == header.keys()
        | {
            "scf_log_sha256",
            "scf_steps",
            "grid_points",
            "electron_integral",
            "scf_history_eh",
            "cube_fields",
        }
    )
    _check(_same(dict(header, steps=data["steps"]), {k: data[k] for k in header}))
    (step,) = data["steps"]
    expected = {
        "label": "system",
        "energy_eh": step["energy_eh"],
        "converged": True,
        "active": list(range(1, n + 1)),
        "ghost_basis": False,
        "basis_functions": nao,
        "electrons": ne,
        "reference": "RKS",
        "homo_eh": step["homo_eh"],
        "lumo_eh": step["lumo_eh"],
    }
    _check(
        _same(step, expected)
        and all(_number(step[k]) for k in ("energy_eh", "homo_eh", "lumo_eh"))
        and step["homo_eh"] <= step["lumo_eh"]
    )
    history = data["scf_history_eh"]
    _check(
        isinstance(history, list)
        and type(data["scf_steps"]) is int
        and 1 <= len(history) == data["scf_steps"] <= 80
        and all(map(_number, history))
        and (len(history) < 2 or abs(history[-1] - history[-2]) < 1e-10)
        and abs(history[-1] - step["energy_eh"]) <= 1e-8
        and _number(data["electron_integral"])
        and abs(data["electron_integral"] - ne) < 1e-6
        and type(data["grid_points"]) is int
        and data["grid_points"] > 0
    )
    _fields(data["cube_fields"], ne)
    _transcript(log, raw, header, step, history, data["scf_log_sha256"])
    result = _run._open_result("s1", job, data)
    result.update(
        job_label="s1-pyscf", output_sha256=sha256(log).hexdigest(), raw_sha256=sha256(raw).hexdigest()
    )
    result["warnings"].append(
        "单锂含氧簇仅在输入坐标上做一次闭壳层单点，需复核局部结构与电子态。不能据此判定稳定性、配位数、结合自由能或动力学。请勿将 PBE0 与 xTB 总能直接相减。"
    )
    return result


def verify_li_pbe0(project: dict, plan: dict, *, job: bytes, raw: bytes, log: bytes) -> dict:
    """Return the canonical success record, with no file I/O or PySCF execution."""
    try:
        _check(isinstance(job, bytes) and job == li_pbe0_input(project, plan))
        _check(
            isinstance(raw, bytes)
            and 0 < len(raw) <= 1024**2
            and isinstance(log, bytes)
            and 0 < len(log) <= MAX_LOG
        )
        return _validate(job, raw, log)
    except _ERRORS as exc:
        raise ValueError("单锂簇的输入、积分设置、电子数、自洽迭代或原始记录未通过复核。") from exc
