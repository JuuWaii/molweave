"""Bind one external Gaussian 09 exchange to immutable RDKit artifacts, not filenames."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from . import (
    __version__,
    compute,
    conformer_report,
    conformer_source,
    gaussian_report,
    schema_versions,
    workflow,
)
from .assistant._protocol import decode
from .geometry_source import fingerprint
from .storage import Conflict, Missing, check_id, encode, timestamp, uid

SCOPE = "conformer-g09"
PROTOCOL = "0.34.0"
ROUTE = "#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D"
BROKEN = "Gaussian 09 外部记录与项目、代表原件或逐帧证据不一致。请核对本机项目及备份。"
INVALID = "未能核对完整的 Gaussian 09 记录，请检查输入包、输出版本和所选文件。"
ORIGIN = "external-gaussian09"
KJ = conformer_report.KJ_PER_HARTREE
MAX_ITEM = 256 * 1024
_ERRORS = (
    Missing,
    OSError,
    KeyError,
    TypeError,
    ArithmeticError,
    IndexError,
    AttributeError,
    RuntimeError,
    RecursionError,
)


@dataclass(frozen=True)
class Package:
    source: conformer_source.Selection
    view: dict
    files: dict[str, bytes]


@dataclass(frozen=True)
class Review:
    view: dict
    evidence: list[dict]


def _require(ok):
    if not ok:
        raise ValueError(INVALID)


def prepare(store, p, query: conformer_source.Choice):
    source = conformer_source.representatives(store, p, query)
    # Stable on reopening this project, independent of ephemeral tickets, report exports and other jobs.
    batch = fingerprint(
        [SCOPE, PROTOCOL, ROUTE, p["id"], source.source_digest, query.model_dump(), source.frames]
    )[:24]
    exchange = compute.gaussian_conformer_inputs(p, source.plan, source.frames, batch_id=batch)
    files = exchange["files"]
    _require(exchange["route"] == ROUTE and len(exchange["titles"]) == len(source.frames))
    expected = {"view.tcl", "representatives.xyz"}
    frames = []
    for frame, title in zip(source.frames, exchange["titles"], strict=True):
        i = frame["position"]
        prefix = f"frames/{i:02}/"
        expected.update((prefix + "geometry.xyz", prefix + "single.gjf"))
        gjf = files[prefix + "single.gjf"].decode("ascii")
        _require(
            title == f"MW034-{batch}-{i:02}-{frame['xyz_sha256'][:20]}"
            and files[prefix + "geometry.xyz"] == frame["xyz"].encode()
            and gjf == f"{ROUTE}\n\n{title}\n\n0 1\n" + frame["xyz"].split("\n", 2)[2] + "\n"
        )
        frames.append(dict(frame, title=title, gjf=gjf))
    _require(
        files.keys() == expected
        and files["representatives.xyz"] == "".join(f["xyz"] for f in frames).encode()
    )
    first = source.originals[0].geometry
    notes = []
    if first["partial"]:
        notes.append("原 RDKit 筛查有未成功样本，只使用已核对的代表。")
    if len(frames) == 1:
        notes.append("只有一帧，核对后仅给绝对电子能，不作排序。")
    view = {
        **query.model_dump(),
        **source.size,
        "protocol": PROTOCOL,
        "batch_id": batch,
        "source_digest": source.source_digest,
        "source_recorded_at": first["recorded_at"],
        "rdkit_version": source.version,
        "representative_count": first["representative_count"],
        "partial": first["partial"],
        "charge": 0,
        "multiplicity": 1,
        "method": "PBE1PBE",
        "basis": "6-31G(d,p)",
        "route": ROUTE,
        "frames": frames,
        "warnings": notes + gaussian_report.NOTES,
        "rationale": gaussian_report.RATIONALE,
        "references": gaussian_report.REFERENCES,
    }
    # representatives() checked the explicit atom graph against both SMILES and archived SDF.
    return Package(source, view, {**files, **gaussian_report.index(view, p["structures"][0]["bonds"])})


def _compare(package, rows):
    view = package.view
    frames = []
    evidence = []
    n = len(view["ranks"])
    _require(len(rows) == n)
    for f, row in zip(view["frames"], rows, strict=True):
        energy, err = row["energy_eh"], row["max_error_angstrom"]
        _require(
            type(row["position"]) is int
            and row["position"] == f["position"]
            and type(row["log_index"]) is int
            and 1 <= row["log_index"] <= n
            and re.fullmatch("[a-f0-9]{64}", row["log_sha256"])
            and re.fullmatch(r"Gaussian 09 Rev\. [A-Z]\.[0-9]{2}", row["gaussian_version"])
            and type(energy) is float
            and math.isfinite(energy)
            and -10000 < energy < 0
            and type(row["cycles"]) is int
            and row["cycles"] > 0
            and type(err) in (int, float)
            and 0 <= err <= 5.00001e-7
            and type(row["evidence"]) is dict
            and len(encode(row["evidence"])) <= MAX_ITEM
        )
        evidence.append(row["evidence"])
        frames.append(
            {
                **f,
                **{
                    k: row[k]
                    for k in ("log_index", "log_sha256", "energy_eh", "cycles", "max_error_angstrom")
                },
            }
        )
    _require(
        len({f["log_index"] for f in frames}) == n
        and len({f["log_sha256"] for f in frames}) == n
        and len({r["gaussian_version"] for r in rows}) == 1
    )
    zero = min(r["energy_eh"] for r in frames) if n > 1 else None
    for f in frames:
        f["relative_kj_mol"] = (f["energy_eh"] - zero) * KJ if zero is not None else None
    message = "单帧，仅列绝对电子能。" if n == 1 else "相对电子能只在本批选集内归零，小差异需复核。"
    summary = f"外部日志与 {n} 份固定输入一致。{message}文本核对不能证明外部运行真实性。"
    return Review(
        dict(
            view,
            origin=ORIGIN,
            gaussian_version=rows[0]["gaussian_version"],
            frames=frames,
            summary=summary,
            kj_mol_per_eh=KJ,
        ),
        evidence,
    )


def _replay(p, package, evidence):
    source = package.source
    rows = compute.verify_gaussian_conformers(
        p, source.plan, source.frames, evidence, batch_id=package.view["batch_id"]
    )
    result = _compare(package, rows)
    _require(fingerprint(result.evidence) == fingerprint(evidence))
    return result


def review(p, package, logs):
    source = package.source
    try:
        rows = compute.check_gaussian_conformers(
            p, source.plan, source.frames, logs, batch_id=package.view["batch_id"]
        )
        checked = _compare(package, rows)
        for f in checked.view["frames"]:
            _require(f["log_sha256"] == sha256(logs[f["log_index"] - 1]).hexdigest())
        replay = _replay(p, package, checked.evidence)
        _require(fingerprint(replay.view) == fingerprint(checked.view))
        return replay
    except _ERRORS as exc:
        raise ValueError(INVALID) from exc


def _archive(package, reviewed, rid, when, version):
    view = reviewed.view
    index = {
        k: view[k]
        for k in (
            "plan_id",
            "source_run_id",
            "batch_id",
            "ranks",
            "gaussian_version",
            "summary",
            "origin",
        )
    }
    # Raw file order does not distinguish two copies of the same evidence.
    index.update(
        run_id=rid,
        recorded_at=when,
        status="success",
        version=version,
        log_set_sha256=fingerprint([row["log_sha256"] for row in view["frames"]]),
    )
    result = {**view, **index}
    files = {**package.files, **gaussian_report.derived(result)}
    for i, evidence in enumerate(reviewed.evidence, 1):
        files[f"frames/{i:02}/evidence.json"] = encode(evidence)
    return index, result, files


def _digest(p, index, files):
    return fingerprint([p["id"], index, {k: sha256(v).hexdigest() for k, v in files.items()}])


def save(store, p, package, reviewed):
    verified(store, p)
    rid = uid()[:12]
    index, _, files = _archive(package, reviewed, rid, timestamp(), __version__)
    if any(
        entry["log_set_sha256"] == index["log_set_sha256"] for entry in p.get("gaussian_batches", [])
    ):
        raise Conflict("这些外部文件已经核对并保存。请查看原有记录。")
    if any(
        rid in (e.get("run_id"), e.get("gaussian_batch_id"), e.get("conformer_batch_id"))
        for e in p["events"]
    ):
        raise Conflict("记录编号冲突，请重新预览。")
    if fingerprint(store.load(p["id"])) != fingerprint(p):
        raise Conflict("项目内容已改变，请重新预览。")
    with store.transaction(p) as bundle:
        bundle.collect(
            f"{SCOPE}/{rid}",
            "gaussian",
            lambda out: conformer_report.write(out, files, labels=gaussian_report.LABELS),
            gaussian_batch_id=rid,
        )
        p.setdefault("gaussian_batches", []).append(index)
        workflow.event(
            p,
            SCOPE,
            plan_id=index["plan_id"],
            gaussian_batch_id=rid,
            source_run_id=index["source_run_id"],
            batch_id=index["batch_id"],
            evidence_sha256=_digest(p, index, files),
        )


def _read(store, p, index, event, artifacts):
    rid = index["run_id"]
    _require(
        re.fullmatch("[a-f0-9]{12}", rid)
        and index["version"] in schema_versions(34)
        and datetime.fromisoformat(index["recorded_at"]).tzinfo is not None
        and event["action"] == SCOPE
        and event["plan_id"] == index["plan_id"]
        and event["source_run_id"] == index["source_run_id"]
        and event["batch_id"] == index["batch_id"]
        and not any(r.get("run_id") == rid for r in p["results"])
        and len({f["bundle"] for f in artifacts}) == 1
    )
    choice = conformer_source.Choice.model_validate(
        {k: index[k] for k in ("plan_id", "source_run_id", "ranks")}
    )
    package = prepare(store, p, choice)
    prefix = f"{SCOPE}/{rid}/"
    files = {}
    for f in artifacts:
        local = f["path"].removeprefix(prefix)
        name = local.split("/")[-1]
        label = gaussian_report.LABELS[name]
        if local.startswith("frames/"):
            label = f"批内第 {int(local.split('/')[1])} 帧 · {label}"
        _require(
            f["path"].startswith(prefix)
            and local not in files
            and f["scope"] == "gaussian"
            and f["system_id"] == "s1"
            and f["kind"] == name.rsplit(".", 1)[-1]
            and f["label"] == label
            and f["url"] == f"/api/projects/{p['id']}/files/{check_id(f['id'])}"
            and type(f["size"]) is int
            and 0 < f["size"] <= MAX_ITEM
        )
        files[local] = store.file(p, f).read_bytes()
    _require(event["evidence_sha256"] == _digest(p, index, files))
    evidence = [
        decode(files[f"frames/{i:02}/evidence.json"].decode("utf-8"))
        for i in range(1, len(choice.ranks) + 1)
    ]
    reviewed = _replay(p, package, evidence)
    expected, result, rebuilt = _archive(package, reviewed, rid, index["recorded_at"], index["version"])
    _require(fingerprint(expected) == fingerprint(index) and rebuilt == files)
    return result, rebuilt


def verified(store, p, run_id=None):
    """Fail closed even if an entire index, batch artifact or audit event disappears."""
    try:
        records = p.get("gaussian_batches", [])
        events = []
        for event in p["events"]:
            if event.get("action") == "select":
                events.clear()
            elif event.get("action") == SCOPE or "gaussian_batch_id" in event:
                events.append(event)
        files = {}
        for f in p["files"]:
            if (
                f["path"].startswith(SCOPE + "/")
                or f["scope"] == "gaussian"
                or "gaussian_batch_id" in f
            ):
                files.setdefault(f["gaussian_batch_id"], []).append(f)
        ids = [r["run_id"] for r in records]
        _require(
            len(ids) == len(set(ids)) == len({r["log_set_sha256"] for r in records})
            and ids == [e["gaussian_batch_id"] for e in events]
            and set(ids) == files.keys()
        )
        if run_id and run_id not in ids:
            raise Conflict("当前项目没有这条 Gaussian 09 外部记录，请重新选择。")
        return [
            _read(store, p, index, event, files[rid])
            for rid, index, event in zip(ids, records, events, strict=True)
            if not run_id or rid == run_id
        ]
    except (*_ERRORS, ValueError) as exc:
        raise Conflict(BROKEN) from exc
