"""A separate, explicit local pair run. Only A owns the new evidence."""

from __future__ import annotations

import threading
from typing import Literal

from pydantic import Field

from . import frequencies, relaxation, storage, torsion_followup, xtb_pair
from . import xtb_pbe0_store as records
from .complete_model import Ticket
from .compute import _conformer_worker as worker
from .compute import _xtb_pbe0 as calc
from .metal_pair import installation
from .models import RelaxStructure
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden, uid

KIND = "xtb-pbe0"
STALE = "原件、项目或本机设置已变化，请重新核对 A、B。"
UNAVAILABLE = "未配置可用的本机 PySCF。请指定带 PySCF 2.15.0 的可信独立 Python。仍可重核已有记录。"


class Preview(xtb_pair.Pair):
    pair_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")
    comparable: bool
    basis: Literal["def2-SVP", "def2-TZVP"]


class Run(Preview, Ticket):
    confirmed: bool


class Left(RelaxStructure):
    updated_at: str = Field(min_length=1, max_length=64)


class Result(Left):
    batch_id: str = Field(pattern=r"^[0-9a-f]{12}$")


class Download(Result, Ticket):
    confirmed: bool


class Cancel(Result):
    job_id: str = Field(pattern=r"^[0-9a-f]{32}$")


def current(a, q):
    if q.updated_at != a["updated_at"] or q.plan_id != a["selected_plan_id"]:
        raise Conflict(STALE)
    row = relaxation._record(a, q.run_id, frequencies.ENGINE)
    if row.get("source_precision") != "tight":
        raise Conflict("请从精细松弛后的原质量频率打开两点复核。")


def _jobs(pair, basis, batch_id, owner, selection, sources):
    # Both independent transcripts bind the *same* ordered, original request.
    # No private project IDs or grants are written into the solver input.
    key = fingerprint([owner, selection, sources])
    return calc.inputs(pair, basis, batch_id, key)


def _snapshots(store, pid, peer):
    return {key: xtb_pair._snapshot(store, key) for key in sorted({pid, peer})}


def _peer(store, a, pid):
    if pid == a["id"]:
        return a
    b = store.load(pid)
    torsion_followup.verify_project(store, b)
    return b


def _sources(pair, files):
    # Exclude unrelated project edits from durable provenance, but bind every
    # reviewed byte and the full pair of original run identities.
    return {
        k: fingerprint([pair[k]["source"], sorted((f["path"], f["sha256"]) for f in group)])
        for k, group in zip(("a", "b"), files, strict=True)
    }


def recheck(store, a, b, files, snapshots):
    xtb_pair._check_files(store, a, files[0], "A")
    xtb_pair._check_files(store, b, files[1], "B")
    if _snapshots(store, a["id"], b["id"]) != snapshots:
        raise Conflict(STALE)


def _details(pair, data):
    return {
        **{
            k: pair[k]
            for k in (
                "formula",
                "a",
                "b",
                "warnings",
                "direction",
                "eh_to_kj_mol",
                "identical_geometry",
            )
        },
        "settings": worker.pair_settings(data["basis"]),
        "electrons": data["electrons"],
        "basis_functions": data["basis_functions"],
    }


def _prepare(store, a, q, previews):
    current(a, q)
    if not q.comparable:
        raise Forbidden("请先核对 A、B 的结构、电子态及可比性。")
    snapshots = _snapshots(store, a["id"], q.other.project_id)
    selection = xtb_pair.Pair.model_validate(q.model_dump(include=set(xtb_pair.Pair.model_fields)))
    proof = {"snapshots": snapshots, "selection": selection.model_dump()}
    grant = (xtb_pair.KIND, a, proof, q.pair_id)
    previews.verify(*grant)
    b = _peer(store, a, q.other.project_id)
    pair, files = xtb_pair.review(store, a, b, selection)
    batch_id = uid()[:12]
    sources = _sources(pair, files)
    jobs = _jobs(pair, q.basis, batch_id, a["id"], proof["selection"], sources)
    archive = records.revision(records.catalog(store, a["id"]))
    engine = installation()
    details = _details(pair, jobs[0])
    binding = {
        "pair": q.pair_id,
        "proof": proof,
        "inputs": fingerprint(details),
        "sources": sources,
        "engine": engine and engine[1],
        "archive": archive,
    }
    recheck(store, a, b, files, snapshots)
    previews.verify(*grant)
    return details, engine, binding, jobs, selection


def preview(store, a, q, previews):
    details, engine, binding, _, _ = _prepare(store, a, q, previews)
    view = dict(details, ready=False, expires_in=0, preview_id=None, detail=UNAVAILABLE)
    if engine:
        try:
            storage.check_private_capacity(store.project_dir(a["id"]), a, extra_pbe0=1)
        except Conflict as exc:
            view.update(detail=str(exc))
            return view
        grant = previews.issue(KIND, a, binding, scope=(KIND, a["id"]))
        view.update(
            ready=True,
            expires_in=previews.TTL,
            preview_id=grant["preview_id"],
            detail="已指定独立 Python。授权后才启动并检查 PySCF 2.15.0。A 项目最多保存 16 批，取消和失败也会登记。",
        )
    return view


class Task:
    def __init__(self, jobs, selection, engine, binding):
        self.id = jobs[0]["batch_id"]
        self.basis = jobs[0]["basis"]
        self.jobs = jobs
        self.selection = selection
        self.engine = engine
        self.snapshots = binding["proof"]["snapshots"]
        self.sources = binding["sources"]
        self.archive = binding["archive"]
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.saving = False
        self.step = None
        self.message = "两点复核尚未完成。"

    def matches(self, q):
        return all(getattr(q, k) == getattr(self.selection, k) for k in Left.model_fields)

    def cancel(self):
        with self.lock:
            if self.saving or self.stop.is_set():
                return False
            self.stop.set()
            return True

    def progress(self, item):
        if self.stop.is_set():
            item["message"] = "正在取消两点复核，不采纳能量。"
        elif self.saving:
            item["message"] = "正在核对原件并保存。"
        elif self.step:
            item["message"] = (
                f"PBE0/{self.basis} · 单点 {self.step}（{'1' if self.step == 'A' else '2'}/2）"
            )
        return item

    def check(self, store, p):
        pid = p["id"]
        peer = self.selection.other.project_id
        if self.snapshots != _snapshots(store, pid, peer) or self.engine != installation():
            raise Conflict(STALE)
        a = store.load(pid)
        b = _peer(store, a, peer)
        pair, files = xtb_pair.review(store, a, b, self.selection)
        if (
            self.sources != _sources(pair, files)
            or worker.encode(
                _jobs(pair, self.basis, self.id, pid, self.selection.model_dump(), self.sources)
            )
            != worker.encode(self.jobs)
            or self.archive != records.revision(records.catalog(store, pid))
        ):
            raise Conflict(STALE)
        storage.check_private_capacity(store.project_dir(pid), a, extra_pbe0=1)
        recheck(store, a, b, files, self.snapshots)


def authorize(store, p, q, previews):
    if not q.confirmed:
        raise Forbidden("请单独确认在本机运行两个单点并在 A 项目保存证据。")
    _, engine, binding, jobs, selection = _prepare(store, p, q, previews)
    if not engine:
        raise Conflict(UNAVAILABLE)
    storage.check_private_capacity(store.project_dir(p["id"]), p, extra_pbe0=1)
    task = Task(jobs, selection, engine, binding)
    previews.consume_all(
        [(KIND, p, binding, q.preview_id), (xtb_pair.KIND, p, binding["proof"], q.pair_id)]
    )
    return task


def run(store, p, task):
    evidence = {}
    reason = "cancelled"
    for job in task.jobs:
        task.check(store, p)
        if task.stop.is_set():
            break
        task.step = job["side"]
        try:
            reason, files = calc.execute(job, task.engine[0], task.stop.is_set)
            if reason != "success":
                if reason not in calc.REASONS:
                    reason = "invalid"
                break
            calc.read_point(job, files)
            for name, raw in {"job.json": worker.encode(job), **files}.items():
                evidence[task.step + "-" + name] = raw
            if task.step == "B":
                calc.verify(task.jobs, evidence)
        except (OSError, RuntimeError):
            reason = "engine"
            break
        except xtb_pair._BAD:
            reason = "invalid"
            break
    with task.lock:
        task.saving = True
        if task.stop.is_set():
            reason = "cancelled"
    records.publish(store, p, task, reason, evidence if reason == "success" else {})
    task.message = records.message(reason, task.step)
    return reason == "success"


def replay(store, a, b, q, row, files):
    current(a, q)
    selection = xtb_pair.Pair.model_validate(row["selection"])
    selection.updated_at = a["updated_at"]
    selection.other.updated_at = b["updated_at"]
    pair, archives = xtb_pair.review(store, a, b, selection)
    if _sources(pair, archives) != row["sources"]:
        raise Conflict(STALE)
    try:
        jobs = _jobs(pair, row["basis"], q.batch_id, a["id"], row["selection"], row["sources"])
        points = calc.verify(jobs, files)
        result = dict(
            _details(pair, jobs[0]),
            batch_id=q.batch_id,
            version=row["version"],
            pair_sha256=jobs[0]["pair_sha256"],
            recorded_at=row["recorded_at"],
            points=points,
            rows=calc.rows(pair, points),
            record_sha256=worker.digest(worker.encode(row)),
        )
    except xtb_pair._BAD:
        raise Conflict(records.DAMAGED) from None
    return result, archives
