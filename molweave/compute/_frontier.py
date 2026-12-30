"""Offline verification of a single restricted SCF and its signed frontier fields."""

import json
import math
import re
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _difference as ao
from . import _frontier_worker as worker
from . import _process, _water
from ._frontier_worker import SIZE, digest, encode, require
from ._li_pbe0 import _close, _iteration

EV_PER_EH = 27.211386245981
# PySCF 2.15.0 real spherical shells. Same 9-significant-digit fingerprint
# of normalized exponents and coefficients as the density verifier.
_BASIS = {
    "STO-3G": {
        "H": "16ad8bd7e885a095fb23011dd5cec22415d4e85a8e5353bef711b8190a8f9cd7",
        "C": "4d67394763f6b3719ec94c592280c02191ca18def00cc92ff53ab1b872d1d615",
        "N": "f12553bf152d1bfcde5788da06272931733422b154eb2c28ef5cc971a5ebc5a5",
        "O": "7568897d0f1de1a8d6e3190dc9b334f41d58052aa851e749b528f498cea55163",
        "F": "fff2a4af7f3120dc6659dd62823c8eaa38353ea745cc43119d50c9c2d4506460",
    },
    "def2-SVP": {
        "H": "0646d31c0125ae72e80a7ac1db3198d5a4101b1e0c470e902c52b71d7d6ce316",
        "C": "75380abd472a0c4f87a6fb1154dd95bad2e1716173900732a679d421e102b90e",
        "N": "09c581649e5ab455c35927d9c3857d43716e019c7306aa5a77103ef24f775b0f",
        "O": "7fd83f3370124fe0dac990534e806e0de1a5959c21073080ebe5ef036546565b",
        "F": "57cc7e1ba31295220585a1fb24ed4a736eeb2ff35cc62f20c47be0d6b36352c5",
        "Li": "e55f9e3207aec5488b912c4e65b133856cc44ba61c7a475b7f00299b464eaea2",
    },
}
_KEYS = {
    "schema",
    "input_sha256",
    "run_id",
    "versions",
    "converged",
    "energy_eh",
    "cycles",
    "scf_history_eh",
    "scf_log_sha256",
    "grid_points",
    "trace_ds",
    "occupations",
    "orbital_eh",
    "shells",
    "coefficients",
    "fock",
    "cubes",
}


def _transcript(data, record, raw, log):
    history = record["scf_history_eh"]
    require(type(history) is list)
    require(type(record["cycles"]) is int and 1 <= len(history) == record["cycles"] <= 80)
    require(all(map(ao._numeric, history)) and ao._numeric(record["energy_eh"]))
    require(re.fullmatch(rb"[\x20-\x7e\n]+", log))
    *lines, footer, end = log.decode("ascii").split("\n")
    require(not end and footer == "result_sha256=" + digest(raw))
    require(digest(("\n".join(lines) + "\n").encode()) == record["scf_log_sha256"])
    settings = [
        "method = " + data["reference"],
        "SCF conv_tol = 1e-10",
        "SCF max_cycles = 80",
        "direct_scf = True",
    ]
    if data["reference"] == "RKS":
        settings += [
            "XC library pyscf.dft.libxc version " + record["versions"]["libxc"],
            "XC functionals = PBE0",
        ]
        require(type(record["grid_points"]) is int and 0 < record["grid_points"] < 2_000_000)
    else:
        require(record["grid_points"] is None)
    k = len(settings)
    require(lines[:k] == settings and len(lines) == k + len(history) + 3)
    initial = re.fullmatch(r"init E= +(\S+)", lines[k])
    require(initial and math.isfinite(float(initial[1])))
    previous = float(initial[1])
    for i, energy in enumerate(history, 1):
        de, gradient = _iteration(lines[k + i], str(i), energy, previous)
        previous = energy
    require(de <= 1e-10 and gradient <= 1e-5)
    energy = record["energy_eh"]
    de, gradient = _iteration(lines[-2], None, energy, history[-1])
    require(de <= 1e-8 and gradient <= 1e-4)
    final = re.fullmatch(r"converged SCF energy = (\S+)", lines[-1])
    require(final and _close(final[1], energy))


def _matrices(data, record, energies):
    import numpy as np

    n = data["basis_functions"]
    ao._check_shells(data, record["shells"], expected=_BASIS[data["basis"]])
    c, fock = (ao._unpack(record[key], n) for key in ("coefficients", "fock"))
    require(all(np.max(abs(m)) < 1e6 for m in (c, fock)))
    s = ao._overlap(data, record["shells"])
    require(np.max(abs(fock - fock.T)) < 1e-9)
    require(np.max(abs(c.T @ s @ c - np.eye(n))) < 1e-7)
    require(np.max(abs(fock @ c - (s @ c) * energies)) < 1e-7)
    dm = (c * record["occupations"]) @ c.T
    trace = _water.check_matrices(dm, s, n, data["electrons"])
    require(ao._numeric(record["trace_ds"]) and abs(record["trace_ds"] - trace) < 1e-7)
    return c


def _fields(data, record, files, c):
    import numpy as np

    indices = worker.indices(data)
    hashes = {name: digest(files[name]) for _, _, name in indices}
    require(hashes == record["cubes"])
    binding = digest(encode({k: v for k, v in record.items() if k != "cubes"}))
    fields = np.empty((len(indices), SIZE, SIZE, SIZE))
    for field, (i, label, name) in zip(fields, indices, strict=True):
        raw = files[name]
        header = worker.header(data, i, label, binding)
        require(raw.startswith(header))
        values = np.fromstring(raw[len(header) :], sep=" ")
        require(values.size == SIZE**3 and np.isfinite(values).all())
        require(worker.cube(data, i, label, binding, values) == raw)
        field[:] = values.reshape(field.shape)
    centers, origin, step = worker.grid(data)
    axes = np.array(origin)[:, None] + np.arange(SIZE) * np.array(step)[:, None]
    columns = c[:, [i - 1 for i, _, _ in indices]]
    # Independent of PySCF and its native AO evaluator. Keep only four x planes.
    for first, block in ao._ao_slabs(data["atoms"], record["shells"], centers, axes, c.shape[0]):
        expected = columns.T @ block.reshape(c.shape[0], -1)
        actual = fields[:, first : first + 4].reshape(expected.shape)
        require(np.max(abs(expected - actual)) < 1e-9)
    return fields


def verify_scf(data, rid, files, *, extra_keys=()):
    require(files["job.json"] == encode(data) and files["run.txt"] == rid.encode("ascii"))
    require(files["geometry.xyz"] == worker.xyz(data["atoms"]))
    raw = files["done.json"]
    record = json.loads(raw)
    require(
        record.keys() == _KEYS.union(extra_keys)
        and encode(record) == raw
        and record["converged"] is True
    )
    require(record["schema"] == data["schema"] and record["run_id"] == rid)
    require(record["input_sha256"] == digest(encode(data)))
    versions = record["versions"]
    require(
        versions.keys() == {"pyscf", "numpy", "scipy", "libxc"}
        and versions["pyscf"] == data["pyscf_version"]
    )
    require(all(re.fullmatch(r"\d{1,4}(?:\.\d{1,4}){1,3}", v) for v in versions.values()))
    _transcript(data, record, raw, files["output.log"])
    n, h = data["basis_functions"], data["electrons"] // 2
    require(1 <= h < n and encode(record["occupations"]) == encode([2.0] * h + [0.0] * (n - h)))
    energies = record["orbital_eh"]
    require(len(energies) == n and all(map(ao._numeric, energies)) and sorted(energies) == energies)
    require(max(map(abs, energies)) < 1e5)
    return record, _matrices(data, record, energies)


def verify(data, rid, files, *, viewer=False):
    """No engine needed. Check transcript, occupation, eigenproblem and all grid values."""
    import numpy as np

    record, c = verify_scf(data, rid, files)
    n, h = data["basis_functions"], data["electrons"] // 2
    energies = record["orbital_eh"]
    fields = _fields(data, record, files, c)
    levels = [
        {"index": i, "occupation": 2 if i <= h else 0, "energy_eh": e, "energy_ev": e * EV_PER_EH}
        for i, e in enumerate(energies, 1)
    ]
    gap = energies[h] - energies[h - 1]
    orbitals = []
    warnings = []
    for field, (i, label, name) in zip(fields, worker.indices(data), strict=True):
        meta = dict(
            levels[i - 1],
            label=label,
            min=float(field.min()),
            max=float(field.max()),
            cube_sha256=digest(files[name]),
        )
        peak = np.max(abs(field))
        require(peak > 0)
        edge = max(np.max(abs(np.take(field, [0, -1], axis=a))) for a in range(3))
        if edge > 0.01 * peak:
            warnings.append(f"{label} 盒面振幅绝对值超过盒内峰值的 1%，边界可能截断轨道尾部。")
        if viewer:
            meta["values_b64"] = _water.pack(field)
        orbitals.append(meta)
    # Include a degenerate partner just beyond either end of the sampled window.
    for i in range(max(1, h - 2), min(n, h + 3)):
        if (energies[i] - energies[i - 1]) * EV_PER_EH <= 0.01:
            warnings.append(f"轨道 {i}、{i + 1} 的能量相差不超过 0.01 eV，近简并时单条图形可能改变。")
    if energies[h] >= 0:
        warnings.append("LUMO 能量非负，尤其要核查弥散基函数和基组敏感性，不宜据此判断电子束缚。")
    return {
        "total_energy_eh": record["energy_eh"],
        "cycles": record["cycles"],
        "homo": h,
        "lumo": h + 1,
        "gap_eh": gap,
        "gap_ev": gap * EV_PER_EH,
        "levels": levels,
        "orbitals": orbitals,
        "warnings": warnings,
        "versions": record["versions"],
        "grid_points": record["grid_points"],
        "ev_per_eh": EV_PER_EH,
    }


def limits(data):
    return {
        "job.json": 16384,
        "run.txt": 12,
        "geometry.xyz": 8192,
        "done.json": 2 * 1024**2,
        "output.log": 65536,
        **{name: 3 * 1024**2 for _, _, name in worker.indices(data)},
    }


def execute(data, rid, *, cancelled, deadline):
    return execute_field(data, rid, "pyscf-frontier", limits(data), cancelled, deadline)


def execute_field(data, rid, engine, bounds, cancelled, deadline, *, progress=None):
    files = {
        "job.json": encode(data),
        "run.txt": rid.encode("ascii"),
        "geometry.xyz": worker.xyz(data["atoms"]),
    }
    with TemporaryDirectory(prefix=f"mw-{engine}-") as directory:
        root = Path(directory)
        for name, content in files.items():
            (root / name).write_bytes(content)

        def poll():
            if progress:
                # A fixed worker writes one byte before each new point.
                marker = root / "progress"
                if marker.is_file():
                    progress(marker.stat().st_size)
            return cancelled()

        log, _, error = _process.execute(
            engine,
            _process.executable("pyscf"),
            root,
            deadline,
            cancelled=poll if progress else cancelled,
        )
        if error:
            raise RuntimeError(error)
        if cancelled() or time.monotonic() >= deadline:
            raise RuntimeError("计算任务已取消或超时。")
        files["output.log"] = log
        for name, limit in bounds.items():
            if name != "output.log":
                path = root / name
                require(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit)
                if name in files:
                    require(path.read_bytes() == files[name])
                else:
                    files[name] = path.read_bytes()
            require(0 < len(files[name]) <= limit)
    return files
