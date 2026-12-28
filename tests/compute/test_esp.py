"""Engine-free water reference. Use analytical Gaussian products, never the ESP worker."""

import base64
import json
import math
from functools import lru_cache

import numpy as np
import pytest

from molweave.compute import _esp as calc
from molweave.compute import _esp_worker as worker
from molweave.compute._esp_worker import digest, encode
from tests.compute.test_frontier import FIXTURE, RUN, bind


def _boys(r2):
    """F_0,1,2 from erf and upward recurrence, series at the origin."""
    x = np.maximum(r2, 1e-3)
    y = np.sqrt(x)
    f0 = math.sqrt(math.pi) / 2 * np.fromiter(map(math.erf, y), float, count=len(y)) / y
    ex = np.exp(-x)
    f1 = (f0 - ex) / (2 * x)
    f2 = (3 * f1 - ex) / (2 * x)
    small = r2 < 1e-3
    for i, f in enumerate((f0, f1, f2)):
        f[small] = sum((-r2[small]) ** j / ((2 * (i + j) + 1) * math.factorial(j)) for j in range(5))
    return f0, f1, f2


@lru_cache(maxsize=1)
def _water_grids():
    fixture = json.loads(FIXTURE.read_bytes())
    record = fixture["scf"]
    centers = np.array([p for _, p in fixture["atoms"]]) / 0.52917721092
    axes = np.linspace(centers.min(0) - 5.5, centers.max(0) + 5.5, 49)
    points = np.array(np.meshgrid(*axes.T, indexing="ij")).reshape(3, -1)
    coeff = np.frombuffer(base64.b64decode(record["coefficients"]), "<f8").reshape(7, 7)
    dm = 2 * coeff[:, :5] @ coeff[:, :5].T
    nuclear = np.zeros(points.shape[1])
    # Expand the seven contracted real AOs into s/p primitives, including
    # normalized angular factors. Closed-form Gaussian Coulomb integrals
    # below are independent of PySCF and of the production AO verifier.
    primitives = []
    n = 0
    for (e, _), a in zip(fixture["atoms"], centers, strict=True):
        nuclear += (8 if e == "O" else 1) / np.linalg.norm(points - a[:, None], axis=0)
        for lval, exps, coefs in record["shells"][e]:
            assert lval in (0, 1)
            for axis in (None,) if not lval else range(3):
                for alpha, weight in zip(exps, coefs, strict=True):
                    primitives.append(
                        (n, a, axis, alpha, weight * math.sqrt((2 * lval + 1) / (4 * math.pi)))
                    )
                n += 1
    assert n == 7
    rho = np.zeros_like(nuclear)
    electronic = np.zeros_like(nuclear)
    for u, (i, a, x, alpha, wa) in enumerate(primitives):
        for k, (j, b, y, beta, wb) in enumerate(primitives[: u + 1]):
            p = alpha + beta
            center = (alpha * a + beta * b) / p
            d = points - center[:, None]
            r2 = p * np.einsum("ij,ij->j", d, d)
            weight = (
                dm[i, j]
                * wa
                * wb
                * (1 if k == u else 2)
                * math.exp(-alpha * beta / p * np.dot(a - b, a - b))
            )
            ax, dx = (1, 0) if x is None else (center[x] - a[x], d[x])
            by, dy = (1, 0) if y is None else (center[y] - b[y], d[y])
            rho += weight * np.exp(-r2) * (ax + dx) * (by + dy)
            f0, f1, f2 = _boys(r2)
            kernel = ax * by * f0 + (ax * dy + by * dx) * f1 + dx * dy * f2
            if x is not None and x == y:
                kernel += (f0 - f1) / (2 * p)
            electronic += weight * 2 * math.pi / p * kernel
    return rho, nuclear - electronic, electronic


def replay(data, rid, *, cancelled=None, deadline=None):
    """Bind test-only analytical fields to the shipped water SCF fixture."""
    fixture = json.loads(FIXTURE.read_bytes())
    assert data["atoms"] == fixture["atoms"] and data["basis"] == "STO-3G"
    rho, v, term = _water_grids()
    raw = fixture["scf"]
    files = {
        "geometry.xyz": worker.xyz(data["atoms"]),
        "job.json": encode(data),
        "run.txt": rid.encode(),
        "output.log": ("\n".join(fixture["transcript"]) + "\n").encode(),
        "electronic.bin": term.astype("<f8").tobytes(),
    }
    raw.update(
        schema=data["schema"],
        run_id=rid,
        input_sha256=digest(encode(data)),
        python="3.11.0",
        electronic_sha256=digest(files["electronic.bin"]),
        rinv_checks=[[i, float(term[i])] for i in worker.probe_indices(rho)],
    )
    binding = digest(encode(raw))
    for name, values in zip(worker.FIELDS, (rho, v), strict=True):
        files[name] = worker.base.scalar_cube(worker.header(data, name, binding), values)
    bind(files, raw)
    return files


@pytest.fixture(scope="module")
def water():
    atoms = json.loads(FIXTURE.read_bytes())["atoms"]
    data = worker.job("hf-sto3g", atoms, "1" * 64, "2" * 64, [])
    return data, replay(data, RUN)


def test_reconstruct_water(water):
    data, files = water
    result = calc.verify(data, RUN, files)
    assert result["trace_ds"] == pytest.approx(10)
    assert result["point_count"] == 3116
    assert result["minimum_au"] == pytest.approx(-0.0708025665, abs=2e-9)
    assert result["maximum_au"] == pytest.approx(0.0531729750, abs=2e-9)
    assert result["below_scale"] == 506 and result["above_scale"] == 151
    assert result["boundary_max_density"] < 1e-6


@pytest.mark.parametrize(
    "issue",
    [
        "sign",
        "density",
        "offset",
        "short",
        "nan",
        "cross",
        "electrons",
        "scf",
        "trace",
        "probe",
        "version",
        "unit",
    ],
)
def test_reject_rebound_payloads(water, issue):
    data, source = water
    files = source.copy()
    record = json.loads(files["done.json"])
    if issue in ("sign", "density", "offset", "short", "nan"):
        name = "density.cube" if issue == "density" else "potential.cube"
        head = files[name].split(b"\n", 9)
        values = np.fromstring(head[-1], sep=" ")
        if issue == "offset":
            head[2] = head[2].replace(b"-5.5", b"-5.4")
        elif issue == "short":
            values = values[:-49]
        elif issue == "sign":
            values = -values
        else:
            values[200] = 0.01 if issue == "density" else np.nan
        files[name] = worker.base.scalar_cube(b"\n".join(head[:-1]) + b"\n", values)
    elif issue == "cross":
        files["density.cube"] = files["potential.cube"]
    elif issue == "electrons":
        files["electronic.bin"] = files["electronic.bin"][::-1]
    elif issue == "scf":
        record["converged"] = False
    elif issue == "version":
        record["versions"]["pyscf"] = "2.14.0"
    elif issue == "unit":
        data = dict(data, potential_unit="V")
        files["job.json"] = encode(data)
        record["input_sha256"] = digest(files["job.json"])
    elif issue == "trace":
        record["trace_ds"] += 0.01
    elif issue == "probe":
        record["rinv_checks"][0][1] += 0.01
        new = digest(encode({k: v for k, v in record.items() if k != "cubes"}))
        for name in worker.FIELDS:
            files[name] = worker.header(data, name, new) + files[name].split(b"\n", 9)[9]
    bind(files, record)
    with pytest.raises(ValueError):
        calc.verify(data, RUN, files)


def test_origin_moves_both_grids_off_nuclei():
    data = worker.job("hf-sto3g", [["H", [0, 0, -0.37]], ["H", [0, 0, 0.37]]], "a" * 64, "b" * 64, [])
    centers, origin, step = worker.grid(data)
    assert origin[0] == -5.5 + 0.008
    for pos in centers:
        assert min(abs(origin[0] + i * step[0] - pos[0]) for i in range(49)) > 0.003
    a, b = [worker.header(data, name, "a" * 64).splitlines() for name in worker.FIELDS]
    assert a[1:] == b[1:] and a[0] != b[0]


def test_endpoint_is_unique_and_values_are_not_clipped():
    rho = np.zeros((49,) * 3)
    rho[15, 15, 15] = 0.004
    rho[16, 15, 15] = 0.001
    field = np.zeros_like(rho)
    field[15, 15, 15] = -1
    field[16, 15, 15] = 2
    data = calc.surface(rho, field, [0] * 3, [1] * 3)
    assert data["point_count"] == 6
    assert data["minimum_au"] == -0.25 and data["maximum_au"] == 2
    assert data["below_scale"] == 5 and data["above_scale"] == 1
    assert len({tuple(r[:3]) for r in data["points"]}) == 6


@pytest.mark.parametrize("issue", ["touch", "flat", "missing", "nonfinite", "wrong-shape"])
def test_invalid_surfaces(issue):
    rho = np.zeros((49,) * 3)
    v = np.ones_like(rho)
    if issue == "touch":
        rho[-1, 24, 24] = 0.001
    elif issue == "flat":
        rho[5, 5, 5] = 0.001
    elif issue == "nonfinite":
        rho[10, 10, 10] = 0.002
        v[0, 0, 0] = np.inf
    elif issue == "wrong-shape":
        rho = rho[:48]
    with pytest.raises(ValueError):
        calc.surface(rho, v, [0] * 3, [1] * 3)
