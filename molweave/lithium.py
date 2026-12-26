"""Separate whole-cluster and fragment RKS jobs for gas-phase Li–O models. Rebuild the input before execution and on replay."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256

from . import chemistry, compute
from .chemistry import li_cp
from .models import LithiumCPRun
from .storage import Conflict, Forbidden, Missing, encode, safe_path, uid

PLAN = "li-pbe0-svp"
CP = li_cp.PLAN
PLANS = {PLAN, CP}
JOB = "s1-pyscf-job.json"
INVALID = "单锂含氧簇的坐标、电子态、任务或原始结果与记录不符，无法确认本次计算。"
CP_ROUTES = ("/pyscf/li-cp/preview", "/pyscf/li-cp/run")
BAD_REQUEST = "请只提交本方案的预览或确认信息，明确核对分片和本次计算，不要附加参数或凭据。"
TIMEOUT = 300
_METADATA = ("source", "run_id", "plan_id", "recorded_at")


@dataclass(frozen=True)
class Single:
    plan: dict
    view: dict


def cp_request(raw, model):
    """Reject ambiguous JSON before interpreting either authorization flag."""

    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError(BAD_REQUEST)
        return data

    try:
        return model.model_validate(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError(BAD_REQUEST) from exc


def _input(p, plan):
    if plan["id"] == CP:
        return compute.li_cp_input(p, plan)
    return compute.li_pbe0_input(p, plan)


def write_input(p, plan, out):
    (out / JOB).write_bytes(_input(p, plan))
    item = {"path": JOB, "kind": "json", "system_id": "s1", "label": "PySCF · 单锂簇固定几何输入"}
    if plan["id"] == CP:
        item["label"] = "PySCF · Li⁺ 与中性配体反平衡计算输入"
    return {"files": [item]}


def _require(ok):
    if not ok:
        raise Conflict(INVALID)


def _same(left, right):
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def _sha(data):
    return sha256(data).hexdigest()


def _inputs(store, p):
    def read(path, scope):
        (item,) = [f for f in p["files"] if f["path"] == path]
        _require(item["scope"] == scope and item["system_id"] == "s1" and not item.get("run_id"))
        return store.file(p, item).read_bytes()

    target = p["selected_plan_id"]
    _require(target in PLANS)
    (plan,) = [q for q in p["plans"] if q["id"] == target]
    expected = chemistry.li_cp_plan if target == CP else chemistry.li_pbe0_plan
    _require(_same(plan, expected(p)))
    (system,) = p["systems"]
    (st,) = p["structures"]
    original = read("structures/s1/s1-original.xyz", "structure")
    xyz = read("structures/s1/s1.xyz", "structure")
    _require(system["text"] == st["original"] == original.decode() and st["xyz"] == xyz.decode())
    job = _input(p, plan)
    _require(job == read(f"inputs/{target}/{JOB}", "plan"))
    settings = json.loads(job)
    electrons = sum({"Li": 3, "H": 1, "C": 6, "O": 8}[a["element"]] for a in st["atoms"]) - 1
    extra = {}
    if target == CP:
        _require(_same(settings["cp_fragments"], plan["cp_fragments"]))
        extra = {"cp_fragments": plan["cp_fragments"], "scf_count": 5}
    return Single(
        plan,
        {
            "plan_id": target,
            **extra,
            "project_id": p["id"],
            "system_id": "s1",
            "name": system["name"],
            "source_sha256": _sha(original),
            "geometry_sha256": _sha(xyz),
            "input_sha256": _sha(job),
            "xyz": original.decode(),
            "atom_count": len(st["atoms"]),
            "electrons": electrons,
            **{
                k: settings[k]
                for k in (
                    "charge",
                    "multiplicity",
                    "method",
                    "basis",
                    "reference",
                    "medium",
                    "grid_level",
                    "conv_tol",
                    "max_cycle",
                    "threads",
                    "density_fitting",
                )
            },
            "timeout": li_cp.TIMEOUT if target == CP else TIMEOUT,
            "warnings": plan["warnings"],
        },
    )


def verify_project(store, p):
    """Verification is offline, including when the executable has since been removed."""
    rows = p["results"]
    target = p["selected_plan_id"]
    if target not in PLANS:
        _require(not any(r.get("plan_id") in PLANS for r in rows))
        return
    try:
        single = _inputs(store, p)
        events = p["events"]
        start = max(i for i, e in enumerate(events) if e["action"] == "select")
        _require(events[start]["plan_id"] == target)
        runs = [e for e in events[start:] if e["action"] == "pyscf"]
        ids = {row["run_id"] for row in rows}
        _require(len(ids) == len(rows) == len(runs))
        _require(
            ids
            == {
                f["run_id"]
                for f in p["files"]
                if f["path"].endswith("/snapshot.json") and f["scope"] == "result"
            }
        )
        for row, event in zip(rows, runs, strict=True):
            _require(
                event["plan_id"] == target and row["plan_id"] == target and row["source"] == "pyscf"
            )
            _require(event["run_id"] == row["run_id"] and event["statuses"] == [row["status"]])
            _require(event["input_sha256"] == single.view["input_sha256"])
            _require(event["recorded_at"] == row["recorded_at"])
            if target == CP:
                _require(_same(event["confirmed_fragments"], single.view["cp_fragments"]))
                _require(("difference_sha256" in event) == (row["status"] == "success"))
            result = {k: v for k, v in row.items() if k not in _METADATA}
            _check(store, p, single, row["run_id"], result)
        return single
    except (KeyError, TypeError, ValueError, IndexError, Missing, OSError, OverflowError) as exc:
        raise Conflict(INVALID) from exc


def prepare(store, p, request, *, expected=PLAN):
    if p["selected_plan_id"] != expected or request.plan_id != expected:
        if expected == CP:
            raise Conflict("请先选择 Li⁺ 与含氧配体的固定几何相互作用能方案")
        raise Conflict("请先选择单锂含氧簇的 PBE0/def2-SVP 气相单点方案")
    single = verify_project(store, p)
    if expected == CP:
        from . import difference

        difference.verify(store, p)
    available = compute.capabilities()["pyscf"]["available"]
    return Single(single.plan, dict(single.view, ready=available))


def authorize(store, p, request, previews):
    if not request.consent:
        raise Forbidden("请先核对单锂簇的几何、电子态与 CPU 预算，再单独授权本次计算")
    cp = isinstance(request, LithiumCPRun)
    if cp and not request.confirm_fragments:
        raise Forbidden("请先明确确认 Li⁺ 与其余中性配体的分片、电荷与单重态。")
    expected = CP if cp else PLAN
    single = prepare(store, p, request, expected=expected)
    previews.consume(expected, p, single.view, request.preview_id)
    if not single.view["ready"]:
        raise Conflict("请先配置本机 PySCF 环境，再重新预览")
    return single


def _snapshot(single, rid):
    data = {k: v for k, v in single.view.items() if k != "ready"}
    if single.plan["id"] == CP:
        data["confirmed_fragments"] = True
    return encode(data | {"run_id": rid})


def _check(store, p, single, rid, result, bundle=None):
    _require(re.fullmatch("[a-f0-9]{12}", rid))
    prefix = f"results/{rid}/output/"
    files = [f for f in p["files"] if f["path"].startswith(prefix)]
    items = {f["path"][len(prefix) :]: f for f in files}
    _require(len(files) == len(items))

    def read(name):
        f = items[name]
        _require(f["scope"] == "result" and f["run_id"] == rid and f["system_id"] == "s1")
        if bundle is not None:
            return safe_path(bundle.root, f["path"]).read_bytes()
        return store.file(p, f).read_bytes()

    _require(_snapshot(single, rid) == read("snapshot.json"))
    job = read(JOB)
    log = read("s1-pyscf.out") if "s1-pyscf.out" in items else b""
    _require(_sha(job) == single.view["input_sha256"] == result["input_sha256"])
    _require(_sha(log) == result["output_sha256"])
    # The adapter writes the same ordered record as the project, plus a final LF.
    _require(read("s1-pyscf-result.json") == encode(result) + b"\n")
    _require(result["engine"] == "pyscf" and result["system_id"] == "s1")
    _require(result["method"] == "PBE0" and result["basis"] == "def2-SVP")
    cp = single.plan["id"] == CP
    if cp:
        _require(job == _input(p, single.plan))
    if cp and result["status"] == "success":
        _require(_same(result["cp_fragments"], single.view["cp_fragments"]))
        _require(result["density_difference"]["fragment_count"] == 2)
        steps = result["steps"]
        _require(len(steps) == 5 and all(x["converged"] is True for x in steps))
        a, b = single.view["cp_fragments"]
        for step, state in zip(steps, (single.view, a, a, b, b), strict=True):
            for key in ("charge", "multiplicity", "electrons"):
                _require(_same(step[key], state[key]))
        _require(_sha(read("s1-pyscf-difference.cube")) == result["density_difference"]["cube_sha256"])
        _require(
            _sha(read("s1-pyscf-difference.json")) == result["density_difference"]["evidence_sha256"]
        )
    elif result["status"] == "success":
        raw = read("s1-pyscf-raw.json")
        actual = compute.verify_li_pbe0(p, single.plan, job=job, raw=raw, log=log)
        _require(_same(result, actual))
        for field in (
            "geometry_sha256",
            "source_sha256",
            "atom_count",
            "charge",
            "multiplicity",
            "grid_level",
            "threads",
            "conv_tol",
            "max_cycle",
        ):
            _require(_same(result[field], single.view[field]))
        _require(result["steps"][0]["electrons"] == single.view["electrons"])
    else:
        _require(result["status"] == "failed" and not result["values"] and "energy_eh" not in result)
        _require(not result.get("cube_fields") and not result.get("steps"))
        if cp:
            _require(
                not {
                    "density_difference",
                    "interaction_kj_mol",
                    "interaction_cp_kj_mol",
                    "bsse_kj_mol",
                }.intersection(result)
            )
            _require("s1-pyscf-difference.json" not in items)
    cubes = result.get("cube_fields", {})
    names = {f"s1-pyscf-{k}.cube" for k in cubes}
    if cp and result["status"] == "success":
        names.add("s1-pyscf-difference.cube")
    _require({n for n in items if n.endswith(".cube")} == names)
    for field, info in cubes.items():
        name = f"s1-pyscf-{field}.cube"
        _require(items[name]["kind"] == "cube")
        _require(items[name]["quantity"] == {"density": "density", "homo": "orbital"}[field])
        # CP binds both 49³ preview digests in the difference evidence, which
        # the full-field verifier also checks on ingestion and replay.
        _require(_sha(read(name)) == (items[name]["sha256"] if cp else info["sha256"]))


def run(store, p, single):
    from . import workflow
    from .models import PlanChoice

    current = store.load(p["id"])
    target = single.plan["id"]
    if (
        not _same(current, p)
        or prepare(store, current, PlanChoice(plan_id=target), expected=target) != single
    ):
        raise Conflict("排队期间项目或运行条件发生变化，请重新预览")
    rid = uid()[:12]

    def execute(out):
        data = compute.run_calculation(
            p, single.plan, out, engine="pyscf", inputs=[], timeout=single.view["timeout"]
        )
        (out / "snapshot.json").write_bytes(_snapshot(single, rid))
        data["files"].append(
            {
                "path": "snapshot.json",
                "system_id": "s1",
                "kind": "json",
                "label": "反平衡计算 · 坐标、分片与预算"
                if target == CP
                else "本次气相单点 · 坐标、电子态和预算",
            }
        )
        return data

    with store.transaction(p) as bundle:
        data = bundle.collect(f"results/{rid}/output", "result", execute, run_id=rid)
        (result,) = data["results"]
        _check(store, p, single, rid, result, bundle)
        workflow.local_grids(p, bundle, rid, [result])
        workflow.record_results(p, single.plan, bundle, [result], rid, "pyscf")
        p["events"][-1].update(input_sha256=result["input_sha256"], recorded_at=result["recorded_at"])
        if target == CP:
            from . import difference

            p["events"][-1]["confirmed_fragments"] = single.view["cp_fragments"]
            difference.save(store, p, bundle, rid)
    return result["status"] == "success"
