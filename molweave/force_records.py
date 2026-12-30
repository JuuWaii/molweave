"""Reconstruct one archived single point. No engine discovery, subprocess, or new geometry."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime
from hashlib import sha256

from . import frame_energies, schema_versions
from ._report_zip import Archive
from .chemistry import writers
from .chemistry.context import context as chemical_context
from .chemistry.periodic import cp2k_text
from .chemistry.planning import plans
from .compute import _frame_point
from .sdf_group import fingerprint
from .solid import _grid_log, _kpoints, _run
from .storage import encode
from .structure_evidence import verify_files
from .visual import formats
from .visual.prepare import check_smiles_graph

_META = {"source", "run_id", "plan_id", "recorded_at"}


def _require(ok):
    if not ok:
        raise ValueError("受力记录与所选单点不一致。")


def binding(p, plan, row):
    """A local consistency receipt, not a signature. Bind just this system's original artifacts."""
    sid = row["system_id"]
    files = [
        f
        for f in p["files"]
        if f.get("system_id") == sid
        and (
            f["scope"] == "plan"
            or f["path"].startswith(f"results/{row['run_id']}/output/")
            or (f.get("run_id") == row["run_id"] and f["kind"] == "xyz")
            or (
                f["scope"] == "structure" and f["kind"] in {"xyz", "csv", "sdf", "pdb", "poscar", "cif"}
            )
        )
    ]
    return fingerprint(
        [
            p["id"],
            p["version"],
            plan,
            p["solvent"],
            row,
            files,
            [s for s in p["systems"] if s["id"] == sid],
            [s for s in p["structures"] if s["id"] == sid],
        ]
    )


def _structure(store, p, sid, periodic):
    (s,) = (a for a in p["systems"] if a["id"] == sid)
    (st,) = (a for a in p["structures"] if a["id"] == sid)
    _require(
        st["periodic"] is periodic
        and st["pbc"] == [periodic] * 3
        and all(flag is periodic for flag in st["pbc"])
        and bool(st["cell"]) is periodic
        and not st.get("asymmetric_unit")
        and 0 < len(st["atoms"]) <= (512 if periodic else 256)
        and all(
            encode(s[k]) == encode(st[k])
            for k in ("format", "role", "charge", "multiplicity", "fragments")
        )
        and type(s["charge"]) is int
        and type(s["multiplicity"]) is int
        and s["multiplicity"] == 1
        and not any(src.get(k) for src in (s, st) for k in ("solvent", "solvent_model"))
        and st["xyz"] == formats.xyz_text(st)
    )
    fmt = s["format"]
    if fmt == "smiles":
        _require(not periodic and not st.get("original"))
        # Check the graph without re-embedding. The archived job is the geometry authority.
        check_smiles_graph(s, st)
        original = None
    else:
        _require(
            st["source"] == fmt and st["original"] == s["text"] and 0 < len(s["text"]) <= 4_000_000
        )
        original = s["text"].encode()
        if periodic:
            readers = {"poscar": formats.read_poscar, "cif": formats.read_cif, "xyz": formats.read_xyz}
            # Use the same strictly bounded archived trigonometric basis as XRD on another OS.
            options = {"archived_cell": st["cell"]} if fmt == "cif" else {}
            parsed = readers[fmt](s["text"].strip("\r\n"), **options)
            _require(all(parsed.pbc) and parsed.cell == st["cell"] and parsed.atoms == st["atoms"])
        else:
            # _frame_point regenerates and checks XYZ/PDB as part of the xTB recipe.
            _require(fmt in {"xyz", "pdb"})
    verify_files(
        store,
        p,
        st,
        original,
        st["xyz"].encode("ascii"),
        require_project_url=not isinstance(store, Archive),
    )
    return st


def _file(store, p, sid, path, rid=None):
    (entry,) = (f for f in p["files"] if f["path"] == path)
    kind = path.rsplit(".", 1)[1]
    _require(entry["kind"] == ("log" if kind == "out" else kind))
    if isinstance(store, Archive):
        _require(
            entry["scope"] == ("result" if rid else "plan")
            and entry.get("run_id") == rid
            and entry["system_id"] == sid
            and type(entry["size"]) is int
            and 0 < entry["size"] <= 16 * 1024**2
            and store.size(path) == entry["size"]
            and store.hashes[path] == entry["sha256"]
        )
        return store.read(path, entry["size"])
    return frame_energies._checked_file(store, p, entry, rid=rid, sid=sid)


def _gas(store, p, plan, row, result):
    _require(
        not p.get("cell")
        and not p.get("periodic")
        and not any(p.get("pbc", []))
        and plan["system_ids"] == ["s1"]
        and result["medium"] == "gas"
        and result["converged"] is True
    )
    files = frame_energies._output_files(store, p, row)
    for name in ("s1-xtb-job.json", "s1-xtb.xyz"):
        _require(
            _file(store, p, "s1", "inputs/xtb/" + name)
            == (files[name] if name in files else result["xyz"].encode())
        )
    _require(files["s1-xtb-result.json"] == encode(result) + b"\n")
    _frame_point.verify(p, plan, files, result)
    job = json.loads(files["s1-xtb-job.json"])
    _require(job["task"] == "singlepoint" and job["medium"] == "gas")
    # When saved, the rendering copy is another witness, never the source of positions.
    for f in p["files"]:
        if f.get("run_id") != row["run_id"]:
            continue
        if f["kind"] == "xyz":
            _require(
                f["path"] == f"results/{row['run_id']}/figures/s1-r1-frame.xyz"
                and _file(store, p, "s1", f["path"], row["run_id"])
                == p["structures"][0]["xyz"].encode()
            )
        if f["path"].endswith("/output/s1-xtb-stderr.txt"):
            _file(store, p, "s1", f["path"], row["run_id"])
    return job["positions_angstrom"], [], result["versions"]["tblite"]


def _report_recipe(p, plan):
    # A project title can change the planner's keywords, warnings and explanatory
    # text. Rebuild the versioned physical recipe, not those prose fields. This
    # path cannot issue a job or authorize a project operation.
    context = chemical_context(p)
    (recipe,) = (r for r in plans(context) if r["id"] == plan["id"])
    keys = (
        "recipe_version",
        "id",
        "method",
        "basis",
        "system_ids",
        "ready",
        "engines",
        "blockers",
        "task",
        "solvent_model",
    )
    _require(
        recipe["ready"] is True
        and "cp2k" in recipe["engines"]
        and all(encode(plan[k]) == encode(recipe[k]) for k in keys)
    )
    return context, recipe


def _crystal(store, p, plan, row, result):
    sid, rid = row["system_id"], row["run_id"]
    stem = sid + "-" + plan["id"]
    context, recipe = (
        _report_recipe(p, plan) if isinstance(store, Archive) else writers.selected(p, plan, "cp2k")
    )
    (system,) = (s for s in context.systems if s["id"] == sid)
    payload = _file(store, p, sid, "inputs/cp2k/" + stem + ".inp")
    _require(
        payload == cp2k_text(system, recipe["id"] == "cp2k-pbe-d3").encode("ascii")
        and sha256(payload).hexdigest() == row["input_sha256"]
    )
    prefix = f"results/{rid}/output/"
    outputs = [f for f in p["files"] if f["path"].startswith(prefix) and f.get("system_id") == sid]
    names = {f["path"].removeprefix(prefix + stem) for f in outputs}
    _require(
        (isinstance(store, Archive) or len({f["bundle"] for f in outputs}) == 1)
        and {".out", "-result.json"} <= names <= {".out", "-result.json", "-stderr.txt"}
    )
    log = _file(store, p, sid, prefix + stem + ".out", rid)
    diag = _file(store, p, sid, prefix + stem + "-stderr.txt", rid) if "-stderr.txt" in names else b""
    stored = _file(store, p, sid, prefix + stem + "-result.json", rid)
    _require(sha256(log).hexdigest() == row["output_sha256"] and stored == encode(result) + b"\n")
    # A normal end banner is insufficient. Check the original ENERGY_FORCE output,
    # cell, controls, printed atom sequence, SCF history and the complete force block.
    proof, _ = _grid_log.check_point(payload, log, diag, None)
    _require(proof and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", proof["version"]))
    lines = [line.strip() for line in payload.decode("ascii").splitlines()]
    points = [s.split() for s in lines[lines.index("UNIT angstrom") + 1 : lines.index("&END COORD")]]
    cell = list(_grid_log._cell_vectors(lines).values())
    mesh = list(map(int, _grid_log._one(lines, "SCHEME MONKHORST-PACK ").split()))
    # Ordinary single points allow up to 20 along each axis. The separate
    # k-sensitivity experiment retains its original 512-point cap.
    output = log.decode().splitlines()
    _kpoints.check_sampling(
        output,
        payload,
        {"k_mesh": mesh, "nominal_points": math.prod(mesh)},
        max_points=20**3,
    )
    expected = _run._result(sid, recipe, len(points), log, diag, None)
    expected.update(input_sha256=row["input_sha256"], job_label=stem)
    _require(
        stored == encode(expected) + b"\n"
        and result["energy_eh"] == float(proof["energy_eh_printed"])
        and result["force_vectors_au"]
        == [list(map(float, v)) for v in proof["force_vectors_eh_per_bohr"]]
        and [a["element"] for a in system["atoms"]] == [r[0] for r in points]
    )
    # Keep decimal tokens from these very bytes. A secondary comparison must
    # not re-open the log later or subtract rounded public floats.
    start = lines.index("&CELL") + 2
    evidence = {
        "points": points,
        "lattice": [line.split()[1:] for line in lines[start : start + 3]],
        "k_mesh": mesh,
        "controls": {
            "run_type": _grid_log._one(lines, "RUN_TYPE "),
            "periodic": _grid_log._one(lines, "PERIODIC "),
            "qs": lines[lines.index("&QS") + 1].removeprefix("METHOD "),
            "scheme": _grid_log._one(lines, "SCHEME ").split()[0],
            "eps_scf": float(_grid_log._one(lines, "EPS_SCF ")),
            "max_scf": int(_grid_log._one(lines, "MAX_SCF ")),
            "algorithm": _grid_log._one(lines, "ALGORITHM "),
        },
        "cutoff_ry": int(_grid_log._one(lines, "CUTOFF ")),
        "rel_cutoff_ry": int(_grid_log._one(lines, "REL_CUTOFF ")),
        "energy_printed": proof["energy_eh_printed"],
        "lines": proof["evidence_lines"],
        "dispersion": next(
            (
                clean
                for line in output
                if "DFT-D" in line
                and (clean := " ".join(line.split())).startswith("vdW POTENTIAL| DFT-D")
            ),
            None,
        ),
    }
    return [list(map(float, r[1:])) for r in points], cell, proof["version"], evidence


def read(store, p, q):
    """Return only public, validated numerical fields and a private ticket binding."""
    data, digest, _ = _read(store, p, q)
    return data, digest


def crystal_point(store, p, q):
    """Same point verification, including the exact cell, atom and energy tokens."""
    _require(q.engine == "cp2k")
    return _read(store, p, q)


def _read(store, p, q):
    sid, rid = q.system_id, q.run_id
    periodic = q.engine == "cp2k"
    _require(
        type(p["schema_version"]) is int
        and p["schema_version"] == 1
        and p["version"] in (*schema_versions(1), "0.8.1")
        and (q.plan_id in ("cp2k-pbe", "cp2k-pbe-d3") if periodic else q.plan_id == "xtb-gfn2")
        and p["selected_plan_id"] == q.plan_id
        and q.updated_at == p["updated_at"]
    )
    (plan,) = (x for x in p["plans"] if x["id"] == q.plan_id)
    (event,) = (e for e in p["events"] if e.get("run_id") == rid)
    start = max(i for i, e in enumerate(p["events"]) if e["action"] == "select")
    batch = [r for r in p["results"] if r.get("run_id") == rid]
    (row,) = (r for r in batch if r["system_id"] == sid)
    _require(
        plan["ready"] is True
        and q.engine in plan["engines"]
        and not any(s.get("solvent_model") for s in (p, plan))
        and [r["system_id"] for r in batch] == plan["system_ids"]
        and p["events"][start]["plan_id"] == event["plan_id"] == row["plan_id"] == q.plan_id
        and event in p["events"][start + 1 :]
        and event["action"] == row["source"] == row["engine"] == q.engine
        and event["statuses"] == [r["status"] for r in batch]
        and row["status"] == "success"
        and datetime.fromisoformat(row["recorded_at"]).tzinfo is not None
        and row["method"] == plan["method"]
        and row["basis"] == plan["basis"]
        and row["input_sha256"] == q.input_sha256
        and row["output_sha256"] == q.output_sha256
    )
    if isinstance(store, Archive):
        # report.snapshot removed private bundle IDs. The original local receipt
        # is an opaque input to the portable binding, never a verification shortcut.
        digest = event["force_bindings"][sid]
        _require(periodic and re.fullmatch("[a-f0-9]{64}", digest))
    else:
        digest = binding(p, plan, row)
        if "force_bindings" in event or p["version"] in schema_versions(49):
            _require(event["force_bindings"][sid] == digest)
    if "point_binding" in event or ("frame_origin" in p and p["version"] in schema_versions(45)):
        _require(event["point_binding"] == frame_energies.point_binding(p, plan, row))
    st = _structure(store, p, sid, periodic)
    result = {k: v for k, v in row.items() if k not in _META}
    if periodic:
        xyz, cell, version, evidence = _crystal(store, p, plan, row, result)
    else:
        xyz, cell, version = _gas(store, p, plan, row, result)
        evidence = None
    _require(row["atom_count"] == len(st["atoms"]) and math.isfinite(row["energy_eh"]))
    atoms = []
    for i, (a, pos, force) in enumerate(zip(st["atoms"], xyz, row["force_vectors_au"], strict=True), 1):
        _require(len(pos) == len(force) == 3 and all(math.isfinite(v) for v in (*pos, *force)))
        atoms.append(
            {
                "index": i,
                "element": a["element"],
                "xyz": pos,
                "force": force,
                "norm": math.hypot(*force),
            }
        )
    maximum = max(a["norm"] for a in atoms)
    net = [math.fsum(axis) for axis in zip(*row["force_vectors_au"], strict=True)]
    source = {
        k: row[k]
        for k in (
            "plan_id",
            "engine",
            "run_id",
            "system_id",
            "input_sha256",
            "output_sha256",
            "method",
            "basis",
            "atom_count",
            "charge",
            "multiplicity",
            "scf_steps",
        )
    }
    source.update(
        status="success",
        scf_converged=True,
        version=version,
        project_version=p["version"],
        structure_sha256=sha256(st["xyz"].encode("ascii")).hexdigest(),
        result_sha256=sha256(encode(result) + b"\n").hexdigest(),
    )
    if not periodic:
        source["raw_sha256"] = row["raw_sha256"]
    data = {
        "source": source,
        "energy_eh": row["energy_eh"],
        "periodic": periodic,
        "cell": cell,
        "units": {"xyz": "Å", "cell": "Å", "force": "Eh/bohr", "energy_eh": "Eh"},
        "atoms": atoms,
        "max_force": maximum,
        "max_atoms": [a["index"] for a in atoms if a["norm"] == maximum],
        "net_force": net,
        "net_norm": math.hypot(*net),
        "warnings": [
            "CP2K 周期单点取程序打印的原子力，位置和晶胞取该次输入。极小残量可能受对称性、网格与输出精度影响。"
            if periodic
            else "GFN2-xTB 气相单点逐分量对能量梯度取负。位置与原子顺序取该次作业输入。",
            "固定几何下的受力不能预测运动轨迹或振动模式，也不能证明优化收敛或材料稳定。",
        ],
    }
    return data, fingerprint([digest, event, data]), evidence
