"""Bind a rigid torsion series to one archived representative and replay its points offline."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import (
    __version__,
    compute,
    conformer_report,
    conformer_source,
    schema_versions,
    torsion_report,
    workflow,
)
from .assistant._protocol import decode
from .ensemble import _sample
from .geometry_source import fingerprint
from .models import Payload
from .storage import Conflict, Missing, check_id, encode

SCOPE = "torsion"
INVALID = "请从同一轮 RDKit 结果选择一个代表和有效的 A–B–C–D 编号。请勿提交路径、坐标或脚本。"
BROKEN = "扭转扫描与原代表、轴向、逐点文件或计算记录不符。请核对原件和备份，不采用该曲线。"
ANGLES = tuple(range(-180, 180, 30))
SECONDS = 60
BUDGET = 300
MAX_RAW = 256 * 1024
OUTPUT = ("result.json", "output.log")
MESSAGES = {
    "success": "单点已收敛",
    "skipped": "前序中止，未计算",
    "cancelled": "本点已取消，未采纳输出",
    "timeout": "达到运行时限，未取得有效单点",
    "convergence": "电子自洽未收敛，不采用能量",
    "version": "需使用安装 tblite 0.8.0 的解释器",
    "invalid": "输入、日志或数值核验未通过",
    "runtime": "单点执行失败，请核对 xTB 环境与资源",
}
WARNINGS = (
    "每点从同一代表独立旋转。B、C 不动，C 侧含氢原子刚性转动，其余内部坐标不松弛。",
    "目标角 −180° 与 +180° 等价，只取一次。角度顺序不是时间，折线只连接采样点。",
    "近接触可能抬高刚性点能量。小能差需复核，不能据此推断势垒、过渡态、平衡构象、自由能或机理。",
)
REFERENCES = (
    "有符号扭转角 · IUPAC Gold Book T06406 · https://goldbook.iupac.org/terms/view/T06406",
    "GFN2-xTB · Bannwarth 等 (2019) · DOI 10.1021/acs.jctc.8b01176",
)


def _require(ok):
    if not ok:
        raise Conflict(BROKEN)


class Source(Payload):
    plan_id: Literal["rdkit-conformers"]
    source_run_id: str = Field(pattern="^[a-f0-9]{12}$")
    rank: int = Field(ge=1, le=_sample.COUNT)


class Choice(Source):
    atoms: list[Annotated[int, Field(ge=1, le=24)]] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def ordered(self):
        if len(set(self.atoms)) != 4 or self.atoms[1] >= self.atoms[2]:
            raise ValueError(INVALID)
        return self


def options(store, p, query):
    choice = conformer_source.Choice(
        plan_id=query.plan_id, source_run_id=query.source_run_id, ranks=[query.rank]
    )
    source = conformer_source.representatives(store, p, choice)
    g = source.originals[0].geometry
    frame = source.frames[0]
    warnings = list(WARNINGS)
    if g["partial"]:
        warnings.insert(0, "原筛查有未成功样本。本次仅采用其中已收敛且通过核验的代表。")
    axes = compute.torsion_options(p, source.plan, frame)
    view = {
        **source.size,
        **{
            key: g[key]
            for key in ("rdkit_id", "rank", "recorded_at", "partial", "representative_count")
        },
        "plan_id": choice.plan_id,
        "source_run_id": choice.source_run_id,
        "rdkit_version": source.version,
        "source_xyz": frame["xyz"],
        "source_xyz_sha256": frame["xyz_sha256"],
        "axes": axes,
        "warnings": warnings,
    }
    return source, view


@dataclass(frozen=True)
class Series:
    plan: dict
    source: dict
    source_digest: str
    view: dict

    def inputs(self, p):
        v = self.view
        definition = {
            k: val
            for k, val in v.items()
            if k not in ("source_xyz", "frames", "warnings", "rationale", "references")
        }
        definition.update(
            source_digest=self.source_digest,
            source_files={
                f["path"]: f["sha256"]
                for f in p["files"]
                if f.get("run_id") == v["source_run_id"] and f["kind"] in ("csv", "sdf", "xyz")
            },
            bonds=p["structures"][0]["bonds"],
            frames=[],
        )
        files = {"representative.xyz": v["source_xyz"].encode(), "scan.xyz": b""}
        for row in v["frames"]:
            stem = f"frames/{row['position']:02}/"
            xyz, payload = row["xyz"].encode(), row["input_json"].encode()
            files[stem + "geometry.xyz"] = xyz
            files[stem + "input.json"] = payload
            files["scan.xyz"] += xyz
            definition["frames"].append(
                {
                    **{k: row[k] for k in ("position", "target_deg", "actual_deg", "xyz_sha256")},
                    "input_sha256": sha256(payload).hexdigest(),
                }
            )
        files["source.json"] = encode(definition)
        return files


def prepare(store, p, query):
    source, view = options(store, p, query)
    matching = [axis for axis in view.pop("axes") if axis["atoms"] == query.atoms]
    if len(matching) != 1:
        raise ValueError("此代表上没有该方向的可用重原子序列。请重新查看可旋转轴。")
    frames = compute.torsion_frames(p, source.plan, source.frames[0], query.atoms)
    _require(len(frames) == len(ANGLES))
    for i, (target, frame) in enumerate(zip(ANGLES, frames, strict=True), 1):
        _require(
            frame["position"] == i
            and frame["target_deg"] == target
            and -180 <= frame["actual_deg"] <= 180
            and abs(math.remainder(frame["actual_deg"] - target, 360)) <= 1e-5
            and frame["xyz"].endswith("\n")
            and sha256(frame["xyz"].encode()).hexdigest() == frame["xyz_sha256"]
        )
    view.update(
        matching[0],
        frames=frames,
        method="GFN2-xTB",
        charge=0,
        multiplicity=1,
        seconds_per_frame=SECONDS,
        timeout_seconds=BUDGET,
        rationale="GFN2-xTB 用内置参数化原子轨道，适合低成本比较同一分子的刚性几何。"
        "12 次独立气相单点，不另选基组，不做约束松弛或热修正。",
        references=list(REFERENCES),
    )
    return Series(source.plan, source.frames[0], source.source_digest, view)


def point(p, series, position, output):
    _require(
        type(output) is dict
        and output.keys() == set(OUTPUT)
        and all(type(raw) is bytes and 0 < len(raw) <= MAX_RAW for raw in output.values())
    )
    item = compute.verify_torsion_point(
        p, series.plan, series.source, series.view["atoms"], position, output
    )
    _require(
        item["status"] == "success"
        and item["xtb_version"] == "0.8.0"
        and type(item["energy_eh"]) is float
        and math.isfinite(item["energy_eh"])
        and -10000.0 < item["energy_eh"] < 0
    )
    return item["energy_eh"], item["xtb_version"]


def _summarize(p, series, stamp, outcomes):
    v = series.view
    rows, files = [], series.inputs(p)
    status = "success"
    for (reason, output), item in zip(outcomes, v["frames"], strict=True):
        _require(reason in MESSAGES and ((status != "success") == (reason == "skipped")))
        pos = item["position"]
        row = dict(
            item,
            status=reason,
            reason=reason,
            message=MESSAGES[reason],
            xtb_version="",
            energy_eh=None,
            relative_kj_mol=None,
        )
        if reason == "success":
            row["energy_eh"], row["xtb_version"] = point(p, series, pos, output)
            for name in OUTPUT:
                files[f"frames/{pos:02}/{name}"] = output[name]
        elif reason != "skipped":
            status = "cancelled" if reason == "cancelled" else "failed"
            row["status"] = status
            summary = f"第 {pos} 点（{item['target_deg']}°）{MESSAGES[reason]}。仅列已核单点，不计算相对能、最低点或曲线。"
        rows.append(row)
    minima = []
    if status == "success":
        minimum = min(r["energy_eh"] for r in rows)
        for row in rows:
            row["relative_kj_mol"] = (row["energy_eh"] - minimum) * conformer_report.KJ_PER_HARTREE
            if row["energy_eh"] == minimum:
                minima.append(row["position"])
        angles = "、".join(f"{ANGLES[pos - 1]}°" for pos in minima)
        summary = f"12 个刚性单点均收敛。本批最低采样点的目标角为 {angles}。仅比较这 12 个几何。"
    index = {
        **stamp,
        **{k: v[k] for k in ("plan_id", "source_run_id", "rank", "rdkit_id", "atoms")},
        "status": status,
        "summary": summary,
    }
    result = {
        **v,
        **index,
        "source_recorded_at": v["recorded_at"],
        "source_digest": series.source_digest,
        "frames": rows,
        "minimum_positions": minima,
        "kj_mol_per_eh": conformer_report.KJ_PER_HARTREE,
    }
    files.update(torsion_report.derived(result))
    return index, result, files


def _digest(p, index, files):
    return fingerprint(
        [p["id"], index, {name: sha256(data).hexdigest() for name, data in files.items()}]
    )


def save(store, p, series, rid, recorded_at, outcomes):
    stamp = {"run_id": rid, "recorded_at": recorded_at, "version": __version__}
    index, _, files = _summarize(p, series, stamp, outcomes)
    with store.transaction(p) as bundle:
        bundle.collect(
            f"{SCOPE}/{rid}",
            SCOPE,
            lambda out: conformer_report.write(out, files, labels=torsion_report.LABELS),
            torsion_batch_id=rid,
        )
        p.setdefault("torsion_batches", []).append(index)
        workflow.event(
            p,
            SCOPE,
            plan_id=index["plan_id"],
            torsion_batch_id=rid,
            source_run_id=index["source_run_id"],
            evidence_sha256=_digest(p, index, files),
        )
    return index["status"] == "success"


def _read(store, p, index, event, artifacts):
    rid = index["run_id"]
    _require(
        re.fullmatch("[a-f0-9]{12}", rid)
        and index["version"] in schema_versions(38)
        and datetime.fromisoformat(index["recorded_at"]).tzinfo is not None
        and event["action"] == SCOPE
        and event["plan_id"] == index["plan_id"]
        and event["source_run_id"] == index["source_run_id"]
        and len({f["bundle"] for f in artifacts}) == 1
        and all(r.get("run_id") != rid for r in p["results"])
    )
    query = Choice.model_validate({k: index[k] for k in Choice.model_fields})
    series = prepare(store, p, query)
    prefix = f"{SCOPE}/{rid}/"
    files = {}
    for f in artifacts:
        local = f["path"].removeprefix(prefix)
        _require(
            f["path"].startswith(prefix)
            and local not in files
            and f["scope"] == SCOPE
            and f["system_id"] == "s1"
            and f["kind"] == local.rsplit(".", 1)[-1]
            and f["url"] == f"/api/projects/{p['id']}/files/{check_id(f['id'])}"
            and 0 < f["size"] <= 2 * 1024**2
        )
        files[local] = store.file(p, f).read_bytes()
    _require(event["evidence_sha256"] == _digest(p, index, files))
    # Take only stop reasons from the receipt. All scientific data must replay.
    rows = decode(files["result.json"].decode())["frames"]
    _require(len(rows) == len(ANGLES))
    states = []
    for i, row in enumerate(rows, 1):
        reason = row["reason"]
        raw = {name: files[f"frames/{i:02}/{name}"] for name in OUTPUT} if reason == "success" else {}
        states.append((reason, raw))
    stamp = {k: index[k] for k in ("run_id", "recorded_at", "version")}
    expected, result, rebuilt = _summarize(p, series, stamp, states)
    _require(fingerprint(expected) == fingerprint(index) and files == rebuilt)
    return result, files


def verified(store, p, run_id=None):
    """Never accept orphaned evidence or replay a batch from another plan."""
    try:
        indices = p.get("torsion_batches", [])
        events = []
        for event in p["events"]:
            if event.get("action") == "select":
                events.clear()
            elif event.get("action") == SCOPE or "torsion_batch_id" in event:
                events.append(event)
        artifacts = [
            f
            for f in p["files"]
            if f["path"].startswith(SCOPE + "/") or f["scope"] == SCOPE or "torsion_batch_id" in f
        ]
        ids = [entry["run_id"] for entry in indices]
        _require(
            type(indices) is list
            and len(ids) == len(set(ids))
            and ids == [e["torsion_batch_id"] for e in events]
            and set(ids) == {f["torsion_batch_id"] for f in artifacts}
        )
        if run_id and run_id not in ids:
            raise Conflict("没有找到本项目的扭转扫描，请重新选择。")
        return [
            _read(store, p, index, event, [f for f in artifacts if f["torsion_batch_id"] == rid])
            for rid, index, event in zip(ids, indices, events, strict=True)
            if run_id is None or rid == run_id
        ]
    except (
        Missing,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        IndexError,
        AttributeError,
        RuntimeError,
        RecursionError,
    ) as exc:
        raise Conflict(BROKEN) from exc
