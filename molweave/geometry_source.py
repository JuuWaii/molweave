"""Recover exactly one saved representative or converged frame, without rerunning the solver."""

from __future__ import annotations

import csv
import io
import json
import math
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

import numpy as np
from rdkit import Chem, rdBase

from . import relaxation, workflow
from .ensemble import _conformers, _sample
from .ensemble._batch import validate_positions
from .models import RelaxStructure
from .storage import Conflict, Missing, check_id
from .visual.formats import read_xyz, xyz_text

BAD_SOURCE = "未找到本项目可复核的构型。请检查原运行、收敛状态与配套文件，必要时重新计算。"


@dataclass(frozen=True)
class Frame:
    geometry: dict
    xyz: str
    fingerprint: str
    warnings: list[str]


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def source_digest(p, row):
    """Bind new runs to this project, input, result and artifact index at calculation time."""
    files = [
        {k: v for k, v in f.items() if k not in {"bundle", "url"}}
        for f in p["files"]
        if f.get("run_id") == row["run_id"] or f["scope"] == "structure"
    ]
    return fingerprint(
        [p["id"], p["selected_plan_id"], p["systems"], p["structures"], p["solvent"], row, files]
    )


def _require(ok):
    if not ok:
        raise Conflict(BAD_SOURCE)


def _lookup(p, rid, source, plan):
    (row,) = [r for r in p["results"] if r.get("run_id") == rid]
    (event,) = [e for e in p["events"] if e.get("run_id") == rid]
    _require(
        row["engine"] == row["source"] == event["action"] == source
        and row["plan_id"] == event["plan_id"] == plan["id"]
        and row["system_id"] == "s1"
        and row["status"] in {"success", "partial"}
        and event["statuses"] == [row["status"]]
        and not row.get("comparison")
        and not row.get("association")
        and datetime.fromisoformat(row["recorded_at"]).tzinfo is not None
    )
    digest = source_digest(p, row)
    # Older runs still have the result table, event and independently checkable source files.
    first = 53 if source == "xtb-frequencies" else 29
    if "source_digest" in event or tuple(map(int, p["version"].split("."))) >= (0, first, 0):
        _require(event.get("source_digest") == digest)
    prefix = f"results/{rid}/"
    artifacts = [f for f in p["files"] if f.get("run_id") == rid or f["path"].startswith(prefix)]
    _require(len({f["bundle"] for f in artifacts}) == 1)
    _require(len({f["path"] for f in artifacts}) == len(artifacts))
    for f in artifacts:
        _require(
            f["run_id"] == rid
            and f["path"].startswith(prefix)
            and f["scope"] == "result"
            and f["url"] == f"/api/projects/{p['id']}/files/{check_id(f['id'])}"
        )
    return row, digest


def _text(store, p, path, rid=None):
    (item,) = [f for f in p["files"] if f["path"] == path]
    _require(
        item.get("run_id") == rid
        and item["system_id"] == "s1"
        and item["kind"] == path.rsplit(".", 1)[1]
        and 0 < item["size"] <= 1_500_000
        and item["scope"] == ("result" if rid else "structure")
    )
    content = store.file(p, item).read_bytes()
    _require(sha256(content).hexdigest() == item["sha256"])
    return content.decode("utf-8")


def _table(text, fields):
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    _require(reader.fieldnames[: len(fields)] == fields)
    rows = list(reader)
    _require(1 <= len(rows) <= _sample.COUNT and len(set(reader.fieldnames)) == len(reader.fieldnames))
    return rows


def _sdf(text, elements, graph, frames):
    """Use the independently serialized SDF to catch wrong frame/order/identity, never as XYZ."""
    _require(text.count("$$$$") == len(frames) and text.count("V2000") == len(frames))
    with rdBase.BlockLogs():
        records = Chem.ForwardSDMolSupplier(io.BytesIO(text.encode()), removeHs=False)
        for rank, (mol, (cid, energy, delta, xyz)) in enumerate(zip(records, frames, strict=True), 1):
            _require(
                mol is not None
                and mol.GetProp("_Name") == f"MolWeave representative {rank}"
                and mol.GetProp("Representative_rank") == str(rank)
                and mol.GetProp("RDKit_conformer_id") == str(cid)
                and float(mol.GetProp("MMFF94s_kcal_mol")) == energy
                and float(mol.GetProp("Relative_kcal_mol")) == delta
                and [a.GetSymbol() for a in mol.GetAtoms()] == elements
                and sorted(
                    [*sorted((b.GetBeginAtomIdx() + 1, b.GetEndAtomIdx() + 1)), b.GetBondTypeAsDouble()]
                    for b in mol.GetBonds()
                )
                == graph
            )
            atoms = read_xyz(xyz).atoms
            coords = np.array([[a[k] for k in "xyz"] for a in atoms])
            validate_positions(coords, rank)
            # XYZ has ten decimals in Å. V2000 has four. Only XYZ goes to the viewer.
            _require(
                [a["element"] for a in atoms] == elements
                and np.allclose(coords, mol.GetConformer().GetPositions(), rtol=0.0, atol=0.0000500001)
            )


def _representative(store, p, plan, row, rank):
    _, mol, elements, graph = _conformers._validate(p, plan)
    st = p["structures"][0]
    _require(st["xyz"] == xyz_text(st) == _text(store, p, "structures/s1/s1.xyz"))
    _require(row["method"] == plan["method"] and row["basis"] == plan["basis"])
    rid = row["run_id"]

    def read(suffix):
        return _text(store, p, f"results/{rid}/output/s1-conformers{suffix}", rid)

    values = {v["label"]: v["value"] for v in row["values"]}
    count = values["代表构象数"]
    _require(
        type(count) is int
        and 1 <= rank <= count <= _sample.COUNT
        and type(row.get("representative_count", count)) is int
        and row.get("representative_count", count) == count
        and len(values) == len(row["values"])
        and all(v["unit"] == "kcal/mol" for v in row["values"] if "势能" in v["label"])
    )
    energy_key, delta_key = "MMFF94s_kcal_mol", "relative_kcal_mol"
    table = _table(read(".csv"), ["rank", "rdkit_id", energy_key, delta_key, "heavy_RMSD_to_rank1_A"])
    audit = _table(
        read("-audit.csv"),
        [
            "rdkit_id",
            "mmff_code",
            "status",
            energy_key,
            delta_key,
            "representative_rank",
            "duplicate",
            "heavy_RMSD_to_representative_A",
        ],
    )
    valid = [v for v in audit if v["status"] == "ok" and v["mmff_code"] == "0"]
    representatives = [v for v in valid if v["duplicate"] == "False"]
    _require(
        len(table) == len(representatives) == count
        and len(audit) == values["实际嵌入"]
        and len(valid) == values["校验通过"]
        and sum(a["mmff_code"] == "0" for a in audit) == values["优化收敛"]
        and (len(valid) < _sample.COUNT) == (row["status"] == "partial")
        and [a["rdkit_id"] for a in audit] == list(map(str, range(len(audit))))
    )
    lines = read(".xyz").splitlines(keepends=True)
    n = len(elements) + 2
    _require(len(lines) == count * n)
    frames = []
    minimum = values["最低 MMFF94s 势能"]
    for index, r in enumerate(table, 1):
        cid = int(r["rdkit_id"])
        energy, delta = float(r[energy_key]), float(r[delta_key])
        (check,) = [a for a in representatives if a["representative_rank"] == str(index)]
        xyz = "".join(lines[(index - 1) * n : index * n])
        _require(
            r["rank"] == str(index)
            and check["rdkit_id"] == str(cid)
            and math.isfinite(energy)
            and math.isfinite(delta)
            and energy == float(check[energy_key])
            and delta == float(check[delta_key]) == energy - minimum
            and (delta >= frames[-1][2] if frames else delta == 0.0)
            and xyz.splitlines()[1] == f"Representative {index} MMFF94s relative {delta:.8f} kcal/mol"
        )
        frames.append((cid, energy, delta, xyz))
    _require(read("-lowest.xyz") == frames[0][-1])
    for key, value in (
        ("第二个代表的相对势能", frames[1][2] if count > 1 else None),
        ("代表构象势能跨度", frames[-1][2]),
    ):
        if key in values:
            _require(values[key] == value)
    _sdf(read(".sdf"), elements, graph, frames)
    cid, energy, delta, xyz = frames[rank - 1]
    atoms = read_xyz(xyz).atoms
    pos = np.array([[a[k] for k in "xyz"] for a in atoms])
    _require(_sample.stereo_matches(mol, _conformers._conformer(pos)))
    return xyz, {
        "rdkit_id": cid,
        "representative_count": count,
        "relative_kcal_mol": delta,
        "energy": energy,
        "energy_unit": "kcal/mol",
        "label": f"RDKit 代表构象 #{rank}",
    }


def _origin(store, p, plan, row):
    """Walk only the bounded provenance already validated by verified_xyz."""
    notes = []
    if row["start_source"] == "relaxed":
        parent, _ = _lookup(p, row["source_run_id"], "xtb-relax", plan)
        _require(
            parent.get("precision", "standard") == "standard"
            and parent["status"] == "success"
            and parent["start_source"] in {"batch", "structure"}
        )
        notes.append(f"精修起点为标准松弛 {parent['run_id']} 的收敛末帧。")
        row = parent
    if row["start_source"] == "structure":
        notes.append("原松弛起点为项目输入几何。")
        return notes
    _require(row["start_source"] == "batch")
    batch = relaxation._record(p, row["source_run_id"], "xtb-batch")
    i = row["frame_index"]
    _require(type(i) is int and 1 <= i <= len(batch["frames"]))
    frame = batch["frames"][i - 1]
    _require(
        frame["frame_index"] == i
        and frame["source_index"] == row["source_index"]
        and frame["frame_sha256"] == row["start_sha256"]
    )
    notes.append(f"原松弛起点为 xTB 批次 {batch['run_id']} 的第 {i} 帧。")
    if batch["batch_source"] == "rdkit":
        rank = batch["indices"][i - 1]
        _require(rank == row["source_index"])
        source, _ = _lookup(p, batch["source_run_id"], "rdkit", plan)
        _representative(store, p, plan, source, rank)
        notes.append(f"该帧对应 RDKit 运行 {source['run_id']} 的代表构象 #{rank}。")
    return notes


def recover(store, p, request):
    """Accept one explicit source, verifying the same evidence after restart and on export."""
    plan = workflow.same_plan(p, request)
    rid = request.source_run_id
    try:
        (system,) = p["systems"]
        (st,) = p["structures"]
        _require(
            system["id"] == st["id"] == "s1" and plan["system_ids"] == ["s1"] and plan["ready"] is True
        )
        row, digest = _lookup(p, rid, request.source, plan)
        summary = {
            "source": request.source,
            "source_run_id": rid,
            "plan_id": plan["id"],
            "system_id": "s1",
            "recorded_at": row["recorded_at"],
            "rank": request.rank,
            "representative_count": None,
            "rdkit_id": None,
            "precision": None,
            "step": None,
            "method": row["method"],
            "basis": row["basis"],
            "charge": system["charge"],
            "multiplicity": system["multiplicity"],
            "atom_count": len(st["atoms"]),
            "relative_kcal_mol": None,
            "max_force_eh_bohr": None,
            "partial": row["status"] == "partial",
        }
        if request.source == "rdkit":
            xyz, details = _representative(store, p, plan, row, request.rank)
            notes = ["MMFF94s 势能只在同轮筛查内比较。有限采样不能保证全局最低或给出自由能。"]
            if summary["partial"]:
                notes.append("部分样本未生成、未收敛或未通过校验。这里只展示通过检查的代表构象。")
        else:
            xyz = relaxation.verified_xyz(store, p, RelaxStructure(plan_id=plan["id"], run_id=rid))
            level = row.get("precision", "standard")
            step = row["steps"]
            _require(
                type(step) is int
                and row["charge"] == system["charge"]
                and row["multiplicity"] == system["multiplicity"]
            )
            details = {
                "precision": level,
                "step": step,
                "energy": row["final_energy_eh"],
                "energy_unit": "Eh",
                "max_force_eh_bohr": row["max_force_eh_bohr"],
                "label": f"GFN2-xTB {'精细' if level == 'tight' else '标准'}松弛末帧 · 第 {step} 步",
            }
            notes = _origin(store, p, plan, row) + [
                "末帧通过电子和力收敛检查。局部松弛不能证明极小值、全局最低或自由能。"
            ]
        _require([a["element"] for a in read_xyz(xyz).atoms] == [a["element"] for a in st["atoms"]])
        summary.update(details, xyz_sha256=sha256(xyz.encode()).hexdigest())
        notes.append("仅展示所选原子坐标。距离按三维坐标计算，投影和示意连线不能证明成键或机理。")
        return Frame(summary, xyz, digest, notes)
    except (
        Missing,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        AttributeError,
        RuntimeError,
        csv.Error,
    ) as exc:
        raise Conflict(BAD_SOURCE) from exc
