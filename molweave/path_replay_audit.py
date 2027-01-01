"""Replay the numerical evidence without looking up a project, solver or live task."""

import io
import json
import math
import re
from contextlib import contextmanager

import numpy as np

from . import path_curvature_runner as curvature
from . import path_descent_runner as descent
from . import path_geometry as geometry
from . import path_neb_runner as band
from ._report_zip import MIB, Invalid, digest, require
from .compute import _xtb
from .compute._common import ELEMENTS

SOURCE = "端点、原子顺序、编号、坐标摘要或初值设置不一致，请索取两侧松弛原包。"
BAND = "原始路径输入、逐轮 NEB 几何或受力证据不一致，不能复核峰顶。"
STENCIL = "峰顶位置、双步长梯度、负模或探针不符，无法核实两侧松弛的起点。"
RELEASE = "负侧或正侧的输入、梯度、步序、回退或收敛记录不一致。"
REVIEW = "报告的能量、轨迹、判据或配对与日志重放不符。请向发送者索取原包。"
# Only derived numbers affected by libm/LAPACK reductions can differ between
# machines. Inputs, evidence hashes, printed energies, settings and decisions
# are exact. Angles on the branch cut can legitimately differ by 360 degrees.
_TOL = {
    "frequency_cm1": 1e-7,
    "coarse_cm1": 1e-7,
    "overlap": 1e-10,
    "tangent_overlap": 1e-10,
    "tangent_angle_deg": 2e-6,
    "vector": 1e-9,
    "coarse_vector": 1e-9,
    "rmsd_angstrom": 1e-10,
    "landing_rmsd_angstrom": 1e-10,
    "reference_rmsd_angstrom": 1e-10,
    "true_max_ev_angstrom": 1e-12,
    "neb_true_max_ev_angstrom": 1e-12,
    "neb_band_max_ev_angstrom": 1e-9,
    "max_force_eh_bohr": 1e-14,
    "outward_slope_eh_angstrom": 1e-12,
    "asymmetry": 1e-12,
}


@contextmanager
def _stage(message):
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            yield
    except Invalid:
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
        StopIteration,
        RecursionError,
        np.linalg.LinAlgError,
    ) as exc:
        raise Invalid(message) from exc


def _same(saved, value, field="", tolerance=None):
    """Closed keys, lengths and scalar types (in particular true != 1)."""
    if type(saved) is not type(value):
        raise ValueError
    if isinstance(value, dict):
        # The writer uses comparison key order for CSV column order.
        if saved.keys() != value.keys() or (field == "comparisons" and list(saved) != list(value)):
            raise ValueError
        for key, v in value.items():
            _same(saved[key], v, key, {} if key == "config" else tolerance)
    elif isinstance(value, list):
        for x, y in zip(saved, value, strict=True):
            _same(x, y, field, tolerance)
    elif isinstance(value, float):
        if tolerance is None and field in ("dihedral_deg", "dihedral_difference_deg"):
            if -180 <= saved <= 180 and abs(math.remainder(saved - value, 360)) <= 1e-8:
                return
            raise ValueError
        atol = (tolerance if tolerance is not None else _TOL).get(field, 0)
        if not math.isfinite(value) or abs(saved - value) > atol:
            raise ValueError
    elif saved != value:
        raise ValueError


def _endpoint(side):
    atoms = side["atoms"]
    require(isinstance(atoms, list) and 4 <= len(atoms) <= 32, SOURCE)
    for i, a in enumerate(atoms, 1):
        require(
            a["element"] in ("C", "H", "N", "O", "F")
            and type(a["index"]) is int
            and a["index"] == i
            and all(type(a[k]) is float and abs(a[k]) <= 10000 for k in "xyz"),
            SOURCE,
        )
    return geometry.coordinates(atoms)


def _archived(source, view):
    """Original project metadata has no preimages here, except for the relaxed XYZ."""
    fingerprints = source["archive_sha256"]
    keys = {
        "geometry_sha256",
        "relaxation_records_sha256",
        "relaxation_output_sha256",
        "records_sha256",
    }
    require(fingerprints.keys() == {"a", "b"}, SOURCE)
    for k in ("a", "b"):
        hashes = fingerprints[k]
        require(
            hashes.keys() == keys and all(re.fullmatch("[0-9a-f]{64}", x) for x in hashes.values()),
            SOURCE,
        )
        atoms = view[k]["atoms"]
        frame = _xtb.xyz(
            {
                "task": "optimize",
                "charge": 0,
                "elements": [a["element"] for a in atoms],
                "numbers": [ELEMENTS.index(a["element"]) for a in atoms],
                "positions_angstrom": geometry._points(atoms).tolist(),
            }
        )
        require(digest(frame.encode()) == hashes["geometry_sha256"], SOURCE)
    return fingerprints


def _seed(source, images):
    kind = source["kind"]
    require(kind in ("example", "butane", "xyz", "xtb"), SOURCE)
    originals = tuple(_endpoint(source[k]) for k in ("a", "b"))
    view = geometry.inspect(*originals)
    if kind in ("example", "butane"):
        expected = geometry.inspect(*(geometry.EXAMPLE if kind == "example" else geometry.BUTANE))
        require(all(expected[k] == view[k] for k in ("a", "b")), SOURCE)
    view["kind"] = kind
    if kind == "xtb":
        view["archive_sha256"] = _archived(source, view)
    seed = geometry.seed(view, source["method"], images, source["atoms"], source["direction"])
    fields = ("kind", "formula", "method", "direction", "atoms", "archive_sha256", "a", "b")
    _same(source, {k: seed[k] for k in fields if k in seed}, tolerance={})
    return seed


def _job(z, name, model, **tolerance):
    # Jobs are canonical compact JSON. Retain the original bytes for chained
    # digests only after reproducing all their controls and coordinates.
    raw = z.read(name)
    encoded = band.encode_job(model)
    if raw == encoded:
        return model
    require(bool(tolerance), RELEASE)
    job = z.json(name)
    if raw != band.encode_job(job):
        raise ValueError
    _same(job, json.loads(encoded), tolerance=tolerance)
    return job


def _log(z, name, bound):
    # Reject unbounded single records (including any implicit line separator)
    # before the numerical readers build arrays. Native Python may emit CRLF.
    if z.size(name) > bound:
        raise ValueError
    log = z.read(name, bound)
    if not log.endswith(b"\n") or not log.isascii():
        raise ValueError
    for line in io.BytesIO(log):
        if len(line) >= 32768 or not line.endswith(b"\n") or not line.startswith(b"{"):
            raise ValueError
    return log


def _curvature(z, job, neb):
    logs = (_log(z, "curvature/events.jsonl", 8 * MIB), _log(z, "curvature/probes.jsonl", 65536))
    # The eigensolver on the receiving machine can differ in the last bits.
    # Check the direction against the *recomputed* mode before reproducing the
    # exact original stencil positions and the chained probe input digest.
    analysis, proof, probe, energy, gradient = curvature._analyze(job, neb, logs[0])
    require(probe is not None, STENCIL)
    probe = _job(z, "curvature/probes.json", probe, direction=1e-9)
    analysis["modes"][0]["vector"] = probe["direction"]
    peak, _, _ = curvature._finish(job, neb, logs, analysis, proof, probe, energy, gradient)
    require(peak["candidate"], STENCIL)
    return peak


def replay(z, review):
    with _stage(SOURCE):
        seed = _seed(review["source"], review["result"]["config"]["images"])
        parent = _job(z, "neb/job.json", band.build(seed), path_angstrom=1e-9, pairs=1e-10)
        # The first image never goes through a fit.
        require(parent["path_angstrom"][0] == geometry._points(seed["a"]["atoms"]).tolist(), SOURCE)
    with _stage(BAND):
        raw = _log(z, "neb/events.jsonl", 16 * MIB)
        neb, _ = band.replay(parent, seed, raw, lambda: False)
        require(all(v.isascii() for v in neb["versions"].values()), BAND)
    with _stage(STENCIL):
        stencil = _job(z, "curvature/job.json", curvature.build(parent, neb), tangent=1e-9)
        peak = _curvature(z, stencil, neb)
        _same(review["peak"], peak)
    with _stage(RELEASE):
        plan = descent.build(parent, neb, peak, seed)
        logs = []
        for folder, job in zip(("negative", "positive"), plan[1], strict=True):
            _job(z, folder + "/job.json", job)
            logs.append(_log(z, folder + "/events.jsonl", plan[0]["max_log_bytes_per_side"]))
        result = descent.replay(plan, neb, peak, logs)
    with _stage(REVIEW):
        _same(review["result"], result)
    return seed, parent, neb, peak, result, logs
