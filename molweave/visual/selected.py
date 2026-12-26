"""Render exactly one service-verified representative or relaxed endpoint, without fields."""

from __future__ import annotations

import csv
import io
import itertools
import math
import re
import tempfile
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo

from . import pymol_render, vmd
from .canvas import HEIGHT, INK, MUTED, WIDTH, Canvas, R
from .geometry import coordinates, measure_geometry
from .prepare import prepare_structure
from .views import _cameras, _draw, describe

_KEYS = frozenset(
    [
        "source",
        "source_run_id",
        "plan_id",
        "system_id",
        "recorded_at",
        "rank",
        "representative_count",
        "rdkit_id",
        "precision",
        "step",
        "method",
        "basis",
        "atom_count",
        "charge",
        "multiplicity",
        "energy",
        "energy_unit",
        "relative_kcal_mol",
        "max_force_eh_bohr",
        "xyz_sha256",
        "partial",
        "label",
    ]
)
_LIMITS = {"standard": (96, 120, 5e-4), "tight": (32, 240, 1e-5)}
_PARTIAL = "该轮筛查仅部分成功。图中仅为已通过校验的代表构象，其余候选不一定收敛。"
_LINKS = "原子按 XYZ 行序从 1 编号。连线按三维距离与共价半径推测，不能确定成键或键级。"


def _require(ok):
    if not ok:
        raise ValueError("计算构型的来源、坐标或数值与所选记录不符，请重新核对该次运行。")


def _integer(x, low, high):
    return type(x) is int and low <= x <= high


def _finite(x):
    return type(x) in (int, float) and -1e12 < x < 1e12 and math.isfinite(x)


def _structure(xyz, g):
    # The host replays the underlying record. Independently check the frame boundary,
    # its original title, its digest and the applicable settings before any renderer.
    _require(
        type(g) is dict
        and g.keys() == _KEYS
        and g["system_id"] == "s1"
        and isinstance(g["source_run_id"], str)
        and re.fullmatch("[0-9a-f]{12}", g["source_run_id"])
        and isinstance(g["recorded_at"], str)
        and re.fullmatch(r"[0-9T:.+Z-]{16,40}", g["recorded_at"])
        and isinstance(g["label"], str)
        and 1 <= len(g["label"]) <= 128
        and type(g["partial"]) is bool
        and _integer(g["multiplicity"], 1, 1)
        and _integer(g["charge"], -6, 6)
        and _integer(g["atom_count"], 2, 96)
        and _finite(g["energy"])
        and type(xyz) is str
        and len(xyz) <= 20000
        and xyz.isascii()
        and sha256(xyz.encode()).hexdigest() == g["xyz_sha256"]
    )
    try:
        datetime.fromisoformat(g["recorded_at"])
    except ValueError:
        raise ValueError("来源运行的时间戳无效。") from None
    n = g["atom_count"]
    if g["source"] == "rdkit":
        delta = g["relative_kcal_mol"]
        _require(
            g["plan_id"] == "rdkit-conformers"
            and g["method"] == "ETKDGv3 + MMFF94s"
            and g["basis"] == "分子力场，无轨道基组"
            and g["energy_unit"] == "kcal/mol"
            and g["charge"] == 0
            and _integer(g["representative_count"], 1, 24)
            and _integer(g["rank"], 1, g["representative_count"])
            and _integer(g["rdkit_id"], 0, 23)
            and _finite(delta)
            and delta >= 0
            and (g["rank"] != 1 or delta == 0)
            and all(g[k] is None for k in ("precision", "step", "max_force_eh_bohr"))
        )
        title = f"Representative {g['rank']} MMFF94s relative {delta:.8f} kcal/mol"
    else:
        _require(g["source"] == "xtb-relax" and g["precision"] in ("standard", "tight"))
        atoms, steps, threshold = _LIMITS[g["precision"]]
        force = g["max_force_eh_bohr"]
        _require(
            g["plan_id"] in ("xtb-gfn2", "rdkit-conformers")
            and not g["partial"]
            and g["method"] == "GFN2-xTB"
            and g["basis"] == "内置参数化原子轨道"
            and g["energy_unit"] == "Eh"
            and n <= atoms
            and _integer(g["step"], 0, steps)
            and _finite(force)
            and 0 <= force <= threshold
            and all(
                g[k] is None for k in ("rank", "rdkit_id", "representative_count", "relative_kcal_mol")
            )
        )
        title = f"MolWeave GFN2-xTB Angstrom charge={g['charge']} multiplicity=1"
    _require("\r" not in xyz.replace("\r\n", "\n"))
    lines = xyz.splitlines()
    _require(len(lines) == n + 2 and lines[:2] == [str(n), title])
    s = prepare_structure(
        {
            "id": "s1",
            "format": "xyz",
            "text": xyz,
            "charge": g["charge"],
            "multiplicity": g["multiplicity"],
        }
    )
    _require(len(s["atoms"]) == n and not s["cell"] and not any(s["pbc"]))
    for line, a in zip(lines[2:], s["atoms"], strict=True):
        _require(
            line.split()[0] == a["element"] and re.fullmatch(r"[A-Z][a-z]?[ \t][Ee0-9. +\t-]+", line)
        )
    return s


def _backbone(s, xyz):
    """First nondegenerate four-site path of heavy neighbours. No bond-order claims."""
    graph = {i: [] for i, a in enumerate(s["atoms"], 1) if a["element"] != "H"}
    for j, k, _ in s["bonds"]:
        if j in graph and k in graph:
            graph[j].append(k)
            graph[k].append(j)
    for j in sorted(graph):
        for k in graph[j]:
            if k <= j:
                continue
            axis = xyz[k - 1] - xyz[j - 1]
            axis /= np.linalg.norm(axis)
            for i in graph[j]:
                if i == k:
                    continue
                u = np.cross(axis, xyz[i - 1] - xyz[j - 1])
                if np.linalg.norm(u) < 1e-7:
                    continue
                for l in graph[k]:
                    if l in (i, j):
                        continue
                    v = np.cross(axis, xyz[l - 1] - xyz[k - 1])
                    if np.linalg.norm(v) > 1e-7:
                        angle = math.degrees(math.atan2(axis @ np.cross(u, v), u @ v))
                        return i, j, k, l, angle
    return None


def _measure(s, points):
    m = measure_geometry(s)
    # These jobs have at most 96 sites. Include all distances even in an unbound cluster.
    if len(points) > 80:
        m["distances"] = [
            [i + 1, j + 1, math.dist(points[i], points[j])]
            for i, j in itertools.combinations(range(len(points)), 2)
        ]
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(("measurement", "i", "j", "k", "l", "value", "unit"))
    for i, j, d in m["distances"]:
        writer.writerow(("distance", i, j, "", "", d, "angstrom"))
    for i, j, k, a in m["angles"]:
        writer.writerow(("angle", i, j, k, "", a, "degree"))
    for d, h, a, _, _, theta in m["hbond_candidates"]:
        writer.writerow(("candidate_DHA", d, h, a, "", theta, "degree"))

    def names(*indices):
        return "-".join(s["atoms"][i - 1]["element"] + str(i) for i in indices)

    description = describe(s, m)
    torsion = _backbone(s, points)
    if torsion:
        i, j, k, l, phi = torsion
        path = names(i, j, k, l)
        separation = math.dist(points[i - 1], points[l - 1])
        writer.writerow(("dihedral", i, j, k, l, phi, "degree"))
        description = (
            f"按图中编号，{path} 的三维二面角为 {phi:+.2f}°，"
            f"两端 {names(i, l)} 相距 {separation:.4f} Å。" + description
        )
        feature = ("DIHEDRAL   /   " + path, f"{phi:+.2f}°")
    elif m["angles"]:
        i, j, k, a = m["angles"][0]
        feature = ("ANGLE   /   " + names(i, j, k), f"{a:.2f}°")
    else:
        i, j, d = min(m["distances"], key=lambda row: row[2])
        feature = ("DISTANCE   /   " + names(i, j), f"{d:.4f} Å")
    return m, buf.getvalue().encode(), description, feature


def _source(g):
    if g["source"] == "rdkit":
        label = f"RDKit 代表构象 #{g['rank']}"
        heading = f"RDKit   /   MMFF94s   /   #{g['rank']} of {g['representative_count']}"
        delta = g["relative_kcal_mol"]
        metric = ("RELATIVE MMFF94s ENERGY", f"{delta:.4f} kcal/mol")
        origin = (
            f"{label}（共 {g['representative_count']} 个代表，RDKit ID {g['rdkit_id']}），"
            f"ETKDGv3 采样，MMFF94s 势能 {g['energy']:.6f} kcal/mol，"
            f"以同轮最低代表为零，相对势能 {delta:.6f} kcal/mol。"
        )
        limit = "有限采样的局部构象，不能据此认定全局最低、自由能、平衡布居或实验结构。"
    else:
        level = "精细" if g["precision"] == "tight" else "标准"
        label = f"GFN2-xTB {level}松弛末帧 · 第 {g['step']} 步"
        heading = f"GFN2-xTB   /   {g['precision'].capitalize()}   /   Step {g['step']}"
        metric = ("GFN2-xTB TOTAL ENERGY", f"{g['energy']:.10g} Eh")
        limit_force = _LIMITS[g["precision"]][2]
        origin = (
            f"{label}，气相总能 {g['energy']:.10f} Eh，最大原子力 "
            f"{g['max_force_eh_bohr']:.6g} Eh/bohr（阈值 {limit_force:g} Eh/bohr）。"
        )
        limit = "局部松弛达到力阈值，不能仅凭此确认极小值、全局最低、自由能或实验结构。"
    if g["partial"]:
        limit = _PARTIAL + limit
        heading += "   /   PARTIAL"
    origin += (
        f"来源运行 {g['source_run_id']}，{g['atom_count']} 个原子，"
        f"总电荷 {g['charge']}，自旋多重度 {g['multiplicity']}。"
    )
    return label, heading, metric, origin, limit


def _annotated(canvas, g, feature, metric, title, analysis):
    """Keep the source, method and one 3D measurement visible outside the project ZIP."""
    image = Image.new("RGB", (WIDTH * R, (HEIGHT + 92) * R), INK)
    image.paste(canvas.image)
    canvas.image, canvas.draw = image, ImageDraw.Draw(image)
    for x, (heading, value) in zip(
        (34, 380, 712), (feature, metric, ("SOURCE RUN", g["source_run_id"]))
    ):
        canvas.text(x, HEIGHT + 27, heading, 14, "#91DBD3")
        canvas.text(x, HEIGHT + 60, value, 23, "#FFFFFF")
    canvas.png_info = PngInfo()
    for key, text in (("Title", title), ("Description", analysis), ("XYZ SHA256", g["xyz_sha256"])):
        canvas.png_info.add_itxt(key, text)
    return canvas.png()


def _external(s, xyz, script, folder, renderer, executable, timeout):
    """Only numeric geometry enters PyMOL. The two renderers never inspect other runs."""
    if renderer == "pymol":
        exe = pymol_render._executable(executable, timeout)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            work = Path(tmp).absolute()
            job = pymol_render._build_job(s, {}, work)
            version = pymol_render._execute(exe, work, timeout)
            for i, cam in enumerate(job["views"]["structure"]):
                image = pymol_render._ray_image(work / f"structure-{i}.png")
                yield (
                    f"pymol-{'ab'[i]}.png",
                    f"PyMOL {version}   /   {'AB'[i]}",
                    image,
                    cam,
                    job["palette"],
                )
    elif renderer == "vmd":
        exe = vmd._executable(executable, timeout)
        image = vmd._ray_image(exe, folder, timeout, script, "geometry.xyz", xyz)
        yield "vmd.png", "VMD   /   TachyonInternal", image, None, None


def _external_canvas(s, image, engine, heading, palette):
    canvas = Canvas()
    canvas.header(engine, heading)
    image.thumbnail((874 * R, 390 * R), Image.Resampling.LANCZOS)
    canvas.image.paste(image, ((WIDTH * R - image.width) // 2, 280 * R - image.height // 2))
    # VMD's element palette belongs to the installed renderer. Never infer it.
    if palette and len(palette) <= 7:
        for i, (symbol, color) in enumerate(palette.items()):
            x = 42 + i * 60
            rgb = "#" + "".join(f"{round(255 * c):02x}" for c in color)
            canvas.dot(x, 526, 7, rgb)
            canvas.text(x + 14, 526, symbol, 16)
    elif len(s["formula"]) < 22:
        canvas.text(34, 526, s["formula"], 16)
    canvas.text(
        926,
        526,
        f"{len(s['atoms'])} atoms    /    Measurements from XYZ    /    Not to scale",
        16,
        MUTED,
        "end",
    )
    return canvas


def render_geometry(
    xyz: str,
    out_dir: Path,
    *,
    geometry: dict,
    renderer: str = "local",
    executable: Path | None = None,
    timeout: int = 120,
) -> dict:
    """The service replays the source and authorizes this one choice before calling."""
    if renderer not in ("local", "pymol", "vmd") or not _integer(timeout, 1, 120):
        raise ValueError("请选择内置、PyMOL 或 VMD 出图，时限为 1 至 120 秒。")
    if renderer != "local" and not isinstance(executable, Path):
        raise RuntimeError("未配置所选的本地渲染器，请另行选择内置出图。")
    folder = Path(out_dir)
    if folder.is_symlink() or not folder.is_dir() or any(folder.iterdir()):
        raise ValueError("请为本次构型选择独立空目录，不覆盖已有记录。")
    g = geometry
    s = _structure(xyz, g)
    data = xyz.encode("utf-8")
    points = np.array(coordinates(s))
    measure, table, observation, feature = _measure(s, points)
    label, heading, metric, origin, limit = _source(g)
    script = f"# {heading}    /    Run {g['source_run_id']}\n" + vmd._script(s, data)
    analysis = origin + observation + limit
    warnings = [limit, _LINKS, *measure["warnings"]]
    outputs = {
        "geometry.xyz": ("所选构型 · 原精度 XYZ", data),
        "view.tcl": ("VMD 视图 · 与 geometry.xyz 放在同一目录", script.encode("ascii")),
        "measurements.csv": ("三维测量 · 原子序号从 1 开始", table),
    }
    figures = []

    def record(name, tag, canvas, detail, rotation):
        title = label + " · " + tag
        caption = origin + detail + _LINKS
        outputs[name] = (title, _annotated(canvas, g, feature, metric, title, analysis))
        figure = {
            "path": name,
            "system_id": "s1",
            "title": title,
            "caption": caption,
            "analysis": analysis,
        }
        if rotation is not None:
            figure["rotation"] = rotation
        figures.append(figure)

    for name, engine, image, rotation, palette in _external(
        s, data, script, folder, renderer, executable, timeout
    ):
        plate = _external_canvas(s, image, engine, heading, palette)
        record(
            name, engine, plate, "外部渲染的球径与视角仅供示意，请按三维坐标和测量表读数。", rotation
        )
    for i, cam in enumerate(_cameras(points, None)):
        plate, indexed = _draw(s, measure, points, cam, i, heading)
        note = "正交投影，球径示意，标尺只适用于投影平面。"
        if not indexed:
            note += "未全标序号，请查阅 XYZ。"
        record(f"geometry-{'ab'[i]}.png", f"内置视图 {'AB'[i]}", plate, note, cam.tolist())

    # Do not publish local pictures as a substitute after a failed external job.
    if any(folder.iterdir()):
        raise ValueError("输出目录已变化，请重新选择独立空目录。")
    files = []
    for name, (description, payload) in outputs.items():
        with (folder / name).open("xb") as file:
            file.write(payload)
        files.append(
            {"path": name, "label": description, "kind": name.split(".")[-1], "system_id": "s1"}
        )
    return {"files": files, "figures": figures, "warnings": warnings, "analysis": analysis}
