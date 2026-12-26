"""Stricter than offline import: bind a full CP2K run to one member of one grid experiment."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal

from ._log import _ENERGY, _FATAL, _UNCONVERGED, _real, parse_cp2k_log

UNVERIFIED = "日志不完整或与本点的项目、网格、晶胞、原子顺序、方法或力表不符。"


def _one(lines, prefix):
    found = [line[len(prefix) :].strip() for line in lines if line.startswith(prefix)]
    if len(found) != 1:
        raise ValueError
    return found[0]


def _close(tokens, values, tolerance):
    return len(tokens) == len(values) and all(
        abs(_real(token) - value) <= tolerance for token, value in zip(tokens, values, strict=True)
    )


def _cell_vectors(deck):
    import numpy as np

    # Only the canonical three rows inside SUBSYS/CELL describe lattice axes.
    # In COORD, B and C name atoms and can occur any number of times.
    sections = ("&SUBSYS", "&CELL", "&END CELL", "&COORD", "&END COORD", "&END SUBSYS")
    if [s for s in deck if s.startswith(sections)] != list(sections):
        raise ValueError
    start = deck.index("&CELL")
    if (
        deck[start - 1] != "&SUBSYS"
        or deck[start + 1] != "PERIODIC XYZ"
        or deck[start + 5 : start + 8] != ["&END CELL", "&COORD", "UNIT angstrom"]
    ):
        raise ValueError
    vectors = {}
    for axis, row in zip("abc", deck[start + 2 : start + 5], strict=True):
        label, x, y, z = row.split()
        if label != axis.upper():
            raise ValueError
        vectors[axis] = list(map(_real, (x, y, z)))
    if np.dot(vectors["a"], np.cross(vectors["b"], vectors["c"])) <= 0:
        raise ValueError
    return vectors


def _structure(lines, deck, atoms):
    from molweave.chemistry.context import Z
    from molweave.chemistry.periodic import VALENCE

    for axis, target in _cell_vectors(deck).items():
        vector = _one(lines, f"CELL| Vector {axis} [angstrom]:").split()
        if (
            len(vector) != 6
            or vector[3:5] != [f"|{axis}|", "="]
            or not _close(vector[:3], target, 5.00001e-4)
            or not _close(vector[5:], [math.hypot(*target)], 5.001e-7)
        ):
            raise ValueError
    kinds = {}
    counts = Counter(a[0] for a in atoms)
    bases, potentials = [], []
    for line in lines:
        m = re.fullmatch(r"(\d+)\. Atomic kind: ([A-Za-z]+) Number of atoms: (\d+)", line)
        if m:
            key, element, count = m.groups()
            if key in kinds or element not in counts or counts[element] != int(count):
                raise ValueError
            kinds[key] = element
            bases.append(f"DZVP-MOLOPT-SR-GTH-q{VALENCE[element]}")
            potentials.append(f"GTH-PBE-q{VALENCE[element]}")
    if (
        set(kinds.values()) != set(counts)
        or len(kinds) != len(counts)
        or [s.removeprefix("Orbital Basis Set ") for s in lines if s.startswith("Orbital Basis Set ")]
        != bases
        or [
            s.removeprefix("GTH Potential information for ")
            for s in lines
            if s.startswith("GTH Potential information for ")
        ]
        != potentials
    ):
        raise ValueError
    header = "MODULE QUICKSTEP: ATOMIC COORDINATES IN ANGSTROM"
    if lines.count(header) != 1:
        raise ValueError
    start = lines.index(header) + 1
    if lines[start] != "Atom Kind Element X Y Z Z(eff) Mass":
        raise ValueError
    for i, (element, *position) in enumerate(atoms, 1):
        fields = lines[start + i].split()
        if (
            len(fields) != 9
            or fields[0] != str(i)
            or kinds[fields[1]] != element
            or fields[2] != element
            or fields[3] != str(Z[element])
            or not _close(fields[4:7], list(map(float, position)), 5.001e-7)
            or _real(fields[7]) != VALENCE[element]
            or _real(fields[8]) <= 0
        ):
            raise ValueError
    if not lines[start + len(atoms) + 1].startswith("SCF PARAMETERS "):
        raise ValueError


def _controls(lines, deck):
    # CP2K echoes the two MGRID energies in Hartree. Input uses Ry.
    for key, prefix in (
        ("CUTOFF", "QS| Density cutoff [a.u.]:"),
        ("REL_CUTOFF", "QS| Relative density cutoff [a.u.]:"),
    ):
        if _real(_one(lines, prefix)) * 2 != int(_one(deck, key + " ")):
            raise ValueError
    expected = {
        "GLOBAL| Project name ": _one(deck, "PROJECT "),
        "CELL| Periodicity ": "XYZ",
        "BRILLOUIN| K-point scheme ": "Monkhorst-Pack",
        "BRILLOUIN| K-Point grid ": _one(deck, "SCHEME MONKHORST-PACK "),
        "DFT| Number of spin states ": "1",
        "DFT| Spin restricted Kohn-Sham (RKS) calculation ": "RKS",
        "QS| Method: ": "GPW",
        "QS| Number of grid levels: ": "4",
        "max_scf: ": "120",
    }
    if any(_one(lines, key) != val for key, val in expected.items()):
        raise ValueError
    if _real(_one(lines, "eps_scf: ")) != 1e-7:
        raise ValueError
    functionals = [s for s in lines if re.fullmatch(r"FUNCTIONAL\| [\w+-]+:", s)]
    dispersion = [s for s in lines if s.startswith("vdW POTENTIAL| DFT-D")]
    if functionals != ["FUNCTIONAL| PBE:"]:
        raise ValueError
    if "TYPE DFTD3" in deck:
        if len(dispersion) != 1 or not re.fullmatch(
            r"vdW POTENTIAL\| DFT-D3(?: \(Version [\d.]+\))?", dispersion[0]
        ):
            raise ValueError
    elif dispersion:
        raise ValueError


def _decimal(token):
    # Preserve the digits actually printed by CP2K when subtracting nearly equal totals.
    _real(token)
    value = Decimal(token.lower().replace("d", "e"))
    if not -350 <= value.as_tuple().exponent <= 10:
        raise ValueError
    return value


def _stamp(line, marker):
    text = line.partition(marker)[2].strip()
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?", text):
        raise ValueError
    return datetime.fromisoformat(text)


def _forces(lines, count):
    # parse_cp2k_log has already checked numbering, |f| and component finiteness.
    block = [s[7:].split() for s in lines if s.startswith("FORCES|")]
    if (
        len(block) != count + 4
        or block[1] != ["Atom", "x", "y", "z", "|f|"]
        or block[-2][0] != "Sum"
        or block[-1][:3] != ["Total", "atomic", "force"]
    ):
        raise ValueError
    vectors = [[_decimal(t) for t in row[1:4]] for row in block[2:-2]]
    total = list(map(_decimal, block[-2][1:]))
    for axis, values in enumerate(zip(*vectors, strict=True)):
        rounding = sum(10.0 ** v.as_tuple().exponent for v in (*values, total[axis]) if v) * 0.5
        if abs(math.fsum(map(float, values)) - float(total[axis])) > rounding + 1e-14:
            raise ValueError
    if not math.isclose(math.hypot(*total), _real(block[-1][3]), rel_tol=2e-8, abs_tol=1e-14):
        raise ValueError
    return [[str(v) for v in row] for row in vectors]


def check_point(payload, log, diag, version):
    """Only return usable physics after the full local record passes independent checks."""
    try:
        text = log.decode("utf-8")
        if any(
            _FATAL.search(line.strip()) or _UNCONVERGED.search(line)
            for line in diag.decode("utf-8", "replace").splitlines()
        ):
            return None, "标准错误输出提示异常终止或 SCF 未收敛。"
        parsed = parse_cp2k_log(text)
        if parsed.get("scf_converged") is False:
            return None, "SCF 未收敛，未采纳本点能量和力。"
        if (
            parsed["status"] != "success"
            or parsed.get("scf_converged") is not True
            or not parsed.get("normal_termination")
            or parsed.get("run_type") != "ENERGY_FORCE"
            or not parsed.get("version")
            or parsed.get("charge") != 0
            or parsed.get("multiplicity") != 1
            or not 1 <= parsed.get("scf_steps", 0) <= 120
            or not parsed.get("scf_history_eh")
            or not {"start", "atom_count", "scf_start", "forces"} <= parsed["evidence_lines"].keys()
        ):
            return None, "未能核实单次 ENERGY_FORCE 的正常结束、SCF 历程和完整原子力。"
        if version and version != parsed["version"]:
            return None, "批次内的 CP2K 版本不一致。"
        raw = text.splitlines()
        indices = parsed["evidence_lines"]
        # The grid recipe uses diagonalization with EPS_SCF 1e-7. A success
        # banner alone should not override a contradictory final iteration.
        iterations = [
            row.split()
            for row in raw[indices["history"] : indices["scf"] - 1]
            if row.strip() and row.strip()[0].isdigit()
        ]
        if not 0 <= _real(iterations[-1][-3]) <= 1e-7:
            return None, "最后一步电子密度变化未达到 EPS_SCF，不能采用本点。"
        if _stamp(raw[indices["end"] - 1], "PROGRAM ENDED AT") < _stamp(
            raw[indices["start"] - 1], "PROGRAM STARTED AT"
        ):
            raise ValueError
        lines = [" ".join(s.split()) for s in raw if s.strip()]
        deck = [" ".join(s.split()) for s in payload.decode("ascii").splitlines() if s.strip()]
        atoms = [s.split() for s in deck[deck.index("UNIT angstrom") + 1 : deck.index("&END COORD")]]
        if parsed["atom_count"] != len(atoms):
            return None, "输出原子数与输入不符。"
        _controls(lines, deck)
        _structure(lines, deck, atoms)
        energy = _decimal(_ENERGY.fullmatch(raw[indices["energy"] - 1].strip())[1])
        if (
            abs(float(energy) - _real(_one(lines, "Total energy: "))) > 1e-8
            or abs(float(energy) - parsed["scf_history_eh"][-1]) > 1e-7
        ):
            return None, "SCF 总能与 FORCE_EVAL 总能不一致。"
        forces = _forces(lines, len(atoms))
        if _one(lines, "The number of warnings for this run is :") != "0":
            return None, "CP2K 报告警告，请先核对原始日志。"
        return {
            "version": parsed["version"],
            "scf_converged": True,
            "normal_termination": True,
            "energy_eh_printed": str(energy),
            "force_vectors_eh_per_bohr": forces,
            "scf_steps": parsed["scf_steps"],
            "evidence_lines": parsed["evidence_lines"],
        }, ""
    except (ArithmeticError, ValueError, IndexError, KeyError, TypeError, AttributeError):
        return None, UNVERIFIED
