"""Pair already authenticated, fixed Li/O cluster geometries. No storage or engine access."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from hashlib import sha256
from itertools import combinations

from ..visual.formats import xyz_text
from ._batch import BASIS, METHOD, frame_text
from ._comparison import CLOSE_KJ_MOL, _number
from ._trajectory import MAX_FRAMES

# Half of the last decimal place in an 8-place XYZ plus a small absolute parsing margin.
_COMPONENT_LIMIT = 5.01e-9
# Each end of a distance can move by at most sqrt(3) times the component bound.
_DISTANCE_LIMIT = 2 * math.sqrt(3) * _COMPONENT_LIMIT
_KJ_MOL_PER_EH = 2625.49964
_ID = ("project_id", "version", "run_id")
_STATE = ("charge", "multiplicity")
_FILES = ("input_sha256", "raw_sha256", "output_sha256")
_FRAME = ("source_index", "atoms", "energy_eh", *_FILES)
_XTB_FILES = ("frame_sha256", *_FILES)
_DFT_FILES = ("source_sha256", "geometry_sha256", *_FILES)
_HASHES = (*(f"xtb_{s}" for s in _XTB_FILES), *(f"pbe0_{s}" for s in _DFT_FILES))
_XTB_ORIGIN = (*_ID, "source_run_id", "tblite")
_ROW = (
    "source_index",
    "frame_index",
    "xtb_energy_eh",
    "pbe0_energy_eh",
    "max_delta_angstrom",
    *_ID,
    *_HASHES,
)
_RELATIVE = ("xtb_relative_kj_mol", "pbe0_relative_kj_mol")
_TOTALS = ("matched_count", "frame_count", "xtb_zero_source_index", "pbe0_zero_source_index")
_XTB = {
    "method": METHOD,
    "basis": BASIS,
    "medium": "gas",
    "electronic_temperature_k": 300,
    "accuracy": 0.1,
    "max_iter": 250,
}
_DFT = {
    "method": "PBE0",
    "basis": "def2-SVP",
    "reference": "RKS",
    "medium": "gas",
    "grid_level": 3,
    "conv_tol": 1e-10,
    "max_cycle": 80,
    "density_fitting": False,
    "threads": 1,
}


def _fields(obj, keys):
    if type(obj) is not dict or obj.keys() != set(keys):
        raise ValueError("对照记录字段缺失或包含未核准的内容，请重新复核原件。")


def _integer(value, maximum):
    return type(value) is int and 1 <= value <= maximum


def _hex(value, length):
    return type(value) is str and len(value) == length and re.fullmatch("[0-9a-f]+", value)


def _version(value):
    return type(value) is str and re.fullmatch(r"[0-9][0-9a-zA-Z.+_-]{0,31}", value)


def _identity(row):
    if not (_hex(row["project_id"], 32) and _hex(row["run_id"], 12) and _version(row["version"])):
        raise ValueError("项目编号、运行编号或项目版本无效。")


def _state(row):
    if not all(_integer(row[key], 1) for key in _STATE):
        raise ValueError("单锂含氧簇对照要求总电荷 +1、多重度 1。")


def _geometry(record, elements, *, xtb):
    """Check the original order and reproduce the hash of the appropriate XYZ convention."""
    atoms = record["atoms"]
    if (
        type(atoms) is not list
        or not 2 <= len(atoms) <= 24
        or any(
            type(a) is not list
            or len(a) != 2
            or type(a[0]) is not str
            or a[0] not in ("Li", "H", "C", "O")
            or type(a[1]) is not list
            or len(a[1]) != 3
            or any(type(v) not in (int, float) or not -1e5 < v < 1e5 for v in a[1])
            for a in atoms
        )
    ):
        raise ValueError("须提供 2–24 个 Li、H、C、O 原子的有序有限三维坐标（Å）。")
    symbols = [s for s, _ in atoms]
    if elements is not None and symbols != elements:
        raise ValueError("原子数、元素或原子顺序不一致，不能逐项核对坐标。")
    electrons = sum({"Li": 3, "H": 1, "C": 6, "O": 8}[s] for s in symbols) - 1
    if symbols.count("Li") != 1 or "O" not in symbols or not 2 <= electrons <= 80 or electrons % 2:
        raise ValueError("仅支持一个 Li、至少一个 O 和 2–80 个偶数电子的有限簇。")
    coords = [xyz for _, xyz in atoms]
    distances = [math.dist(a, b) for a, b in combinations(coords, 2)]
    if min(distances) < 0.5:
        raise ValueError("原子间距小于 0.50 Å，请核查单位和重合原子。")
    if xtb:
        text = frame_text(symbols, coords, 1)
        digest = record["frame_sha256"]
    else:
        text = xyz_text({"atoms": _sites(atoms)})
        digest = record["geometry_sha256"]
    if digest != sha256(text.encode()).hexdigest():
        raise ValueError("坐标与对应的几何摘要不一致，请重新复核原件。")
    return symbols, [v for xyz in coords for v in xyz], distances


def _sites(atoms):
    return [{"element": s, "x": x, "y": y, "z": z} for s, (x, y, z) in atoms]


def _delta(left, right):
    return max(abs(a - b) for a, b in zip(left, right, strict=True))


def _distinct(distances, current):
    # Use indexed distances solely to reject possible duplicates. A match always
    # requires a component-wise test on the original, untransformed coordinates.
    if any(_delta(previous, current) <= _DISTANCE_LIMIT for previous in distances):
        raise ValueError("存在重复或无法区分的构型，原子间距离相同的刚体移动不能算作独立构型。")
    distances.append(current)


def compare_li_frames(batch: dict, points: list[dict]) -> dict:
    """Pair authenticated trajectory frames with explicitly selected gas-phase Li/O RKS jobs."""
    from ..chemistry.lithium import _contacts

    _fields(batch, (*_ID, "source_run_id", *_STATE, "frames"))
    _state(batch)
    frames = batch["frames"]
    if type(frames) is not list or not 2 <= len(frames) <= 8:
        raise ValueError("须使用 2–8 帧完整成功的轨迹批次。")
    if type(points) is not list or not 2 <= len(points) <= len(frames):
        raise ValueError("请明确选择同批至少两个不同原帧的成功 PBE0 单点。")

    elements = None
    originals = {}
    distances = []
    for index, frame in enumerate(frames, 1):
        _fields(frame, (*_FRAME, "frame_index", "frame_sha256", "tblite"))
        source = frame["source_index"]
        if (
            not _integer(source, MAX_FRAMES)
            or source in originals
            or not _integer(frame["frame_index"], len(frames))
            or frame["frame_index"] != index
        ):
            raise ValueError("原始帧号必须唯一且在 1–2000 内，批内提交号须从 1 起连续。")
        if (
            not _number(frame["energy_eh"])
            or not _version(frame["tblite"])
            or frame["tblite"] != frames[0]["tblite"]
            or not all(_hex(frame[key], 64) for key in _XTB_FILES)
        ):
            raise ValueError("xTB 整批须具备有效能量、文件摘要和一致的 tblite 版本。")
        elements, xyz, pairs = _geometry(frame, elements, xtb=True)
        _distinct(distances, pairs)
        originals[source] = (frame, xyz)

    rows = []
    distances = []
    for point in points:
        _fields(point, (*_ID, *_STATE, *_FRAME, "source_sha256", "geometry_sha256", "pyscf"))
        _state(point)
        source = point["source_index"]
        if not _integer(source, MAX_FRAMES) or source not in originals:
            raise ValueError("请按本批实际包含的原始轨迹帧号选择，勿用批内提交号替代。")
        if not _version(point["pyscf"]) or point["pyscf"] != points[0]["pyscf"]:
            raise ValueError("所选 PBE0 记录需有一致的 PySCF 版本。")
        _, xyz, pairs = _geometry(point, elements, xtb=False)
        _distinct(distances, pairs)
        frame, expected = originals[source]
        matches = [s for s, (_, target) in originals.items() if _delta(xyz, target) <= _COMPONENT_LIMIT]
        if matches != [source]:
            raise ValueError(
                f"PBE0 坐标未唯一匹配原始帧 {source}，请核实所选原帧、原子顺序及是否经过松弛或对齐。"
            )
        _contacts(_sites(frame["atoms"]))
        _contacts(_sites(point["atoms"]))
        rows.append(
            {
                "source_index": source,
                "frame_index": frame["frame_index"],
                "xtb_energy_eh": frame["energy_eh"],
                "pbe0_energy_eh": point["energy_eh"],
                "max_delta_angstrom": _delta(xyz, expected),
                **{key: point[key] for key in _ID},
                **{f"xtb_{key}": frame[key] for key in _XTB_FILES},
                **{f"pbe0_{key}": point[key] for key in _DFT_FILES},
            }
        )
    origin = {key: batch[key] for key in (*_ID, "source_run_id")}
    origin["tblite"] = frames[0]["tblite"]
    return _report(
        origin,
        points[0]["pyscf"],
        len(elements),
        len(frames),
        sorted(rows, key=lambda r: r["frame_index"]),
    )


def _report(origin, pyscf, atom_count, frame_count, rows):
    """Recompute all derived fields from bounded scalar evidence, also at export."""
    _fields(origin, _XTB_ORIGIN)
    _identity(origin)
    if (
        not _hex(origin["source_run_id"], 12)
        or origin["source_run_id"] == origin["run_id"]
        or not _version(origin["tblite"])
        or not _version(pyscf)
        or not _integer(atom_count, 24)
        or atom_count < 2
        or not _integer(frame_count, 8)
        or not 2 <= len(rows) <= frame_count
    ):
        raise ValueError("批次来源、软件版本、原子数或选中帧数异常。")
    projects = {origin["project_id"]}
    runs = {origin["run_id"], origin["source_run_id"]}
    sources = set()
    previous = 0
    for row in rows:
        _fields(row, _ROW)
        _identity(row)
        if (
            row["project_id"] in projects
            or row["run_id"] in runs
            or not _integer(row["source_index"], MAX_FRAMES)
            or row["source_index"] in sources
            or not _integer(row["frame_index"], frame_count)
            or row["frame_index"] <= previous
        ):
            raise ValueError("请核对重复或错序的项目、运行、原始帧号与批内提交号。")
        if (
            not _number(row["xtb_energy_eh"])
            or not _number(row["pbe0_energy_eh"])
            or not _number(row["max_delta_angstrom"])
            or not 0 <= row["max_delta_angstrom"] <= _COMPONENT_LIMIT
            or not all(_hex(row[key], 64) for key in _HASHES)
        ):
            raise ValueError("所选单点总能、坐标偏差或文件摘要异常。")
        projects.add(row["project_id"])
        runs.add(row["run_id"])
        sources.add(row["source_index"])
        previous = row["frame_index"]

    warnings = [
        "只比较本次共同选中的固定几何。两种方法各自以选集中最低总能归零，不能跨方法相减总能。",
        "排序不能证明稳定性或方法准确性。未做热力学修正，不能据此推断结合自由能、布居或动力学。",
    ]
    if len(rows) < frame_count:
        warnings.append(
            f"仅覆盖批内 {len(rows)}/{frame_count} 帧，所选子集的能量零点可能与原批次不同。"
        )
    if any(row["max_delta_angstrom"] for row in rows):
        warnings.append(
            f"存在坐标尾数差异，已按原子顺序逐分量核对，绝对容差 {_COMPONENT_LIMIT:g} Å。"
            "请查阅每行的最大绝对偏差。"
        )

    result = {
        "frame_count": frame_count,
        "matched_count": len(rows),
        "atom_count": atom_count,
        "charge": 1,
        "multiplicity": 1,
        "geometry": "fixed",
        "coordinate_tolerance_angstrom": _COMPONENT_LIMIT,
        "kj_mol_per_eh": _KJ_MOL_PER_EH,
        "xtb": {**_XTB, **origin},
        "pbe0": {**_DFT, "pyscf": pyscf},
        "rows": [row.copy() for row in rows],
        "warnings": warnings,
    }
    for method, label in (("xtb", METHOD), ("pbe0", "PBE0/def2-SVP")):
        key = f"{method}_energy_eh"
        lowest = min(rows, key=lambda r: r[key])
        result[f"{method}_zero_source_index"] = lowest["source_index"]
        for row in result["rows"]:
            row[f"{method}_relative_kj_mol"] = (row[key] - lowest[key]) * _KJ_MOL_PER_EH
        closest = min(abs(a[key] - b[key]) for a, b in combinations(rows, 2)) * _KJ_MOL_PER_EH
        if closest <= CLOSE_KJ_MOL:
            warnings.append(
                f"{label} 最小帧间能差 {closest:.6g} kJ/mol，接近简并或并列。"
                "1 kJ/mol 仅作复核提示，不能作为方法误差界限。"
            )
    if not any(
        row["xtb_relative_kj_mol"] == row["pbe0_relative_kj_mol"] == 0 for row in result["rows"]
    ):
        warnings.append("两种方法在所选帧中的最低点不同，请复核几何与方法对排序的影响。")
    return result


def _csv(report):
    shared = {
        **{key: report[key] for key in _TOTALS},
        **{f"xtb_{key}": report["xtb"][key] for key in _XTB_ORIGIN},
        "pbe0_pyscf": report["pbe0"]["pyscf"],
        "kj_mol_per_eh": report["kj_mol_per_eh"],
        "coordinate_tolerance_angstrom": report["coordinate_tolerance_angstrom"],
    }
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    columns = (*_ROW[:4], *_RELATIVE, "max_delta_angstrom")
    writer.writerow([*columns, *shared, *(f"pbe0_{key}" for key in _ID), *_HASHES])
    for row in report["rows"]:
        writer.writerow(
            [*(row[k] for k in columns), *shared.values(), *(row[k] for k in (*_ID, *_HASHES))]
        )
    return buf.getvalue().encode()


def _readme(report):
    return (
        "\n".join(
            [
                "单锂含氧簇 · 同构型单点对照",
                f"本次覆盖 {report['matched_count']}/{report['frame_count']} 帧，共 {report['atom_count']} 个原子。气相，电荷 +1，单重态。",
                "按批内提交号 frame_index 排列。source_index 为原始轨迹帧号，两者均从 1 开始。",
                f"GFN2-xTB 零点为原始帧 {report['xtb_zero_source_index']}，RKS PBE0/def2-SVP 零点为原始帧 {report['pbe0_zero_source_index']}。",
                f"相对能（kJ/mol）=（该帧总能 − 本方法所选最低总能）× {_KJ_MOL_PER_EH}。总能单位为 Eh。并列时以先提交的帧标示零点。",
                f"按原始元素顺序逐分量核对，绝对容差 {_COMPONENT_LIMIT:g} Å，不平移、旋转或重排。max_delta_angstrom 为最大分量绝对差。",
                "comparison.csv 保存逐帧数值。建议将编号和摘要列按文本导入，以保留前导零及全部位数。",
                "comparison.json 另列设置及版本。每行的 project_id 和 run_id 指所选 PBE0 项目及运行。",
                "请用各自原项目中的输入、原始结果和输出文件核对对应 SHA-256。文件摘要只用于复核，不代替原件。",
                "",
                *report["warnings"],
            ]
        )
        + "\n"
    ).encode()


def li_comparison_files(comparison: dict) -> dict[str, bytes]:
    """Serialize the comparison only, excluding any project/UI fields or original bodies."""
    try:
        if type(comparison["rows"]) is not list or not 2 <= len(comparison["rows"]) <= 8:
            raise ValueError("对照表须含 2–8 个已核对的构型。")
        report = _report(
            {k: comparison["xtb"][k] for k in _XTB_ORIGIN},
            comparison["pbe0"]["pyscf"],
            comparison["atom_count"],
            comparison["frame_count"],
            [{k: row[k] for k in _ROW} for row in comparison["rows"]],
        )
        # JSON distinguishes true from 1 and forbids non-finite numbers. Never
        # include UI metadata or unverified user text in the outgoing files.
        saved = json.dumps(comparison, sort_keys=True, allow_nan=False)
    except (KeyError, TypeError, IndexError, RecursionError, ValueError) as exc:
        raise ValueError("对照数据不完整，请重新选择原件并预览。") from exc
    if json.dumps(report, sort_keys=True, allow_nan=False) != saved:
        raise ValueError("对照结果与复核字段不符，请重新预览。")
    return {
        "comparison.csv": _csv(report),
        "comparison.json": (
            json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        ).encode(),
        "README.txt": _readme(report),
    }
