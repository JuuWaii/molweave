"""Small, paged navigation hints. No energies, coordinates or paths leave the index."""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime

from . import frequencies, project_indexes, xtb_thermo
from .compute import _harmonic
from .storage import ID, Conflict, Missing
from .visual.prepare import _formula

PAGE = 30
MAX_PROJECTS = 2048
MAX_RECORDS = 8192
MAX_BYTES = 256 * 1024**2
LIMIT = "本机项目或记录较多。请在单独的本机副本中只保留所需项目，再重新打开。"
_BAD = (
    LookupError,
    ValueError,
    TypeError,
    AttributeError,
    RecursionError,
    OverflowError,
    OSError,
    Missing,
    Conflict,
)


def _formula_for(p):
    (structure,) = p["structures"]
    atoms = structure["atoms"]
    if not 2 <= len(atoms) <= 32 or any(a["element"] not in _harmonic.MASS for a in atoms):
        raise ValueError
    return _formula([a["element"] for a in atoms])


def _reason(row, formula, current, charge):
    if row["status"] != "success" or row["electronic_converged"] is not True:
        return "频率未成功，请检查原任务。"
    if formula != current:
        return "元素组成不同。"
    if row["charge"] != charge or row["multiplicity"] != 1:
        return "电荷或多重度不同。"
    if row["negative_count"]:
        return "含虚频，请先在原记录核对。"
    if row["low_count"] or row["uncertain_count"]:
        return "低频或步长待复核，请先核对两档波数。"
    return ""


def _candidate(p, row, formula, current, charge):
    if (
        not re.fullmatch("[0-9a-f]{12}", row["run_id"])
        or not re.fullmatch("[0-9a-f]{64}", row["geometry_sha256"])
        or type(row["atom_count"]) is not int
        or row["atom_count"] != len(p["structures"][0]["atoms"])
        or type(row["multiplicity"]) is not int
        or type(row["charge"]) is not int
        or type(row["linear"]) is not bool
        or row["plan_id"] != p["selected_plan_id"]
        or not isinstance(p["name"], str)
        or not 0 < len(p["name"]) <= 256
        or len(p["name"].encode("utf-16-le")) > 512
    ):
        raise ValueError
    return {
        "project_id": p["id"],
        "name": p["name"],
        "plan_id": p["selected_plan_id"],
        "updated_at": xtb_thermo.checked_time(p["updated_at"]),
        "recorded_at": xtb_thermo.checked_time(row["recorded_at"]),
        "formula": formula,
        "reason": _reason(row, formula, current, charge),
        **{
            k: row[k]
            for k in ("run_id", "atom_count", "charge", "multiplicity", "linear", "geometry_sha256")
        },
    }


def page(store, a, query, row):
    """Enumerate manifest summaries on demand, in a stable order even on ties."""
    current = _formula_for(a)
    keyword = query.keyword.strip().casefold()
    items = []
    count = skipped = records = size = 0
    for directory in store.root.iterdir():
        if not ID.fullmatch(directory.name):
            continue
        count += 1
        if count > MAX_PROJECTS:
            raise Conflict(LIMIT)
        try:
            raw = project_indexes.read_index(store, directory.name, project_indexes.MAX_PROJECT)
        except _BAD:
            skipped += 1
            continue
        size += len(raw)
        if size > MAX_BYTES:
            raise Conflict(LIMIT)
        try:
            p = json.loads(raw)
            if p["id"] != directory.name or not isinstance(p["results"], list):
                raise ValueError
            if p.get("selected_plan_id") not in ("xtb-gfn2", "rdkit-conformers"):
                continue
            relevant = [
                r
                for r in p["results"]
                if r.get("engine") == frequencies.ENGINE and r.get("source_precision") == "tight"
            ]
            if not relevant:
                continue
            formula = _formula_for(p)
            runs = Counter(r.get("run_id") for r in p["results"])
        except _BAD:
            skipped += 1
            continue
        records += len(relevant)
        if records > MAX_RECORDS:
            raise Conflict(LIMIT)
        for r in relevant:
            if runs[r.get("run_id")] != 1:
                skipped += 1
                continue
            if r.get("run_id") == query.run_id and p["id"] == a["id"]:
                continue
            try:
                item = _candidate(p, r, formula, current, row["charge"])
                if item["run_id"] == query.run_id:
                    item["reason"] = "频率运行号与 A 相同，请检查是否为同一记录的副本。"
            except _BAD:
                skipped += 1
                continue
            if not keyword or any(
                keyword in item[k].casefold()
                for k in ("name", "formula", "run_id", "project_id", "geometry_sha256")
            ):
                items.append(item)
    items.sort(
        key=lambda r: (datetime.fromisoformat(r["recorded_at"]), r["project_id"], r["run_id"]),
        reverse=True,
    )
    return {
        "formula": current,
        "total": len(items),
        "offset": query.offset,
        "limit": PAGE,
        "items": items[query.offset : query.offset + PAGE],
        "skipped": skipped,
    }
