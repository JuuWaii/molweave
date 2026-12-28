"""Recheck a paired ESP run and measure its density crossings without PySCF."""

import re

from . import _difference as ao
from . import _esp_worker as worker
from . import _frontier
from ._esp_worker import BOHR, FIELDS, ISO, LIMIT, SIZE, digest, encode, require


def limits(data):
    return {
        "job.json": 16384,
        "run.txt": 12,
        "geometry.xyz": 8192,
        "done.json": 2 * 1024**2,
        "output.log": 65536,
        "electronic.bin": SIZE**3 * 8,
        **{name: 3 * 1024**2 for name in FIELDS},
    }


def execute(data, rid, *, cancelled, deadline):
    return _frontier.execute_field(data, rid, "pyscf-esp", limits(data), cancelled, deadline)


def _fields(data, record, files, c):
    import numpy as np

    require(record["cubes"] == {name: digest(files[name]) for name in FIELDS})
    binding = digest(encode({k: v for k, v in record.items() if k != "cubes"}))
    fields = []
    for name in FIELDS:
        raw = files[name]
        header = worker.header(data, name, binding)
        require(raw.startswith(header))
        values = np.fromstring(raw[len(header) :], sep=" ")
        require(values.size == SIZE**3 and np.isfinite(values).all())
        require(worker.base.scalar_cube(header, values) == raw)
        fields.append(values.reshape((SIZE,) * 3))
    rho, v = fields
    require(np.min(rho) >= 0 and np.max(rho) < 1e5 and np.max(abs(v)) < 1e5)
    term = files["electronic.bin"]
    require(len(term) == 8 * SIZE**3 and digest(term) == record["electronic_sha256"])
    electronic = np.frombuffer(term, dtype="<f8")
    require(np.all((electronic > 0) & (electronic < 1e4)))
    probes = worker.probe_indices(rho)
    require(type(record["rinv_checks"]) is list)
    for expected, (i, value) in zip(probes, record["rinv_checks"], strict=True):
        require(type(i) is int and i == expected and ao._numeric(value))
        require(abs(value - electronic[i]) < 1e-8)
    centers, origin, step = worker.grid(data)
    axes = np.array(origin)[:, None] + np.arange(SIZE) * np.array(step)[:, None]
    # Full density check from normalized spherical AOs and occupied SCF coefficients.
    dm = (c * record["occupations"]) @ c.T
    for i, block in ao._ao_slabs(data["atoms"], record["shells"], centers, axes, c.shape[0]):
        require(np.max(abs(ao._contract(block, dm) - rho[i : i + 4])) < 1e-9)
    # Recombine both contributions at *every* node. The electronic integral is
    # retained from the worker, not approximated by summing the sampled density.
    nuclear = np.zeros_like(v)
    for (e, _), center in zip(data["atoms"], centers, strict=True):
        x, y, z = axes - np.array(center)[:, None]
        r = np.sqrt(x[:, None, None] ** 2 + y[None, :, None] ** 2 + z[None, None, :] ** 2)
        require(np.min(r) > 0.003)
        nuclear += worker.base.Z[e] / r
        require(rho[np.unravel_index(np.argmin(r), r.shape)] >= ISO)
    require(np.max(abs((nuclear - electronic.reshape(v.shape)) - v)) < 1e-9)
    return rho, v


def surface(rho, v, origin, step):
    """Each Cartesian edge once, in X/Y/Z then C order. Never extrapolate."""
    import numpy as np

    require(rho.shape == v.shape == (SIZE,) * 3)
    require(np.isfinite(rho).all() and np.isfinite(v).all() and rho.min() >= 0 and rho.max() > ISO)
    boundary = float(max(np.take(rho, [0, -1], axis=a).max() for a in range(3)))
    require(boundary < ISO)
    points, edges = [], []
    seen = set()
    inside = rho >= ISO
    for axis in range(3):
        left = [slice(None)] * 3
        right = left.copy()
        left[axis] = slice(0, -1)
        right[axis] = slice(1, None)
        cuts = np.argwhere(inside[tuple(left)] != inside[tuple(right)])
        if not len(cuts):
            continue
        ends = cuts.copy()
        ends[:, axis] += 1
        low, high = tuple(cuts.T), tuple(ends.T)
        a, b = rho[low], rho[high]
        t = (ISO - a) / (b - a)
        require(np.all((t >= 0) & (t <= 1)))
        xyz = (origin + (cuts + np.eye(3)[axis] * t[:, None]) * step) * BOHR
        potential = v[low] + (v[high] - v[low]) * t
        require(np.isfinite(xyz).all() and np.isfinite(potential).all())
        for j, (ijk, fraction, pos, value) in enumerate(
            zip(cuts.tolist(), t.tolist(), xyz.tolist(), potential.tolist(), strict=True)
        ):
            if a[j] == ISO or b[j] == ISO:
                # A node can belong to several crossing edges. Preserve its exact value.
                node = tuple(cuts[j] if a[j] == ISO else ends[j])
                if node in seen:
                    continue
                seen.add(node)
                value = float(v[node])
            points.append([*pos, value])
            edges.append([axis, *ijk, fraction])
    require(len(points) >= 6)
    vals = [p[3] for p in points]
    minimum, maximum = min(vals), max(vals)
    return {
        "points": points,
        "edges": edges,
        "point_count": len(points),
        "boundary_max_density": boundary,
        "minimum_index": vals.index(minimum),
        "maximum_index": vals.index(maximum),
        "minimum_au": minimum,
        "maximum_au": maximum,
        "below_scale": sum(x < -LIMIT for x in vals),
        "above_scale": sum(x > LIMIT for x in vals),
    }


def verify(data, rid, files, *, viewer=False):
    expected = worker.job(
        *(data[k] for k in ("plan_id", "atoms", "source_sha256", "origin_sha256", "input_groups"))
    )
    require(encode(data) == encode(expected))
    record, c = _frontier.verify_scf(
        data, rid, files, extra_keys=("python", "electronic_sha256", "rinv_checks")
    )
    require(re.fullmatch(r"3\.\d{1,3}\.\d{1,4}", record["python"]))
    rho, v = _fields(data, record, files, c)
    _, origin, step = worker.grid(data)
    result = surface(rho, v, origin, step)
    warnings = []
    if data["charge"]:
        warnings.append("体系净电荷为 +1，远场含正的单极项。请在相同电荷与几何条件下核对局部起伏。")
    if result["minimum_au"] >= 0 or result["maximum_au"] <= 0:
        warnings.append("本面采样未同时出现正负值，不能推断分子周围所有位置都同号。")
    clipped = result["below_scale"] + result["above_scale"]
    if clipped:
        warnings.append(f"{clipped} 个点超出默认色阶，颜色已饱和。请按原值核对极值和邻近点。")
    if max(step) > 0.45:
        warnings.append("有方向步长超过 0.45 bohr，局部细节可能采样不足，建议用更细网格独立核对。")
    return dict(
        result,
        energy_hartree=record["energy_eh"],
        trace_ds=record["trace_ds"],
        iterations=record["cycles"],
        versions=dict(record["versions"], python=record["python"]),
        grid_points=record["grid_points"],
        cube_sha256=record["cubes"],
        warnings=warnings,
    )
