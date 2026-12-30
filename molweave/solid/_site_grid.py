"""Independent fixed-cell A/B rechecks. Never submit a job or change the bulk grid recipe."""

from __future__ import annotations

import math
import re
from decimal import Decimal
from hashlib import sha256

from . import _grid_log, _kpoints

VERSION = "2025.1"
LEVELS = {"a": (500, 60), "b": (750, 60), "c": (500, 85), "d": (750, 85)}
_BASE = b"    &MGRID\n      CUTOFF 500\n      REL_CUTOFF 60\n    &END MGRID\n"


def decks(source, originals):
    """Use the two already verified canonical inputs. Even the project names stay fixed."""
    if (
        source["version"] != VERSION
        or source["plan_id"] not in {"cp2k-pbe", "cp2k-pbe-d3"}
        or (source["cutoff_ry"], source["rel_cutoff_ry"]) != LEVELS["a"]
        or source["controls"]["eps_scf"] != 1e-7
        or source["controls"]["max_scf"] != 120
        or [r["role"] for r in source["records"]] != ["A", "B"]
        or len(originals) != 2
    ):
        raise ValueError
    files, points = {}, []
    for key, (cut, rel) in LEVELS.items():
        block = f"    &MGRID\n      CUTOFF {cut}\n      REL_CUTOFF {rel}\n    &END MGRID\n".encode()
        for r in source["records"]:
            sid = r["system_id"]
            raw = originals[sid]
            if (
                not re.fullmatch(r"s[1-8]", sid)
                or not re.fullmatch(rb"[a-zA-Z0-9_+. &\r\n\t-]+", raw)
                or raw.count(b"RUN_TYPE ENERGY_FORCE") != 1
                or raw.count(_BASE) != 1
                or sha256(raw).hexdigest() != r["input_sha256"]
                or not 0 < len(raw) <= 65536
            ):
                raise ValueError
            name = f"7{key}{sid}"
            payload = raw.replace(_BASE, block)
            files[f"{name}/deck.inp"] = payload
            points.append(
                {
                    "key": key,
                    "role": r["role"],
                    "system_id": sid,
                    "folder": name,
                    "cutoff_ry": cut,
                    "rel_cutoff_ry": rel,
                    "input_sha256": sha256(payload).hexdigest(),
                }
            )
    return files, points


def _count(lines, label):
    value = _grid_log._one(lines, "Number of " + label + ": ")
    if not re.fullmatch(r"[1-9][0-9]{0,5}", value):
        raise ValueError
    return int(value)


def _basis_counts(lines, functions):
    """Check the orbital total against the basis printed for each atomic kind."""
    kinds = [s.split() for s in lines if ". Atomic kind:" in s]
    counts = {}
    for label in ("Cartesian", "spherical"):
        prefix = f"Number of {label} basis functions: "
        values = [s.removeprefix(prefix) for s in lines if s.startswith(prefix)]
        if not values or any(not re.fullmatch("[1-9][0-9]{0,5}", n) for n in values):
            raise ValueError
        total = 0
        for kind, value in zip(kinds, values, strict=True):
            element = kind[3]
            total += int(kind[-1]) * int(value)
            counts.setdefault(element, []).append(int(value))
        if _grid_log._one(lines, f"- {label.capitalize()} basis functions: ") != str(total):
            raise ValueError
    if total != functions or any(a < b for a, b in counts.values()):
        raise ValueError
    return {k: {"cartesian": a, "spherical": b} for k, (a, b) in sorted(counts.items())}


def _orbitals(lines, deck, mesh):
    # The shared checker verifies the charge count from the q-values and the full
    # Monkhorst-Pack orbit weights. Unlike legacy project records, uploaded logs
    # have to include the declaration, table and all five orbital counts.
    one = _grid_log._one
    if (
        one(lines, "BRILLOUIN| K-Point point group symmetrization ") != "OFF"
        or one(lines, "BRILLOUIN| Wavefunction type ") != "COMPLEX"
        or not one(lines, "BRILLOUIN| List of Kpoints ")
        or lines.count("BRILLOUIN| Number Weight X Y Z") != 1
    ):
        raise ValueError
    nominal = math.prod(mesh)
    _kpoints.check_sampling(lines, deck, {"k_mesh": mesh, "nominal_points": nominal}, max_points=20**3)
    n = _count(lines, "electrons")
    occupied = _count(lines, "occupied orbitals")
    mo = _count(lines, "molecular orbitals")
    functions = _count(lines, "orbital functions")
    independent = _count(lines, "independent orbital functions")
    if not (n == occupied * 2 and occupied == mo <= independent == functions):
        raise ValueError
    return {
        "electrons": n,
        "occupied": occupied,
        "molecular": mo,
        "functions": functions,
        "independent": independent,
        "per_atom": _basis_counts(lines, functions),
    }


def _mesh_dimensions(lines):
    """Four full-space FFT grids. Odd and even point counts have different bounds."""
    headers = [s for s in lines if s.startswith("PW_GRID| Information for grid number ")]
    bounds = [s for s in lines if s.startswith("PW_GRID| Bounds ")]
    if (
        headers != [f"PW_GRID| Information for grid number {i}" for i in range(1, 5)]
        or len(bounds) != 12
    ):
        raise ValueError
    meshes = []
    for i, line in enumerate(bounds):
        match = re.fullmatch(
            r"PW_GRID\| Bounds ([123]) (-?\d{1,7}) (\d{1,7}) Points: ([1-9]\d{0,6})", line
        )
        if not match:
            raise ValueError
        axis, lo, hi, count = map(int, match.groups())
        if axis != i % 3 + 1 or lo != -(count // 2) or hi != lo + count - 1:
            raise ValueError
        if axis == 1:
            meshes.append([])
        if len(meshes) > 1 and count > meshes[-2][axis - 1]:
            raise ValueError
        meshes[-1].append(count)
    return meshes


def _controls(lines, point, dispersion):
    one = _grid_log._one
    decimal = _grid_log._decimal
    if (
        one(lines, "CP2K| version string: ") != f"CP2K version {VERSION}"
        or one(lines, "GLOBAL| Basis set file name ") != "BASIS_MOLOPT"
        or one(lines, "GLOBAL| Potential file name ") != "GTH_POTENTIALS"
        or one(lines, "SCF PARAMETERS Density guess: ") != "ATOMIC"
        or one(lines, "QS| Density plane wave grid type ") != "NON-SPHERICAL FULLSPACE"
        or one(lines, "DFT| XC density smoothing ") != "NONE"
        or one(lines, "DFT| XC derivatives ") != "PW"
        or one(lines, "DFT| Self-interaction correction (SIC) ") != "NO"
        or decimal(one(lines, "eps_scf: ")) != Decimal("1e-7")
        or decimal(one(lines, "QS| Density cutoff [a.u.]: ")) * 2 != point["cutoff_ry"]
        or decimal(one(lines, "QS| Relative density cutoff [a.u.]: ")) * 2 != point["rel_cutoff_ry"]
        or decimal(one(lines, "QS| Grid level progression factor: ")) != 3
    ):
        raise ValueError
    # Standard CP2K prints both the QS multigrid levels and the backing PW grids
    # in Hartree to one decimal. Check both, not just the input keywords.
    pw = [
        decimal(s.removeprefix("PW_GRID| Cutoff [a.u.] "))
        for s in lines
        if s.startswith("PW_GRID| Cutoff [a.u.] ")
    ]
    if len(pw) != 4:
        raise ValueError
    for i, value in enumerate(pw):
        prefix = "QS| " + ("Multi grid cutoff [a.u.]: " if i == 0 else "")
        echoed = decimal(one(lines, f"{prefix}{i + 1}) grid level "))
        if value != echoed or abs(value - Decimal(point["cutoff_ry"]) / (2 * 3**i)) > Decimal("0.05"):
            raise ValueError
    if dispersion:
        if lines.count(dispersion) != 1 or lines.count("vdW POTENTIAL| Zero Damping") != 1:
            raise ValueError
        for label, expected in (
            ("Cutoff Radius [Bohr]", "20"),
            ("s6 Scaling Factor", "1"),
            ("sr6 Scaling Factor", "1.217"),
            ("s8 Scaling Factor", "0.722"),
            ("Cutoff for CN calculation", "1e-6"),
        ):
            if decimal(one(lines, f"vdW POTENTIAL| {label}: ")) != Decimal(expected):
                raise ValueError
    elif any(s.startswith("vdW POTENTIAL|") for s in lines):
        raise ValueError


def inspect(point, deck, raw, source, *, local_stderr=None):
    """Require an independent complete ENERGY_FORCE text, never a reported summary."""
    name = point["folder"]
    digest = sha256(raw).hexdigest()
    if digest in {r["output_sha256"] for r in source["records"]}:
        raise ValueError(f"{name} 使用了原项目日志。基准 a 也必须在独立目录重新运行。")
    try:
        text = raw.decode("utf-8")
        if (
            re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]|\r(?!\n)", text)
            or text.count("\n") > 40000
            or any(len(row) > 4096 for row in text.split("\n"))
        ):
            raise ValueError
        lines = [" ".join(s.split()) for s in text.splitlines()]
        # Project jobs are run in input.inp; a transported deck can be staged
        # with another safe basename. Filenames alone never establish identity.
        basename = _grid_log._one(lines, "CP2K| Input file name ")
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}\.inp", basename) or (
            basename == "input.inp"
        ) != (local_stderr is not None):
            raise ValueError
    except (UnicodeError, ValueError):
        if local_stderr is not None:
            raise ValueError(f"{name} 未取得本机独立运行的标准输出。") from None
        raise ValueError(
            f"{name}/run.out 请使用独立运行 deck.inp 生成的完整 UTF-8 标准输出，勿用项目原日志。"
        ) from None
    proof, error = _grid_log.check_point(deck, raw, local_stderr or b"", VERSION)
    if not proof:
        raise ValueError(f"{name}/run.out 未通过。{error}")
    try:
        _controls(lines, point, source["dispersion"])
        orbitals = _orbitals(lines, deck, source["k_mesh"])
        indices = proof["evidence_lines"].copy()
        for field, prefix in (
            ("cutoff", "QS| Density cutoff [a.u.]:"),
            ("rel_cutoff", "QS| Relative density cutoff [a.u.]:"),
            ("eps_scf", "eps_scf: "),
            ("electrons", "Number of electrons: "),
            ("k_mesh", "BRILLOUIN| K-Point grid "),
        ):
            (indices[field],) = (i for i, s in enumerate(lines, 1) if s.startswith(prefix))
            if not indices["start"] < indices[field] < indices["history"]:
                raise ValueError
        iterations = [
            s.split() for s in lines[indices["history"] : indices["scf"] - 1] if s and s[0].isdigit()
        ]
        if (
            any(not step[1].endswith("/Diag.") for step in iterations)
            or len(iterations) != proof["scf_steps"]
            or not (Decimal(0) <= _grid_log._decimal(iterations[-1][-3]) <= Decimal("1e-7"))
        ):
            raise ValueError
        energy = _grid_log._decimal(proof["energy_eh_printed"])
        if abs(energy - _grid_log._decimal(_grid_log._one(lines, "Total energy: "))) > Decimal(
            "1e-8"
        ) or abs(energy - _grid_log._decimal(iterations[-1][-2])) > Decimal("1e-7"):
            raise ValueError
        forces = proof["force_vectors_eh_per_bohr"]
        norms = [math.hypot(*map(float, v)) for v in forces]
        maximum = max(norms)
        return {
            **point,
            "output_sha256": digest,
            "energy_printed": str(energy),
            "scf_steps": proof["scf_steps"],
            "evidence_lines": indices,
            "orbitals": orbitals,
            "pw_meshes": _mesh_dimensions(lines),
            "max_force": maximum,
            "max_atoms": [i for i, v in enumerate(norms, 1) if v == maximum],
            "forces_sha256": sha256("\n".join(" ".join(v) for v in forces).encode("ascii")).hexdigest(),
        }
    except (ValueError, IndexError, KeyError, ArithmeticError, TypeError):
        raise ValueError(
            f"{name}/run.out 的网格、轨道数、k 点表、色散或 SCF 参数无法核对。请原样运行该目录的 deck.inp。"
        ) from None
