"""Rejoin independent single points to their exact original frames. No engine or project writes."""

from __future__ import annotations

import csv
import io
import re
from contextlib import ExitStack
from datetime import datetime
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Request, Response
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool

from . import (
    __version__,
    difference,
    frame_geometry,
    frame_geometry_export,
    frame_project,
    lithium,
    schema_versions,
)
from .assistant._protocol import decode
from .attribution import ATTRIBUTION, notices, software_files
from .compute import _frame_point
from .models import Payload
from .sdf_group import fingerprint
from .storage import Conflict, Missing, encode

ACTIONS = tuple(
    "/frame/energies/" + name
    for name in ("list", "preview", "download", "geometry", "geometry/download", "geometry/svg")
)
MAX_BYTES = 24 * 1024
INVALID = "请从同一原始入口明确选择 1–64 条记录，同一方法每帧只选一次，不传入坐标或能量。"
_BROKEN = "无法核对父项、原帧或所选单点原件。请重新查找并检查来源、计算输入与日志。"
_STALE = "所选项目或运行已变化，或不属于此来源。请重新查找单点。"
_SCOPE = "original-frame-energies"
_ERRORS = (
    Missing,
    KeyError,
    TypeError,
    ValueError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    OSError,
    StopIteration,
)
_PLANS = {
    "xtb-gfn2": ("xtb", "xtb", "GFN2-xTB", "内置参数化原子轨道"),
    "pbe0-svp": ("pbe0", "pyscf", "PBE0", "def2-SVP"),
    lithium.PLAN: ("pbe0", "pyscf", "PBE0", "def2-SVP"),
}
_FACTOR = 2625.49964
_NOTES = [
    "仅核对所选项目留存的输入、日志与记录。不能据此认证外部身份或证明原始文件真实。",
    "每种方法仅在本次所选原帧内独立归零。单条只列总能，空项不补零。两列帧集和零点可能不同，不能跨方法相减总能。",
    "气相固定几何的电子能不含结构松弛、零点及热校正。小差异须复查方法与数值设置，不能据此认定稳定性、势垒或自由能。",
]


class Selection(Payload):
    project_id: str = Field(pattern="^[a-f0-9]{32}$")
    run_id: str = Field(pattern="^[a-f0-9]{12}$")
    sha256: str = Field(pattern=frame_project.HASH)


class Compare(frame_project.Locator):
    selections: list[Selection] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def distinct(self):
        # One child maps to one original frame and one currently selected plan.
        if len({s.project_id for s in self.selections}) != len(self.selections):
            raise ValueError
        return self


class Download(Compare):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Geometry(Download):
    metric: frame_geometry.Measurement | frame_geometry.Neighbors


class GeometryDownload(Geometry):
    geometry_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class GeometrySVG(GeometryDownload):
    axis: int = Field(ge=0, le=3)


def _require(ok, msg=_BROKEN):
    if not ok:
        raise Conflict(msg)


def _pick(record, *keys):
    return {k: record[k] for k in keys}


def _outputs(p, rid):
    prefix = f"results/{rid}/output/"
    return [f for f in p["files"] if f["path"].startswith(prefix)]


def point_binding(p, plan, row):
    """Additional event receipt for new runs. 0.44 already has the geometry receipt."""
    outputs = _outputs(p, row["run_id"])
    return fingerprint(
        [
            p["id"],
            p["version"],
            p["frame_origin"]["origin_sha256"],
            plan,
            row,
            [
                _pick(f, "id", "bundle", "path", "run_id", "system_id", "kind", "size", "sha256")
                for f in outputs
            ],
        ]
    )


def _same_source(parent, common, child):
    o = child["frame_origin"]
    if any(o[k] != v for k, v in common.items() if k not in {"warnings", "plan_id"}):
        return False
    if o["plan_id"] == common["plan_id"]:
        return True
    # A direct group can be used before the original project has a plan, then
    # reopened after a first selection or a plan change. Only the immutable
    # group has this property. A trajectory belongs to one plan and one run.
    if common["source"] != "sdf":
        return False
    (created,) = (e for e in child["events"] if e["action"] == "create")
    when = datetime.fromisoformat(created["time"])
    then = None
    for event in parent["events"]:
        if event["action"] != "select":
            continue
        selected = datetime.fromisoformat(event["time"])
        if selected >= when:
            break
        then = event["plan_id"]
    return then == o["plan_id"] and (then is None or any(x["id"] == then for x in parent["plans"]))


def _candidate(parent, p, row, common, group):
    """Index only. Never take numerical results from this pass."""
    o = p["frame_origin"]
    frame = o["frame"]
    target = p["selected_plan_id"]
    method, engine, name, basis = _PLANS[target]
    # source_run_id is intentionally null for a direct SDF selection. A mapped
    # trajectory and its group are different origins even with identical bytes.
    if not _same_source(parent, common, p):
        return None
    charge, mult = o["selected_charge"], o["selected_multiplicity"]
    if not (
        p["version"] in schema_versions(44)
        and p["id"] != common["source_project_id"]
        and type(frame) is int
        and 1 <= frame <= common["frame_count"]
        and type(charge) is type(mult) is int
        and abs(charge) <= 6
        and mult == 1
        and (o["charge"] is None or charge == o["charge"])
        and (o["multiplicity"] is None or mult == o["multiplicity"])
        and (method == "xtb" or charge == int(target == lithium.PLAN))
        and row["engine"] == row["source"] == engine
        and row["status"] == "success"
        and row["method"] == name
        and row["basis"] == basis
        and row["system_id"] == "s1"
        and row["plan_id"] == target
        and re.fullmatch("[a-f0-9]{12}", row["run_id"])
        and not row.get("association")
        and not row.get("comparison")
        and isinstance(p["name"], str)
        and 1 <= len(p["name"]) <= 128
        and datetime.fromisoformat(p["updated_at"]).tzinfo is not None
        and re.fullmatch(frame_project.HASH, o["origin_sha256"])
    ):
        return None
    expected = frame_project._sdf(group, frame, common["source_sha256"], o["xyz_sha256"])
    if fingerprint(expected) != fingerprint(o["sdf"]):
        return None
    result = {
        "project_id": p["id"],
        "name": p["name"],
        "updated_at": p["updated_at"],
        "frame": frame,
        "position": expected["position"] if expected else None,
        "method": method,
        "plan_id": target,
        "run_id": row["run_id"],
        "charge": charge,
        "multiplicity": mult,
    }
    (event,) = (e for e in p["events"] if e.get("run_id") == row["run_id"])
    (plan,) = (t for t in p["plans"] if t["id"] == target)
    if not (
        event["action"] == engine
        and event["plan_id"] == target
        and event["statuses"] == ["success"]
        and plan["ready"] is True
        and plan["method"] == name
        and plan["basis"] == basis
    ):
        return None
    result["sha256"] = fingerprint(
        [result, p["version"], o, plan, event, row, _outputs(p, row["run_id"])]
    )
    return result


def _list(store, parent, common, group, source):
    choices = []
    for p in store.manifests():
        if (
            not isinstance(p.get("frame_origin"), dict)
            or p["frame_origin"].get("source_project_id") != parent["id"]
            or not isinstance(p.get("results"), list)
        ):
            continue
        # A malformed, unrelated record must not hide the rest of the local library.
        unique = {}
        for r in p["results"]:
            if isinstance(r, dict) and isinstance(r.get("run_id"), str):
                rid = r["run_id"]
                unique[rid] = r if rid not in unique else None
        for row in unique.values():
            try:
                if row and (c := _candidate(parent, p, row, common, group)):
                    choices.append(c)
            except (*_ERRORS, Conflict):
                continue
    choices.sort(key=lambda c: (c["frame"], c["method"], c["updated_at"], c["project_id"], c["run_id"]))
    return {
        "source": source,
        "candidates": choices,
        "warnings": [
            "仅列本机同一来源中登记成功的适用单点，选择后再核对原件。未列出不代表从未计算。",
        ],
    }


def _checked_file(store, p, f, *, rid=None):
    _require(
        f["scope"] == ("result" if rid else "plan")
        and f.get("run_id") == rid
        and f["system_id"] == "s1"
        and re.fullmatch("[a-f0-9]{32}", f["id"])
        and f["url"] == f"/api/projects/{p['id']}/files/{f['id']}"
        and type(f["size"]) is int
        and 0 < f["size"] <= 16 * 1024**2
    )
    data = store.file(p, f).read_bytes()
    _require(len(data) == f["size"] and sha256(data).hexdigest() == f["sha256"])
    return data


def _output_files(store, p, row):
    rid = row["run_id"]
    stem = "s1-" + row["engine"]
    names = {stem + "-job.json", stem + "-result.json", stem + ".out"}
    if row["engine"] == "xtb":
        names.update({"s1-xtb-raw.json", "s1-xtb-atoms.csv"})
    else:
        _require(set(row["cube_fields"]) <= {"homo", "density"})
        names.update(f"s1-pyscf-{key}.cube" for key in row["cube_fields"])
        if row["plan_id"] == lithium.PLAN:
            names.update({"snapshot.json", "s1-pyscf-raw.json"})
        if "density_difference" in row:
            names.update({"s1-pyscf-difference.json", "s1-pyscf-difference.cube"})
    items = _outputs(p, rid)
    _require(len({f["bundle"] for f in items}) == 1)
    files = {}
    for f in items:
        name = f["path"].removeprefix(f"results/{rid}/output/")
        if name == stem + "-stderr.txt":
            continue
        _require(name in names and name not in files)
        _require(f["kind"] == ("log" if name.endswith(".out") else name.rsplit(".", 1)[-1]))
        files[name] = _checked_file(store, p, f, rid=rid)
    _require(set(files) == names)
    _require(
        sha256(files[stem + "-job.json"]).hexdigest() == row["input_sha256"]
        and sha256(files[stem + ".out"]).hexdigest() == row["output_sha256"]
    )
    return files


def _verify_point(store, p, row):
    rid = row["run_id"]
    plan_id = p["selected_plan_id"]
    (plan,) = (r for r in p["plans"] if r["id"] == plan_id)
    (event,) = (e for e in p["events"] if e.get("run_id") == rid)
    start = max(i for i, e in enumerate(p["events"]) if e["action"] == "select")
    _require(
        p["events"][start]["plan_id"] == event["plan_id"] == plan_id
        and event in p["events"][start + 1 :]
        and event["action"] == row["source"]
        and event["statuses"] == ["success"]
        and plan["ready"] is True
        and plan["system_ids"] == ["s1"]
        and plan["method"] == row["method"]
        and plan["basis"] == row["basis"]
        and not plan.get("solvent_model")
        and not p.get("solvent_model")
        and not p.get("periodic")
        and not p.get("cell")
        and not any(p.get("pbc", []))
        and datetime.fromisoformat(row["recorded_at"]).tzinfo is not None
    )
    for record in (p["systems"][0], p["structures"][0]):
        _require(
            not any(record.get(k) for k in ("periodic", "cell", "solvent", "solvent_model"))
            and not any(record.get("pbc", []))
        )
    if p["version"] in schema_versions(45) or "point_binding" in event:
        _require(event.get("point_binding") == point_binding(p, plan, row))
    result = {k: v for k, v in row.items() if k not in lithium._METADATA}
    files = _output_files(store, p, row)
    _require(files[f"s1-{row['engine']}-result.json"] == encode(result) + b"\n")
    if plan_id == lithium.PLAN:
        _require(
            event["input_sha256"] == row["input_sha256"] and event["recorded_at"] == row["recorded_at"]
        )
        # Limit verification to this run. Damage to a different run must not prevent recovery.
        lithium._check(store, p, lithium._inputs(store, p), rid, result)
    elif plan_id == "pbe0-svp" and p["systems"][0]["fragments"]:
        # Existing water calculations can include fragment/ghost energies. Recheck
        # the complete calculation but take only the full-system energy.
        _require("density_difference" in result)
        difference.verify(store, p, run_id=rid, full=True)
        _require(row["energy_eh"] == row["steps"][0]["energy_eh"])
    else:
        if plan_id == "xtb-gfn2":
            for name in ("s1-xtb-job.json", "s1-xtb.xyz"):
                (item,) = (f for f in p["files"] if f["path"] == "inputs/xtb/" + name)
                data = _checked_file(store, p, item)
                _require(data == (files[name] if name in files else result["xyz"].encode()))
        _frame_point.verify(p, plan, files, result)
    return _frame_point.settings(result), sha256(files[f"s1-{row['engine']}-result.json"]).hexdigest()


def _source(common, group):
    result = _pick(
        common,
        "source",
        "source_project_id",
        "source_version",
        "system_id",
        "source_run_id",
        "plan_id",
        "source_sha256",
        "frame_count",
        "atom_count",
        "charge",
        "multiplicity",
    )
    result["group_sha256"] = group["group_sha256"] if group else None
    return result


def _data(store, p, request, locks, jobs):
    if request.plan_id != p["selected_plan_id"] or request.updated_at != p["updated_at"]:
        raise Conflict(frame_project.STALE)
    selected = []
    if isinstance(request, Compare):
        for s in request.selections:
            _require(s.project_id != p["id"], _STALE)
            target = locks.enter_context(jobs.writing(s.project_id))
            (r,) = (r for r in target["results"] if isinstance(r, dict) and r.get("run_id") == s.run_id)
            selected.append((s, target, r))
    numbers = {child["frame_origin"]["frame"] for _, child, _ in selected}
    common, group, views = frame_project.read_frames(store, p, request, numbers)
    source = _source(common, group)
    if not selected:
        return _list(store, p, common, group, source), None
    data = {}
    methods = {}
    states = set()
    for s, child, r in selected:
        candidate = _candidate(p, child, r, common, group)
        _require(candidate and candidate["sha256"] == s.sha256, _STALE)
        frame, key = candidate["frame"], candidate["method"]
        view = views[frame]
        actual = child["frame_origin"]
        expected = dict(
            view["origin"],
            plan_id=actual["plan_id"],
            selected_charge=candidate["charge"],
            selected_multiplicity=candidate["multiplicity"],
            origin_sha256=actual["origin_sha256"],
        )
        _require(
            fingerprint(expected) == fingerprint(actual) and view["xyz"] == child["systems"][0]["text"]
        )
        row = data.setdefault(
            frame, {"frame": frame, "position": candidate["position"], "xtb": None, "pbe0": None}
        )
        _require(row[key] is None, f"原帧 {frame} 在同一方法下选了多条记录，请只保留一条。")
        states.add((candidate["charge"], candidate["multiplicity"]))
        _require(len(states) == 1, "所选原帧的电荷或多重度不一致，请核对后重新选择。")
        try:
            settings, result_sha = _verify_point(store, child, r)
        except (*_ERRORS, Conflict):
            raise Conflict(
                f"原帧 {frame} 的 {_PLANS[r['plan_id']][2]} 记录未通过核验。请检查单点输入、计算日志和归档文件。"
            ) from None
        config = {
            "id": key,
            "plan_id": r["plan_id"],
            "engine": r["engine"],
            "method": r["method"],
            "basis": r["basis"],
            "label": "GFN2-xTB" if key == "xtb" else "PBE0/def2-SVP",
            "version": settings["versions"]["tblite" if key == "xtb" else "pyscf"],
            "medium": "gas",
            "settings": settings,
            **_pick(candidate, "charge", "multiplicity"),
        }
        _require(
            methods.setdefault(key, config) == config,
            "同列的引擎、数值库版本、方案或参数不同，请分开核对。",
        )
        row[key] = {
            "project_id": s.project_id,
            "run_id": s.run_id,
            "project_version": child["version"],
            "source_plan_id": actual["plan_id"],
            "xyz_sha256": actual["xyz_sha256"],
            "origin_sha256": actual["origin_sha256"],
            "result_sha256": result_sha,
            "raw_sha256": r.get("raw_sha256"),
            "record_sha256": actual["sdf"]["record_sha256"] if actual["sdf"] else None,
            "relative_kj_mol": None,
            **_pick(r, "energy_eh", "input_sha256", "output_sha256"),
        }
    rows = [data[k] for k in sorted(data)]
    headers = []
    for key in ("xtb", "pbe0"):
        if key not in methods:
            continue
        pairs = [(x["frame"], x[key]) for x in rows if x[key] is not None]
        zeros = []
        if len(pairs) > 1:
            low = min(e["energy_eh"] for _, e in pairs)
            for frame, e in pairs:
                e["relative_kj_mol"] = (e["energy_eh"] - low) * _FACTOR
                if e["energy_eh"] == low:
                    zeros.append(frame)
        headers.append(dict(methods[key], count=len(pairs), zero_frames=zeros))
    result = {
        "source": source,
        "methods": headers,
        "rows": rows,
        "eh_to_kj_mol": _FACTOR,
        "graph_sha256": group["graph_sha256"] if group else None,
        "file_sha256": group["file_sha256"] if group else None,
        "fragments_sha256": fingerprint(common["fragments"]),
        "warnings": [
            *_NOTES,
            *(
                [
                    "直接 SDF 按同一构型组复核。部分帧在父项目当前方案选定前已另建，详见每条 source_plan_id。"
                ]
                if any(child["frame_origin"]["plan_id"] != request.plan_id for _, child, _ in selected)
                else []
            ),
        ],
    }
    return result, views


def _archive(data):
    # Only typed ids, digests, ordinals and numbers are written into cells.
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    fields = (
        "energy_eh",
        "relative_kj_mol",
        "project_id",
        "run_id",
        "xyz_sha256",
        "input_sha256",
        "output_sha256",
    )
    writer.writerow(["frame", "sdf_position", *[f"{m}_{k}" for m in ("xtb", "pbe0") for k in fields]])
    for row in data["rows"]:
        writer.writerow(
            [
                row["frame"],
                row["position"],
                *[(row[m] or {}).get(k) for m in ("xtb", "pbe0") for k in fields],
            ]
        )
    desc = [
        "MolWeave 机理谱 · 原帧气相单点复核 " + __version__,
        "",
        "frame 从 1 起。直接 SDF 取构型组内帧，trajectory 取指定运行的未对齐原帧。sdf_position 为 SDF 原条号（如有）。",
        "CSV 只列本次所选原帧。总能单位 Eh，相对能单位 kJ/mol。每列 ΔE = (E − 本列所选最低 E) × 2625.49964。",
        "JSON 中核对项目、运行、电子态和版本，再用原始帧、作业输入与日志的 SHA-256 对照各项目留档。未附坐标与日志。",
        "SDF 来源核对建项时留存的映射与图摘要，不回访原始 SDF 文件。",
        "",
    ]
    for m in data["methods"]:
        refs = "、".join(map(str, m["zero_frames"])) or "仅一条，不归零"
        desc.append(
            f"{m['label']} · {m['version']} · 所选 {m['count']}/{data['source']['frame_count']} 帧 · 零点原帧 {refs}"
        )
    files = {
        "energies.csv": table.getvalue().encode("utf-8-sig"),
        "energies.json": encode(data),
        "README.txt": ("\n".join([*desc, "", *data["warnings"], ""])).encode(),
    }
    return _zip(files, _SCOPE, "energies")


def _zip(files, kind, suffix, **extra):
    files.update(notices())
    files.update({f"software/{k}": v for k, v in software_files().items()})
    files["manifest.json"] = encode(
        {
            "kind": kind,
            "version": __version__,
            "software": ATTRIBUTION,
            **extra,
            "files": sorted([*files, "manifest.json", "SHA256SUMS"]),
        }
    )
    files["SHA256SUMS"] = "".join(
        f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items())
    ).encode()
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return Response(
        out.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-frame-{suffix}.zip"'},
    )


def _geometry(request, parent, data, views, previews):
    analysis = frame_geometry.analyze(parent, data, views, request.metric)
    binding = {"preview_id": request.preview_id, "analysis": analysis}
    scope = "original-frame-geometry"
    if not isinstance(request, GeometryDownload):
        key = previews.issue(scope, parent, binding)["preview_id"]
        return dict(analysis, preview_id=request.preview_id, geometry_id=key, expires_in=previews.TTL)
    previews.verify(scope, parent, binding, request.geometry_id)
    if isinstance(request, GeometrySVG):
        if request.axis >= len(analysis["axes"]):
            raise frame_geometry.InvalidMetric("请选择本次核对的横轴。")
        return Response(
            frame_geometry_export.svg(data, analysis, request.axis),
            media_type="image/svg+xml",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-frame-geometry.svg"'},
        )
    files, metadata = frame_geometry_export.archive(data, analysis)
    return _zip(files, scope, "geometry", **metadata)


def register(app, route, store, jobs, previews):
    def respond(pid, request):
        try:
            with ExitStack() as locks:
                parent = locks.enter_context(jobs.writing(pid))
                data, views = _data(store, parent, request, locks, jobs)
                if not isinstance(request, Compare):
                    return data
                receipt = {"selections": [s.model_dump() for s in request.selections], "data": data}
                if isinstance(request, Download):
                    previews.verify(_SCOPE, parent, receipt, request.preview_id)
                    if isinstance(request, Geometry):
                        return _geometry(request, parent, data, views, previews)
                    return _archive(data)
                key = previews.issue(_SCOPE, parent, receipt)["preview_id"]
                return dict(data, preview_id=key, expires_in=previews.TTL)
        except frame_geometry.InvalidMetric:
            raise
        except _ERRORS:
            raise Conflict(_BROKEN) from None

    async def read(pid, request, model):
        try:
            q = model.model_validate(decode((await request.body()).decode("utf-8")))
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise ValueError(
                frame_geometry.INVALID if issubclass(model, Geometry) else INVALID
            ) from None
        return await run_in_threadpool(respond, pid, q)

    @app.post(route + ACTIONS[0])
    async def candidates(pid: str, request: Request):
        return await read(pid, request, frame_project.Locator)

    @app.post(route + ACTIONS[1])
    async def preview(pid: str, request: Request):
        return await read(pid, request, Compare)

    @app.post(route + ACTIONS[2])
    async def download(pid: str, request: Request):
        return await read(pid, request, Download)

    @app.post(route + ACTIONS[3])
    async def geometry(pid: str, request: Request):
        return await read(pid, request, Geometry)

    @app.post(route + ACTIONS[4])
    async def geometry_download(pid: str, request: Request):
        return await read(pid, request, GeometryDownload)

    @app.post(route + ACTIONS[5])
    async def geometry_svg(pid: str, request: Request):
        return await read(pid, request, GeometrySVG)
