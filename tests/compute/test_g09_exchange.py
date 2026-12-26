"""Only RDKit input records are actual project data. All positive G09 logs are synthetic."""

import json
import os
import re
import subprocess
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from molweave import compute
from molweave.compute import _g09_print as reader
from molweave.compute import _process
from tests.compute.g09_synthetic import synthetic_log
from tests.compute.test_conformer_pbe0 import case

BATCH = "abcd" * 6
ROUTE = "#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D"
OLD = "#P PBE1PBE/6-31G(d,p) SP SCF=Tight Int=UltraFine NoSymm 5D"
MARKER = b"SYNTHETIC TEST ONLY"
FAKE = b"/private/fictitious/ALICE_ONLY@example.invalid/report.log"


def source():
    project, plan, frame = case()
    return project, plan, [frame, case(2)[2]]


def inputs(*args):
    return compute.gaussian_conformer_inputs(*args, batch_id=BATCH)


def check(args, logs):
    return compute.check_gaussian_conformers(*args, logs, batch_id=BATCH)


def verify(args, records):
    return compute.verify_gaussian_conformers(*args, records, batch_id=BATCH)


@pytest.fixture(scope="module")
def logs():
    files = inputs(*source())["files"]
    return [synthetic_log(files[f"frames/{n:02}/single.gjf"], energy=-158.031 * n) for n in (1, 2)]


def test_exact_files_original_precision_and_no_process_or_sampling(monkeypatch):
    from molweave.ensemble import _sample

    def forbidden(*args, **kwargs):
        pytest.fail("A file-only operation attempted to execute or re-embed")

    for obj, key in (
        (_process, "executable"),
        (_process, "execute"),
        (subprocess, "Popen"),
        (_sample, "sample"),
    ):
        monkeypatch.setattr(obj, key, forbidden)
    args = source()
    args[0]["name"] = "actual private data\n%chk=any.chk"
    before = deepcopy(args)
    result = inputs(*args)
    assert result.keys() == {"route", "titles", "files"} and result["route"] == ROUTE
    files = result["files"]
    assert set(files) == {
        "frames/01/geometry.xyz",
        "frames/02/geometry.xyz",
        "frames/01/single.gjf",
        "frames/02/single.gjf",
        "representatives.xyz",
        "view.tcl",
    }
    assert all(type(raw) is bytes and raw.isascii() and b"private" not in raw for raw in files.values())
    trajectory = b""
    records = []
    for i, frame in enumerate(args[2], 1):
        prefix = f"frames/{i:02}/"
        geometry = frame["xyz"].encode()
        assert files[prefix + "geometry.xyz"] == geometry
        trajectory += geometry
        title = f"MW034-{BATCH}-{i:02}-{sha256(geometry).hexdigest()[:20]}"
        assert title == result["titles"][i - 1] and len(title) <= 70
        gjf = files[prefix + "single.gjf"]
        assert gjf == f"{ROUTE}\n\n{title}\n\n0 1\n".encode() + geometry.split(b"\n", 2)[2] + b"\n"
        assert b"%" not in gjf and b"def2" not in gjf
        records.append(synthetic_log(gjf.decode()))
    assert files["representatives.xyz"] == trajectory
    script = files["view.tcl"]
    assert b"representatives.xyz" in script and b"mol new $mw_xyz type xyz waitfor all" in script
    commands = b"\n".join(line for line in script.splitlines() if not line.lstrip().startswith(b"#"))
    assert not re.search(
        rb"\b(?:exec|open|fileevent|socket|eval|source|load|http|python|delete)\b", commands
    )
    single = inputs(*args[:2], args[2][:1])
    assert single["files"]["view.tcl"] == script and len(single["files"]) == 4
    rows = check(args, records)
    assert verify(args, [r["evidence"] for r in rows]) == rows
    assert args == before and result == inputs(*args)


@pytest.mark.parametrize(
    "batch_id", ["f" * 23, "a" * 25, "f" * 24 + "\n", "A" * 24, 1, None, "../" + "a" * 21]
)
def test_bad_batch(batch_id):
    with pytest.raises(ValueError):
        compute.gaussian_conformer_inputs(*source(), batch_id=batch_id)


@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "tuple",
        "five",
        "duplicate",
        "duplicate_id",
        "duplicate_coords",
        "rank",
        "source",
        "order",
        "frame_key",
        "hash",
        "project",
        "route",
        "charge",
        "solvent",
        "digest",
        "version",
    ],
)
def test_reject_stale_sources_and_bad_shapes(fault):
    p, plan, f = source()
    if fault == "empty":
        f = []
    if fault == "tuple":
        f = tuple(f)
    if fault == "five":
        f = f * 2 + f[:1]
    if fault == "duplicate":
        f[1] = f[0] | {"position": 2}
    if fault == "duplicate_id":
        f[1]["rdkit_id"] = f[0]["rdkit_id"]
    if fault == "duplicate_coords":
        f[1]["xyz"] = "\n".join(f[1]["xyz"].split("\n")[:2] + f[0]["xyz"].split("\n")[2:])
        f[1]["xyz_sha256"] = sha256(f[1]["xyz"].encode()).hexdigest()
    if fault == "rank":
        f[1]["rank"] = 2
    if fault == "source":
        f[0]["source_run_id"] = "0" * 12
    if fault == "order":
        f.reverse()
    if fault == "frame_key":
        f[0]["route"] = ROUTE
    if fault == "hash":
        f[1]["xyz_sha256"] = "0" * 64
    if fault == "project":
        p["id"] = "1" * 12
    if fault == "route":
        plan["method"] = "PBE1PBE"
    if fault == "charge":
        p["systems"][0]["charge"] = True
    if fault == "solvent":
        p["solvent"] = "water"
    if fault == "digest":
        p["events"][0].pop("source_digest")
    if fault == "version":
        p["results"][0]["parameters"]["rdkit_version"] = "unknown"
    with pytest.raises(ValueError):
        inputs(p, plan, f)


def test_reorders_from_titles_and_only_keeps_replayable_observations(logs):
    args = source()
    actual = [
        b"\xef\xbb\xbf" + b.replace(MARKER, FAKE + b"\n " + MARKER).replace(b"\n", b"\r\n")
        for b in reversed(logs)
    ]
    rows = check(args, actual)
    assert [r["position"] for r in rows] == [1, 2] and [r["log_index"] for r in rows] == [2, 1]
    assert [r["energy_eh"] for r in rows] == [-158.031, -316.062]
    assert [r["log_sha256"] for r in rows] == [sha256(raw).hexdigest() for raw in reversed(actual)]
    assert all(0 < r["max_error_angstrom"] <= 5.001e-7 and r["cycles"] == 9 for r in rows)
    assert all("relative_kj_mol" not in r for r in rows)
    raw = json.dumps(rows, allow_nan=False).encode()
    assert all(v not in raw for v in (MARKER, FAKE, b"ALICE_ONLY", b"SYNTHETIC", b"/private"))
    records = [r["evidence"] for r in json.loads(raw)]
    assert [r["rdkit_id"] for r in records] == [22, 13]
    assert [r["rank"] for r in records] == [2, 1]
    assert records[0]["basis_functions"] == 106 and records[0]["alpha"] == records[0]["beta"] == 17
    assert records[0]["source_digest"] == args[0]["events"][0]["source_digest"]
    assert verify(args, records) == rows
    with pytest.raises(ValueError):
        compute.verify_gaussian_conformers(*args, records, batch_id="a" * 24)


@pytest.mark.parametrize("rev", ["A.02", "B.01", "C.01", "D.01", "E.01"])
def test_print_compatibility(rev):
    p, plan, frames = source()
    args = p, plan, frames[:1]
    gjf = inputs(*args)["files"]["frames/01/single.gjf"]
    raw = synthetic_log(gjf, revision=rev, cycles=12)
    if rev[0] in "ABC":
        raw = raw.replace(b"NFock= 12  Conv=0.31D-08", b"Convg  =    0.3123D-08")
    if rev == "D.01":
        raw = raw.replace(b"Version=ES64L-G09RevD.01", b"Version=ES64L-G09RevD")
    raw = raw.replace(b"\\", b"|").replace(ROUTE.encode(), ROUTE.lower().encode())
    (row,) = check(args, [raw])
    assert row["gaussian_version"] == "Gaussian 09 Rev. " + rev
    assert verify(args, [row["evidence"]]) == [row]


@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "missing",
        "tuple",
        "one_again",
        "extra",
        "old",
        "batch",
        "not_bytes",
        "blank",
        "long",
        "unicode_nul",
        "overflow",
        "second_task",
        "postscript",
        "truncated",
        "revision",
        "crossed",
    ],
)
def test_all_or_nothing(logs, fault):
    a, b = logs
    files = {
        "empty": [],
        "missing": [a],
        "tuple": (a, b),
        "one_again": [a, a],
        "extra": [a, b, a],
        "old": [a, b.replace(ROUTE.encode(), OLD.encode())],
        "batch": [a, b.replace(BATCH.encode(), b"0" * 24)],
        "not_bytes": [a, b.decode()],
        "blank": [a, b""],
        "long": [a, b + b"x" * 2097152],
        "unicode_nul": [a, b + b"\0"],
        "overflow": [a, b"\n" * 50001 + b],
        "second_task": [a, b + b],
        "postscript": [a, b + b" additional data\n"],
        "truncated": [a, b[:-41]],
        "revision": [a, b.replace(b"RevD.01", b"RevC.01")],
        "crossed": [a, b.replace(b"-02-9b7838ea81e65aa1607c", b"-01-8ad99a1a2921c38bbb88", 1)],
    }[fault]
    with pytest.raises(ValueError):
        check(source(), files)


@pytest.mark.parametrize(
    "before,after",
    [
        ("Entering Gaussian System", "External command"),
        ("Gaussian 09:", "Gaussian 16:"),
        ("RevD.01", "RevZ.99"),
        (ROUTE, OLD),
        ("PBE1PBE/", "B3LYP/"),
        ("6-31G(d,p)", "def2-SVP"),
        ("UltraFine", "Fine"),
        ("SCF=Tight", "SCF=Loose"),
        ("NoSymm", "Symm"),
        ("5D", "6D"),
        ("#P SP", "#P Opt"),
        ("MW034-", "MW033-"),
        ("-01-8ad99", "-01-bad99"),
        ("0 Multiplicity", "1 Multiplicity"),
        ("Multiplicity = 1", "Multiplicity = 3"),
        ("C 1.53202", "O 1.53202"),
        ("C 1.53202", "C 1.53204"),
        ("Input orientation:", "Standard orientation:"),
        ("Angstroms", "Bohr"),
        ("1          6           0", "2          6           0"),
        ("1          6           0", "1          7           0"),
        ("1          6           0", "1          6           1"),
        ("1.532021 ", "1.532022 "),
        ("1.532021 ", "1.53202 "),
        ("1.532021 ", "NaN "),
        ("1.532021 ", "1e999 "),
        ("1.532021 ", "******* "),
        ("Symmetry turned off", "Symmetry turned on"),
        ("5D, 7F", "6D, 7F"),
        ("106 basis functions", "105 basis functions"),
        ("110 cartesian", "106 cartesian"),
        ("17 alpha", "18 alpha"),
        ("17 beta", "16 beta"),
        ("DFT=T", "DFT=F"),
        ("Ex+Corr=PBE1PBE", "Ex+Corr=B3LYP"),
        ("0.250000", "0.200000"),
        ("1.00D-08 within", "1.00D-05 within"),
        ("128 cycles", "300 cycles"),
        ("energy=1.00D-06", "energy=1.00D-04"),
        ("Cycle   4", "Cycle   6"),
        ("E= -158.030999999000", "E= -158.029999999000"),
        ("RMSDP=3.12D-09", "RMSDP=3.12D-06"),
        ("MaxDP=4.23D-08", "MaxDP=4.23D-05"),
        ("E= -158.031000000000", "E= -158.131000000000"),
        ("E(RPBE1PBE)", "E(UPBE1PBE)"),
        ("E(RPBE1PBE)", "E(RB3LYP)"),
        ("=  -158.031000000", "=  -159.031000000"),
        ("A.U.", "eV"),
        ("9 cycles", "8 cycles"),
        ("Conv=0.31D-08", "Conv=0.98D-08"),
        ("Normal termination", "Error termination"),
        ("termination of Gaussian 09", "termination of Gaussian 16"),
    ],
)
def test_reject_malformed_or_inconsistent_printout(logs, before, after):
    a, b = logs
    bad = a.replace(before.encode(), after.encode(), 1)
    assert bad != a
    with pytest.raises(ValueError, match="第 2 份日志"):
        check(source(), [b, bad])


@pytest.mark.parametrize(
    "extra",
    [
        "--Link1--",
        "Link1: Proceeding to internal job step number 2.",
        "#P SP HF/STO-3G",
        "%chk=outside.chk",
        "SCF Done:  E(RHF) = -100 A.U. after 1 cycles",
        "scf  done: E(RPBE1PBE)",
        "Convergence failure -- run terminated.",
        "SCF has not converged",
        "Error termination",
        "Normal termination of Gaussian 09",
        "Numerical failure = Infinity",
        "Standard orientation:",
        "Z-Matrix orientation:",
        "Frequencies -- 100.0",
        "Optimization completed.",
        "Charge = 0 Multiplicity = 3",
        "Input orientation:",
        "NAtoms=  15",
        "NBasis= 105",
        "Integral grid: Fine",
        "SCRF=PCM",
        "Open shell SCF:",
        "Gaussian 16: EM64L-G16RevC.01",
    ],
)
def test_no_silent_extra_chemistry_or_leaked_paths(logs, extra):
    a, b = logs
    bad = a.replace(MARKER, FAKE + b"\n " + extra.encode() + b"\n " + MARKER)
    with pytest.raises(ValueError) as exc:
        check(source(), [bad, b])
    assert "ALICE_ONLY" not in str(exc.value) and extra not in str(exc.value)


@pytest.mark.parametrize(
    "before,after",
    [
        ("SP\\RPBE1PBE", "Opt\\RPBE1PBE"),
        ("RPBE1PBE", "RB3LYP"),
        ("6-31G(d,p)", "6-31G(d)"),
        (ROUTE, OLD),
        ("MW034", "MW033"),
        ("0,1\\C", "0,3\\C"),
        ("C,0,1.532", "O,0,1.532"),
        ("C,0,1.532", "C,0,2.532"),
        ("RevD.01", "RevC.01"),
        ("HF=-158.031", "HF=-158.032"),
        ("State=1-A", "State=3-A"),
        ("State=1-A", "State=1-A\\MP2=-159.0"),
        ("RMSD=3.12e-09", "RMSD=9.12e-05"),
        ("@", "!"),
    ],
)
def test_independent_archive_crosscheck(logs, before, after):
    a, b = logs
    prefix, archive = a.split(b"1\\1\\SYNTHETIC")
    packed, tail = archive.split(b"\n Normal termination")
    flat = packed.replace(b"\n ", b"")
    changed = flat.replace(before.encode(), after.encode(), 1)
    assert flat != changed
    wrapped = b"\n ".join(changed[i : i + 70] for i in range(0, len(changed), 70))
    bad = prefix + b"1\\1\\SYNTHETIC" + wrapped + b"\n Normal termination" + tail
    with pytest.raises(ValueError):
        check(source(), [bad, b])


@pytest.mark.parametrize(
    "field,new",
    [
        ("log_index", True),
        ("log_index", 2),
        ("log_sha256", "x" * 64),
        ("route", OLD),
        ("cycles", 10),
        ("cycles", True),
        ("method", "RB3LYP"),
        ("charge", False),
        ("revision", "C.01"),
        ("position", 2),
        ("xyz_sha256", "0" * 64),
        ("basis", "def2-SVP"),
        ("energy_eh", -157.0),
        ("energy_eh", float("nan")),
        ("alpha", 99),
        ("beta", False),
        ("title", "pretend"),
        ("rank", 1),
        ("grid", "fine"),
        ("symmetry", True),
        ("orientation_angstrom", []),
        ("archive_energy_eh", -100.0),
        ("archive_rmsd", 1e-4),
        ("max_error_angstrom", -1.0),
        ("iterations", []),
        ("conv", 0.1),
        ("command", "ignored"),
        ("source_digest", "0" * 64),
        ("termination", "error"),
    ],
)
def test_replay_rechecks_observations_even_with_new_checksum(logs, field, new):
    args = source()
    evidence = [r["evidence"] for r in check(args, logs)]
    first = evidence[0]
    first[field] = new
    del first["evidence_sha256"]
    first["evidence_sha256"] = sha256(
        json.dumps(first, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    with pytest.raises(ValueError):
        verify(args, evidence)


def test_no_missing_reordered_or_crossed_evidence(logs):
    args = source()
    one, two = (r["evidence"] for r in check(args, logs))
    for records in ([one], [two, one], [one, one], [one, None], [one, two | {"log_sha256": "0" * 64}]):
        with pytest.raises(ValueError):
            verify(args, records)


@pytest.mark.parametrize(
    "filename,n,cycles",
    [
        ("BSL_opt_freq_DFT.out", 13, None),
        ("Dahlgren_TS.log", 14, None),
        ("OPT_td_g09.out", 30, None),
        ("benzene_freq.log", 12, None),
        ("dvb_chelpg.out", 20, 11),
        ("dvb_gopt_unconverged.log", 20, 12),
        ("irc_point.log", 6, 12),
    ],
)
def test_optional_public_real_print_formats_and_wrong_job_rejection(filename, n, cycles):
    """Independent real sections only. None of these are MolWeave #P PBE1PBE inputs."""
    folder = os.getenv("MOLWEAVE_TEST_G09_LOGS")
    if not folder or not (Path(folder) / filename).is_file():
        pytest.skip("未配置可选公开 Gaussian 09 日志")
    raw = (Path(folder) / filename).read_bytes()
    original = raw.decode("ascii", "replace").splitlines()
    lines = [s.strip() for s in original]
    assert any(re.fullmatch(reader._VERSION, s) for s in lines)
    points = reader._coordinates(lines, lines.index("Input orientation:"), n)
    assert len(points) == n
    if cycles:
        start = next(i for i, s in enumerate(lines) if s.startswith("Requested convergence on RMS"))
        done = next(i for i, s in enumerate(lines) if s.startswith("SCF Done:"))
        steps = reader._iterations(lines, start, done)
        assert len(steps) == cycles and steps[-1][2] <= 1e-8
        assert steps[-1][1] == pytest.approx(float(lines[done].split("=")[1].split()[0]), abs=1e-9)
    if filename in ("Dahlgren_TS.log", "OPT_td_g09.out", "dvb_chelpg.out"):
        _, _, archive = reader._archive(original)
        assert archive[0][3] == "SP" and any(s.startswith("HF=") for s in archive[-1])
    p, plan, frames = source()
    with pytest.raises(ValueError):
        check((p, plan, frames[:1]), [raw])
