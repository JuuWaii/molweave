"""Keep a reviewed SDF subset as immutable structure inputs, separate from later runs."""

from __future__ import annotations

import re
from hashlib import sha256
from typing import Literal

from pydantic import Field

from . import sdf_group
from .assistant._protocol import decode
from .models import Measurement, NewProject, PlanChoice, Trajectory
from .storage import Conflict, Forbidden, Missing, encode
from .visual.formats import read_xyz, xyz_text

ROOT = "structures/sdf/"
BROKEN = "SDF 构型组的原条号、坐标或项目记录不一致。请恢复完整项目或从原 SDF 重新建项。"


class Statistics(PlanChoice):
    system_id: Literal["s1"]
    group_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    updated_at: str = Field(min_length=1, max_length=64)
    measurements: list[Measurement] = Field(default_factory=list, max_length=6)
    confirmed: bool


def parse_request(raw):
    try:
        if len(raw) > 4096:
            raise ValueError
        return Statistics.model_validate(decode(raw.decode("utf-8")))
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError(
            "请使用本项目的构型组、当前方案和最多 6 项测量，不要附加坐标或其他数据。"
        ) from None


def _binding(p, receipt):
    return sdf_group.fingerprint(
        {
            "project": p["id"],
            "system": "s1",
            "receipt": receipt,
            "charge": p["systems"][0]["charge"],
            "multiplicity": p["systems"][0]["multiplicity"],
        }
    )


def create_project(store, request, selection):
    from . import chemistry, workflow

    receipt = selection["receipt"]
    inputs = NewProject(
        name=request.name,
        direction=request.direction,
        systems=[
            {
                "name": request.name,
                "format": "xyz",
                "text": selection["frames"][0]["xyz"],
                "charge": request.charge,
                "multiplicity": request.multiplicity,
            }
        ],
    )
    p = workflow.prepare(inputs)
    if not p["structures"]:
        raise ValueError("首帧不能用于建项，请核对坐标、电子数、总电荷和自旋多重度。")
    p["plans"] = chemistry.project_plans(p)
    p["sdf_group"] = {**receipt, "group_sha256": _binding(p, receipt)}
    p["warnings"].append(
        "项目首帧来自 SDF 构型组。XYZ 显示的连接由几何估计，原文件显式键表见映射记录。"
    )
    if request.charge != receipt["formal_charge"]:
        p["warnings"].append("手填总电荷与 SDF 形式电荷合计不同。已保留手填值，计算前请再次核对。")
    return workflow.save_new(store, p, sdf_frames=sdf_group.xyz_bytes(selection["frames"]))


def _csv(group):
    fields = ("frame", "position", "version", "record_sha256", "xyz_sha256")
    text = "frame,sdf_record,ctab_version,record_sha256,xyz_sha256\n"
    return (
        text + "".join(",".join(str(f[k]) for k in fields) + "\n" for f in group["frames"])
    ).encode()


def persist(bundle, frames):
    group = bundle.project["sdf_group"]

    def write(out):
        files = []
        for name, label, body in (
            ("frames.xyz", "SDF 构型组 · 原序坐标", frames),
            ("mapping.json", "SDF 构型组 · 显式图与来源记录", encode(group)),
            ("frames.csv", "SDF 构型组 · 帧号与原条号", _csv(group)),
        ):
            (out / name).write_bytes(body)
            files.append({"path": name, "kind": name.split(".")[-1], "label": label, "system_id": "s1"})
        return {"files": files}

    bundle.collect(ROOT.rstrip("/"), "structure", write)
    return group["group_sha256"]


def _require(ok):
    if not ok:
        raise Conflict(BROKEN)


def _read(store, p, path, rid=None):
    (f,) = [f for f in p["files"] if f["path"] == path]
    _require(
        f["system_id"] == "s1"
        and f["scope"] == ("structure" if rid is None else "result")
        and f.get("run_id") == rid
        and 0 < f["size"] <= 8 * 1024**2
        and f["kind"] == path.rsplit(".", 1)[-1]
    )
    data = store.file(p, f).read_bytes()
    _require(sha256(data).hexdigest() == f["sha256"])
    return data


def _frames(p, group, data):
    (st,), (system,) = p["structures"], p["systems"]
    _require(
        system["id"] == st["id"] == "s1"
        and system["format"] == st["format"] == "xyz"
        and system["role"] == st["role"] == "primary"
        and not system["fragments"]
        and not st["fragments"]
        and not st["cell"]
        and not st["periodic"]
        and not any(st["pbc"])
        and not p["solvent"]
        and st["charge"] == system["charge"]
        and st["multiplicity"] == system["multiplicity"]
        and type(st["charge"]) is type(st["multiplicity"]) is int
        and group["kind"] == "sdf"
        and group["method"] == sdf_group.METHOD
        and group["units"] == "angstrom"
        and group["version"] == p["version"]
        and group["graph_sha256"] == sdf_group.fingerprint(group["graph"])
        and group["xyz_sha256"] == sha256(data).hexdigest()
        and len(st["atoms"]) == group["atom_count"] == len(group["graph"]["atoms"])
        and 2 <= len(group["frames"]) == group["frame_count"] <= group["record_count"] <= 100
    )
    atoms = group["graph"]["atoms"]
    _require(sum(a["formal_charge"] for a in atoms) == group["formal_charge"])
    symbols = [a["element"] for a in atoms]
    lines = data.decode("ascii").splitlines(keepends=True)
    n = len(atoms) + 2
    _require(len(lines) == n * len(group["frames"]))
    seen = set()
    for i, row in enumerate(group["frames"]):
        xyz = "".join(lines[i * n : (i + 1) * n])
        pos = row["position"]
        _require(
            row["frame"] == i + 1
            and type(pos) is int
            and pos not in seen
            and 1 <= pos <= group["record_count"]
            and row["xyz_sha256"] == sha256(xyz.encode()).hexdigest()
            and xyz.startswith(f"{len(atoms)}\nMolWeave XYZ (Angstrom)\n")
        )
        actual = read_xyz(xyz).atoms
        _require([a["element"] for a in actual] == symbols)
        if i == 0:
            _require(
                xyz == st["original"] == system["text"]
                and actual == st["atoms"]
                and st["xyz"] == xyz_text(st)
            )
        seen.add(pos)


def _verify_results(store, p, group, data):
    # An ordinary, separately uploaded trajectory must never acquire SDF labels.
    positions = [r["position"] for r in group["frames"]]
    # Replacing a plan retires the old results, but retains its audit events.
    markers = {}
    for event in reversed(p["events"]):
        if event["action"] == "select":
            break
        if "sdf_result_sha256" in event:
            _require(event["run_id"] not in markers)
            markers[event["run_id"]] = event
    origins = set()
    for row in p["results"]:
        rid = row["run_id"]
        linked = row.get("batch_source") == "trajectory" and row.get("source_run_id") in origins
        if not (linked or rid in markers or "sdf_positions" in row or "sdf_group_sha256" in row):
            continue
        _require(
            re.fullmatch("[a-f0-9]{12}", rid)
            and row["system_id"] == "s1"
            and row["sdf_group_sha256"] == group["group_sha256"]
            and row["plan_id"] == p["selected_plan_id"]
            and row["engine"] == row["source"]
        )
        if row["source"] == "trajectory":
            marker = markers.pop(rid)
            _require(
                marker["action"] == "trajectory"
                and marker["plan_id"] == row["plan_id"]
                and marker["sdf_result_sha256"] == sdf_group.fingerprint(row)
                and row["status"] == "success"
                and row["sdf_positions"] == positions
                and _read(store, p, f"results/{rid}/trajectory/trajectory.xyz", rid) == data
            )
            if row["plan_id"] == "xtb-gfn2":
                source = _read(store, p, f"results/{rid}/trajectory/source.json", rid)
                _require(sha256(source).hexdigest() == row["origin_sha256"])
            origins.add(rid)
        else:
            _require(
                row["source"] == "xtb-batch"
                and row["batch_source"] == "trajectory"
                and row["source_run_id"] in origins
                and row["source_sha256"] == group["xyz_sha256"]
                and all(type(i) is int and 1 <= i <= len(positions) for i in row["indices"])
                and row["sdf_positions"] == [positions[i - 1] for i in row["indices"]]
                and _read(store, p, f"results/{rid}/xtb-batch/records/trajectory.json", rid)
                == encode(row)
            )
    _require(not markers)


def verify(store, p):
    """Check the clean snapshot. The original SDF is intentionally not retained."""
    try:
        if "sdf_group" not in p:
            _require(
                not any(f.get("path", "").startswith(ROOT) for f in p.get("files", []))
                and not any(
                    "sdf_group_sha256" in r or "sdf_positions" in r for r in p.get("results", [])
                )
                and not any(
                    "sdf_group_sha256" in e or "sdf_result_sha256" in e for e in p.get("events", [])
                )
            )
            return None
        group = p["sdf_group"]
        receipt = dict(group)
        binding = receipt.pop("group_sha256")
        (event,) = [e for e in p["events"] if e["action"] == "create"]
        _require(binding == event["sdf_group_sha256"] == _binding(p, receipt))
        _require(_read(store, p, ROOT + "mapping.json") == encode(group))
        _require(_read(store, p, ROOT + "frames.csv") == _csv(group))
        data = _read(store, p, ROOT + "frames.xyz")
        _frames(p, group, data)
        _require(_read(store, p, "structures/s1/s1-original.xyz") == p["systems"][0]["text"].encode())
        _require(_read(store, p, "structures/s1/s1.xyz") == p["structures"][0]["xyz"].encode())
        _verify_results(store, p, group, data)
        return data
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        Missing,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
    ):
        raise Conflict(BROKEN) from None


def analyze(store, p, request):
    from . import workflow

    if not request.confirmed:
        raise Forbidden("请明确确认使用本项目的 SDF 构型组进行本地统计。")
    workflow.same_plan(p, request)
    if request.updated_at != p["updated_at"] or request.group_sha256 != p.get("sdf_group", {}).get(
        "group_sha256"
    ):
        raise Conflict("所选构型组与当前项目不符或已变化，请重新打开项目再核对。")
    raw = verify(store, p)
    try:
        data = Trajectory(
            plan_id=request.plan_id,
            system_id="s1",
            text=raw.decode("ascii"),
            measurements=request.measurements,
        )
    except ValueError:
        raise ValueError("请核对测量原子编号，同一测量项和倒序项不能重复。") from None
    return workflow.trajectory(store, p, data, from_sdf=True)
