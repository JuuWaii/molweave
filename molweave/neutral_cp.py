"""One-use local authorization, atomic evidence and offline replay for two neutral fragments."""

from __future__ import annotations

import re
import time

from fastapi import Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import conformer_pbe0, lithium, neutral_report, workflow
from .chemistry.neutral_cp import PLAN, TIMEOUT
from .compute import _neutral as calc
from .compute import _process
from .compute._neutral_worker import digest, encode, require
from .models import Payload, PlanChoice
from .storage import Conflict, Forbidden, Missing, safe_path, timestamp

JOB = "s1-pyscf-job.json"
RESULT = "s1-pyscf-result.json"
LOG = "s1-pyscf.out"
INPUT = f"inputs/{PLAN}/{JOB}"
OUTPUT = {
    "job.json": JOB,
    "output.log": LOG,
    "geometry.xyz": "geometry.xyz",
    "run.txt": "run.txt",
    "done.json": "done.json",
}
LABELS = {
    JOB: "双中性片段 · 五点输入",
    RESULT: "五点核对结果",
    LOG: "逐点 PySCF 收敛日志",
    "done.json": "原始计算回执",
    "geometry.xyz": "实际计算坐标",
    "run.txt": "运行编号",
    "neutral-cp.csv": "五点与相互作用能表",
    "neutral-cp.svg": "反平衡有符号图",
}
INVALID = "双中性片段的原位参照、几何、电子态、输入或计算记录不符。请核对原始项目。"
ERRORS = (
    KeyError,
    TypeError,
    ValueError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    OSError,
    Missing,
)


class Discard(Payload):
    preview_id: str = Field(pattern="^[a-zA-Z0-9_-]{32}$")


class Run(PlanChoice, Discard):
    confirm_a: bool
    confirm_b: bool
    consent: bool


class Cancel(PlanChoice):
    job_id: str = Field(pattern="^[0-9a-f]{32}$")


class Task(conformer_pbe0.Batch):
    position = 0

    def progress(self, n):
        if 1 <= n <= 5:
            self.position = n


ACTIONS = {"preview": PlanChoice, "run": Run, "cancel": Cancel, "discard": Discard}
ROUTES = tuple("/pyscf/neutral-cp/" + name for name in ACTIONS)


def _write(directory, files):
    items = []
    for name, raw in files.items():
        (directory / name).write_bytes(raw)
        items.append(
            {"path": name, "kind": name.split(".")[-1], "system_id": "s1", "label": LABELS[name]}
        )
    return {"files": items}


def write_input(p, out):
    try:
        raw = encode(calc.prepare(p))
    except ERRORS as exc:
        raise Conflict(INVALID) from exc
    return _write(out, {JOB: raw})


def _result_files(row, data, files):
    out = {JOB: encode(data), RESULT: encode(row)}
    if row["status"] == "success":
        out.update({OUTPUT[k]: v for k, v in files.items()})
        out["neutral-cp.csv"] = neutral_report.table(row)
        out["neutral-cp.svg"] = neutral_report.plot(row)
    return out


def _event(r):
    return {
        "plan_id": PLAN,
        "run_id": r["run_id"],
        "statuses": [r["status"]],
        "recorded_at": r["recorded_at"],
        "input_sha256": r["input_sha256"],
        "confirmed_fragments": r["cp_fragments"],
        "result_sha256": digest(encode(r)),
    }


def check_records(p, read):
    """Re-derive trusted results both from a project store and from a complete report."""
    data = calc.prepare(p)
    items = {f["path"]: f for f in p["files"]}
    require(len(items) == len(p["files"]))

    def get(path, scope, sid="s1", rid=None, limit=65536):
        item = items[path]
        require(item["scope"] == scope and item["system_id"] == sid and item.get("run_id") == rid)
        require(type(item["size"]) is int and 0 < item["size"] <= limit)
        raw = read(item, limit)
        require(len(raw) == item["size"] and digest(raw) == item["sha256"])
        return raw

    for st in p["structures"]:
        sid = st["id"]
        for suffix, field in (("-original", "original"), ("", "xyz")):
            require(get(f"structures/{sid}/{sid}{suffix}.xyz", "structure", sid) == st[field].encode())
    require(get(INPUT, "plan") == encode(data))
    (index,) = [i for i, e in enumerate(p["events"]) if e["action"] == "select"]
    require(p["events"][index]["plan_id"] == PLAN)
    require(not any(e["action"] == "pyscf" for e in p["events"][:index]))
    events = [e for e in p["events"][index + 1 :] if e["action"] == "pyscf"]
    rows = p["results"]
    require(len(rows) == len({r["run_id"] for r in rows}) == len(events))
    require(all(r["source"] == "pyscf" for r in rows))
    paths = set()
    for row, e in zip(rows, events, strict=True):
        rid = row["run_id"]
        require(re.fullmatch("[0-9a-f]{12}", rid))
        require(encode(e) == encode(dict(_event(row), time=e["time"], action="pyscf")))
        prefix = f"results/{rid}/output/"
        files = {}
        if row["status"] == "success":
            files = {
                key: get(prefix + name, "result", rid=rid, limit=calc.LIMITS[key])
                for key, name in OUTPUT.items()
            }
        fresh = calc.replay(data, rid, files, error=row.get("error"))
        expected = dict(fresh, plan_id=PLAN, source="pyscf", run_id=rid, recorded_at=row["recorded_at"])
        require(encode(row) == encode(expected))
        for name, raw in _result_files(expected, data, files).items():
            path = prefix + name
            if name not in OUTPUT.values() or not files:
                require(get(path, "result", rid=rid) == raw)
            paths.add(path)
    require(paths == {path for path in items if path.startswith("results/") and "/output/" in path})
    return data


def check_scope(p):
    """An input or result cannot be relabeled as a generic single point."""
    if p["selected_plan_id"] == PLAN:
        return True
    require(not any(r.get("plan_id") == PLAN for r in p["results"]))
    require(
        not any(
            f["path"] == INPUT or f["path"].endswith(("/neutral-cp.csv", "/neutral-cp.svg"))
            for f in p["files"]
        )
    )
    return False


def verify_project(store, p, bundle=None):
    def read(item, limit):
        if bundle is not None and item["bundle"] == bundle.key:
            path = safe_path(bundle.root, item["path"])
        else:
            path = store.file(p, item)
        with path.open("rb") as fp:
            return fp.read(limit + 1)

    try:
        return check_records(p, read) if check_scope(p) else None
    except ERRORS as exc:
        raise Conflict(INVALID) from exc


def _engine():
    """Short-lived local binding only. No executable names in previews, logs or files."""
    try:
        path = _process.executable("pyscf")
        stat = path.stat()
        return digest(repr((str(path), stat.st_size, stat.st_mtime_ns, stat.st_ino)).encode())
    except (OSError, RuntimeError):
        return None


def _proposal(store, p, q):
    if q.plan_id != PLAN or p["selected_plan_id"] != PLAN:
        raise Conflict("请先选择双中性片段固定几何与反平衡校正方案。")
    data = verify_project(store, p)
    engine = _engine()
    view = {k: v for k, v in data.items() if k not in ("atoms", "schema", "timeout_seconds", "task")}
    view.update(
        name=p["systems"][0]["name"],
        geometry_sha256=digest(p["structures"][0]["xyz"].encode()),
        calculation_xyz_sha256=data["geometry_sha256"],
        xyz=p["systems"][0]["text"],
        timeout=TIMEOUT,
        ready=bool(engine),
        input_sha256=digest(encode(data)),
        warnings=p["plans"][0]["warnings"],
    )
    return view, engine


def authorize(store, p, q, previews):
    try:
        if not (q.confirm_a and q.confirm_b and q.consent):
            raise Forbidden("请分别确认 A、B 的分组和中性单重态，并另行授权这 5 次 SCF。")
        view, engine = _proposal(store, p, q)
        previews.consume((PLAN, engine), p, view, q.preview_id)
        if not engine:
            raise Conflict("请先配置本机 PySCF 2.15.0，再重新预览。")
        return Task(q, {"view": view, "engine": engine})
    finally:
        previews.discard(q.preview_id, scope=(PLAN, p["id"]))


def _current(store, p, task):
    current = store.load(p["id"])
    if encode(current) != encode(p) or task.proof["engine"] != _engine():
        raise Conflict("项目或计算环境发生变化，请重新预览。")
    data = verify_project(store, current)
    if digest(encode(data)) != task.proof["view"]["input_sha256"]:
        raise Conflict(INVALID)
    return data


def run(store, p, task):
    data = _current(store, p, task)
    rid = task.id
    deadline = time.monotonic() + TIMEOUT
    error = None
    try:
        files = calc.execute(data, rid, task, deadline)
        result = calc.replay(data, rid, files)
    except RuntimeError as exc:
        msg = str(exc)
        error = (
            "timeout" if "超时" in msg or "时限" in msg else "scf" if "SCF 未收敛" in msg else "engine"
        )
    except ERRORS:
        error = "invalid"
    if task.finish():
        error = "cancelled"
    elif time.monotonic() >= deadline:
        error = "timeout"
    if error:
        files = {}
        result = calc.replay(data, rid, files, error=error)
    _current(store, p, task)
    row = dict(result, source="pyscf", plan_id=PLAN, run_id=rid, recorded_at=timestamp())
    with store.transaction(p) as bundle:
        bundle.collect(
            f"results/{rid}/output",
            "result",
            lambda out: _write(out, _result_files(row, data, files)),
            run_id=rid,
        )
        p["results"].append(row)
        workflow.event(p, "pyscf", **_event(row))
        verify_project(store, p, bundle)
    return error is None


def register(app, route, store, jobs, previews):
    def handle(pid, q):
        if isinstance(q, Run):
            return jobs.submit(pid, q, previews=previews)
        if isinstance(q, Cancel):
            return jobs.cancel_neutral(pid, q)
        scope = (PLAN, pid)
        if isinstance(q, Discard):
            previews.discard(q.preview_id, scope=scope)
            return {"discarded": True}
        with jobs.writing(pid) as p:
            view, engine = _proposal(store, p, q)
            ticket = previews.issue((PLAN, engine), p, view, scope=scope)
            return {**ticket, "expires_in": previews.TTL}

    def endpoint(model):
        async def action(pid: str, request: Request):
            q = lithium.cp_request(await request.body(), model)
            return await run_in_threadpool(handle, pid, q)

        return action

    for path, model in zip(ROUTES, ACTIONS.values(), strict=True):
        app.post(route + path)(endpoint(model))
