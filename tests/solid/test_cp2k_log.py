import json
from pathlib import Path

import pytest

from molweave.solid import parse_cp2k_log as parse


@pytest.mark.parametrize(
    "name, energy, first, last",
    [
        ("pbe", -31.491228455435234, -31.8233187413, -31.4912284554),
        ("pbe-d3", -31.534391729534459, -31.8664820154, -31.5343917295),
    ],
)
def test_linux_2025_silicon_without_printed_forces(name, energy, first, last):
    # Selected verbatim output lines from the team's initial Linux CP2K run.
    text = Path(__file__).with_name(f"crystal-a-{name}.txt").read_text(encoding="utf-8")
    result = parse(text)
    assert result["version"] == "2025.1" and result["atom_count"] == 8
    assert result["charge"] == 0 and result["multiplicity"] == 1
    assert result["normal_termination"] and result["scf_converged"]
    assert result["scf_steps"] == len(result["scf_history_eh"]) == 12
    assert "PBE" in result["method"] and ("DFT-D3" in result["method"]) == ("d3" in name)
    assert "DZVP-MOLOPT-SR-GTH-q4" in result["basis"] and "GTH-PBE-q4" in result["basis"]
    assert result["scf_history_eh"][0] == first and result["scf_history_eh"][-1] == last
    assert result["energy_eh"] == energy
    assert result["values"][0]["value"] == energy
    assert result["status"] == "partial" and "force_vectors_au" not in result
    assert any("原子力" in s for s in result["warnings"])


def test_modern_force_norm_and_history(modern):
    result = parse("\ufeff" + modern.replace("\n", "\r\n"), system_id="s3")
    assert result["engine"] == "cp2k" and result["system_id"] == "s3"
    assert result["status"] == "success" and result["energy_eh"] == -8.1
    assert result["force_vectors_au"] == [[0.003, -0.004, 0], [-0.003, 0.004, 0]]
    assert result["max_force_au"] == 0.005
    assert result["scf_history_eh"] == [-8.521, -8]
    assert [v["unit"] for v in result["values"]] == ["Eh", "Eh/bohr"]
    assert modern.splitlines()[result["evidence_lines"]["energy"] - 1].strip().startswith("ENERGY|")
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("unit", ["(a.u.):", "[a.u.]:", "[hartree]"])
def test_legacy_forces(unit):
    text = f"""CP2K| version string: CP2K version 9.0
 *** SCF run converged in 3 steps ***
 ENERGY| Total FORCE_EVAL ( QS ) energy {unit} -12.50
 ATOMIC FORCES in [a.u.]

 # Atom Kind Element X Y Z
  1 1 Si -0.001 0.0 0.0
  2 1 Si  0.001 0.0 0.0
 SUM OF ATOMIC FORCES 0.0 0.0 0.0 0.0
 **** **** ****** ** PROGRAM ENDED AT 2021-10-01 20:09:10.111"""
    result = parse(text)
    assert result["status"] == "success"
    assert result["force_vectors_au"] == [[-0.001, 0, 0], [0.001, 0, 0]]
    assert "scf_history_eh" not in result


@pytest.mark.parametrize(
    "before,after",
    [
        ("FORCES|      2", "FORCES|      4"),
        ("FORCES|      2", "FORCES|      1"),
        ("-3.0E-03", "NaN"),
        ("3.0E-03", "1.1E+999"),
        ("5.0E-03", "7.0E-03"),
        ("- Atoms: 2", "- Atoms: 3"),
        ("Total atomic force", "Total"),
        ("[hartree/bohr]", "[eV/angstrom]"),
        ("FORCES| Sum", "FORCES| missing"),
    ],
)
def test_bad_force_table(modern, before, after):
    result = parse(modern.replace(before, after))
    assert result["status"] == "partial"
    assert result["energy_eh"] == -8.1 and "force_vectors_au" not in result


@pytest.mark.parametrize("token", ["NaN", "inf", "1e+6000", "1e-65536", "*****", "0x22", "3.5_1"])
def test_invalid_energy_never_replaced_by_scf(modern, token):
    result = parse(modern.replace("-8.100D+00", token))
    assert result["status"] != "success" and not result["values"] and "energy_eh" not in result
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    "line",
    [
        "SCF run NOT converged",
        "*** SCF run NOT converged after 120 steps ***",
        "outer SCF loop NOT converged",
        "*** ERROR in qs ***",
        "MPI_ABORT was invoked",
        "* [ABORT] *",
        "ERROR: invalid input",
    ],
)
def test_errors_override_positive_markers(modern, line):
    result = parse(modern + line)
    assert result["status"] == "failed" and not result["values"]
    assert "energy_eh" not in result and "force_vectors_au" not in result


def test_energy_only_no_gap_or_free_energy_confusion(modern):
    text = (
        modern.split(" FORCES|")[0].replace("ENERGY_FORCE", "ENERGY")
        + """
 ENERGY| Total FORCE_EVAL ( QS ) gap [hartree] 1.50
 ENERGY| Total FORCE_EVAL ( QS ) free energy [hartree] -55.50
 PROGRAM ENDED AT 2026-02-13 10:11:32.000"""
    )
    result = parse(text)
    assert result["status"] == "success" and result["energy_eh"] == -8.1
    assert "force_vectors_au" not in result


def test_discontinuous_scf_table_is_omitted(modern):
    result = parse(modern.replace("2 DIIS", "3 DIIS"))
    assert "scf_history_eh" not in result and any("迭代" in s for s in result["warnings"])


def test_no_splicing_or_fallback(modern):
    for text in (
        modern + modern,
        modern + "PROGRAM STARTED AT 2026-01-01",
        modern + "SCF WAVEFUNCTION OPTIMIZATION",
        modern.replace("ENERGY_FORCE", "GEO_OPT"),
        modern.split("PROGRAM ENDED")[0],
        modern.replace("SCF run converged", "unknown"),
        modern.replace("[hartree]", "[eV]"),
        modern.replace("energy [hartree]", "free energy [hartree]"),
    ):
        result = parse(text)
        assert result["status"] != "success"
        assert not result["values"] and "force_vectors_au" not in result


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Gaussian Normal termination",
        "CP2K|\0",
        "x" * 16385,
        "\n" * 250001 + "x",
        "过" * 3600000,
        None,
    ],
)
def test_reject_invalid_logs(text):
    with pytest.raises(ValueError):
        parse(text)


def test_invalid_identifier(modern):
    with pytest.raises(ValueError):
        parse(modern, system_id="../s1")


@pytest.mark.parametrize(
    "name,energy,fy_first",
    [
        ("pbe", -31.491228455435234, 2.75584500e-11),
        ("pbe-d3", -31.534391729534459, 2.75584503e-11),
    ],
)
def test_linux_2025_silicon_with_printed_forces(name, energy, fy_first, tmp_path):
    import csv
    import math

    from molweave import visual

    text = Path(__file__).with_name(f"crystal-b-{name}.txt").read_text(encoding="utf-8")
    result = parse(text)
    assert result["status"] == "success" and result["normal_termination"]
    assert result["energy_eh"] == energy and len(result["scf_history_eh"]) == 12
    assert result["atom_count"] == len(result["force_vectors_au"]) == 8
    assert result["force_vectors_au"][0][1] == fy_first
    assert result["max_force_au"] == pytest.approx(1.16211632e-8, rel=1e-8, abs=0)
    rows = [s.split() for s in text.splitlines() if s.strip().startswith("FORCES|")]
    for i, v in enumerate(result["force_vectors_au"], 1):
        assert v == list(map(float, rows[i + 1][2:5]))
        assert math.isclose(math.hypot(*v), float(rows[i + 1][-1]), rel_tol=1e-8)

    # The normal workbench renderer consumes both series, with no rescaling of CSV vectors.
    data = visual.render_results({}, {"system_ids": ["s1"]}, [dict(result, source="import")], tmp_path)
    assert len(data["figures"]) >= 2
    for figure in data["figures"]:
        assert (tmp_path / figure["path"]).is_file()
    csv_files = [tmp_path / item["path"] for item in data["files"] if item["kind"] == "csv"]
    rows = [list(csv.reader(path.read_text(encoding="utf-8-sig").splitlines())) for path in csv_files]
    forces = next(table for table in rows if len(table) == 9)
    assert [list(map(float, row[1:4])) for row in forces[1:]] == result["force_vectors_au"]
