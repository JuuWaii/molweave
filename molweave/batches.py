"""Verified, one-use secondary xTB calculations. Never replace the source plan or run."""

import hashlib
from dataclasses import dataclass

from . import (
    __version__,
    chemistry,
    compute,
    distance,
    ensemble,
    sdf_origin,
    trajectory_batch,
    workflow,
)
from .models import BatchPreview
from .storage import Conflict, Forbidden, Missing, encode, timestamp, uid


@dataclass(frozen=True)
class Batch:
    view: dict
    plan: dict
    frames: list[str]
    original: str | None


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _representatives(store, p, rid):
    rows = [row for row in p["results"] if row.get("run_id") == rid]
    if len(rows) != 1:
        raise Conflict("未找到本项目的唯一 RDKit 来源记录")
    row = rows[0]
    if not (
        row.get("source") == row.get("engine") == "rdkit"
        and row.get("plan_id") == "rdkit-conformers"
        and row.get("system_id") == "s1"
        and row.get("status") in ("success", "partial")
    ):
        raise Conflict("请选择同一方案中已成功保留代表构象的 RDKit 记录")
    count = row.get("representative_count")
    if count is None:  # Older MolWeave projects only stored this value in the result table.
        values = [v["value"] for v in row.get("values", []) if v.get("label") == "代表构象数"]
        count = values[0] if len(values) == 1 else None
    if type(count) is not int or not 2 <= count <= 24:
        raise Conflict("该轮没有至少两个可核对的代表构象")
    files = [
        f
        for f in p["files"]
        if f.get("run_id") == rid
        and f["scope"] == "result"
        and f.get("system_id") == "s1"
        and f["path"] == f"results/{rid}/output/s1-conformers.xyz"
    ]
    if len(files) != 1:
        raise Conflict("该轮没有唯一的代表构象 XYZ 文件")
    item = files[0]
    try:
        raw = store.file(p, item).read_bytes()
        if hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise Conflict("代表构象 XYZ 已改变，请重新检查文件")
        return raw.decode("utf-8"), count, row["status"] == "partial"
    except (Missing, OSError, UnicodeError) as exc:
        raise Conflict("代表构象 XYZ 缺失或不可读，请重新执行构象筛查") from exc


def prepare(store, p, request):
    parent = workflow.same_plan(p, request)
    sdf_origin.verify(store, p)
    rdkit = request.source == "rdkit"
    stored = request.source == "trajectory"
    if parent["id"] != ("rdkit-conformers" if rdkit else "xtb-gfn2"):
        raise Conflict("多帧 XYZ 与片段距离序列需选择 GFN2-xTB 方案，复算代表构象需选择原 RDKit 方案")
    s = p["systems"][0]
    count, partial = None, False
    if request.source == "distance":
        plan = chemistry.distance_xtb_plan(p)
        distance.check_structure(store, p)
        scan = request.scan.model_dump()
        info = ensemble.prepare_distance_frames(p, scan=scan)
        raw = s["text"]
        info.update(scan=scan, fragments=s["fragments"], preview_frames=info["frames"])
    else:
        plan = chemistry.batch_xtb_plan(p)
        raw = request.text
        if rdkit:
            raw, count, partial = _representatives(store, p, request.source_run_id)
        if stored:
            raw, count, origin = trajectory_batch.source(store, p, parent, request)
        info = ensemble.prepare_xtb_frames(p, text=raw, source=request.source, indices=request.indices)
        if stored:
            if info["available_count"] != count or info["indices"] != request.indices:
                raise Conflict("原始轨迹帧数或帧序号与所选记录不符")
            info.update(**origin, preview_frames=info["frames"])
            info["warnings"].append(
                "按所选顺序读取原始 XYZ，未对齐或优化。仅比较这些帧的固定几何电子能，"
                "不代表时间演化、结合自由能或构象布居。"
            )
            if "manually displaced Li24" in raw:
                info["warnings"].append("轨迹含手工移动 Li24 的演示初猜，未进行动力学模拟。")
    frames = info.pop("frames")
    if rdkit and info["available_count"] != count:
        raise Conflict("代表构象 XYZ 的帧数与本轮记录不符，请重新检查来源")
    if partial:
        info["warnings"].append("原采样部分完成，复算仅涉及已保留且选中的代表构象。")
    view = dict(
        info,
        plan_id=parent["id"],
        source=request.source,
        source_run_id=request.source_run_id,
        system_id=s["id"],
        system_name=s["name"],
        charge=s["charge"],
        multiplicity=s["multiplicity"],
        method=plan["method"],
        basis=plan["basis"],
        purpose=plan["purpose"],
        assumptions=plan["assumptions"],
        total_atoms=len(frames) * info["atom_count"],
        timeout=600,
        ready=compute.capabilities()["xtb"]["available"],
        sha256=_sha("".join(frames)),
        source_sha256=_sha(raw),
    )
    if stored:
        view["assumptions"] = [
            "批内按选择顺序编号，原帧号另列。读取原始 XYZ 坐标（Å），不对齐、重排原子、补氢或优化。",
            *plan["assumptions"][1:],
        ]
    return Batch(view, plan, frames, None if rdkit or stored else raw)


def authorize(store, p, request, previews):
    if not request.consent:
        raise Forbidden("请单独确认本批原子对应、电子态和计算预算")
    batch = prepare(store, p, request)
    previews.consume("xtb-batch", p, batch.view, request.preview_id)
    if not batch.view["ready"]:
        raise Conflict("尚未配置可用的 xTB 计算环境，请启用后重新预览")
    return batch


def _write(out, artifacts):
    files = []
    for name, label, data in artifacts:
        (out / name).write_bytes(data.encode("utf-8") if isinstance(data, str) else encode(data))
        files.append({"path": name, "kind": name.split(".")[-1], "label": label, "system_id": "s1"})
    return {"files": files}


def run(store, p, batch):
    view = batch.view
    current = store.load(p["id"])
    if current["updated_at"] != p["updated_at"] or current["selected_plan_id"] != view["plan_id"]:
        raise Conflict("排队期间项目发生改变，请重新预览")
    extra = {}
    if view["source"] == "distance":
        args = BatchPreview(plan_id=view["plan_id"], source="distance", scan=view["scan"])
        if prepare(store, current, args) != batch:
            raise Conflict("排队期间片段、锚原子或距离发生改变，请重新预览")
        extra = {"scan": view["scan"]}
    if view["source"] == "rdkit":
        raw, count, _ = _representatives(store, current, view["source_run_id"])
        if _sha(raw) != view["source_sha256"] or count != view["available_count"]:
            raise Conflict("排队期间代表构象发生改变，请重新预览")
    if view["source"] == "trajectory":
        request = trajectory_batch.request(view)
        if prepare(store, current, request) != batch:
            raise Conflict("排队期间原始轨迹或选择发生改变，请重新预览")
    rid = uid()[:12]
    prefix = f"results/{rid}/xtb-batch"
    snapshot = {
        "run_id": rid,
        "started_at": timestamp(),
        "preview": view,
        "plan": batch.plan,
        "version": __version__,
    }
    inputs = [
        ("snapshot.json", "批次来源、预算与实际子方案", snapshot),
        ("frames.xyz", "实际计算的规范 XYZ 帧", "".join(batch.frames)),
    ]
    if batch.original is not None:
        label = "两片段原始 XYZ" if view["source"] == "distance" else "多帧 XYZ 输入原文"
        inputs.append(("original.xyz", label, batch.original))
    with store.transaction(p) as bundle:

        def collect(folder, writer):
            return bundle.collect(f"{prefix}/{folder}", "result", writer, run_id=rid)

        collect("input", lambda out: _write(out, inputs))
        data = collect(
            "output",
            lambda out: compute.run_xtb_batch(
                p, batch.plan, out, frames=batch.frames, timeout=view["timeout"], **extra
            ),
        )
        rows = data["results"]
        comparison = collect(
            "comparison",
            lambda out: ensemble.compare_xtb(
                p,
                batch.plan,
                out,
                frames=batch.frames,
                results=rows,
                indices=view["indices"],
                source=view["source"],
                **extra,
            ),
        )
        (result,) = comparison["results"]
        result.update(
            batch_source=view["source"],
            source_run_id=view["source_run_id"],
            calculation_plan_id=batch.plan["id"],
            indices=view["indices"],
            input_sha256=view["sha256"],
        )
        if view["source"] == "distance":
            distance.check_table(batch, result, rows)
        result["warnings"] = list(dict.fromkeys([*view["warnings"], *result.get("warnings", [])]))
        p["warnings"].extend(view["warnings"])
        workflow.record_results(p, workflow.selected(p), bundle, [result], rid, "xtb-batch")
        records = [("frames.json", "各帧完整计算记录", rows)]
        if view["source"] == "distance":
            records.append(("distance.json", "实测锚距、逐帧诊断与比较记录", result))
        if view["source"] == "trajectory":
            records.extend(trajectory_batch.record(batch, result, rows))
        collect("records", lambda out: _write(out, records))
    return result["status"] == "success" and result["complete"] is True


def replay(store, p, row):
    if row.get("batch_source") == "trajectory" or "selected_measurements" in row:
        return trajectory_batch.replay(store, p, row)
    return distance.replay(store, p, row)
