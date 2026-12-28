"""Rebuild a named-solvent series from its original, individually bound single points."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from . import __version__, chemistry, schema_versions, sdf_origin, solvation, storage, workflow
from .compute import _media
from .distance import KJ_PER_MOL
from .geometry_source import fingerprint
from .storage import Conflict, Missing, check_id, encode, safe_path

INVALID = "多介质对照与当前体系、原始输入或单点记录不一致。请核对方案及文件完整性。"
_BAD = (
    ValueError,
    OSError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    Missing,
)
MESSAGES = {
    "success": "电子自洽收敛，已核对原始文件。",
    "cancelled": "已取消，未采纳本点数值。",
    "timeout": "整批 600 秒时限已到，未采纳本点数值。",
    "convergence": "电子自洽未收敛，请检查结构和电荷。",
    "version": "环境不一致，请核对独立 Python、NumPy 和 tblite 0.8.0。",
    "model": "指定 ALPB 介质未成功启用，未回退到气相。",
    "runtime": "本地进程失败，请检查计算环境与资源。",
    "invalid": "原始数值或自洽记录未通过核验。",
    "skipped": "前面有未完成的点，未启动。",
}
LIMIT = "固定同一输入取向。隐式模型可能有小幅数值取向依赖，勿将末位或不同取向的小差异解释为物理效应。"


def _require(condition):
    if not condition:
        raise Conflict(INVALID)


def _hash(content):
    return sha256(content).hexdigest()


def _valid_order(solvents):
    return (
        isinstance(solvents, list)
        and 2 <= len(solvents) <= 8
        and all(code in _media.SOLVENTS for code in solvents)
        and len(set(solvents)) == len(solvents)
    )


@dataclass(frozen=True)
class Series:
    view: dict
    jobs: dict[str, bytes]

    def inputs(self):
        return {
            "geometry.xyz": self.view["xyz"].encode(),
            **{f"{i:02d}-{s}/job.json": job for i, (s, job) in enumerate(self.jobs.items(), 1)},
        }

    def fits(self, p):
        size, count = storage.usage(p)
        n = len(self.jobs)
        # At most two bounded solver outputs per point, the receipt and original inputs.
        return (
            count + 2 + 3 * n <= storage.MAX_FILES
            and size + 2 * n * _media.MAX_OUTPUT + 1024**2 <= storage.MAX_TOTAL
        )


def prepare(store, p, solvents, rid):
    """No calculator, no implicit medium changes and no regeneration of a SMILES conformer."""
    if not _valid_order(solvents):
        raise ValueError("请按运行顺序选择 2–8 种不同的命名介质。气相会自动放在首位。")
    try:
        sdf_origin.verify(store, p)
        plan = chemistry.alpb_xtb_plan(p)
        _require(solvation._same(plan, workflow.selected(p)))
        pair = solvation._pair(store, p, plan, check_engine=False)
        v = pair.view
        selected = next((e for e in reversed(p["events"]) if e.get("action") == "select"), {})
        _require(selected.get("plan_id") == solvation.ENGINE)
        binding = fingerprint([p["id"], selected, v["input_sha256"], plan])
        jobs = _media.inputs(pair.gas, solvents, rid, binding)
        view = {
            k: v[k]
            for k in (
                "plan_id",
                "system_id",
                "system_name",
                "atom_count",
                "charge",
                "multiplicity",
                "convention",
                "method",
                "basis",
                "accuracy",
                "max_iter",
                "electronic_temperature_k",
                "timeout",
                "xyz",
                "sha256",
                "source_sha256",
            )
        }
        view.update(
            project_id=p["id"],
            updated_at=p["updated_at"],
            project_solvent=plan["solvent"],
            engine=_media.ENGINE,
            version=__version__,
            tblite_version=pair.gas["tblite"],
            threads=1,
            run_id=rid,
            solvents=solvents,
            media=list(jobs),
            point_count=len(jobs),
            input_sha256={s: _hash(job) for s, job in jobs.items()},
            warnings=[LIMIT, *plan["limitations"]],
        )
        return Series(view, jobs)
    except _BAD as exc:
        raise Conflict(INVALID) from exc


def _header(series, started, states):
    v = series.view
    done = states.count("success")
    n = v["point_count"]
    _require(len(states) == n)
    status, message = "success", "全部单点已核对，可切换差值参照。"
    if done < n:
        code = states[done]
        _require(
            code in MESSAGES
            and code not in ("success", "skipped")
            and states == ["success"] * done + [code] + ["skipped"] * (n - done - 1)
        )
        status = "cancelled" if code == "cancelled" else "failed"
        message = f"第 {done + 1} 点" + MESSAGES[code] + "本批不提供差值。"
    datetime.fromisoformat(started)
    return {
        **{
            k: v[k]
            for k in (
                "run_id",
                "plan_id",
                "engine",
                "solvents",
                "media",
                "point_count",
                "system_id",
                "sha256",
            )
        },
        "started_at": started,
        "status": status,
        "complete": done == n,
        "completed": done,
        "message": message,
    }


def _point(code, state, record):
    fields = (
        "energy_eh",
        "max_force_eh_bohr",
        "max_force_atom",
        "atomic_charges_e",
        "force_vectors_au",
        "scf_steps",
        "raw_sha256",
        "output_sha256",
    )
    return {
        "medium": code,
        "status": state if state in {"success", "skipped", "cancelled"} else "failed",
        "message": MESSAGES[state],
        "delta_eh": None,
        "delta_kj_mol": None,
        **{k: record.get(k) for k in fields},
    }


def _recover(series, header, states, files):
    """All derived values are ephemeral. Never compare serialized norms across libm versions."""
    expected = series.inputs()
    _require(all(files[name] == raw for name, raw in expected.items()))
    points, versions = [], None
    warnings = list(series.view["warnings"])
    for i, ((code, job), state) in enumerate(zip(series.jobs.items(), states, strict=True), 1):
        record = {}
        if state == "success":
            names = [f"{i:02d}-{code}/{name}" for name in ("output.log", "done.json")]
            expected.update({k: files[k] for k in names})
            record = _media.verified(job, *(files[k] for k in names))
            if versions is None:
                versions = record["versions"]
            _require(versions == record["versions"])
            for warning in record["warnings"]:
                if "分数占据" in warning:
                    warnings.append(f"第 {i} 点 · {warning}")
        points.append(_point(code, state, record))
    _require(expected.keys() == files.keys())
    if header["complete"]:
        gas = points[0]["energy_eh"]
        for point in points:
            point["delta_eh"] = point["energy_eh"] - gas
            point["delta_kj_mol"] = point["delta_eh"] * KJ_PER_MOL
    return dict(
        series.view,
        **header,
        versions=versions,
        kj_per_mol=KJ_PER_MOL,
        points=points,
        warnings=warnings,
    )


def save(store, p, series, started, outcomes):
    states = [state for state, _ in outcomes]
    header = _header(series, started, states)
    files = series.inputs()
    for i, ((state, result), code) in enumerate(zip(outcomes, series.jobs, strict=True), 1):
        if state == "success":
            for name in ("output.log", "done.json"):
                files[f"{i:02d}-{code}/{name}"] = result[name]
    _recover(series, header, states, files)
    receipt = encode(
        {
            "header": header,
            "version": __version__,
            "states": states,
            "sha256": {k: _hash(data) for k, data in files.items()},
        }
    )
    files["receipt.json"] = receipt
    with store.transaction(p) as bundle:
        size = sum(map(len, files.values()))
        _require(
            bundle.size + size <= storage.MAX_TOTAL and bundle.count + len(files) <= storage.MAX_FILES
        )
        for name, data in files.items():
            path = bundle.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
            _require(_read(bundle.root, name, len(data)) == data)
        index = {
            "header": header,
            "count": len(files),
            "size": size,
            "bundle": bundle.key,
            "sha256": _hash(receipt),
        }
        p.setdefault("media_runs", []).append(index)
        workflow.event(
            p,
            _media.ENGINE,
            media_run_id=header["run_id"],
            plan_id=solvation.ENGINE,
            receipt_sha256=index["sha256"],
            index_sha256=fingerprint(index),
        )
    return header["complete"]


def _read(root, name, limit):
    path = safe_path(root, name)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    _require(0 < len(data) <= limit)
    return data


def _replay(store, p, index):
    row = index["header"]
    series = prepare(store, p, row["solvents"], row["run_id"])
    folder = safe_path(store.project_dir(p["id"]), "files/" + check_id(index["bundle"]), regular=False)
    receipt = _read(folder, "receipt.json", 16384)
    _require(_hash(receipt) == index["sha256"])
    details = json.loads(receipt)
    states = details["states"]
    header = _header(series, row["started_at"], states)
    _require(fingerprint(row) == fingerprint(header))
    names = list(series.inputs())
    for i, code in enumerate(header["media"][: header["completed"]], 1):
        names.extend(f"{i:02d}-{code}/{n}" for n in ("output.log", "done.json"))
    files = {name: _read(folder, name, _media.MAX_OUTPUT) for name in names}
    _require(
        index["size"] == len(receipt) + sum(map(len, files.values()))
        and index["count"] == len(files) + 1
        and details["version"] in schema_versions(52)
        and receipt
        == encode(
            {
                "header": header,
                "version": details["version"],
                "states": states,
                "sha256": {k: _hash(data) for k, data in files.items()},
            }
        )
    )
    result = _recover(series, header, states, files)
    result["producer_version"] = details["version"]
    return result, dict(files, **{"receipt.json": receipt})


def verified(store, p, rid=None):
    """Cross-check the manifest against this plan's own events. Read only requested artifacts."""
    try:
        rows = p.get("media_runs", [])
        events = []
        for event in reversed(p["events"]):
            if event["action"] == "select":
                break
            if event["action"] == _media.ENGINE or "media_run_id" in event:
                events.append(event)
        _require(isinstance(rows, list) and len(rows) == len(events) <= storage.MAX_FILES // 5)
        found, seen = [], set()
        for index, event in zip(rows, reversed(events), strict=True):
            key = index["header"]["run_id"]
            _require(
                re.fullmatch("[0-9a-f]{32}", key)
                and key not in seen
                and event["action"] == _media.ENGINE
                and event["media_run_id"] == key
                and event["plan_id"] == solvation.ENGINE == p["selected_plan_id"]
                and event["receipt_sha256"] == index["sha256"]
                and event["index_sha256"] == fingerprint(index)
            )
            seen.add(key)
            if rid is None or key == rid:
                found.append(_replay(store, p, index))
        _require(rid is None or len(found) == 1)
        return found
    except _BAD as exc:
        raise Conflict(INVALID) from exc
