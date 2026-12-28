"""Offline validation of same-run counterpoise matrices, SCF records and signed CUBE."""

import base64
import json
import math
import re
import warnings
from hashlib import sha256

from . import _water as water
from . import _worker
from ._common import MAX_LOG, valid_id
from ._water import GRID, encode, require

# Element shell order, exponents and normalized radial coefficients, rounded to
# nine significant figures for cross-platform PySCF 2.15.0 basis identification.
_SHELLS = {
    "STO-3G": "1413d829ea3bc94f35e9eb29f1e8d0e29bdc404f570338b6d513cb15e9ca7981",
    "def2-SVP": "46d4fcb696f26085760b2b9876894e61668e1b26a6b5809cb9f6be866b69e118",
}
_LI_CP_SHELLS = {
    "Li": "e55f9e3207aec5488b912c4e65b133856cc44ba61c7a475b7f00299b464eaea2",
    "C": "75380abd472a0c4f87a6fb1154dd95bad2e1716173900732a679d421e102b90e",
}


def _numeric(value):
    return type(value) is float and math.isfinite(value)


def _unpack(string, n):
    import numpy as np

    require(isinstance(string, str) and len(string) == 4 * ((8 * n * n + 2) // 3))
    raw = base64.b64decode(string, validate=True)
    return np.frombuffer(raw, dtype="<f8").astype(np.float64, copy=False).reshape(n, n)


def _overlap(job, shells):
    """Integrate the normalized contracted s/p/d basis, independently of libcint.

    After the Gaussian product theorem each axis has polynomial degree <= 4,
    so three Gauss-Hermite nodes give the exact moment to floating precision.
    """
    import numpy as np

    third = 1 / math.sqrt(12)
    # Each term is x power, y power, z power, relative coefficient.
    polynomials = (
        [[(0, 0, 0, 1)]],
        [[(1, 0, 0, 1)], [(0, 1, 0, 1)], [(0, 0, 1, 1)]],
        [
            [(1, 1, 0, 1)],
            [(0, 1, 1, 1)],
            [(0, 0, 2, 2 * third), (2, 0, 0, -third), (0, 2, 0, -third)],
            [(1, 0, 1, 1)],
            [(2, 0, 0, 0.5), (0, 2, 0, -0.5)],
        ],
    )
    coords, _, _ = water.geometry(job)
    ao = 0
    terms = []
    for (symbol, _), center in zip(job["atoms"], coords, strict=True):
        for order, exps, coeff in shells[symbol]:
            scale = math.sqrt((1, 3, 15)[order] / (4 * math.pi))
            for polynomial in polynomials[order]:
                for x, y, z, weight in polynomial:
                    for exp, c in zip(exps, coeff, strict=True):
                        terms.append((ao, exp, center, (x, y, z), weight * scale * c))
                ao += 1
    ids, exp, centers, powers, weights = map(np.asarray, zip(*terms))
    contraction = np.zeros((len(ids), ao))
    contraction[np.arange(len(ids)), ids] = weights
    width = exp[:, None] + exp
    spread = np.sqrt(1.5 / width)
    product = (np.pi / width) ** 1.5
    for center, power in zip(centers.T, powers.T, strict=True):
        distance = center - center[:, None]
        shift = distance * exp / width
        product *= np.exp(-(distance**2) * exp[:, None] * exp / width)
        moments = 0
        for displacement, weight in ((-spread, 1), (0, 4), (spread, 1)):
            left = (shift + displacement) ** power[:, None]
            moments = moments + weight * left * left.T
        product *= moments / 6
    return contraction.T @ product @ contraction


def _matrix(job, evidence):
    """Rebuild ΔD from full-basis records, never from the own-basis energies."""
    import numpy as np

    data = evidence["calculation"]
    rows = evidence["matrices"]
    require(isinstance(rows, list) and isinstance(data["steps"], list))
    _, reference, _, _ = water.LEVELS[job["method"]]
    full = None
    for (label, active, ghost), record, step in zip(water.steps(job), rows, data["steps"], strict=True):
        charge, ne, n = water.state(job, active, ghost)
        expected = {
            "label": label,
            "energy_eh": step["energy_eh"],
            "active": active,
            "converged": True,
            "ghost_basis": ghost,
            "electrons": ne,
            "basis_functions": n,
            "reference": reference,
        }
        if "cp_fragments" in job:
            require(type(step["grid_points"]) is int and step["grid_points"] > 0)
            expected.update(charge=charge, multiplicity=1, grid_points=step["grid_points"])
        if label == "system":
            require(
                _numeric(step["homo_eh"])
                and _numeric(step["lumo_eh"])
                and step["homo_eh"] <= step["lumo_eh"]
            )
            expected.update(homo_eh=step["homo_eh"], lumo_eh=step["lumo_eh"])
            require(encode(data["scf_history_eh"]) == encode(record["history_eh"]))
        require(_numeric(step["energy_eh"]) and encode(step) == encode(expected))
        history = record["history_eh"]
        require(isinstance(history, list) and 1 <= len(history) <= 80 and all(map(_numeric, history)))
        require(len(history) == 1 or abs(history[-1] - history[-2]) < 1e-10)
        require(abs(history[-1] - step["energy_eh"]) < 1e-8)
        require(
            record.keys()
            == {
                "label",
                "charge",
                "spin",
                "electrons",
                "trace_ds",
                "trace_residual",
                "history_eh",
                "density",
            }
            | (set() if ghost else {"overlap"})
        )
        require(
            record["label"] == label
            and encode([record["charge"], record["spin"], record["electrons"]])
            == encode([charge, 0, ne])
        )
        dm = _unpack(record["density"], n)
        s = full if ghost else _unpack(record["overlap"], n)
        integral = water.check_matrices(dm, s, n, ne)
        require(
            _numeric(record["trace_ds"])
            and _numeric(record["trace_residual"])
            and abs(record["trace_ds"] - integral) < 1e-10
            and abs(record["trace_residual"] - (integral - ne)) < 1e-10
        )
        if label == "system":
            full = s
            delta = dm.copy()
            _check_shells(job, evidence["shells"])
            require(np.allclose(full, _overlap(job, evidence["shells"]), rtol=0, atol=5e-11))
            require(np.linalg.eigvalsh(full)[0] > 1e-10)
            per_atom = water.AO_COUNT[job["method"]]
            centers = np.repeat(
                np.arange(1, len(job["atoms"]) + 1), [per_atom[e] for e, _ in job["atoms"]]
            )
        elif ghost:
            delta -= dm
        else:
            keep = np.isin(centers, active)
            require(np.allclose(s, full[np.ix_(keep, keep)], rtol=0, atol=1e-12))
    residual = water.trace(delta, full)
    reported = evidence["grid"]["trace_delta"]
    require(_numeric(reported) and abs(residual) < 1e-7 and abs(residual - reported) < 1e-10)
    return delta


def _transcript(job, evidence, log, digest):
    from ._li_pbe0 import _close, _iteration

    data = evidence["calculation"]
    versions = data["versions"]
    dft = job["method"] == "PBE0"
    require(versions.keys() == {"pyscf", "numpy", "scipy"} | ({"libxc"} if dft else set()))
    require(all(re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,31}", v) for v in versions.values()))
    require(versions["pyscf"] == "2.15.0")
    header = {"versions": versions, "threads": 1, "steps": []}
    if dft:
        header.update(grid_level=3, xc="PBE0")
    require(data.keys() == header.keys() | {"cube_fields", "scf_history_eh"})
    require(
        encode({k: data[k] for k in header if k != "steps"})
        == encode({k: v for k, v in header.items() if k != "steps"})
    )
    lines = log.decode("utf-8").split("\n")
    require(encode(json.loads(lines[0])) == encode(header))
    pos = 1
    for step, record in zip(data["steps"], evidence["matrices"], strict=True):
        label = step["label"]
        start = f"{label} {job['basis']} active={step['active']} ghost={step['ghost_basis']} charge={record['charge']} mult=1"
        require(lines[pos : pos + 2] == ["", start])
        pos += 2
        end = next(i for i in range(pos, len(lines)) if lines[i].startswith("{"))
        require(encode(json.loads(lines[end])) == encode(step))
        native = lines[pos:end]
        pos = end + 1
        options = {
            "method": step["reference"],
            "SCF conv_tol": "1e-10",
            "SCF max_cycles": "80",
            "direct_scf": "True",
        }
        if dft:
            options["XC functionals"] = "PBE0"
            require(native.count("XC library pyscf.dft.libxc version " + versions["libxc"]) == 1)
        else:
            require(not any("XC functionals" in line for line in native))
        for k, v in options.items():
            require([line for line in native if line.startswith(k + " = ")] == [f"{k} = {v}"])
        require(not any("not converged" in line.lower() for line in native))
        cycles = [line for line in native if line.startswith("cycle=")]
        history = record["history_eh"]
        for i, (line, energy) in enumerate(zip(cycles, history, strict=True)):
            de, grad = _iteration(line, str(i + 1), energy, history[i - 1] if i else None)
        require(de <= 1e-10 and grad <= 1e-5)
        require(sum(line.startswith("Extra cycle") for line in native) == 1)
        _iteration(native[-2], None, step["energy_eh"], history[-1])
        final = re.fullmatch(r"converged SCF energy = (\S+)", native[-1])
        require(final and _close(final[1], step["energy_eh"]))
        require(sum("converged SCF energy" in line for line in native) == 1)
        if label == "system":
            pair = re.fullmatch(r"\s*HOMO = (\S+)\s+LUMO = (\S+).*", native[-3])
            require(pair and _close(pair[1], step["homo_eh"]) and _close(pair[2], step["lumo_eh"]))
    require(lines[pos:] == ["difference_evidence_sha256=" + digest, ""])


def _check_shells(job, shells, *, expected=None):
    require(shells.keys() == {e for e, _ in job["atoms"]})
    rounded = {}
    for element, rows in shells.items():
        require(isinstance(rows, list) and 1 <= len(rows) <= 6)
        rounded[element] = []
        for order, exponents, coeff in rows:
            require(type(order) is int and order in (0, 1, 2))
            require(
                isinstance(exponents, list)
                and isinstance(coeff, list)
                and 1 <= len(coeff) == len(exponents) <= 5
            )
            require(all(map(_numeric, exponents + coeff)))
            rounded[element].append(
                [order, [format(x, ".9g") for x in exponents], [format(x, ".9g") for x in coeff]]
            )
    if expected is not None:
        for element, rows in rounded.items():
            require(sha256(encode({element: rows}).rstrip()).hexdigest() == expected[element])
        return
    if "cp_fragments" in job:
        for element, digest in _LI_CP_SHELLS.items():
            if element in rounded:
                require(sha256(encode({element: rounded.pop(element)}).rstrip()).hexdigest() == digest)
    require(sha256(encode(rounded).rstrip()).hexdigest() == _SHELLS[job["basis"]])


def _shell_factors(atoms, centers, shells, axes):
    """Normalized primitives at x, y, z coordinates in bohr, prior to contraction."""
    import numpy as np

    for (element, _), center in zip(atoms, centers, strict=True):
        displacements = axes - np.array(center)[:, None]
        for order, exp, coeff in shells[element]:
            factors = np.exp(-np.asarray(exp)[:, None, None] * displacements**2)
            factors[:, 0] *= np.asarray(coeff)[:, None] * math.sqrt((1, 3, 15)[order] / (4 * math.pi))
            yield order, displacements, factors


def _fill_shell(ao, offset, order, radial, a, b, c):
    """Real spherical functions in PySCF order for one contracted s, p or d shell."""
    if order == 0:
        ao[offset] = radial
    elif order == 1:
        ao[offset : offset + 3] = [radial * v for v in (a, b, c)]
    else:
        for j, poly in enumerate(
            (
                a * b,
                b * c,
                (2 * c * c - a * a - b * b) / math.sqrt(12),
                a * c,
                (a * a - b * b) / 2,
            )
        ):
            ao[offset + j] = radial * poly
    return offset + 2 * order + 1


def _contract(ao, delta):
    import numpy as np

    flat = ao.reshape(ao.shape[0], -1)
    return np.einsum("ij,ij->j", flat, delta @ flat).reshape(ao.shape[1:])


def _ao_slabs(atoms, shells, coords, axes, n):
    """Real spherical AO expansion shared by density and orbital verification."""
    import numpy as np

    # Reuse the three sets of one-dimensional factors for every grid slab.
    terms = list(_shell_factors(atoms, coords, shells, axes))
    size = axes.shape[1]
    for first in range(0, size, 4):
        ao = np.empty((n, min(4, size - first), size, size), dtype=float)
        offset = 0
        for order, (x, y, z), factors in terms:
            a = x[first : first + 4, None, None]
            b = y[None, :, None]
            c = z[None, None, :]
            radial = 0
            for fx, fy, fz in factors:
                radial = (
                    radial + fx[first : first + 4, None, None] * fy[None, :, None] * fz[None, None, :]
                )
            offset = _fill_shell(ao, offset, order, radial, a, b, c)
        require(offset == n)
        yield first, ao


def _reconstruct(job, shells, delta):
    """Independent real spherical AO expansion on the whole grid, using only NumPy."""
    import numpy as np

    coords, origin, step = water.geometry(job)
    axes = np.array(origin)[:, None] + np.arange(GRID) * np.array(step)[:, None]
    values = np.empty((GRID, GRID, GRID), dtype=float)
    for first, ao in _ao_slabs(job["atoms"], shells, coords, axes, delta.shape[0]):
        values[first : first + 4] = _contract(ao, delta)
    return values


def _line_values(job, shells, delta, line):
    """Evaluate χ(r)ᵀ ΔD χ(r) at the physical coordinates, independent of CUBE spacing."""
    import numpy as np

    atoms = job["atoms"]
    start, end = (atoms[i - 1][1] for i in line)
    xyz = np.linspace(start, end, 201, dtype=np.float64)
    centers, _, _ = water.geometry(job)
    ao = np.empty((delta.shape[0], len(xyz)), dtype=np.float64)
    offset = 0
    for order, displacements, factors in _shell_factors(atoms, centers, shells, xyz.T / water.BOHR):
        # The three factors belong to the same point, not a Cartesian product.
        radial = (factors[:, 0] * factors[:, 1] * factors[:, 2]).sum(axis=0)
        offset = _fill_shell(ao, offset, order, radial, *displacements)
    require(offset == delta.shape[0])
    values = _contract(ao, delta)
    require(values.shape == (201,) and values.dtype == np.float64 and np.isfinite(values).all())
    return values


def _grid(job, digest, cube, delta, shells):
    import numpy as np

    header = water.header(job, digest)
    require(cube.startswith(header) and cube.endswith(b"\n"))
    body = cube[len(header) :]
    require(body.count(b"\n") == GRID * GRID * ((GRID + 5) // 6))
    require(not body.translate(None, b"0123456789+-E. \n"))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        values = np.fromstring(body, dtype=np.float64, sep=" ")
    require(values.size == GRID**3 and np.isfinite(values).all() and values.min() < 0 < values.max())
    values = values.reshape((GRID,) * 3)
    # The complete field, including both signs, is bound to the archived AO matrices.
    rebuilt = _reconstruct(job, shells, delta)
    require(np.allclose(values, rebuilt, atol=1e-10, rtol=1e-9))
    return values


def _previews(evidence, previews):
    fields = evidence["calculation"]["cube_fields"]
    require(fields.keys() == previews.keys() == evidence["preview_sha256"].keys())
    require(fields.keys() <= {"density", "homo"})
    if evidence["schema"] == "molweave.li-cp-density.v1":
        require(fields.keys() == {"density", "homo"})
    for key, content in previews.items():
        expected = {"unit": "e/bohr³", "shape": [49] * 3}
        if key == "homo":
            expected.update(
                unit="bohr^(-3/2)", orbital=evidence["calculation"]["steps"][0]["electrons"] // 2
            )
        require(encode(fields[key]) == encode(expected))
        require(isinstance(content, bytes) and 0 < len(content) <= 4 * 1024**2)
        require(evidence["preview_sha256"][key] == sha256(content).hexdigest())


def validate(payload, log, raw, cube, previews, *, line=None):
    """Validate process output before storage and rebuild the exact canonical result."""
    from . import _run

    require(
        all(
            isinstance(x, bytes) and 0 < len(x) <= limit
            for x, limit in ((log, MAX_LOG), (raw, 8 * 1024**2), (cube, 8 * 1024**2))
        )
    )
    job = json.loads(payload)
    if job.get("plan_id") == _worker.LI_CP_ID:
        _worker.validate_li_cp(job)
    else:
        water.validate_job(job)
    if line is not None:
        require(
            type(line) is tuple
            and len(line) == 2
            and all(type(i) is int and 1 <= i <= len(job["atoms"]) for i in line)
            and line[0] != line[1]
        )
    evidence = json.loads(raw)
    require(
        raw == encode(evidence)
        and evidence.keys()
        == {
            "schema",
            "input_sha256",
            "calculation",
            "grid",
            "matrix_format",
            "shells",
            "matrices",
            "preview_sha256",
        }
    )
    digest = sha256(payload).hexdigest()
    require(
        evidence["input_sha256"] == digest
        and evidence["schema"] == water.schema(job)
        and evidence["matrix_format"] == water.MATRIX_FORMAT
    )
    info = evidence["grid"]
    require(encode(info) == encode(water.summary(job, sha256(cube).hexdigest(), info["trace_delta"])))
    sid = job["density_difference"]["system_id"]
    evidence_hash = sha256(raw).hexdigest()
    _previews(evidence, previews)
    delta = _matrix(job, evidence)
    _transcript(job, evidence, log, evidence_hash)
    values = _grid(job, digest, cube, delta, evidence["shells"])
    result = _run._open_result(sid, job, evidence["calculation"])
    result.update(
        density_difference=dict(info, evidence_sha256=evidence_hash),
        input_sha256=digest,
        output_sha256=sha256(log).hexdigest(),
        job_label=sid + "-pyscf",
    )
    field = {
        "values": values,
        "origin_bohr": info["origin_bohr"],
        "step_bohr": info["step_bohr"],
        "bohr_angstrom": info["bohr_angstrom"],
    }
    if line is not None:
        field["line_values"] = _line_values(job, evidence["shells"], delta, line)
    return result, field


def verify_density_difference(
    project: dict,
    plan: dict,
    *,
    system_id: str,
    files: dict[str, bytes],
    line: tuple[int, int] | None = None,
) -> dict:
    """Verify offline. An optional one-based atom pair adds 201 direct samples, endpoints included."""
    from . import _run

    try:
        sid = valid_id(system_id)
        require(
            plan["id"] in ("hf-sto3g", "pbe0-svp", _worker.LI_CP_ID) and plan["system_ids"] == [sid]
        )
        structures = _run._structures(project, plan, "pyscf")
        ((_, stem, payload),) = _run._open_jobs(project, plan, structures)
        require((plan["id"] == _worker.LI_CP_ID or structures[sid][3]) and isinstance(files, dict))
        require(files[stem + "-job.json"] == payload)
        allowed = {
            stem + ext
            for ext in (
                "-job.json",
                ".out",
                "-result.json",
                "-difference.cube",
                "-difference.json",
                "-density.cube",
                "-homo.cube",
                "-stderr.txt",
            )
        }
        require(files.keys() <= allowed and all(isinstance(v, bytes) for v in files.values()))
        previews = {
            key: files[stem + "-" + key + ".cube"]
            for key in ("density", "homo")
            if stem + "-" + key + ".cube" in files
        }
        result, field = validate(
            payload,
            files[stem + ".out"],
            files[stem + "-difference.json"],
            files[stem + "-difference.cube"],
            previews,
            line=line,
        )
        require(files[stem + "-result.json"] == _run._json(result))
        return field
    except (
        ValueError,
        TypeError,
        ArithmeticError,
        IndexError,
        KeyError,
        AttributeError,
        RecursionError,
        StopIteration,
        Warning,
    ) as exc:
        raise ValueError(
            "差分电子密度与原始体系、参考片段、SCF 记录、全簇基组矩阵或 CUBE 不符，请核对文件或重新授权计算。"
        ) from exc
