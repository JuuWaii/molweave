"""The CO2 archive is native tblite 0.8.0 output. Toy tensors test the linear algebra only."""

import copy
import json
import math
from hashlib import sha256

import numpy as np
import pytest

from molweave.compute import _freq_worker as driver
from molweave.compute import _frequencies, _infrared, _run
from tests.compute.test_frequencies import STEM, recorded, sample


def _native():
    params = dict(json.loads(recorded(STEM + "-job.json")), dipole_source=driver.DIPOLE_SOURCE)
    payload = _run._json(params)
    log = recorded("co2-infrared.out")
    raw, proof = _frequencies._result(params, payload, log, "", math.inf)
    assert raw["infrared"] is True
    hessian = _run._json(proof)
    raw["hessian_sha256"] = sha256(hessian).hexdigest()
    return {
        "result": raw,
        "job": payload.decode(),
        "xyz": recorded("geometry.xyz").decode(),
        "log": log.decode(),
        "hessian": hessian.decode(),
    }


def test_real_co2_independent_dipole_projection_and_degenerate_subspace():
    data = _native()
    _, proof = _frequencies.replay(*sample(), **data)
    ir = _infrared.analyze(proof)
    points = [json.loads(line) for line in data["log"].splitlines()]
    mu = {
        (p["coordinate"], p["offset_angstrom"]): g["dipole_e_bohr"]
        for p, g in zip(points[1:-1:2], points[2:-1:2], strict=True)
    }
    assert len(mu) == 37 and ir["center_dipole_e_bohr"] == mu[-1, 0]
    rotated = copy.deepcopy(proof)
    for j, (s, h) in enumerate(zip(ir["stencils"], (0.005, 0.01), strict=True)):
        assert [g["mode_indices"] for g in s["groups"]] == [[1, 2], [3], [4]]
        bending, dark, stretch = s["groups"]
        assert bending["frequency_cm1"] == pytest.approx(601, abs=0.3)
        assert bending["strength_e2_u"] == pytest.approx(0.14083, abs=0.0001)
        assert dark["strength_e2_u"] < 1e-16 and dark["relative"] is None
        assert stretch["relative"] == 100 and stretch["strength_e2_u"] == pytest.approx(
            1.073, abs=0.0002
        )
        for m in s["modes"]:
            # Independently recover the mass norm from the display vectors.
            v = np.asarray(m["displacements"])
            mass_norm = math.sqrt(
                sum(t * t * a for row, a in zip(v, proof["masses_amu"], strict=True) for t in row)
            )
            expected = [
                sum(t * (mu[i, h][a] - mu[i, -h][a]) for i, t in enumerate(v.flat))
                * 0.529177210544
                / (2 * h * mass_norm)
                for a in range(3)
            ]
            assert m["derivative_e_sqrt_u"] == pytest.approx(expected, abs=1e-13)
            assert m["strength_e2_u"] == pytest.approx(math.hypot(*expected) ** 2, abs=1e-13)
        # Rotate only the check stencil. Its eigenvectors are not the main stencil's.
        if j:
            c = rotated["stencils"][j]["mass_normalized_cartesian_modes"]
            a, b = np.array(c[:2])
            c[:2] = [(0.6 * a + 0.8 * b).tolist(), (0.8 * a - 0.6 * b).tolist()]
            c[3] = (-np.array(c[3])).tolist()
    data["hessian"] = _run._json(rotated).decode()
    data["result"]["hessian_sha256"] = sha256(data["hessian"].encode()).hexdigest()
    _, checked = _frequencies.replay(*sample(), **data)
    alternate = _infrared.analyze(checked)["stencils"][1]
    assert alternate["modes"][3]["derivative_e_sqrt_u"] == pytest.approx(
        -np.array(s["modes"][3]["derivative_e_sqrt_u"])
    )
    assert alternate["groups"][0]["strength_e2_u"] == pytest.approx(bending["strength_e2_u"])


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "truncated",
        "extra",
        "order",
        "bool",
        "too_large",
        "alter",
        "duplicate",
        "nan",
        "wrong_hash",
        "wrong_input",
        "flip",
    ],
)
def test_malformed_or_misbound_native_moments_yield_no_result(case):
    params = dict(json.loads(recorded(STEM + "-job.json")), dipole_source=driver.DIPOLE_SOURCE)
    rows = list(map(json.loads, recorded("co2-infrared.out").splitlines()))
    point = rows[4]
    key = "dipole_e_bohr"
    if case == "missing":
        del point[key]
    elif case == "truncated":
        rows.pop(-2)
    elif case == "extra":
        point["note"] = "untrusted"
    elif case == "wrong_input":
        rows[0]["input_sha256"] = "0" * 64
    elif case == "order":
        point[key], rows[6][key] = rows[6][key], point[key]
    elif case == "flip":
        rows[3], rows[5] = rows[5], rows[3]
    elif case == "alter":
        point[key][0] += 1e-15
    elif case == "wrong_hash":
        point["point_sha256"] = rows[2]["point_sha256"]
    elif case != "duplicate":
        point[key] = {"bool": [1, True, 0], "too_large": [1e8, 0, 0], "nan": [math.nan, 2, 3]}[case]
    if case in ("missing", "extra", "too_large", "bool"):
        del point["point_sha256"]
        point["point_sha256"] = driver.point_digest(rows[0]["input_sha256"], point)
    lines = [json.dumps(row, separators=(",", ":")) for row in rows]
    if case == "duplicate":
        lines[4] = '{"dipole_e_bohr":[0,0,0],' + lines[4][1:]
    raw, proof = _frequencies._result(
        params, _run._json(params), ("\n".join(lines) + "\n").encode(), "", math.inf
    )
    assert raw["status"] == "failed" and raw["stop_reason"] == "invalid_output"
    assert proof is None and not raw["modes"] and "infrared" not in raw


@pytest.mark.parametrize(
    "case",
    [
        "dipoles",
        "legacy",
        "new_result_old_log",
        "old_result_new_log",
        "fake",
        "modes",
        "stray",
        "impure",
    ],
)
def test_repacked_gradient_and_dipole_archives_remain_separate(case):
    data = _native()
    hessian = json.loads(data["hessian"])
    if case == "dipoles":
        hessian["dipoles_e_bohr"].reverse()
    elif case == "legacy":
        del data["result"]["infrared"]
    elif case == "new_result_old_log":
        data["log"] = recorded(STEM + ".out").decode()
        data["result"]["output_sha256"] = sha256(data["log"].encode()).hexdigest()
    elif case == "old_result_new_log":
        del data["result"]["infrared"]
        data["job"] = recorded(STEM + "-job.json").decode()
        data["result"]["input_sha256"] = sha256(data["job"].encode()).hexdigest()
    elif case == "fake":
        hessian["dipole_source"] = "charges"
    elif case == "modes":
        hessian["stencils"][1]["mass_normalized_cartesian_modes"][0][0][0] += 0.03
    elif case == "stray":
        hessian["projection"]["file"] = "not-to-export"
    elif case == "impure":
        data["result"]["infrared"] = 1
    data["hessian"] = _run._json(hessian).decode()
    data["result"]["hessian_sha256"] = sha256(data["hessian"].encode()).hexdigest()
    with pytest.raises(ValueError):
        _frequencies.replay(*sample(), **data)


def test_span_not_chained_nonpositive_modes_and_low_frequencies():
    values = [-121, -1, 0, 99, 100, 104, 104.01, 210, 215]
    block = {
        "step_angstrom": 0.005,
        "frequencies_cm1": values,
        "mass_normalized_cartesian_modes": np.eye(9).reshape(9, 3, 3),
    }
    s = _infrared._stencil(block, np.ones((9, 3)))
    assert s["negative_count"] == 2 and s["low_count"] == 3
    assert all(m["group_index"] is None for m in s["modes"][:3])
    assert [g["mode_indices"] for g in s["groups"]] == [[4, 5, 6], [7], [8, 9]]
    assert s["groups"][0]["low"] and s["groups"][0]["strength_e2_u"] == 9


def test_saved_basis_survives_different_diagonalizer_last_bit(monkeypatch):
    data = _native()
    original = _frequencies._harmonic.analyze

    def replay_on_another_host(*args):
        modes, proof = original(*args)
        for s in proof["stencils"]:
            s["frequencies_cm1"][0] = math.nextafter(s["frequencies_cm1"][0], -math.inf)
        return modes, proof

    monkeypatch.setattr(_frequencies._harmonic, "analyze", replay_on_another_host)
    proof, saved = _frequencies.replay(*sample(), **data)
    assert saved["stencils"][0]["frequencies_cm1"] != proof["stencils"][0]["frequencies_cm1"]
    assert _infrared.analyze(saved) == _infrared.analyze(json.loads(data["hessian"]))
    inconsistent = json.loads(data["hessian"])
    inconsistent["stencils"][0]["frequencies_cm1"][0] += 1e-9
    data["hessian"] = _run._json(inconsistent).decode()
    data["result"]["hessian_sha256"] = sha256(data["hessian"].encode()).hexdigest()
    with pytest.raises(ValueError):
        _frequencies.replay(*sample(), **data)


def test_origin_and_pure_center_of_mass_terms_cancel():
    proof = json.loads(_native()["hessian"])
    reference = _infrared.analyze(proof)
    # Algebraic test with an artificial origin shift and a pure translation response.
    masses = np.asarray(proof["masses_amu"])
    for (index, h), mu in zip(driver.stencil(3), proof["dipoles_e_bohr"], strict=True):
        mu[1] += 2.6
        if index >= 0:
            mu[index % 3] += h / driver.BOHR * masses[index // 3] / masses.sum()
    shifted = _infrared.analyze(proof)
    assert shifted["center_dipole_e_bohr"] != reference["center_dipole_e_bohr"]
    for first, second in zip(reference["stencils"], shifted["stencils"], strict=True):
        for a, b in zip(first["modes"], second["modes"], strict=True):
            assert a["derivative_e_sqrt_u"] == pytest.approx(b["derivative_e_sqrt_u"], abs=1e-13)


@pytest.mark.parametrize("scale,ratio", [(0, 1), (1e-6, 1), (1e-6, 0), (2, -1), (2, 0.1), (1, 0)])
def test_never_amplify_absent_or_incoherent_derivatives(scale, ratio):
    data = json.loads(_native()["hessian"])
    for i, mu in enumerate(data["dipoles_e_bohr"]):
        data["dipoles_e_bohr"][i] = [scale * v * (ratio if i > 18 else 1) for v in mu]
    view = _infrared.analyze(data)
    assert view["normalization_blocked"] == (scale >= 1)
    for step in view["stencils"]:
        assert step["max_strength_e2_u"] is None
        assert all(g["relative"] is None for g in step["groups"])
