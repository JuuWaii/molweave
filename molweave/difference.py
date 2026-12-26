"""Local, read-only planes and direct line profiles of a verified full-basis counterpoise density difference."""

from __future__ import annotations

import json
import math
import re
from hashlib import sha256
from threading import Lock
from typing import Literal

import numpy as np
from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import __version__, compute, difference_plot, lithium
from .attribution import AUTHOR, LICENSE, NAME, SOURCE
from .models import PlanChoice
from .storage import Conflict, Missing, encode, safe_path
from .visual import prepare_structure
from .visual.formats import xyz_text

ACTION = "/pyscf/difference"
LINE_ACTION = ACTION + "/line"
LINE_INVALID = "请为当前计算指定两个不同的原子编号，编号从 1 开始。"
LINE_COUNT = 201
INVALID = "请选择本项目的 PySCF 差分电子密度记录、截面方向 X/Y/Z 和层号 1–65。"
MISMATCH = "差分电子密度与本次计算的输入、片段、日志或图表不一致。请核对原件并重新计算。"
ABSENT = "这次计算没有可复核的差分场。请核对方案、分片与电子态后另行授权运行 PySCF。"
PLANS = {
    "hf-sto3g": ("HF", "STO-3G"),
    "pbe0-svp": ("PBE0", "def2-SVP"),
    lithium.CP: ("PBE0", "def2-SVP"),
}
SIZE = 65
AXES = "xyz"
_ADDED = ("run_id", "plan_id", "source", "recorded_at")
_ERRORS = (
    Missing,
    OSError,
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
    ValueError,
    ArithmeticError,
)


class FieldRecord(PlanChoice):
    run_id: str = Field(pattern="^[0-9a-f]{12}$")
    system_id: Literal["s1"]


class Line(FieldRecord):
    a: int = Field(ge=1, le=24)
    b: int = Field(ge=1, le=24)


class Section(FieldRecord):
    axis: Literal["x", "y", "z"] | None = None
    index: int | None = Field(default=None, ge=1, le=SIZE)


def _require(ok):
    if not ok:
        raise Conflict(MISMATCH)


def _sha(data):
    return sha256(data).hexdigest()


def _source(store, p):
    """Check both the full-precision structure and, for coordinate inputs, the submitted bytes."""
    (st,) = p["structures"]
    if p["selected_plan_id"] == lithium.CP:
        # A view only. Keep the original system unfragmented and preserve atom order.
        task = lithium._inputs(store, p)
        return dict(st, fragments=[f["atoms"] for f in task.view["cp_fragments"]])
    (s,) = p["systems"]
    _require(st["id"] == s["id"] == "s1" and st["format"] == s["format"])
    _require(not st.get("cell") and not st.get("periodic") and not any(st.get("pbc", [])))
    _require(st["charge"] == s["charge"] == 0 and st["multiplicity"] == s["multiplicity"] == 1)
    _require(st["fragments"] == s["fragments"] and 2 <= len(st["fragments"]) <= 8)
    _require(len(st["atoms"]) == 3 * len(st["fragments"]))

    def saved(name):
        (item,) = [f for f in p["files"] if f["path"] == "structures/s1/" + name]
        _require(item["scope"] == "structure" and item["system_id"] == "s1" and not item.get("run_id"))
        return store.file(p, item).read_bytes()

    _require(saved("s1.xyz") == st["xyz"].encode() == xyz_text(st).encode())
    fmt = s["format"]
    if fmt in {"pdb", "xyz"}:
        _require(saved("s1-original." + fmt) == st["original"].encode() == s["text"].encode())
    else:
        # The only accepted disconnected SMILES has a fixed, local O.O initial geometry.
        _require(fmt == "smiles" and st["source"] == "water_dimer_guess")
    rebuilt = prepare_structure(s)
    _require(not rebuilt["cell"] and not any(rebuilt["pbc"]) and rebuilt["atoms"] == st["atoms"])
    _require(rebuilt["source"] == st["source"])
    return st


def preflight(store, p, plan):
    if plan["id"] in PLANS and any(s.get("fragments") for s in p["systems"]):
        try:
            _source(store, p)
        except _ERRORS as exc:
            raise Conflict(MISMATCH) from exc


def _atoms(st):
    group = {i: f for f, members in enumerate(st["fragments"], 1) for i in members}
    return [
        {
            "index": i,
            "element": a["element"],
            "xyz_angstrom": [a[k] for k in AXES],
            "fragment": group[i],
        }
        for i, a in enumerate(st["atoms"], 1)
    ]


def contact(atoms):
    """Nearest Li/O pair or a cross-fragment H/O pair plus the H fragment oxygen."""
    oxygens = [a for a in atoms if a["element"] == "O"]
    if ions := [a for a in atoms if a["element"] == "Li"]:
        (li,) = ions
        return li, min(
            oxygens, key=lambda o: (math.dist(li["xyz_angstrom"], o["xyz_angstrom"]), o["index"])
        )
    _, h, o = min(
        (
            (math.dist(h["xyz_angstrom"], o["xyz_angstrom"]), h, o)
            for h in atoms
            for o in oxygens
            if h["element"] == "H" and h["fragment"] != o["fragment"]
        ),
        key=lambda t: (t[0], t[1]["index"], t[2]["index"]),
    )
    return next(a for a in oxygens if a["fragment"] == h["fragment"]), h, o


def _grid_metadata(r, st, field):
    info = r["density_difference"]
    grid = field["values"]
    _require(grid.shape == (SIZE,) * 3 and grid.dtype == np.float64 and np.isfinite(grid).all())
    _require(grid.min() < 0 < grid.max() and info["unit"] == "e/bohr^3" and info["grid"] == SIZE)
    _require(info["fragment_count"] == len(st["fragments"]) and abs(info["trace_delta"]) < 1e-7)
    factor = field["bohr_angstrom"]
    _require(0.52917 < factor < 0.52918 and factor == info["bohr_angstrom"])
    _require(info["origin_bohr"] == field["origin_bohr"] and info["step_bohr"] == field["step_bohr"])
    origin = np.array(field["origin_bohr"], dtype=float) * factor
    step = np.array(field["step_bohr"], dtype=float) * factor
    _require(origin.shape == step.shape == (3,) and np.isfinite([origin, step]).all() and min(step) > 0)
    atoms = _atoms(st)
    xyz = np.array([a["xyz_angstrom"] for a in atoms])
    _require(np.all(xyz >= origin) and np.all(xyz <= origin + (SIZE - 1) * step))
    return {
        **({"cp_fragments": r["cp_fragments"]} if r["plan_id"] == lithium.CP else {}),
        **{k: r[k] for k in ("plan_id", "run_id", "system_id", "method", "basis", "input_sha256")},
        **{k: info[k] for k in ("grid", "fragment_count", "trace_delta", "unit", "cube_sha256")},
        "origin_angstrom": origin.tolist(),
        "step_angstrom": step.tolist(),
        "atoms": atoms,
        "software": {
            "name": NAME,
            "authors": AUTHOR,
            "version": __version__,
            "url": SOURCE,
            "license": LICENSE,
        },
    }


def _section(r, st, field, axis=None, index=None):
    """Z fastest in the CUBE. Each browser row is increasing u, each next row increases v."""
    metadata = _grid_metadata(r, st, field)
    atoms = metadata["atoms"]
    origin = np.array(metadata["origin_angstrom"])
    step = np.array(metadata["step_angstrom"])
    xyz = np.array([a["xyz_angstrom"] for a in atoms])
    grid = field["values"]
    sites = np.array([a["xyz_angstrom"] for a in contact(atoms)])
    if axis is None:
        # Prefer the plane showing all atoms for tied contact spreads.
        normal = min(range(3), key=lambda i: (np.ptp(sites[:, i]), np.ptp(xyz[:, i]), -i))
        axis = AXES[normal]
    normal = AXES.index(axis)
    if index is None:
        mid = (min(sites[:, normal]) + max(sites[:, normal])) / 2
        index = 1 + round((mid - origin[normal]) / step[normal])
    _require(1 <= index <= SIZE)
    plane = grid.take(index - 1, axis=normal).T

    def extrema(flat):
        pos = np.unravel_index(flat, grid.shape)
        return {
            "indices": [int(k) + 1 for k in pos],
            "value": float(grid[pos]),
            "xyz_angstrom": (origin + step * pos).tolist(),
        }

    return {
        **metadata,
        "axis": axis,
        "axes": [a for a in AXES if a != axis],
        "index": index,
        "coordinate_angstrom": float(origin[normal] + step[normal] * (index - 1)),
        "minimum": extrema(grid.argmin()),
        "maximum": extrema(grid.argmax()),
        "values": plane.tolist(),
        "slice_min": float(plane.min()),
        "slice_max": float(plane.max()),
    }


def _profile(row, st, field, a, b):
    """Keep direct values and the nearest grid sample separate, even at endpoints."""
    metadata = _grid_metadata(row, st, field)
    atoms = metadata["atoms"]
    start = np.array(atoms[a - 1]["xyz_angstrom"], dtype=np.float64)
    end = np.array(atoms[b - 1]["xyz_angstrom"], dtype=np.float64)
    distance = math.dist(start, end)
    _require(0 < distance < math.inf)
    values = field["line_values"]
    _require(
        isinstance(values, np.ndarray)
        and values.dtype == np.float64
        and values.shape == (LINE_COUNT,)
        and np.isfinite(values).all()
    )
    xyz = np.linspace(start, end, LINE_COUNT)
    along = np.linspace(0.0, distance, LINE_COUNT)
    origin = np.array(metadata["origin_angstrom"])
    step = np.array(metadata["step_angstrom"])
    # This is a diagnostic only. The curve never consumes values from the CUBE.
    # Round an exact grid-index tie upwards on each orthogonal axis.
    indices = np.floor((xyz - origin) / step + 0.5).astype(int)
    _require(indices.min() >= 0 and indices.max() < SIZE)
    grid_xyz = origin + indices * step
    nearest = field["values"][tuple(indices.T)]
    offsets = np.linalg.norm(grid_xyz - xyz, axis=1)
    _require(offsets.max() <= math.hypot(*step) / 2 + 1e-10)
    return {
        **metadata,
        "a": a,
        "b": b,
        "distance_angstrom": distance,
        "points": [
            {
                "index": i + 1,
                "distance_angstrom": float(along[i]),
                "xyz_angstrom": xyz[i].tolist(),
                "value": float(values[i]),
                "nearest": {
                    "indices": (indices[i] + 1).tolist(),
                    "xyz_angstrom": grid_xyz[i].tolist(),
                    "value": float(nearest[i]),
                    "offset_angstrom": float(offsets[i]),
                },
            }
            for i in range(LINE_COUNT)
        ],
    }


def _owners(p):
    """Include orphaned receipts and artifacts, so a removed result cannot silently become legacy."""
    owners = {r["run_id"] for r in p["results"] if "density_difference" in r}
    for entry in reversed(p.get("events", ())):
        if entry["action"] == "select":
            break
        if "difference_sha256" in entry:
            owners.add(entry["run_id"])
    for obj in (*p["files"], *p.get("figures", ())):
        if obj.get("quantity") == "difference" or re.fullmatch(
            r"results/[^/]+/(?:output/s1-pyscf-difference\.(?:cube|json)|fields/s1-difference/.+)",
            obj["path"],
        ):
            owners.add(obj["run_id"])
    return owners


def _record(p, rid):
    _require(re.fullmatch("[a-f0-9]{12}", rid))
    (result,) = [r for r in p["results"] if r["run_id"] == rid]
    (event,) = [e for e in p["events"] if e.get("run_id") == rid]
    start = max(i for i, e in enumerate(p["events"]) if e["action"] == "select")
    _require(p["events"][start]["plan_id"] == p["selected_plan_id"] and event in p["events"][start:])
    (plan,) = [pl for pl in p["plans"] if pl["id"] == p["selected_plan_id"]]
    _require(plan["id"] in PLANS and plan["id"] == result["plan_id"] == event["plan_id"])
    _require(PLANS[plan["id"]] == (result["method"], result["basis"]))
    _require(event["action"] == result["source"] == result["engine"] == "pyscf")
    _require(
        result["system_id"] == "s1" and result["status"] == "success" and not result.get("comparison")
    )
    _require(event["statuses"] == ["success"] and "density_difference" in result)
    if plan["id"] == lithium.CP:
        _require(
            event["recorded_at"] == result["recorded_at"]
            and event["input_sha256"] == result["input_sha256"]
        )
        _require(
            encode(plan["cp_fragments"])
            == encode(result["cp_fragments"])
            == encode(event["confirmed_fragments"])
        )
    return result, event, plan


def _artifacts(p, rid):
    prefix = f"results/{rid}/"
    files = {}
    for item in p["files"]:
        if not item["path"].startswith((prefix + "output/", prefix + "fields/s1-difference/")):
            continue
        _require(item["scope"] == "result" and item["system_id"] == "s1" and item["run_id"] == rid)
        name = item["path"].removeprefix(prefix)
        _require(name not in files and 0 <= item["size"] <= 32 * 1024**2)
        files[name] = item
    _require(len({f["bundle"] for f in files.values()}) == 1)
    _require(len(files) <= 16 and sum(f["size"] for f in files.values()) <= 80 * 1024**2)
    cube = files["output/s1-pyscf-difference.cube"]
    _require(cube["quantity"] == "difference" and cube["kind"] == "cube")
    return files


def _receipt(p, rid, items):
    row, event, plan = _record(p, rid)
    (figure,) = [
        fig for fig in p["figures"] if fig.get("run_id") == rid and fig.get("quantity") == "difference"
    ]
    _require(figure["path"] == items["fields/s1-difference/difference.png"]["path"])
    # Bind the exact input, execution, generated picture and downloads to this version of the record.
    return _sha(
        encode(
            [
                p["id"],
                p["systems"],
                p["structures"],
                p["solvent"],
                plan,
                row,
                event["time"],
                figure,
                items,
            ]
        )
    )


def _field(store, p, r, plan, items, *, bundle=None, line=None):
    outputs = {}
    for name, item in items.items():
        if not name.startswith("output/"):
            continue
        if bundle is not None:
            _require(item["bundle"] == bundle.key)
            path = safe_path(bundle.root, item["path"])
        else:
            path = store.file(p, item)
        data = path.read_bytes()
        _require(len(data) == item["size"] and _sha(data) == item["sha256"])
        outputs[name.removeprefix("output/")] = data
    info = r["density_difference"]
    _require(
        encode({k: v for k, v in r.items() if k not in _ADDED}) + b"\n"
        == outputs["s1-pyscf-result.json"]
    )
    for suffix, expected in (
        ("-job.json", r["input_sha256"]),
        (".out", r["output_sha256"]),
        ("-difference.cube", info["cube_sha256"]),
        ("-difference.json", info["evidence_sha256"]),
    ):
        _require(_sha(outputs["s1-pyscf" + suffix]) == expected)
    if plan["id"] == lithium.CP:
        single = lithium._inputs(store, p)
        _require(outputs.pop("snapshot.json") == lithium._snapshot(single, r["run_id"]))
        _require(r["input_sha256"] == single.view["input_sha256"])
    return compute.verify_density_difference(
        p, plan, system_id=r["system_id"], files=outputs, **({"line": line} if line else {})
    )


def save(store, p, bundle, rid):
    """Only new successful PySCF outputs can issue a receipt. No backfill at read time."""
    try:
        if rid not in _owners(p):
            return
        st = _source(store, p)
        r, event, plan = _record(p, rid)
        field = _field(store, p, r, plan, _artifacts(p, rid), bundle=bundle)
        view = _section(r, st, field)
        focus = contact(view["atoms"])
        bundle.collect(
            f"results/{rid}/fields/s1-difference",
            "result",
            lambda out: difference_plot.write(out, view, focus, r),
            run_id=rid,
        )
        event["difference_sha256"] = _receipt(p, rid, _artifacts(p, rid))
    except _ERRORS as exc:
        raise Conflict(MISMATCH) from exc


def _check(store, p, rid, *, full):
    items = _artifacts(p, rid)
    st = _source(store, p)
    r, event, plan = _record(p, rid)
    _require(event["difference_sha256"] == _receipt(p, rid, items))
    for name, item in items.items():
        if not full or not name.startswith("output/"):
            store.file(p, item)
    return r, st, plan, items


def _curve(store, p, checked, pair=None):
    row, st, plan, items = checked
    if pair is None:
        start, end = contact(_atoms(st))[-2:]
        pair = (start["index"], end["index"])
    field = _field(store, p, row, plan, items, line=pair)
    return _profile(row, st, field, *pair)


def report_lines(store, p):
    """Verify every original once and derive a representative line without saving it."""
    try:
        return {rid: _curve(store, p, _check(store, p, rid, full=True)) for rid in sorted(_owners(p))}
    except _ERRORS as exc:
        raise Conflict(MISMATCH) from exc


def verify(store, p, *, run_id=None, full=False):
    """Recheck the recorded files on reopen, rebuilding the scientific data for downstream use."""
    try:
        for rid in _owners(p):
            if run_id is None or rid == run_id:
                row, _, plan, items = _check(store, p, rid, full=full)
                if full:
                    _field(store, p, row, plan, items)
    except _ERRORS as exc:
        raise Conflict(MISMATCH) from exc


def _request(raw, model=Section):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError
        return result

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        q = model.model_validate(data)
        if isinstance(q, Line):
            if q.a == q.b:
                raise ValueError
        elif None in data.values() or (q.index is not None and not q.axis):
            raise ValueError
        return q
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError(LINE_INVALID if model is Line else INVALID) from exc


def register(app, route, store, jobs):
    # A slider may submit a second layer while the first is being verified. Serialize
    # the bounded reads without retaining any field or cache between projects.
    lock = Lock()

    def read(pid, query):
        with lock, jobs.writing(pid) as p:
            try:
                if query.plan_id != p["selected_plan_id"] or query.run_id not in _owners(p):
                    raise Conflict(ABSENT)
                checked = _check(store, p, query.run_id, full=True)
                row, st, plan, items = checked
                if isinstance(query, Line):
                    if max(query.a, query.b) <= len(st["atoms"]):
                        return _curve(store, p, checked, (query.a, query.b))
                else:
                    field = _field(store, p, row, plan, items)
                    return _section(row, st, field, query.axis, query.index)
            except _ERRORS as exc:
                raise Conflict(MISMATCH) from exc

            raise ValueError(LINE_INVALID)

    @app.post(route + ACTION)
    async def section(pid: str, request: Request):
        query = _request(await request.body())
        return await run_in_threadpool(read, pid, query)

    @app.post(route + LINE_ACTION)
    async def line(pid: str, request: Request):
        query = _request(await request.body(), Line)
        return await run_in_threadpool(read, pid, query)
