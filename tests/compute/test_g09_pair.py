"""Invented print-format exercises, including an asymmetric four-site geometry."""

from hashlib import sha256

import numpy as np
import pytest

from molweave import g09_pair
from molweave.compute import _g09_alignment as fit
from molweave.compute import _g09_pair as pair
from molweave.compute._g09_vibration_table import _HEADER
from tests.compute.test_g09_optimization import DONE, STOP, job
from tests.compute.test_g09_vibrations import linear

ROTATED = g09_pair._EXAMPLES["rotated"]
OTHER = g09_pair._EXAMPLES["different"]
# Untagged format inputs exercise file handling. These are not calculations.
OPT = DONE.replace(b"MOLWEAVE SYNTHETIC EXAMPLE", b"TEST_PRIVATE_OPT")
FREQ = ROTATED.replace(b"MOLWEAVE SYNTHETIC EXAMPLE", b"TEST_PRIVATE_FREQ")
POINTS = np.array([[0.0, 0.0, 0.0], [1.1, 0.0, 0.0], [-0.4, 0.9, 0.2], [0.12, -0.4, 1.2]])
ORDER = (6, 1, 1, 8)
MASSES = {6: 12.00000, 1: 1.00783, 8: 15.99491}


def _fixture(xyz, *, opt=False, order=ORDER):
    """Invent a record from coordinates. No use of production fitting routines."""
    n = len(order)
    lines = [
        "Entering Gaussian System",
        "Gaussian 09: G09RevD.01",
        "-------",
        "#p HF/STO-3G " + ("Opt" if opt else "Freq"),
        "-------",
        "MOLWEAVE SYNTHETIC EXAMPLE",
        "Charge = 0 Multiplicity = 1",
        "Standard orientation:",
        "-------",
        "Center Atomic Atomic Coordinates (Angstroms)",
        "Number Number Type X Y Z",
        "-------",
        *(
            f"{i} {z} 0 {p[0]:.6f} {p[1]:.6f} {p[2]:.6f}"
            for i, (z, p) in enumerate(zip(order, xyz, strict=True), 1)
        ),
        "-------",
        "Standard basis: STO-3G (5D, 7F)",
        "SCF Done: E(RHF) = -101.002492000 A.U. after 6 cycles",
    ]
    if opt:
        lines += [
            "Step number 1 out of a maximum of 20",
            "Item Value Threshold Converged?",
            "Maximum Force 0.000001 0.000450 YES",
            "RMS Force 0.000000 0.000300 YES",
            "Maximum Displacement 0.000010 0.001800 YES",
            "RMS Displacement 0.000007 0.001200 YES",
            "Optimization completed.",
            "-- Stationary point found.",
        ]
    else:
        # Build six orthogonal internal vectors excluding translation and rotation.
        masses = np.array([MASSES[z] for z in order])
        p = xyz - np.average(xyz, axis=0, weights=masses)
        t = np.tile(np.eye(3), (n, 1))
        basis = np.column_stack((t, *(np.cross(p, axis).ravel() for axis in np.eye(3))))
        roots = np.repeat(np.sqrt(masses), 3)
        q, _ = np.linalg.qr(roots[:, None] * basis, mode="complete")
        modes = q[:, 6:].T / roots
        modes /= np.linalg.norm(modes, axis=1)[:, None]
        mu = modes**2 @ np.repeat(masses, 3)
        nu = np.array([-101.0, 0.0, 99.9999, 100.0, 500.0, 1001.0])
        force = np.abs(nu) * nu * mu * 5.89183e-7
        lines.extend(_HEADER)
        for origin in (0, 3):
            span = slice(origin, origin + 3)
            lines += [" ".join(str(i + 1) for i in range(origin, origin + 3)), "A A A"]
            for field, val in [
                ("Frequencies", nu),
                ("Red. masses", mu),
                ("Frc consts", force),
                ("IR Inten", nu**0),
            ]:
                lines.append(field + " -- " + " ".join(f"{x:.4f}" for x in val[span]))
            lines.append("Atom AN X Y Z X Y Z X Y Z")
            for i, z in enumerate(order):
                vectors = modes[span, 3 * i : 3 * i + 3].ravel()
                lines.append(f"{i + 1} {z} " + " ".join(f"{x:.2f}" for x in vectors))
        lines.append("- Thermochemistry -")
        lines.extend(
            f"Atom {i} has atomic number {z} and mass {MASSES[z]:.5f}" for i, z in enumerate(order, 1)
        )
    lines.append("Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.")
    return ("\n".join(lines) + "\n").encode()


def _failed(view):
    assert view["status"] == "mismatch" and view["vibrations"] is None
    assert not view["can_prepare"] and not view["can_download"] and view["route"] is None
    return {k["key"] for k in view["checks"] if not k["ok"]}


def test_rotation_translation_preserve_order_and_lines():
    # Known proper non-trivial rotation. Each Cartesian coordinate is rounded
    # independently by the format generator before the reader sees the numbers.
    axis = np.array([1, -2, 3]) / np.sqrt(14)
    skew = np.cross(axis, np.eye(3))
    r = np.eye(3) + np.sin(0.31) * skew + (1 - np.cos(0.31)) * skew @ skew
    shifted = POINTS @ r + [5.5, -41.2, 0.2]
    opt = _fixture(POINTS, opt=True)
    freq = _fixture(shifted)
    v = pair.inspect(opt, freq)
    assert v["status"] == "matched" and v["synthetic"] and v["can_download"] and not v["can_prepare"]
    for key, data in (("opt", opt), ("freq", freq)):
        item = v[key]
        lines = data.splitlines()
        assert item["source_sha256"] == sha256(data).hexdigest()
        for field, text in [
            ("route", b"#p"),
            ("charge", b"Charge"),
            ("orientation", b"Standard"),
            ("basis", b"Standard basis"),
            ("scf", b"SCF Done"),
            ("termination", b"Normal termination"),
        ]:
            assert lines[item[field + "_line"] - 1].startswith(text)
        assert lines[item["first_atom_line"] - 1].startswith(b"1 6")
        assert lines[item["last_atom_line"] - 1].startswith(b"4 8")
    g = v["geometry"]
    assert g["raw_rmsd_a"] > 40
    assert np.linalg.det(g["rotation"]) == pytest.approx(1, abs=1e-12)
    np.testing.assert_allclose(g["rotation"], r.T, atol=1e-6)
    assert 0 < g["rmsd_a"] <= g["rmsd_limit_a"] < 2e-6
    assert not g["degenerate"] and not g["reflection_risk"]
    rows = g["atoms"]
    real = np.round(shifted, 6)
    displacement = real @ np.asarray(g["rotation"]) + g["translation_a"] - POINTS
    np.testing.assert_allclose([a["raw_a"] for a in rows], real - POINTS)
    np.testing.assert_allclose([a["aligned_a"] for a in rows], displacement, atol=1e-13)
    residuals = np.linalg.norm(displacement, axis=1)
    assert g["max_atom"] == int(residuals.argmax()) + 1
    assert g["max_residual_a"] == pytest.approx(max(residuals), abs=1e-13)
    assert g["rmsd_a"] == pytest.approx(np.sqrt(np.mean(residuals**2)), abs=1e-13)
    largest = max(
        (abs(np.linalg.norm(POINTS[i] - POINTS[j]) - np.linalg.norm(real[i] - real[j])), [i + 1, j + 1])
        for j in range(4)
        for i in range(j)
    )
    assert g["max_pair_delta_a"] == pytest.approx(largest[0]) and g["max_pair"] == largest[1]
    modes = v["vibrations"]
    assert (modes["negative_count"], modes["low_count"], modes["mode_count"]) == (1, 2, 6)
    for m in modes["modes"]:
        assert b"Frequencies --" in freq.splitlines()[m["line"] - 1]
        assert m["last_atom_line"] == m["first_atom_line"] + 3


def test_identical_distances_do_not_hide_reflection():
    v = pair.inspect(_fixture(POINTS, opt=True), _fixture(POINTS * [-1, 1, 1]))
    assert _failed(v) == {"alignment"}
    g = v["geometry"]
    assert g["max_pair_delta_a"] == 0 and g["rmsd_a"] > 0.1 and g["reflection_risk"]
    assert np.linalg.det(g["rotation"]) == pytest.approx(1)


@pytest.mark.parametrize("factor", [1.00001, 1.2, 0.98])
def test_no_rescaling(factor):
    v = pair.inspect(_fixture(POINTS, opt=True), _fixture(POINTS * factor))
    assert {"alignment", "distances"} <= _failed(v)


def test_no_reassignment_same_or_different_elements():
    v = pair.inspect(_fixture(POINTS, opt=True), _fixture(POINTS[[0, 2, 1, 3]]))
    assert "distances" in _failed(v)
    assert v["geometry"]["atoms"][1]["residual_a"] > 0.01
    v = pair.inspect(_fixture(POINTS, opt=True), _fixture(POINTS[[3, 1, 2, 0]], order=(8, 1, 1, 6)))
    assert _failed(v) == {"order"} and v["geometry"] is None
    v = pair.inspect(_fixture(POINTS, opt=True), ROTATED)
    assert "order" in _failed(v) and v["geometry"] is None


def test_no_single_errant_atom_hidden_in_low_rmsd():
    p = np.array([[i, 0.0, 0.0] for i in range(100)])
    q = p.copy()
    q[50, 0] += 4e-6
    assert np.sqrt(np.mean(np.sum((p - q) ** 2, axis=1))) < fit.RMSD_LIMIT
    assert not fit.matches(p, q)
    q[50, 0] -= 1e-6
    assert fit.matches(p, q)


def test_earlier_step_not_a_substitute_and_no_claim_if_exhausted():
    v = pair.inspect(DONE, OTHER)
    assert "alignment" in _failed(v)
    assert "第 2 步" in "".join(v["warnings"])
    v = pair.inspect(STOP, OTHER)
    assert "completion" in _failed(v)
    almost = (
        STOP.replace(b"0.761000", b"0.760000")
        .replace(b"0.594000", b"0.593000")
        .replace(b"959110000", b"959280000")
    )
    assert _failed(pair.inspect(almost, ROTATED)) == {"completion"}


def test_linear_antiparallel_geometry_and_basis_spelling():
    raw = linear().replace(b"-180.00 ", b"-180.00000000 ")
    opt = (
        raw.split(b"Harmonic frequencies")[0]
        .replace(b" Freq\n", b" Opt\n")
        .replace(b"6-31G(d)", b"6-31G*")
    )
    opt = opt.replace(b"-1.160000", b"1.160000", 1).replace(
        b"3 8 0 0.000000 0.000000 1.160000", b"3 8 0 0.000000 0.000000 -1.160000"
    )
    suffix = job().split(b"Step number", 1)[1]
    result = pair.inspect(opt + b"Step number" + suffix, raw)
    assert result["status"] == "matched" and result["vibrations"]["linear"]
    assert result["geometry"]["degenerate"] and result["geometry"]["rmsd_a"] < 1e-12
    assert np.linalg.det(result["geometry"]["rotation"]) == pytest.approx(1)
    assert any("共线" in s for s in result["warnings"])


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (b"D.01", b"C.01", "revision"),
        (b"(5D, 7F)", b"(6D, 7F)", "basis"),
        (b"(5D, 7F)", b"(5D, 10F)", "basis"),
        (b" (5D, 7F)", b"", "basis"),
        (b"STO-3G", b"6-31G", "basis"),
        (b"HF", b"B3LYP", "method"),
        (b" Freq\n", b" Freq Int=UltraFine\n", "settings"),
        (b" Freq\n", b" Freq SCF=QC\n", "settings"),
        (b"MOLWEAVE SYNTHETIC EXAMPLE", b"untagged", "source"),
        (b"959280000", b"95928", "energy"),
        (b"959280000", b"959281001", "energy"),
        (b"959280000", b"959278999", "energy"),
    ],
)
def test_independent_failures(old, new, reason):
    assert old in ROTATED
    assert _failed(pair.inspect(DONE, ROTATED.replace(old, new))) == {reason}


@pytest.mark.parametrize(
    ("digits", "diff"), [(b"959281000", -1e-6), (b"959279000", 1e-6), (b"959280001", -1e-9)]
)
def test_decimal_scf_only_a_fingerprint(digits, diff):
    v = pair.inspect(DONE, ROTATED.replace(b"959280000", digits))
    assert v["status"] == "matched" and v["energy_delta_eh"] == diff


def test_electronic_state_and_unrestricted_freq():
    ion = ROTATED.replace(b"Charge = 0", b"Charge = 2").replace(
        b"5 alpha electrons  5 beta", b"4 alpha electrons  4 beta"
    )
    assert _failed(pair.inspect(DONE, ion)) == {"state"}
    triplet = (
        ROTATED.replace(b"Multiplicity = 1", b"Multiplicity = 3")
        .replace(b"RHF", b"UHF")
        .replace(b"5 alpha electrons  5 beta", b"6 alpha electrons  4 beta")
    )
    assert _failed(pair.inspect(DONE, triplet)) == {"state", "method"}


def test_canonical_options_and_distinct_checkpoint_provenance():
    a = OPT.replace(b" Opt(", b" SCF=(Tight) Integral=UltraFine Opt(")
    b = FREQ.replace(b" Freq\n", b" Freq Geom=AllCheck Guess=Read Int=UltraFine SCF=Tight\n")
    v = pair.inspect(a, b)
    assert v["status"] == "matched" and v["opt"]["settings"] == ["INT=ULTRAFINE", "SCF=TIGHT"]
    assert "GEOM=ALLCHECK" in v["freq"]["settings"] and "检查点" in "".join(v["warnings"])


@pytest.mark.parametrize(
    ("a", "b", "message"),
    [
        (OPT + FREQ, FREQ, "Opt"),
        (OPT, FREQ + FREQ, "Freq"),
        (OPT, OPT, "Freq"),
        (FREQ, OPT, "Opt"),
        (OPT[:-12], FREQ, "Opt"),
        (OPT, FREQ[:-7], "Freq"),
        (OPT, FREQ.replace(b" Freq\n", b" Freq Opt\n"), "Freq"),
        (OPT, FREQ.replace(b" Freq\n", b" Freq GuEss=Read Guess=Read\n"), "Freq"),
        (OPT, FREQ.replace(b" Freq\n", b" Freq SCF=Tight SCF=QC\n"), "Freq"),
        (OPT, FREQ.replace(b" Freq\n", b" Freq Geom=Check Geom=AllCheck\n"), "Freq"),
        (OPT, FREQ.replace(b" A.U.", b" kcal/mol"), "Freq"),
        (OPT, FREQ.replace(b"Harmonic frequencies", b"Step number 1\nHarmonic frequencies"), "Freq"),
        (OPT.replace(b" Opt(", b" SCRF=Water Opt("), FREQ, "Opt"),
        (OPT.replace(b"Opt(MaxCycles=20)", b"Opt=TS"), FREQ, "Opt"),
    ],
)
def test_independent_job_guards(a, b, message):
    with pytest.raises(ValueError, match=message):
        pair.inspect(a, b)


def test_repeated_freq_archive_cannot_contradict_scf_or_coordinates():
    archive = r"1\1\x\Freq\RHF\STO-3G\\#p HF/STO-3G Freq\\Private\\0,1\O,0,0,0\H,0.593,0.76,0\H,0.593,-0.76,0\\Version=G09RevD.01\HF=-74.9592800\NImag=1\\@"
    data = FREQ.replace(b" Normal termination", archive.encode() + b"\n Normal termination")
    assert pair.inspect(OPT, data)["status"] == "matched"
    for bad in (
        data.replace(b"HF=-74.9592800", b"HF=-74.9592801"),
        data.replace(b"0.593,", b"0.599,"),
        data.replace(b"H,0.593,", b"C,0.593,"),
    ):
        with pytest.raises(ValueError, match="Freq.*归档"):
            pair.inspect(OPT, bad)


def test_only_controlled_gjf_without_title_options_or_paths():
    raw = (
        OPT.replace(
            b" #p HF/STO-3G",
            b" %chk=/PRIVATE/my.chk\n #p B3LYP/6-31G** SCF=Tight Int=UltraFine Geom=Connectivity",
        )
        .replace(b"STO-3G (5D, 7F)", b"6-31G(d,p) (6D, 10F)")
        .replace(b"RHF", b"RB3LYP")
    )
    v = pair.inspect(raw)
    assert v["can_prepare"] and v["status"] == "opt_only" and not v["can_download"]
    assert v["route"] == "#P Freq B3LYP/6-31G(D,P) 6D 10F INT=ULTRAFINE SCF=TIGHT"
    gjf = pair.gjf(v).decode("ascii")
    assert all(
        t not in gjf
        for t in ("%", "PRIVATE", "MaxCycle", "Connectivity", "--Link1--", "0.820000", "0.762000")
    )
    assert (
        gjf
        == v["route"]
        + "\n\nMW Opt SHA256 "
        + sha256(raw).hexdigest()
        + "\n\n0 1\nO 0.000000 0.000000 0.000000\nH 0.760000 0.000000 0.593000\nH -0.760000 0.000000 0.593000\n\n"
    )
    assert max(map(len, gjf.splitlines())) <= 80


@pytest.mark.parametrize(
    "raw",
    [
        DONE,
        STOP,
        STOP.replace(b"MOLWEAVE SYNTHETIC EXAMPLE", b"TEST"),
        OPT.replace(b" (5D, 7F)", b""),
        OPT.replace(b"STO-3G", b"3-21++G(2D,P)"),
        job(102),
    ],
)
def test_no_input_without_reconstructible_source(raw):
    v = pair.inspect(raw)
    assert not v["can_prepare"] and v["route"] is None and v["prepare_reason"]
    with pytest.raises(ValueError):
        pair.gjf(v)


@pytest.mark.parametrize(
    "record",
    [
        b"SCF did not converge",
        b"SCF failure",
        b"NO convergence. Nonconvergence detected",
        b"EUMP2 = -74.9876",
        b"CCSD(T)= -74.9876",
        b"The following ModRedundant input section has been read:",
        b"Open shell SCF:",
        b"Entering Link 1 = unexpected",
        b"Optimization on a surface",
        b"Point Number: 1 Path Number: 1",
    ],
)
def test_freq_special_or_conflicting_context_never_joint(record):
    bad = FREQ.replace(b" SCF Done:", record + b"\n SCF Done:")
    with pytest.raises(ValueError, match="Freq"):
        pair.inspect(OPT, bad)


def test_marked_lesson_cannot_be_made_executable_by_case_or_spacing():
    raw = OPT.replace(b"TEST_PRIVATE_OPT", b"molweave   synthetic\texample")
    v = pair.inspect(raw)
    assert v["synthetic"] and not v["can_prepare"]
    assert _failed(pair.inspect(raw, FREQ)) == {"source"}


def test_unexpected_values_cannot_pass_through_parser_diagnostics(monkeypatch):
    def failed(_):
        raise ValueError("PRIVATE_TITLE")

    monkeypatch.setattr(pair.optimization, "parse", failed)
    with pytest.raises(ValueError, match="Opt") as error:
        pair.inspect(OPT)
    assert "PRIVATE" not in str(error.value)


def test_loose_opt_tolerance_is_visible_but_never_a_freq_option():
    loose = OPT.replace(b"Opt(MaxCycles", b"Opt(Loose,MaxCycles")
    v = pair.inspect(loose)
    assert "OPT=LOOSE" in v["opt"]["settings"] and "宽松" in "".join(v["warnings"])
    assert b"LOOSE" not in pair.gjf(v) and v["can_prepare"]
    assert pair.inspect(loose, FREQ)["status"] == "matched"


def test_irc_marker_conflicts_with_opt_even_without_freq():
    data = OPT.replace(b"TEST_PRIVATE_OPT", b"Point Number: 2 Path Number: 1")
    with pytest.raises(ValueError, match="Opt"):
        pair.inspect(data)


def test_earlier_exact_scf_and_geometry_can_contradict_marginal_last_step():
    # The previous step matches both the Freq geometry and its energy exactly.
    # The final step differs by only one coordinate digit and 1e-9 Eh.
    opt = (
        DONE.replace(b"0.762000", b"0.760001")
        .replace(b"0.595000", b"0.593000")
        .replace(b"-74.959000000", b"-74.959280001")
    )
    freq = ROTATED.replace(b"0.760000", b"0.760001").replace(b"-74.959280000", b"-74.959280001")
    v = pair.inspect(opt, freq)
    assert 0 < v["geometry"]["rmsd_a"] <= fit.RMSD_LIMIT and abs(v["energy_delta_eh"]) == 1e-9
    assert _failed(v) == {"alignment"}
    assert any("第 2 步" in c["detail"] for c in v["checks"])
    assert pair.inspect(opt, ROTATED)["status"] == "matched"
    assert pair.inspect(DONE, freq)["status"] == "matched"
