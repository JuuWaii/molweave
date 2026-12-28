"""Offline replay of fixed-geometry single points saved in original-frame children."""

from __future__ import annotations

import json
import math
import re
from hashlib import sha256

from . import _li_pbe0, _run, _water, _xtb
from ._common import ELEMENTS

# Number of spherical def2-SVP functions for the ordinary PBE0 route.
_AO = {
    "H": 5,
    **dict.fromkeys(("B", "C", "N", "O", "F"), 14),
    **dict.fromkeys(("Si", "P", "S", "Cl"), 18),
}


def _require(condition):
    if not condition:
        raise ValueError("单点的原始输入、收敛记录或计算条件不符。")


def _sha(data):
    return sha256(data).hexdigest()


def _xtb_point(p, plan, files):
    settings = _run.xtb_input(p, plan)
    job = files["s1-xtb-job.json"]
    _require(job == _run._json(settings))
    log, raw = files["s1-xtb.out"], files["s1-xtb-raw.json"]
    result = _xtb.result(job, raw, log)
    # The single-point worker (unlike the batch worker) has no frame marker.
    # Match the full precision energy, SCC trace, gas, population and version header.
    lines = log.splitlines()
    _require(
        raw == (json.dumps(json.loads(raw), indent=2, allow_nan=False) + "\n").encode()
        and lines[:3]
        == [
            json.dumps(result["versions"]).encode(),
            b"GFN2-xTB / gas / single point",
            f"atoms={len(settings['numbers'])} charge={settings['charge']} uhf=0 positions=bohr".encode(),
        ]
        and log.endswith(b"\n")
        and log.isascii()
        and result.get("scf_history_eh")
        and files["s1-xtb-atoms.csv"] == _xtb.atom_table(job, result)
    )
    energy = result["energy_eh"]
    markers = [f"GFN2-xTB energy (Eh) = {energy:.16g}".encode()]
    _xtb.check_scc(lines[3:], markers, result["scf_steps"], energy)
    return result


def _check_cube(data, atoms, version, name):
    """Geometry witness for old neutral RKS jobs, not a recalculation of the field."""
    cube = data.split(b"\n", 6 + len(atoms))
    _require(
        cube[0].startswith(b"Electron density" if name == "density" else b"Orbital value")
        and cube[1].startswith(f"PySCF Version: {version}  Date:".encode())
    )
    n, *origin = cube[2].split()
    _require(int(n) == len(atoms) and len(origin) == 3)
    # The worker uses a 3 bohr margin on each side, including both endpoints.
    # Native CUBE coordinates and increments are printed with six decimals.
    for i, a in enumerate(origin):
        axis = [xyz[i] / _water.BOHR for _, xyz in atoms]
        size, *delta = cube[3 + i].split()
        _require(
            int(size) == 49
            and len(delta) == 3
            and abs(float(a) - (min(axis) - 3)) <= 5.01e-7
            and abs(float(delta[i]) - (max(axis) - min(axis) + 6) / 48) <= 5.01e-7
            and all(float(v) == 0 for j, v in enumerate(delta) if i != j)
        )
    for line, (symbol, xyz) in zip(cube[6:-1], atoms, strict=True):
        z, charge, *position = line.split()
        _require(
            int(z) == ELEMENTS.index(symbol)
            and float(charge) == 0
            and all(
                abs(float(q) - x / _water.BOHR) <= 5.01e-7 for q, x in zip(position, xyz, strict=True)
            )
        )
    samples = cube[-1].split(None, 49**3)
    _require(len(samples) == 49**3)
    values = list(map(float, samples))
    _require(all(map(math.isfinite, values)) and any(values))
    if name == "density":
        _require(min(values) >= 0)


def _neutral(p, plan, files, result):
    """0.44 neutral RKS has step JSON in stdout instead of a separate raw JSON."""
    [(sid, stem, job)] = _run._open_jobs(p, plan, _run._structures(p, plan, "pyscf"))
    params = json.loads(job)
    _require(
        sid == "s1"
        and stem == "s1-pyscf"
        and files[stem + "-job.json"] == job
        and params["charge"] == 0
        and params["multiplicity"] == 1
        and not params["fragments"]
    )
    atoms = params["atoms"]
    ne = sum(ELEMENTS.index(e) for e, _ in atoms)
    versions = result["versions"]
    header = {"versions": versions, "threads": 1, "steps": [], "grid_level": 3, "xc": "PBE0"}
    active = list(range(1, len(atoms) + 1))
    [step] = result["steps"]
    lines = files[stem + ".out"].decode().splitlines()
    _require(
        lines[:3]
        == [json.dumps(header), "", f"system def2-SVP active={active} ghost=False charge=0 mult=1"]
        and lines[-1] == json.dumps(step, allow_nan=False)
        and _li_pbe0._same(
            step,
            {
                "label": "system",
                "energy_eh": result["energy_eh"],
                "converged": True,
                "active": active,
                "ghost_basis": False,
                "basis_functions": sum(_AO[e] for e, _ in atoms),
                "electrons": ne,
                "reference": "RKS",
                "homo_eh": step["homo_eh"],
                "lumo_eh": step["lumo_eh"],
            },
        )
        and all(_li_pbe0._number(step[k]) for k in ("energy_eh", "homo_eh", "lumo_eh"))
    )
    history = result["scf_history_eh"]
    _li_pbe0._native_scf(lines[3:-1], versions, step, history)
    _require(
        step["homo_eh"] <= step["lumo_eh"]
        and (len(history) < 2 or abs(history[-1] - history[-2]) < 1e-10)
        and abs(history[-1] - step["energy_eh"]) <= 1e-8
    )
    fields = result["cube_fields"]
    expected = {
        "density": {"unit": "e/bohr³", "shape": [49] * 3},
        "homo": {"unit": "bohr^(-3/2)", "shape": [49] * 3, "orbital": ne // 2},
    }
    # Legacy neutral logs do not echo the input digest. Require a geometric
    # cross-check from the archived 49³ whole-system field, in the printed order.
    _require(fields and set(fields) <= expected.keys())
    for name, info in fields.items():
        _require(_li_pbe0._same(info, expected[name]))
        _check_cube(files[f"{stem}-{name}.cube"], atoms, versions["pyscf"], name)
    raw = dict(header, steps=[step], scf_history_eh=result["scf_history_eh"], cube_fields=fields)
    return _run._open_result(sid, params, raw)


def _align_xtb_rms(replay, saved):
    """Allow one binary64 step in the derived RMS only, never in the gradient or energy."""
    key = "rms_gradient_eh_bohr"
    local, archived = replay[key], saved[key]
    if local == archived:
        return
    # v**2 in the original RMS reduction uses platform libm. A last-bit
    # difference can propagate through fsum and sqrt, even for identical forces.
    _require(
        _li_pbe0._number(archived)
        and _li_pbe0._same(replay["values"][2]["value"], local)
        and archived > 0
        and local > 0
        and math.nextafter(local, archived) == archived
    )
    # Align only the transient reconstruction. The final strict comparison
    # requires both copies in the archive to match the same float exactly.
    replay[key] = replay["values"][2]["value"] = archived


def verify(p, plan, files, result):
    """Rebuild the non-fragment worker record. No executable or capability probe."""
    engine = result["engine"]
    stem = "s1-" + engine
    payload, log = files[stem + "-job.json"], files[stem + ".out"]
    if engine == "xtb":
        expected = _xtb_point(p, plan, files)
        _align_xtb_rms(expected, result)
    else:
        expected = _neutral(p, plan, files, result)
    expected.update(input_sha256=_sha(payload), job_label=stem, output_sha256=_sha(log))
    _require(_li_pbe0._same(expected, result))


def settings(result):
    """Return only verified, public comparison conditions. No arbitrary worker text."""
    versions = result["versions"]
    xtb = result["engine"] == "xtb"
    keys = {"python", "numpy", "tblite"} if xtb else {"pyscf", "numpy", "scipy", "libxc"}
    _require(
        versions.keys() == keys
        and all(re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", value) for value in versions.values())
        and type(result["energy_eh"]) is float
        and math.isfinite(result["energy_eh"])
        and abs(result["energy_eh"]) < 1e8
    )
    if xtb:
        return {
            "versions": versions,
            "electronic_temperature_k": 300,
            "accuracy": 0.1,
            "max_iter": 250,
            "uhf": 0,
        }
    _require(result["steps"][0]["reference"] == "RKS" and result["steps"][0]["converged"] is True)
    return {
        "versions": versions,
        "reference": "RKS",
        "grid_level": 3,
        "conv_tol": 1e-10,
        "max_cycle": 80,
        "threads": 1,
        "density_fitting": False,
        "extra_dispersion": False,
    }
