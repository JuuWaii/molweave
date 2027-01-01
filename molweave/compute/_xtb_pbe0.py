"""Two bounded, independent gas-phase RKS single points on verified frequency centres."""

from __future__ import annotations

import time
from decimal import Decimal, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _conformer, _process, _rrho_pair, _run
from . import _conformer_worker as worker

BASIS = ("def2-SVP", "def2-TZVP")
REASONS = {
    "success": "两点已保存。重核两份原件后可查看差值。",
    "cancelled": "已取消，未采纳数值。",
    "timeout": "超过单点时限。可改用较小基组并重新预览。",
    "engine": "请核对独立 Python、PySCF 2.15.0 和运行环境。",
    "scf": "SCF 未收敛，不能报告能差。请核实结构与闭壳层假设。",
    "invalid": "输入、求解设置、收敛轨迹或双份记录无法核对，未采纳数值。",
}
FIELDS = (
    ("xtb_eh", "GFN2-xTB 模型"),
    ("pbe0_eh", "PBE0 单点"),
    ("xtb", "GFN2-xTB 模型"),
    ("pbe0", "PBE0 单点"),
    ("shift", "能量差的改变（PBE0 − xTB）"),
    ("zpe", "xTB 零点能校正"),
    ("pbe0_zpe", "PBE0 + xTB 零点能校正"),
    ("g", "xTB 吉布斯能校正"),
    ("pbe0_g", "PBE0 + xTB 吉布斯能校正"),
)


def inputs(pair, basis, batch_id, pair_sha256):
    if not pair["ready"]:
        raise _rrho_pair.Incompatible("两侧都必须通过原质量双步长频率和气相热化学核查。")
    jobs = []
    for label in ("A", "B"):
        view = pair[label.lower()]
        src = view["source"]
        if src["charge"] != 0 or src["multiplicity"] != 1 or src["medium"] != "gas":
            raise _rrho_pair.Incompatible(f"{label} · 单点复核目前只支持气相中性闭壳层单重态。")
        atoms = [[atom["element"], atom["xyz_angstrom"]] for atom in view["atoms"]]
        identity = {
            "batch_id": batch_id,
            "pair_sha256": pair_sha256,
            "side": label,
            "source_run_id": src["run_id"],
            "source_sha256": src["source_sha256"],
            "geometry_sha256": src["geometry_sha256"],
        }
        try:
            jobs.append(worker.pair_job(atoms, basis, identity))
        except ValueError:
            raise _rrho_pair.Incompatible(
                f"{label} · 请检查末态距离（至少 0.5 Å）。仅限 2–12 个 H/C/N/O/F 原子、"
                "最多 60 个电子和 240 个球基函数。超出基组预算可试 def2-SVP。"
            ) from None
    return jobs


def execute(data, exe, cancelled):
    """Run only one fixed, regenerated request, using the existing isolated RKS runner."""
    payload = worker.encode(data)
    worker.validate_pair(payload)
    return execute_point(
        "pyscf-xtb-pbe0", payload, exe, cancelled, time.monotonic() + data["max_seconds"]
    )


def execute_point(engine, payload, exe, cancelled, deadline):
    """A fresh private directory per verified RKS request. No user filenames."""
    worker.require(engine in ("pyscf-xtb-pbe0", "pyscf-path-pbe0"))
    with TemporaryDirectory(prefix="mw-xtb-pbe0-") as temp:
        work = Path(temp)
        job = work / "job.json"
        job.write_bytes(payload)
        log, _, failure = _process.execute(engine, exe, work, deadline, cancelled=cancelled)
        if cancelled():
            return "cancelled", {}
        if time.monotonic() >= deadline or "超时" in failure:
            return "timeout", {}
        if failure:
            return ("scf" if "SCF 未收敛" in failure else "engine"), {}
        if job.is_symlink() or job.stat().st_size != len(payload) or job.read_bytes() != payload:
            return "invalid", {}
        return "success", {"result.json": _run._worker_output(work), "output.log": log}


def read_point(data, files):
    raw = worker.encode(data)
    worker.validate_pair(raw)
    record = _conformer.verify_transcript(raw, files)
    worker.require(record["grid_points"] <= 10_000_000)
    return {
        **{
            k: record[k]
            for k in (
                "side",
                "energy_eh",
                "cycles",
                "grid_points",
                "converged",
                "trace_ds",
                "versions",
                "input_sha256",
                "scf_history_eh",
                "scf_log_sha256",
            )
        },
        "output_sha256": worker.digest(files["output.log"]),
        "result_sha256": worker.digest(files["result.json"]),
    }


def verify(jobs, evidence):
    """Check both ordered jobs and the matching SCF transcripts."""
    points = []
    for data in jobs:
        prefix = data["side"] + "-"
        worker.require(evidence[prefix + "job.json"] == worker.encode(data))
        points.append(
            read_point(data, {k: evidence[prefix + k] for k in ("result.json", "output.log")})
        )
    worker.require(points[0]["versions"] == points[1]["versions"])
    return points


def rows(pair, points):
    # Substitute electronic terms only. Do not subtract rounded totals or add ZPE twice.
    with localcontext() as ctx:
        ctx.prec = 48
        a, b = (Decimal(str(p["energy_eh"])) for p in points)
        columns = []
        for terms, eh in zip(
            _rrho_pair.terms_by_side(pair["a"], pair["b"]), (a, b, b - a), strict=True
        ):
            pbe0 = eh * _rrho_pair.KJ_PER_EH
            columns.append(
                {
                    "xtb_eh": terms["model_eh"],
                    "xtb": terms["model"],
                    "pbe0_eh": eh,
                    "pbe0": pbe0,
                    "shift": pbe0 - terms["model"],
                    "zpe": terms["zpe"],
                    "pbe0_zpe": pbe0 + terms["zpe"],
                    "g": terms["g"],
                    "pbe0_g": pbe0 + terms["g"],
                }
            )
        return [
            {
                "key": key,
                "label": label,
                "unit": "Eh" if key.endswith("_eh") else "kJ/mol",
                "a": None if key == "shift" else float(columns[0][key]),
                "b": None if key == "shift" else float(columns[1][key]),
                "delta": float(columns[2][key]),
            }
            for key, label in FIELDS
        ]
