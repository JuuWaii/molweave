"""Offline checks of the release assertions and failure injection, without network or engines."""

import json
import runpy
from pathlib import Path

import pytest


@pytest.fixture
def guard():
    return runpy.run_path(str(Path(__file__).with_name("offline.py")))


@pytest.mark.parametrize(
    "event,args",
    [
        ("socket.connect", (None, ("192.0.2.1", 80))),
        ("socket.getaddrinfo", ("example.invalid", 443, 0, 0, 0)),
        ("socket.gethostbyname", (b"example.invalid",)),
        ("socket.sendto", (None, ("2001:db8::1", 8080, 0, 0))),
        ("socket.bind", (None, ("0.0.0.0", 0))),
    ],
)
def test_offline_guard(guard, event, args, capsys):
    hook = guard["check_socket"]
    hook("socket.connect", (None, ("127.0.0.1", 9000)))
    hook("socket.bind", (None, ("::1", 0, 0, 0)))
    with pytest.raises(PermissionError):
        hook(event, args)
    error = capsys.readouterr().err
    assert "QA_NETWORK_DENIED" in error and "example.invalid" not in error


@pytest.mark.parametrize(
    "command", [["python", "-I", "_xtb_worker.py"], 'python -I "test path/_xtb_worker.py"']
)
def test_inject_only_second_frame(guard, command, tmp_path):
    hook = guard["deny_second_frame"]
    args = ("python", command, tmp_path, None)
    for i in [1, 2, 3]:
        (tmp_path / "job.json").write_text(json.dumps({"frame_index": i}), encoding="ascii")
        if i == 2:
            with pytest.raises(PermissionError):
                hook("subprocess.Popen", args)
        else:
            hook("subprocess.Popen", args)


def test_reject_invalid_ranking_and_units():
    # Synthetic, dimensionless test doubles for the checker. Never used in actual release runs.
    batch = runpy.run_path(str(Path(__file__).with_name("xtb_batch.py")))
    records = []
    rows = []
    for i, e in enumerate([1.0, 0.0], 1):
        records.append(
            {
                "frame_index": i,
                "status": "success",
                "energy_eh": e,
                "converged": True,
                "method": "GFN2-xTB",
                "versions": {"tblite": "0.8.0"},
                "atom_count": 2,
                "charge": 0,
                "multiplicity": 1,
                "atomic_charges_e": [0, 0],
                "force_vectors_au": [[3, 4, 0], [-3, -4, 0]],
            }
        )
        rows.append(
            {
                "frame_index": i,
                "status": "success",
                "source_index": 3 - i,
                "energy_rank": 3 - i,
                "energy_eh": e,
                "max_force_eh_bohr": 5.0,
                "relative_kj_mol": e * 2625.49964,
            }
        )
    summary = {
        "batch_source": "rdkit",
        "atom_count": 2,
        "charge": 0,
        "lowest_frame": 2,
        "spread_kj_mol": 2625.49964,
        "frames": rows,
    }
    verify = batch["verify_numbers"]
    verify(summary, records)
    for field, wrong in (
        ("source_index", 1),
        ("energy_rank", 1),
        ("max_force_eh_bohr", 4),
        ("relative_kj_mol", 627.5),
        ("energy_eh", float("nan")),
    ):
        invalid = [{**rows[0], field: wrong}, rows[1]]
        with pytest.raises(AssertionError):
            verify({**summary, "frames": invalid}, records)
