"""Rebuild the same four single-point inputs at preview, execution and offline replay."""

from __future__ import annotations

import json
import math
import re
from hashlib import sha256

from . import _process

POINTS = {"a": (500, 60), "b": (650, 60), "c": (500, 80), "d": (650, 80)}
EDGES = (("a", "b"), ("c", "d"), ("a", "c"), ("b", "d"))


def _original(project, plan):
    import numpy as np

    from molweave.chemistry.periodic import cp2k_text, mesh
    from molweave.chemistry.writers import selected

    if (
        plan.get("id") not in ("cp2k-pbe", "cp2k-pbe-d3")
        or plan.get("ready") is not True
        or plan.get("system_ids") != ["s1"]
        or len(project["systems"]) != 1
        or len(project["structures"]) != 1
    ):
        raise ValueError("网格实验仅支持就绪的单晶胞 CP2K PBE 或 PBE-D3 方案。")
    source, structure = project["systems"][0], project["structures"][0]
    if (
        source.get("format") not in ("poscar", "cif")
        or source.get("role", "primary") not in ("primary", "bulk")
        or structure.get("id") != "s1"
        or structure.get("periodic") is not True
        or structure.get("pbc") != [True, True, True]
        or source.get("fragments")
        or not 1 <= len(structure["atoms"]) <= 32
    ):
        raise ValueError("网格实验需要一个包含 1–32 个原子的三维体相晶胞。")
    # Same eligibility check and renderer as write_periodic_inputs, without the
    # filesystem round trip. External replay must never write an uploaded deck.
    context, canonical = selected(project, plan, "cp2k")
    if canonical.get("surface_study"):
        raise ValueError("板层吸附方案不能用于三维体相晶胞的采样实验。")
    if [s["id"] for s in context.systems] != ["s1"]:
        raise ValueError("周期输入与选定体系不对应。")
    raw = cp2k_text(context.systems[0], canonical["id"] == "cp2k-pbe-d3").encode("ascii")
    cell = structure["cell"]
    # Use the same scalar triple product as the preview. A determinant via
    # log/exp can spuriously push a 10 Å cube above the inclusive upper limit.
    volume = float(np.dot(cell[0], np.cross(cell[1], cell[2])))
    if not 0 < volume <= 1000 or math.prod(mesh(cell)) > 512:
        raise ValueError("网格实验的晶胞体积上限为 1000 Å³，初始 k 网格最多 512 点。")
    if not re.fullmatch(rb"[a-zA-Z0-9_+. &\n\t-]+", raw) or raw.count(b"RUN_TYPE ENERGY_FORCE") != 1:
        raise ValueError("需使用规范 CP2K ENERGY_FORCE 输入。")
    return raw


def grid_inputs(project: dict, plan: dict) -> dict[str, bytes]:
    """No engine or user-provided path. Only PROJECT and both MGRID lines can differ."""
    try:
        original = _original(project, plan)
        name = b"  PROJECT mw_s1_" + (b"d3" if plan["id"] == "cp2k-pbe-d3" else b"pbe")
        baseline = b"    &MGRID\n      CUTOFF 500\n      REL_CUTOFF 60\n    &END MGRID\n"
        if original.count(name + b"\n") != 1 or original.count(baseline) != 1:
            raise ValueError("CP2K 基准网格模板不匹配，请核对版本。")
        decks = {}
        for label, (cut, rel) in POINTS.items():
            block = f"    &MGRID\n      CUTOFF {cut}\n      REL_CUTOFF {rel}\n    &END MGRID\n"
            decks[label] = original.replace(name + b"\n", name + b"_" + label.encode() + b"\n").replace(
                baseline, block.encode()
            )
        return decks
    except (AttributeError, TypeError, KeyError, IndexError, OverflowError, OSError) as exc:
        raise ValueError("无法重建所选周期方案的四份规范输入。") from exc


def data_names(d3):
    return ("BASIS_MOLOPT", "GTH_POTENTIALS", *(("dftd3.dat",) if d3 else ()))


def fingerprint_of(hashes):
    return sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _digest(path, limit):
    try:
        target = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise RuntimeError("无法核对 CP2K 程序或数据文件。") from exc
    if not _process._local(target) or not target.is_file() or not 0 < target.stat().st_size <= limit:
        raise RuntimeError("CP2K 程序或数据文件为空、过大或不在本机。")
    digest = sha256()
    with target.open("rb") as f:
        remaining = limit
        while block := f.read(1024 * 1024):
            remaining -= len(block)
            if remaining < 0:
                raise RuntimeError("CP2K 文件超过核对上限。")
            digest.update(block)
    return digest.hexdigest()


def installation(d3):
    if type(d3) is not bool:
        raise ValueError("请明确 PBE-D3 选择。")
    exe, data = _process.configuration(d3=d3)
    if data is None:
        raise RuntimeError("网格实验需显式设置 MOLWEAVE_CP2K_DATA，以核对基组、赝势及色散数据。")
    hashes = {"executable": _digest(exe, 1024**3)}
    for name in data_names(d3):
        hashes[name] = _digest(data / name, 64 * 1024**2)
    return exe, data, hashes


def grid_capability(*, d3: bool) -> dict:
    """Inspect only files selected by administrator settings. Never start a program."""
    try:
        _, _, hashes = installation(d3)
    except RuntimeError as exc:
        return {"available": False, "detail": str(exc), "fingerprint": ""}
    except OSError:
        return {"available": False, "detail": "无法读取本机 CP2K 程序或数据。", "fingerprint": ""}
    return {
        "available": True,
        "detail": "已核对程序与数据文件，未启动 CP2K。本次需单独确认四点计算。",
        "fingerprint": fingerprint_of(hashes),
    }
