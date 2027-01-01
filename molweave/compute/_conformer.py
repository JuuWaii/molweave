"""Read-only RDKit representative preflight, single-frame execution and offline replay."""

import json
import math
import re
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _conformer_worker as worker
from . import _process, _run
from ._li_pbe0 import _close, _iteration, _same

_ERRORS = (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, IndexError, RecursionError)
_FRAME_KEYS = {"position", "rank", "rdkit_id", "source_run_id", "xyz", "xyz_sha256"}
_SUMMARY = {"status", "energy_eh", "cycles", "converged", "grid_points", "trace_ds"}


class _Unsupported(ValueError):
    """A bounded, user-facing eligibility error with no source or engine text."""


def _check(ok):
    if not ok:
        raise ValueError("代表构象的来源、电子态、坐标或求解器记录不一致。")


def _source(project, plan, frame):
    """Check source identity and sampling protocol. The host also replays SDF and audit rows."""
    from molweave import geometry_source
    from molweave.ensemble import _conformers, _sample

    (row,) = [r for r in project["results"] if r.get("run_id") == frame["source_run_id"]]
    (event,) = [e for e in project["events"] if e.get("run_id") == frame["source_run_id"]]
    _check(
        row["source"] == row["engine"] == event["action"] == "rdkit"
        and row["plan_id"] == event["plan_id"] == plan["id"]
        and event["statuses"] == [row["status"]]
        and row["system_id"] == "s1"
        and row["status"] in ("success", "partial")
        and row["method"] == plan["method"]
        and row["basis"] == plan["basis"]
        and not row.get("comparison")
        and not row.get("association")
        and event["source_digest"] == geometry_source.source_digest(project, row)
    )
    params = row["parameters"]
    version = params["rdkit_version"]
    _check(
        _same(
            params,
            {
                "rdkit_version": version,
                "seed": _sample.SEED,
                "threads": 1,
                "requested": _sample.COUNT,
                "max_embed_attempts_per_conformer": _sample.EMBED_TRIES,
                "max_mmff_steps": _sample.MMFF_STEPS,
                "heavy_rmsd_A": _conformers.RMS_TOL,
                "energy_tolerance_kcal_mol": _conformers.ENERGY_TOL,
            },
        )
    )
    values = {r["label"]: r["value"] for r in row["values"]}
    count, valid, converged, embedded = [
        values[name] for name in ("代表构象数", "校验通过", "优化收敛", "实际嵌入")
    ]
    _check(
        len(values) == len(row["values"])
        and all(type(n) is int for n in (count, valid, converged, embedded))
        and _same(row["representative_count"], count)
        and 1 <= frame["rank"] <= count <= valid <= converged <= embedded <= _sample.COUNT
        and 0 <= frame["rdkit_id"] < embedded
        and 1 <= frame["position"] <= min(count, 4)
        and (valid < _sample.COUNT) == (row["status"] == "partial")
    )
    return version, row["status"], event["source_digest"], values


def _graph(project, plan):
    from rdkit import Chem

    from molweave.chemistry.batch import _selected
    from molweave.ensemble import _conformers
    from molweave.visual.formats import xyz_text

    _check(project["selected_plan_id"] == plan["id"] == "rdkit-conformers")
    (saved,) = [p for p in project["plans"] if p["id"] == plan["id"]]
    _check(_same(plan, saved) and not plan.get("blockers") and plan.get("task") == "conformers")
    (system,) = project["systems"]
    (st,) = project["structures"]
    for obj in (project, system, st):
        _check(
            obj.get("solvent", "").strip().casefold()
            in {"", "气相", "真空", "无", "无溶剂", "gas", "vacuum", "gas phase", "none"}
            and obj.get("solvent_model") in (None, "")
            and obj.get("fragments", []) == []
            and obj.get("periodic", False) is False
            and obj.get("cell", []) == []
            and _same(obj.get("pbc", [False] * 3), [False] * 3)
        )
    _check(_same(st.get("formal_charge", 0), 0) and st["xyz"] == xyz_text(st))
    # The existing selector rechecks the executable fields without comparing obsolete UI text.
    rebuilt = _selected(project)
    _check(
        rebuilt["id"] == plan["id"] and _same(rebuilt.get("recipe_version"), plan.get("recipe_version"))
    )
    _, mol, elements, original_bonds = _conformers._validate(project, plan)
    _check(_same(st["bonds"], original_bonds))
    if not (
        2 <= len(elements) <= 24
        and set(elements) <= worker.Z.keys()
        and {"C", "H"} <= set(elements)
        and len(elements) - elements.count("H") <= 12
        and sum(worker.Z[e] for e in elements) <= 80
    ):
        raise _Unsupported(
            "代表构象复算限完整的中性 H/C/N/O/F 有机分子，需同时含 C 和 H，最多 24 个原子、12 个重原子和 80 个电子。"
        )
    # Keep aromatic and stereochemical labels on mol; only the integer valence check needs Kekulé.
    graph = Chem.Mol(mol)
    Chem.Kekulize(graph, clearAromaticFlags=True)
    bonds = []
    for bond in graph.GetBonds():
        order = bond.GetBondTypeAsDouble()
        _check(order in (1, 2, 3))
        ends = sorted((bond.GetBeginAtomIdx() + 1, bond.GetEndAtomIdx() + 1))
        bonds.append([*ends, int(order)])
    return mol, elements, sorted(bonds), worker.digest(system["text"].encode())


def _input(project, plan, frame):
    import numpy as np

    from molweave.ensemble import _conformers, _sample

    _check(
        type(frame) is dict
        and frame.keys() == _FRAME_KEYS
        and all(type(frame[k]) is int for k in ("position", "rank", "rdkit_id"))
        and all(type(frame[k]) is str for k in ("source_run_id", "xyz", "xyz_sha256"))
    )
    text = frame["xyz"]
    _check(
        0 < len(text) <= 4096 and text.isascii() and worker.digest(text.encode()) == frame["xyz_sha256"]
    )
    mol, elements, bonds, smiles_sha = _graph(project, plan)
    version, status, source_digest, values = _source(project, plan, frame)
    lines = text.splitlines()
    _check(len(lines) == len(elements) + 2 and lines[0] == str(len(elements)))
    rank = frame["rank"]
    for check_rank, delta in (
        (1, 0.0),
        (2, values.get("第二个代表的相对势能")),
        (values["代表构象数"], values.get("代表构象势能跨度")),
    ):
        if rank == check_rank and delta is not None:
            _check(
                type(delta) in (int, float)
                and math.isfinite(delta)
                and delta >= 0
                and lines[1] == f"Representative {rank} MMFF94s relative {delta:.8f} kcal/mol"
            )
    atoms = []
    for line, expected in zip(lines[2:], elements, strict=True):
        symbol, x, y, z = line.split()
        _check(symbol == expected)
        atoms.append([symbol, [float(x), float(y), float(z)]])
    identity = {k: v for k, v in frame.items() if k != "xyz"}
    identity.update(
        rdkit_version=version,
        source_status=status,
        source_digest=source_digest,
        source_smiles_sha256=smiles_sha,
        xyz_title=lines[1],
    )
    # worker.job regenerates and hashes the exact original 10-decimal XYZ, including the final LF.
    data = worker.job(atoms, bonds, identity)
    conf = _conformers._conformer(np.array([xyz for _, xyz in atoms]))
    _check(_sample.stereo_matches(mol, conf))
    return mol, data


def validated_representative(project: dict, plan: dict, frame: dict):
    """Recover a checked graph and full-precision sites without sampling or running a solver."""
    try:
        return _input(project, plan, frame)
    except _Unsupported:
        raise
    except (*_ERRORS, RuntimeError, StopIteration) as exc:
        raise ValueError(
            "请核对已选的 RDKit 来源、采样版本、代表序号、全氢分子图和原始坐标。只支持气相中性单重态。"
        ) from exc


def conformer_pbe0_input(project: dict, plan: dict, frame: dict) -> bytes:
    """Prepare one frame from the host's audited representative. Never embed or run PySCF."""
    _, data = validated_representative(project, plan, frame)
    return worker.encode(data)


def _numeric(x):
    return type(x) is float and math.isfinite(x)


def _transcript(meta, summary, raw, log, history, digest):
    lines = log.decode("ascii").split("\n")
    _check(lines[0] == json.dumps(meta, sort_keys=True))
    _check(
        lines[-3:] == [json.dumps(summary, sort_keys=True), "result_sha256=" + worker.digest(raw), ""]
    )
    native = lines[1:-3]
    _check(worker.digest(("\n".join(native) + "\n").encode()) == digest)
    _check(
        native[:6]
        == [
            "method = RKS",
            "SCF conv_tol = 1e-10",
            "SCF max_cycles = 80",
            "direct_scf = True",
            "XC library pyscf.dft.libxc version " + meta["versions"]["libxc"],
            "XC functionals = PBE0",
        ]
    )
    _check(len(native) == len(history) + 9)
    initial = re.fullmatch(r"init E=\s*(\S+)", native[6])
    _check(initial and math.isfinite(float(initial[1])))
    previous = float(initial[1])
    for i, (line, energy) in enumerate(zip(native[7:-2], history, strict=True), 1):
        de, gradient = _iteration(line, str(i), energy, previous)
        previous = energy
    _check(de <= 1e-10 and gradient <= 1e-5)
    energy = summary["energy_eh"]
    de, gradient = _iteration(native[-2], None, energy, history[-1])
    _check(de <= 1e-8 and gradient <= 1e-4)
    final = re.fullmatch(r"converged SCF energy = (\S+)", native[-1])
    _check(final and _close(final[1], energy))


def verify_transcript(payload, files):
    """Replay the isolated RKS worker against an independently rebuilt input."""
    _check(
        type(files) is dict
        and files.keys() == {"result.json", "output.log"}
        and all(type(v) is bytes and 0 < len(v) <= 256 * 1024 for v in files.values())
    )
    raw = files["result.json"]
    data = json.loads(raw)
    _check(raw == worker.encode(data))
    versions = data["versions"]
    _check(
        versions.keys() == {"pyscf", "numpy", "scipy", "libxc"}
        and versions["pyscf"] == worker.SETTINGS["pyscf_version"]
        and all(re.fullmatch(r"[0-9][0-9a-zA-Z.+_-]{0,31}", v) for v in versions.values())
    )
    meta = worker.metadata(json.loads(payload), payload, versions)
    _check(
        data.keys() == meta.keys() | _SUMMARY | {"scf_history_eh", "scf_log_sha256"}
        and _same(meta, {k: data[k] for k in meta})
    )
    summary = {k: data[k] for k in _SUMMARY}
    h = data["scf_history_eh"]
    _check(
        data["status"] == "success"
        and data["converged"] is True
        and type(data["cycles"]) is int
        and type(h) is list
        and 1 <= len(h) == data["cycles"] <= 80
        and all(map(_numeric, h))
        and (len(h) == 1 or abs(h[-1] - h[-2]) < 1e-10)
        and _numeric(data["energy_eh"])
        and -10000 < data["energy_eh"] < 0
        and abs(h[-1] - data["energy_eh"]) <= 1e-8
        and _numeric(data["trace_ds"])
        and abs(data["trace_ds"] - meta["electrons"]) < 1e-7
        and type(data["grid_points"]) is int
        and data["grid_points"] > 0
    )
    _transcript(meta, summary, raw, files["output.log"], h, data["scf_log_sha256"])
    return data


def _verify(payload, files):
    data = verify_transcript(payload, files)
    return {
        "status": "success",
        "energy_eh": data["energy_eh"],
        "cycles": data["cycles"],
        "pyscf_version": data["versions"]["pyscf"],
        "message": "固定几何 RKS PBE0/def2-SVP 单点收敛。",
    }


def verify_conformer_pbe0(project: dict, plan: dict, frame: dict, files: dict[str, bytes]) -> dict:
    """Rebuild the exact input and replay both records without the external engine."""
    payload = conformer_pbe0_input(project, plan, frame)
    try:
        return _verify(payload, files)
    except _ERRORS as exc:
        raise ValueError("代表构象的输入、运行设置、电子数、SCF 收敛与能量记录不符。") from exc


def run_conformer_pbe0(
    project: dict, plan: dict, frame: dict, *, timeout: int = 300, cancelled=None
) -> dict[str, bytes]:
    """Run one approved representative. No artifacts are returned on any failure."""
    if (
        type(timeout) is not int
        or not 1 <= timeout <= 300
        or (cancelled is not None and not callable(cancelled))
    ):
        raise ValueError("每帧须给定 1–300 秒的整数时限及有效取消检测。")
    deadline = time.monotonic() + timeout

    def should_stop():
        flag = cancelled() if cancelled is not None else False
        if type(flag) is not bool:
            raise RuntimeError("取消状态无效，未采纳数值。")
        return flag

    def checkpoint():
        if should_stop():
            raise RuntimeError("代表构象计算已取消，未采纳数值。")
        if time.monotonic() >= deadline:
            raise RuntimeError("代表构象计算超时，未采纳数值。")

    checkpoint()
    payload = conformer_pbe0_input(project, plan, frame)
    checkpoint()
    exe = _process.executable("pyscf")
    try:
        with TemporaryDirectory(prefix="mw-conformer-") as temp:
            work = Path(temp)
            (work / "job.json").write_bytes(payload)
            log, _, failure = _process.execute(
                "pyscf-conformer", exe, work, deadline, cancelled=should_stop
            )
            if failure:
                raise RuntimeError(failure)
            checkpoint()
            files = {"result.json": _run._worker_output(work), "output.log": log}
            _verify(payload, files)
    except (*_ERRORS, OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("代表构象单点未形成可复核的完整记录，未采纳数值。") from exc
    checkpoint()
    return files
