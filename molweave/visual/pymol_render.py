"""Opt-in PyMOL rendering from verified numeric geometry and controlled PySCF grids."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageColor, ImageDraw

from .canvas import INK, MUTED, TEAL, font
from .cube import _read
from .formats import NUMBERS, atom, check_cell, xyz_text
from .geometry import coordinates, measure_geometry
from .output import Output
from .prepare import prepare_structure, system_id
from .views import COLORS, PALETTE, _cameras, _rotation, cell_edges, describe

# CODATA 2022, bohr radius in Å.
BOHR = 0.529177210544
HOMO_BLUE = "#216CCC"
HOMO_ORANGE = "#DF6421"
DENSITY = "#239E94"
REASONS = {
    "import": "隔离解释器不能加载 PyMOL，请检查开源版及其依赖",
    "configure": "渲染设置不可用，请检查 PyMOL 版本",
    "model": "结构载入或原子数核对失败",
    "structure": "结构光线追踪失败",
    "map": "网格坐标、数值核对或等值面生成失败",
    "orbital": "HOMO 光线追踪失败",
    "density": "电子密度光线追踪失败",
}


def _rgb(hexcode):
    return [v / 255 for v in ImageColor.getrgb(hexcode)]


def _regular(path):
    if (
        not isinstance(path, Path)
        or not path.is_absolute()
        or ".." in path.parts
        or str(path).startswith(("//", "\\\\"))
    ):
        return False
    for p in (path, *path.parents):
        if (
            sys.platform == "darwin"
            and p in (Path("/var"), Path("/tmp"))
            and p.resolve() == Path("/private") / p.name
        ):
            continue
        if p.is_symlink() or (p.exists() and getattr(p.lstat(), "st_file_attributes", 0) & 0x400):
            return False
    return path.is_file() and path.stat().st_nlink == 1


def _geometry(s):
    """Recreate an inert structure, never handing user text or identifiers to the worker."""
    if (
        not isinstance(s, dict)
        or not isinstance(s.get("atoms"), list)
        or not 1 <= len(s["atoms"]) <= 20000
    ):
        raise ValueError("PyMOL 需要有效的单帧输入结构。")
    sid = system_id(s.get("id"))
    atoms = []
    for a in s["atoms"]:
        if (
            not isinstance(a, dict)
            or not isinstance(a.get("element"), str)
            or a["element"] not in NUMBERS
            or any(type(a.get(k)) not in (int, float) or not abs(a[k]) <= 1e5 for k in "xyz")
        ):
            raise ValueError("PyMOL 输入原子或坐标无效。")
        atoms.append(atom(a["element"], [a[k] for k in "xyz"]))
    raw = {"atoms": atoms}
    if s.get("cell"):
        raw.update(cell=check_cell(s["cell"]), pbc=s.get("pbc", [True] * 3))
    elif s.get("periodic"):
        raise ValueError("周期结构缺少晶胞，无法渲染。")
    checked = prepare_structure(
        {
            "id": sid,
            "format": "xyz",
            "text": xyz_text(raw),
            "charge": s.get("charge"),
            "multiplicity": s.get("multiplicity"),
        }
    )
    # Keep validated topology, including explicit instead of proximity-based connections.
    edges = s.get("bonds", checked["bonds"])
    if not isinstance(edges, list) or len(edges) > len(atoms) * 12:
        raise ValueError("PyMOL 连接数异常。")
    unique = set()
    for edge in edges:
        if (
            not isinstance(edge, list)
            or len(edge) != 3
            or any(type(i) is not int or not 1 <= i <= len(atoms) for i in edge[:2])
            or edge[0] == edge[1]
        ):
            raise ValueError("PyMOL 连接序号无效。")
        unique.add(tuple(sorted(edge[:2])))
    checked["bonds"] = [[i, j, 1.0] for i, j in sorted(unique)]
    return checked


def _get_grid(path, kind, s):
    sid = s["id"]
    suffix = "homo" if kind == "orbital" else "density"
    if (
        not _regular(path)
        or path.name != f"{sid}-pyscf-{suffix}.cube"
        or not 0 < path.stat().st_size <= 4 * 1024**2
    ):
        raise ValueError("只接受本次成功计算的同体系 PySCF 原始网格文件。")
    if s.get("cell") or len(s["atoms"]) > 24 or (kind == "orbital" and s.get("multiplicity") != 1):
        raise ValueError("输入几何或自旋不符合本机 PySCF 网格条件。")
    try:
        with path.open("rb") as fp:
            raw = fp.read(4 * 1024**2 + 1)
        if len(raw) > 4 * 1024**2:
            raise ValueError("网格超过本机预览上限。")
        text = raw.decode("ascii")
    except (UnicodeDecodeError, OSError) as exc:
        raise ValueError("无法读取受控 PySCF 网格。") from exc
    head = text.split("\n", 7 + len(s["atoms"]))
    if (
        len(head) < 7 + len(s["atoms"])
        or not head[1].startswith("PySCF Version:")
        or not head[0].lower().startswith("orbital" if kind == "orbital" else "electron density")
    ):
        raise ValueError("PySCF 网格来源或物理量标记不匹配。")
    origin, step, values = _read(text)
    if values.shape != (49, 49, 49) or int(head[2].split()[0]) != len(s["atoms"]):
        raise ValueError("PySCF 预览网格尺寸或原子数不匹配。")
    for a, row in zip(s["atoms"], head[6:]):
        tokens = row.split()
        if int(tokens[0]) != NUMBERS[a["element"]] or any(
            abs(float(v) * BOHR - a[k]) > 2e-5 for v, k in zip(tokens[2:], "xyz")
        ):
            raise ValueError("PySCF 网格的元素、原子顺序或坐标与输入不匹配。")
    coords = np.array(coordinates(s)) / BOHR
    if not np.allclose(origin, coords.min(axis=0) - 3, atol=1e-5, rtol=0) or not np.allclose(
        np.array(origin) + 48 * np.array(step), coords.max(axis=0) + 3, atol=5e-5, rtol=0
    ):
        raise ValueError("PySCF 预览网格边距或原点不匹配。")
    return np.array(origin) * BOHR, np.array(step) * BOHR, values, hashlib.sha256(raw).hexdigest()


def _field(kind, path, s, work):
    origin, step, values, digest = _get_grid(path, kind, s)
    lo, hi = float(values.min()), float(values.max())
    orbital = kind == "orbital"
    if (not orbital and lo < 0) or max(abs(lo), abs(hi)) <= 0:
        raise ValueError("PySCF 标量场为空或密度含负值。")
    boundary = max(float(abs(np.take(values, [0, -1], axis=j)).max()) for j in range(3))
    threshold = 0.04 if orbital else 0.004
    if max(abs(lo), abs(hi)) <= threshold:
        threshold = max(abs(lo), abs(hi)) * 0.5
    levels = [v for v in (threshold, -threshold) if lo < v < hi]
    if not levels:
        raise ValueError("PySCF 网格没有穿过所选等值面，无法渲染。")
    info = {
        "origin": origin.tolist(),
        "step": step.tolist(),
        "levels": levels,
        "positive": _rgb(HOMO_BLUE if orbital else DENSITY),
        "negative": _rgb(HOMO_ORANGE),
        "minimum": lo,
        "maximum": hi,
        "edge_abs_max": boundary,
        "sha256": digest,
    }
    index = np.unravel_index(np.abs(values).argmax(), values.shape)
    peak = origin + np.asarray(index) * step
    distances = np.linalg.norm(np.asarray(coordinates(s)) - peak, axis=1)
    nearest = int(distances.argmin())
    info["abs_peak"] = {
        "xyz": peak.tolist(),
        "value": float(values[index]),
        "nearest_atom": s["atoms"][nearest]["element"] + str(nearest + 1),
        "distance": float(distances[nearest]),
    }
    np.save(work / (kind + ".npy"), values, allow_pickle=False)
    return info, values


def _build_job(s, fields, work):
    xyz = np.array(coordinates(s))
    elements = [a["element"] for a in s["atoms"]]
    palette = {
        e: _rgb(COLORS.get(e, PALETTE[i % len(PALETTE)])) for i, e in enumerate(sorted(set(elements)))
    }
    cams = [cam.tolist() for cam in _cameras(xyz, s.get("cell"))]
    cell = [[a.tolist(), b.tolist()] for a, b, _ in cell_edges(s)]
    buffer = 0.55
    if cell:
        buffer += float(np.linalg.norm(np.array(cell) - xyz.mean(axis=0), axis=2).max())
    job = {
        "atoms": list(zip(elements, xyz.tolist())),
        "edges": [[i, j] for i, j, _ in s["bonds"]],
        "cell": cell,
        "palette": palette,
        "fields": {},
        "views": {"structure": cams[:1] if len(xyz) == 1 and not cell else cams},
        "buffers": {"structure": buffer},
    }
    for kind, path in fields.items():
        info, values = _field(kind, path, s, work)
        job["fields"][kind] = info
        job["buffers"][kind] = 2.1
        if kind == "orbital" and len(info["levels"]) == 2:
            # Both phase lobes should be visible in projection.
            peak_delta = (
                np.array(np.unravel_index(values.argmax(), values.shape))
                - np.array(np.unravel_index(values.argmin(), values.shape))
            ) * info["step"]
            unit = peak_delta / np.linalg.norm(peak_delta)
            basis = np.asarray(cams[0])
            choices = [
                _rotation(x, y, 0) @ basis
                for x in (15, 45, 70, -20, -55, -85)
                for y in (0, 22, -27, 55)
            ]

            def score(cam, unit=unit):
                return (
                    1
                    - abs(unit @ cam[2])
                    + 0.35 * float(np.ptp(xyz @ cam[0])) / max(1, np.linalg.norm(np.ptp(xyz, axis=0)))
                )

            first = max(choices, key=score)
            second = max((c for c in choices if abs(c[2] @ first[2]) < 0.67), key=score)
            job["views"][kind] = [first.tolist(), second.tolist()]
        else:
            job["views"][kind] = cams
    (work / "job.json").write_text(json.dumps(job, allow_nan=False), encoding="ascii")
    return job


def _execute(exe, work, timeout):
    env = {
        k: os.environ[k]
        for k in ("SystemRoot", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE")
        if k in os.environ
    }
    env.update(
        {
            k: str(work)
            for k in (
                "HOME",
                "USERPROFILE",
                "TMPDIR",
                "TEMP",
                "TMP",
                "XDG_CACHE_HOME",
                "XDG_CONFIG_HOME",
                "APPDATA",
                "LOCALAPPDATA",
            )
        }
    )
    env.update(
        {
            "OMP_NUM_THREADS": "2",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "PATH": os.pathsep.join([str(exe.parent), os.defpath]),
        }
    )
    worker = Path(__file__).with_name("_pymol_worker.py").absolute()
    try:
        child = subprocess.Popen(
            [str(exe), "-I", "-B", str(worker)],
            cwd=work,
            env=env,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as exc:
        raise RuntimeError("PyMOL 隔离解释器启动失败，请检查本机配置。") from exc
    try:
        code = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            child.kill()
        else:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("PyMOL 已超时，未能确认进程退出。") from exc
        raise RuntimeError(f"PyMOL 光线追踪超过 {timeout} 秒，已停止。") from None
    path = work / "state.json"
    if not _regular(path) or path.stat().st_size > 2048:
        raise RuntimeError(f"PyMOL 未返回渲染状态，退出码 {code}，请检查解释器和依赖。")
    try:
        state = json.loads(path.read_text(encoding="ascii"))
        if not isinstance(state, dict) or not isinstance(state.get("stage"), str):
            raise ValueError  # noqa: TRY004 - invalid worker status
    except (ValueError, OSError) as exc:
        raise RuntimeError("PyMOL 渲染状态文件异常。") from exc
    if code or state["stage"] != "done":
        reason = REASONS.get(state["stage"], "未确认输出完整性")
        raise RuntimeError(f"PyMOL {reason}（退出码 {code}）。")
    version = state.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,36}", version):
        raise RuntimeError("无法确认 PyMOL 版本。")
    return version


def _ray_image(path):
    """Decode an actual, uncropped worker frame before adding provenance labels."""
    if not _regular(path) or path.stat().st_size > 24 * 1024**2:
        raise RuntimeError("PyMOL 渲染文件缺失或体积异常。")
    try:
        with Image.open(path, formats=["PNG"]) as source:
            if source.size != (2400, 1800):
                raise RuntimeError("PyMOL 输出图像尺寸与预设不符。")
            rgb = source.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise RuntimeError("PyMOL 输出 PNG 无法解码。") from exc
    bounds = ImageChops.difference(rgb, Image.new("RGB", rgb.size, "white")).getbbox()
    if not bounds:
        raise RuntimeError("PyMOL 输出为空白图像。")
    if not min(bounds[0], bounds[1], rgb.width - bounds[2], rgb.height - bounds[3]) > 0:
        raise RuntimeError("PyMOL 视野不足，结构投影被裁切，未采用。")
    return rgb.crop(bounds)


def _plate(path, kind, i, s, job, initial):
    obj = _ray_image(path)
    factor = min(1810 / obj.width, 1040 / obj.height)
    obj = obj.resize((round(obj.width * factor), round(obj.height * factor)), Image.Resampling.LANCZOS)
    plate = Image.new("RGB", (2100, 1440), "white")
    plate.paste(obj, ((2100 - obj.width) // 2, (1440 - obj.height) // 2))
    draw = ImageDraw.Draw(plate)
    line = "#D7E1E6"
    for y in (128, 1312):
        draw.line((65, y, 2035, y), line, width=3)
    title = {"structure": "Input geometry", "orbital": "HOMO amplitude", "density": "Electron density"}[
        kind
    ]
    if initial and kind == "structure":
        title = "SMILES initial guess"
    draw.text((65, 66), title, fill=INK, font=font(52), anchor="lm")
    draw.text(
        (2035, 66),
        f"{s['id'].upper()}   /   PyMOL    /    VIEW {'AB'[i]}",
        fill=TEAL,
        font=font(37),
        anchor="rm",
    )
    x = 80
    if kind == "structure":
        palette = job["palette"]
        items = [
            (name, tuple(round(a * 255) for a in color)) for name, color in list(palette.items())[:9]
        ]
        suffix = f"{len(s['atoms'])} atoms" if len(s["atoms"]) > 1 else "1 atom"
        if len(palette) > 9:
            suffix += f"   /   +{len(palette) - 9} elements"
    else:
        suffix = "PySCF   /   49 x 49 x 49"
        unit = "bohr^(-3/2)" if kind == "orbital" else "e bohr^-3"
        items = [
            (f"{v:+.4g} {unit}", HOMO_BLUE if v > 0 else HOMO_ORANGE)
            for v in job["fields"][kind]["levels"]
        ]
        if kind == "density":
            items = [(label, DENSITY) for label, _ in items]
    for text, color in items:
        draw.ellipse((x - 15, 1360, x + 15, 1390), fill=color)
        draw.text((x + 40, 1375), text, fill=INK, font=font(37), anchor="lm")
        x += 115 + draw.textlength(text, font=font(37))
    draw.text((2035, 1375), suffix, fill=MUTED, font=font(36), anchor="rm")
    data = io.BytesIO()
    plate.save(data, format="PNG", dpi=(300, 300))
    return data.getvalue()


def _notes(kind, job, geometry):
    info = job["fields"][kind]
    orbital = kind == "orbital"
    unit = "bohr^(-3/2)" if orbital else "e/bohr³"
    levels = "、".join(f"{v:+.4g}" for v in info["levels"])
    title = "HOMO 振幅等值面" if orbital else "总电子密度等值面"
    edge = info["edge_abs_max"]
    legend = (
        "蓝色为正相位，橙色为负相位，整体相位任意，符号不表示电荷正负。"
        if orbital
        else "青色表示总电子密度，不能据此单独判定电荷转移。"
    )
    if orbital and len(info["levels"]) == 1:
        legend += "网格仅跨越一个符号的阈值，仅绘制该等值面。"
    caption = f"PySCF 固定几何，{geometry}。等值 {levels} {unit}。" + legend
    analysis = (
        f"49³ 预览网格范围 [{info['minimum']:.6g}, {info['maximum']:.6g}] {unit}，"
        f"边界采样的最大绝对值为 {edge:.6g} {unit}。"
    )
    peak = info["abs_peak"]
    point = ", ".join(f"{v:.3f}" for v in peak["xyz"])
    analysis += f"绝对值最大样点之一为 ({point}) Å，最近原子 {peak['nearest_atom']}，相距 {peak['distance']:.3f} Å。"
    if edge >= abs(info["levels"][0]):
        warning = "有边界样点达到或超过等值阈值，表面可能被截断。需要扩大计算网格后复核。"
    else:
        warning = "边界采样未达到等值阈值，仍需检验网格间距和范围的影响。"
    return title, caption, analysis + warning + "仅供形状判读，不用于精确积分。"


def _executable(executable, timeout):
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("PyMOL 渲染时限为 1 到 600 秒。")
    exe = Path(executable or "")
    if (
        not exe.is_absolute()
        or ".." in exe.parts
        or str(exe).startswith(("//", "\\\\"))
        or (os.name == "nt" and exe.suffix.lower() != ".exe")
        or not exe.is_file()
        or not os.access(exe, os.X_OK)
    ):
        raise RuntimeError("未配置有效的本地 MOLWEAVE_PYMOL_PYTHON 绝对路径。")
    return exe


def run_pymol(
    structure: dict,
    out_dir: Path,
    *,
    executable: Path,
    timeout: int = 120,
    fields: dict[str, Path] | None = None,
) -> dict:
    """Caller verifies per-run consent, file hashes and project/run provenance."""
    exe = _executable(executable, timeout)
    if fields is None:
        fields = {}
    if not isinstance(fields, dict) or not fields.keys() <= {"orbital", "density"}:
        raise ValueError("仅可传入本机 PySCF 的 density / orbital 受控网格。")
    if (
        any(not isinstance(p, Path) for p in fields.values())
        or len({p.parent for p in fields.values()}) > 1
    ):
        raise ValueError("同一体系的场须来自同一轮计算输出目录。")
    s = _geometry(structure)
    sid = s["id"]
    out = Output(out_dir)
    initial = structure.get("format") == "smiles"
    geometry = "SMILES 初猜几何" if initial else "项目输入几何"
    measurement = describe(s, measure_geometry(s))
    with tempfile.TemporaryDirectory(dir=out.folder) as temp:
        work = Path(temp).absolute()
        job = _build_job(s, fields, work)
        version = _execute(exe, work, timeout)
        for kind, cameras in job["views"].items():
            if kind == "structure":
                title = "结构"
                caption = f"{geometry}，未采用计算后坐标。球径示意，连线不表示实测键级。"
                analysis = measurement
            else:
                title, caption, analysis = _notes(kind, job, geometry)
                meta = job["fields"][kind]
                if meta["edge_abs_max"] >= abs(meta["levels"][0]):
                    out.warnings.append(f"{sid} {title}可能被网格边界截断，详见图注。")
            for i, cam in enumerate(cameras):
                data = _plate(work / f"{kind}-{i}.png", kind, i, s, job, initial)
                filename = f"{sid}-pymol-{kind}-{'ab'[i]}.png"
                label = f"{sid} · PyMOL {title} {'AB'[i]}"
                out.add(sid, filename, label, data)
                out.figures.append(
                    {
                        "system_id": sid,
                        "path": filename,
                        "title": label,
                        "caption": f"PyMOL {version} 光线追踪。" + caption,
                        "analysis": analysis,
                        "rotation": cam,
                        "geometry_source": "input",
                    }
                )
        record = {
            "renderer": "PyMOL",
            "version": version,
            "source": "input",
            "views": job["views"],
            "fields": job["fields"],
            "length_unit": "angstrom",
            "density_unit": "e/bohr^3",
            "orbital_unit": "bohr^(-3/2)",
            "grid_shape": [49] * 3 if fields else None,
        }
        out.add(
            sid,
            sid + "-pymol.json",
            "PyMOL 视角和网格核对记录",
            json.dumps(record, allow_nan=False, indent=2),
        )
    return out.result()
