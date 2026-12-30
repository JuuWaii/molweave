"""Negative controls deliberately refresh internal digests after each inconsistent change."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pytest

from molweave import examples
from molweave.compute import _metal_pair as calc
from molweave.compute import _metal_worker as worker
from molweave.compute import _process
from tests.compute import metal_fixture as fake


def _data():
    atoms = []
    for line in examples.AQUA_IRON.strip().splitlines()[2:]:
        e, *nums = line.split()
        atoms.append([e, [float(x) for x in nums]])
    return worker.job(atoms, "pbe", "1" * 64, "2" * 64, "a" * 12)


def _change(files, result):
    """Rebind each state to the whole output, but retain the independent SCF evidence."""
    raw = worker.encode(result)
    old = json.loads(files["done.json"])
    log = files["output.log"].replace(
        worker.digest(files["done.json"]).encode(), worker.digest(raw).encode()
    )
    for left, right in zip(old["states"], result["states"], strict=True):
        log = log.replace(
            worker.digest(worker.encode(left)).encode(), worker.digest(worker.encode(right)).encode()
        )
    return {**files, "done.json": raw, "output.log": log}


def test_independent_orbital_metric_trace_energy_and_native_records():
    data = _data()
    files = fake.fixture(data)
    view = calc.verify(data, files)
    assert view["delta_eh"] < 0 and view["states"][1]["s2"] == 6.01
    for field, bad in [
        ("spin", 0),
        ("multiplicity", 1),
        ("n_alpha", 44.0),
        ("n_beta", 41),
        ("n_alpha", 43),
        ("s2", 6.0),
        ("target_s2", 6.01),
        ("formalism", "RKS"),
        ("energy_eh", -1600.03),
        ("grid_points", 1),
        ("converged", False),
        ("converged", 1),
        ("cycles", 90),
        ("shell_sha256", []),
        ("aux_sha256", ["0" * 64] * 19),
        ("scf_log_sha256", "0" * 64),
        ("input_sha256", "0" * 64),
    ]:
        body = json.loads(files["done.json"])
        body["states"][1][field] = bad
        with pytest.raises(ValueError):
            calc.verify(data, _change(files, body))
    for change in [
        lambda state: state["occupations"][0].__setitem__(0, 0.5),
        lambda state: state["occupations"][1].__setitem__(79, 1.0),
        lambda state: state["occupied"].reverse(),
        lambda state: state["occupied"].__setitem__(1, worker._pack(np.eye(175, 40))),
        lambda state: state["trace"][-1].update(gradient=0.01),
        lambda state: state["trace"][1].update(previous_eh=-100.0),
        lambda state: state["trace"].reverse(),
        lambda state: state["components"].update(exc=-121.0),
        lambda state: state["components"].update(nuc=state["components"]["nuc"] + 1, coul=1199.0),
    ]:
        body = json.loads(files["done.json"])
        change(body["states"][1])
        with pytest.raises(ValueError):
            calc.verify(data, _change(files, body))
    body = json.loads(files["done.json"])
    body["overlap"] = worker._pack(np.eye(175) * 1.000001)
    with pytest.raises(ValueError):
        calc.verify(data, _change(files, body))
    for patch in [
        {"job.json": worker.encode(dict(data, method="pbe0"))},
        {"output.log": files["output.log"][1:]},
        {"done.json": files["done.json"] + b"\n"},
        {"job.json": b"x" * 8193},
        {"extra": b"oops"},
    ]:
        with pytest.raises(ValueError):
            calc.verify(data, files | patch)


def test_state_and_point_inputs_never_interchangeable():
    data = _data()
    files = fake.fixture(data)
    for new in [
        dict(data, run_id="b" * 12),
        dict(data, method="pbe0", settings=worker.settings("pbe0")),
        dict(data, atoms=data["atoms"][::-1]),
    ]:
        incoming = fake.fixture(new)
        for name in files:
            with pytest.raises(ValueError):
                calc.verify(data, {**files, name: incoming[name]})
    body = json.loads(files["done.json"])
    body["states"][1]["energy_eh"] = body["states"][1]["trace"][-1]["energy_eh"]
    with pytest.raises(ValueError):
        calc.verify(data, _change(files, body))


def test_fresh_workspace_no_inherited_secrets_timeout_and_nonconvergence(monkeypatch, tmp_path):
    key = "pyscf-metal-pair"
    monkeypatch.setenv("PYSCF_CONFIG_FILE", "private-marker")
    monkeypatch.setenv("MOLWEAVE_AI_API_KEY", "private-marker")
    env = _process._environment(tmp_path, key)
    assert "private-marker" not in str(env)
    assert (
        env["PYSCF_MAX_MEMORY"] == "1152"
        and env["OMP_NUM_THREADS"] == env["OPENBLAS_NUM_THREADS"] == "1"
    )
    assert _process._WORKERS[key] == "_metal_worker.py"
    data = _data()
    work = []

    def closed(engine, exe, path, deadline, *, cancelled):
        assert engine == key and [f.name for f in path.iterdir()] == ["job.json"]
        assert (path / "job.json").read_bytes() == worker.encode(data)
        work.append(path)
        (path / "progress").write_bytes(b"5")
        cancelled()
        return b"not a complete first SCF", b"private-marker\nSCF_NOT_CONVERGED\r\n", "error"

    monkeypatch.setattr(_process, "execute", closed)
    seen = []
    for stop, deadline, reason in [
        (False, 0, "timeout"),
        (False, time.monotonic() + 5, "scf"),
        (True, 0, "cancelled"),
    ]:
        assert calc.execute(data, Path("unused"), lambda stop=stop: stop, seen.append, deadline) == (
            reason,
            {},
        )
    assert seen == [5, 5, 5] and len(set(work)) == 3 and not any(f.exists() for f in work)
    output = calc.record_log(b"", b"private-marker OpenMP is not available\nWARN: HOMO 1 >= LUMO 0\n")
    assert b"private-marker" not in output and b'"occupation_warnings":1' in output
