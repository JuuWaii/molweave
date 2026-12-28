"""A fixed-geometry series. Only the ordered ALPB interaction varies after the gas point."""

import json
import time

from . import _alpb, _alpb_worker, _run, _xtb

SECONDS = 600
ENGINE = "xtb-media"
MAX_OUTPUT = 1024**2
SOLVENTS = _alpb_worker.SOLVENTS


def inputs(gas, solvents, run_id, binding):
    """Start from the reconstituted, byte-checked gas input of the selected ALPB plan."""
    _alpb_worker.validate(gas)
    if gas["task"] != _alpb.ENGINE or gas["medium"] != "gas":
        raise ValueError
    common = dict(
        gas,
        task=ENGINE,
        solvents=solvents,
        run_id=run_id,
        source_binding=binding,
        point_count=1 + len(solvents),
    )
    del common["pair_solvent"]
    jobs = {}
    for i, code in enumerate(("gas", *solvents), 1):
        job = dict(common, position=i)
        if i > 1:
            job.update(medium="alpb", solvent=code, convention="gsolv")
        _alpb_worker.validate(job)
        jobs[code] = _run._json(job)
    return jobs


def verified(payload, log, data):
    """Validate original bytes, including effective model, SCC table and ordered raw arrays."""
    job = json.loads(payload)
    _alpb_worker.validate(job)
    if job["task"] != ENGINE or payload != _run._json(job):
        raise ValueError
    record = _alpb._success(job, payload, log, data)
    _xtb.check_scc(log.splitlines()[3:-2], [], record["scf_steps"], record["energy_eh"])
    return record


def calculate(exe, payload, deadline, cancelled):
    """Return only checked stdout and raw JSON or a fixed, non-sensitive diagnostic code."""
    if cancelled():
        return "cancelled", {}
    if time.monotonic() >= deadline:
        return "timeout", {}
    try:
        log, _, data, failure = _alpb._execute(exe, payload, deadline, cancelled=cancelled)
        if cancelled():
            return "cancelled", {}
        if time.monotonic() > deadline or "超时" in failure or "时限" in failure:
            return "timeout", {}
        if failure:
            for marker, code in (
                ("未收敛", "convergence"),
                ("版本", "version"),
                ("无法加载", "version"),
                ("无法启用", "model"),
            ):
                if marker in failure:
                    return code, {}
            return "runtime", {}
        record = verified(payload, log, data)
        return "success", {"versions": record["versions"], "output.log": log, "done.json": data}
    except _alpb._INVALID:
        return "invalid", {}
    except (RuntimeError, OSError):
        return "runtime", {}
