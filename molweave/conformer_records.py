"""Recreate every comparison from its original, ordered RDKit selection and SCF evidence."""

from __future__ import annotations

import math
import re
from datetime import datetime
from hashlib import sha256

from . import __version__, compute, conformer_report, schema_versions, workflow
from .assistant._protocol import decode
from .conformer_source import SCOPE, Choice, prepare
from .geometry_source import fingerprint
from .storage import Conflict, Missing, check_id, encode

BROKEN = "构象复算与所选代表、设置或逐帧文件不符。请核对原项目及备份，不采用该比较。"
MAX_ITEM = 2 * 1024**2
OUTPUT = {"output.log", "result.json"}
MESSAGES = {
    "success": "SCF 已收敛",
    "skipped": "前序中止，未计算",
    "cancelled": "本帧已取消，未采纳输出",
    "timeout": "达到运行时限，未取得有效单点",
    "convergence": "SCF 未收敛，不采用能量",
    "version": "解释器缺少指定的 PySCF 2.15.0",
    "invalid": "数据未能通过输入、日志和数值核验",
    "runtime": "单点执行失败，请核对 PySCF 环境与资源",
}


def _require(ok):
    if not ok:
        raise Conflict(BROKEN)


def inputs(p, prepared):
    data = prepared.inputs()
    view = prepared.view
    provenance = {
        k: v for k, v in view.items() if k not in {"frames", "warnings", "references", "rationale"}
    }
    provenance["source_digest"] = prepared.source_digest
    provenance["source_files"] = {
        f["path"]: f["sha256"]
        for f in p["files"]
        if f.get("run_id") == view["source_run_id"] and f["kind"] in {"xyz", "sdf", "csv"}
    }
    provenance["frames"] = [
        {
            **{k: v for k, v in f.items() if k not in {"xyz", "input_json"}},
            "input_sha256": sha256(f["input_json"].encode()).hexdigest(),
        }
        for f in view["frames"]
    ]
    data["source.json"] = encode(provenance)
    return data


def point(p, prepared, index, output):
    _require(
        type(output) is dict
        and output.keys() == OUTPUT
        and all(type(v) is bytes and 0 < len(v) <= MAX_ITEM for v in output.values())
    )
    entry = compute.verify_conformer_pbe0(p, prepared.plan, prepared.frames[index], output)
    _require(
        entry["status"] == "success"
        and entry["pyscf_version"] == "2.15.0"
        and type(entry["energy_eh"]) is float
        and math.isfinite(entry["energy_eh"])
        and -10000 < entry["energy_eh"] < 0
        and type(entry["cycles"]) is int
        and 1 <= entry["cycles"] <= 80
    )
    return {k: entry[k] for k in ("pyscf_version", "energy_eh", "cycles")}


def _summarize(p, prepared, stamp, outcomes):
    """No incomplete selection gets even one relative value. Never borrow the source zero."""
    view = prepared.view
    rows, files = [], inputs(p, prepared)
    status = "success"
    for i, ((reason, output), item) in enumerate(zip(outcomes, view["frames"], strict=True)):
        _require(reason in MESSAGES and ((status != "success") == (reason == "skipped")))
        row = {k: item[k] for k in ("position", "rank", "rdkit_id", "xyz_sha256", "mmff_kcal_mol")}
        row.update(
            energy_eh=None,
            cycles=None,
            pyscf_version="",
            message=MESSAGES[reason],
            mmff_relative_kj_mol=None,
            pbe0_relative_kj_mol=None,
            reason=reason,
        )
        if reason == "success":
            row.update(status="success", **point(p, prepared, i, output))
            for name in sorted(OUTPUT):
                files[f"frames/{i + 1:02}/{name}"] = output[name]
        elif reason == "skipped":
            row["status"] = "skipped"
        else:
            status = "cancelled" if reason == "cancelled" else "failed"
            row["status"] = status
        rows.append(row)
    warnings = view["warnings"].copy()
    minima = None
    if status != "success":
        summary = (
            "已取消" if status == "cancelled" else "复算未完整成功"
        ) + "。仅保留各帧诊断与已核对的单点，不计算选集相对能。"
    elif len(rows) == 1:
        summary = "单帧 SCF 已收敛。仅列该代表的势能与电子能，不作比较。"
    else:
        mmff = min(r["mmff_kcal_mol"] for r in rows)
        pbe0 = min(r["energy_eh"] for r in rows)
        minima = {"mmff_kcal_mol": mmff, "energy_eh": pbe0}
        for r in rows:
            r["mmff_relative_kj_mol"] = (r["mmff_kcal_mol"] - mmff) * conformer_report.KJ_PER_KCAL
            r["pbe0_relative_kj_mol"] = (r["energy_eh"] - pbe0) * conformer_report.KJ_PER_HARTREE
        warnings.insert(0, conformer_report.COMPARE)
        summary = f"{len(rows)} 帧 SCF 均收敛。两列按各自选集最低值归零，保留用户选择顺序。"
    index = {
        **stamp,
        "plan_id": view["plan_id"],
        "source_run_id": view["source_run_id"],
        "ranks": view["ranks"],
        "status": status,
        "summary": summary,
    }
    result = {
        **{k: v for k, v in view.items() if k not in ("recorded_at", "frames")},
        **index,
        "source_recorded_at": view["recorded_at"],
        "source_digest": prepared.source_digest,
        "frames": rows,
        "warnings": warnings,
        "minima": minima,
        "kj_mol_per_eh": conformer_report.KJ_PER_HARTREE,
        "kj_mol_per_kcal": conformer_report.KJ_PER_KCAL,
    }
    files.update(conformer_report.derived(result))
    return index, result, files


def _digest(p, index, files):
    return fingerprint(
        [p["id"], index, {path: sha256(data).hexdigest() for path, data in files.items()}]
    )


def save(store, p, prepared, rid, recorded_at, outcomes):
    stamp = {"run_id": rid, "recorded_at": recorded_at, "version": __version__}
    index, _, files = _summarize(p, prepared, stamp, outcomes)
    with store.transaction(p) as bundle:
        bundle.collect(
            f"{SCOPE}/{rid}",
            "conformer",
            lambda out: conformer_report.write(out, files),
            conformer_batch_id=rid,
        )
        p.setdefault("conformer_batches", []).append(index)
        workflow.event(
            p,
            SCOPE,
            plan_id=index["plan_id"],
            conformer_batch_id=rid,
            source_run_id=index["source_run_id"],
            evidence_sha256=_digest(p, index, files),
        )
    return index["status"] == "success"


def _read(store, p, index, event, artifacts):
    rid = index["run_id"]
    _require(
        re.fullmatch("[a-f0-9]{12}", rid)
        and index["version"] in schema_versions(33)
        and datetime.fromisoformat(index["recorded_at"]).tzinfo is not None
        and event["action"] == SCOPE
        and event["plan_id"] == index["plan_id"]
        and event["source_run_id"] == index["source_run_id"]
        and len({item["bundle"] for item in artifacts}) == 1
        and all(r.get("run_id") != rid for r in p["results"])
    )
    query = Choice.model_validate({k: index[k] for k in ("plan_id", "source_run_id", "ranks")})
    prepared = prepare(store, p, query)
    prefix = f"{SCOPE}/{rid}/"
    files = {}
    for item in artifacts:
        local = item["path"].removeprefix(prefix)
        _require(
            item["path"].startswith(prefix)
            and local not in files
            and item["scope"] == "conformer"
            and item["system_id"] == "s1"
            and item["kind"] == local.rsplit(".", 1)[-1]
            and item["url"] == f"/api/projects/{p['id']}/files/{check_id(item['id'])}"
            and 0 < item["size"] <= MAX_ITEM
        )
        files[local] = store.file(p, item).read_bytes()
    _require(event["evidence_sha256"] == _digest(p, index, files))
    # Only the stop reason is taken from the receipt. Rebuild all numbers, tables and plot.
    frames = decode(files["result.json"].decode())["frames"]
    _require(len(frames) == len(query.ranks))
    states = []
    for i, frame in enumerate(frames, 1):
        reason = frame["reason"]
        raw = {name: files[f"frames/{i:02}/{name}"] for name in OUTPUT} if reason == "success" else {}
        states.append((reason, raw))
    stamp = {k: index[k] for k in ("run_id", "recorded_at", "version")}
    expected, result, rebuilt = _summarize(p, prepared, stamp, states)
    _require(fingerprint(expected) == fingerprint(index) and files == rebuilt)
    return result, files


def verified(store, p, run_id=None):
    """Fail closed on orphaned files, modified indices and misplaced or missing runs."""
    try:
        indices = p.get("conformer_batches", [])
        events = []
        for event in p["events"]:
            if event.get("action") == "select":
                events.clear()
            elif event.get("action") == SCOPE or "conformer_batch_id" in event:
                events.append(event)
        artifacts = [
            f
            for f in p["files"]
            if f["path"].startswith(SCOPE + "/")
            or f["scope"] == "conformer"
            or "conformer_batch_id" in f
        ]
        ids = [index["run_id"] for index in indices]
        _require(
            len(ids) == len(set(ids))
            and ids == [e["conformer_batch_id"] for e in events]
            and set(ids) == {item["conformer_batch_id"] for item in artifacts}
        )
        if run_id and run_id not in ids:
            raise Conflict("没有找到本项目的构象复算记录。请重新选择。")
        return [
            _read(store, p, index, event, [f for f in artifacts if f["conformer_batch_id"] == rid])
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
