"""Explicit VMD handoff. The application owns executable configuration and consent."""

from __future__ import annotations

import io
import math
import os
import signal
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .formats import NUMBERS, xyz_text
from .geometry import measure_geometry
from .output import Output
from .prepare import system_id
from .views import cell_edges, describe


def _point(p):
    if len(p) != 3 or not all(math.isfinite(v) and abs(v) <= 300000 for v in p):
        raise ValueError("VMD 坐标超出支持范围。")
    return "{" + " ".join(f"{float(v):.10g}" for v in p) + "}"


def view_script(s):
    return _script(s)


def _script(s, selected_xyz=None):
    sid = system_id(s["id"])
    n = len(s["atoms"])
    elements = [a["element"] for a in s["atoms"]]
    if not all(e in NUMBERS for e in elements):
        raise ValueError("VMD 输入包含非法元素。")
    neighbors = [[] for _ in range(n)]
    for i, j, _ in s["bonds"]:
        if not (type(i) is int and type(j) is int and 1 <= i <= n and 1 <= j <= n and i != j):
            raise ValueError("VMD 连接表序号错误。")
        neighbors[i - 1].append(str(j - 1))
        neighbors[j - 1].append(str(i - 1))
    adjacency = " ".join("{" + " ".join(items) + "}" for items in neighbors)
    commands = [
        "# Source this script alongside its XYZ file in a fresh VMD session.",
        "# VMD index is zero-based. MolWeave tables use index + 1.",
    ]
    if selected_xyz is None:
        commands.append(f"set xyz [file join [file dirname [info script]] {sid}.xyz]")
    else:
        # The paired download must not load a namesake XYZ of a different representative.
        # Binary comparison needs no VMD/Tcl extensions and preserves all coordinate digits.
        commands.extend(
            [
                "set xyz [file normalize [file join [file dirname [info script]] geometry.xyz]]",
                'if {![file isfile $xyz] || [file type $xyz] ne "file"} {error "Missing geometry.xyz"}',
                "set f [open $xyz rb]",
                f"binary scan [read $f {len(selected_xyz) + 1}] H* actual",
                "close $f",
                f'if {{$actual ne "{selected_xyz.hex()}"}} {{error "XYZ does not match the selected geometry"}}',
                "unset f actual",
            ]
        )
    commands.extend(
        [
            "set mw [mol new $xyz type xyz waitfor all autobonds off]",
            "set sel [atomselect $mw all]",
            f'if {{[$sel num] != {n}}} {{error "XYZ atom count mismatch"}}',
            "$sel set element {" + " ".join(elements) + "}",
            "$sel setbonds {" + adjacency + "}",
            "$sel delete",
            "mol modcolor 0 $mw Element",
            "mol modstyle 0 $mw CPK 0.28 0.12 24 18"
            if n <= 1500
            else "mol modstyle 0 $mw CPK 0.22 0.09 10 8",
            "color Display Background white",
            "display projection Orthographic",
            "display depthcue off",
            "axes location Off",
            "display resetview",
        ]
    )
    if s.get("cell"):
        commands.append("graphics $mw color gray")
        commands.extend(
            f"graphics $mw line {_point(a)} {_point(b)} width 2" for a, b, _ in cell_edges(s)
        )
        commands.extend(["rotate x by 22", "rotate y by -30", "scale by 0.65"])
    return "\n".join(commands) + "\n"


def _execute(exe, work, timeout):
    env = {
        k: os.environ[k]
        for k in ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "VMDDIR", "VMDPLUGINPATH")
        if k in os.environ
    }
    env.update({k: str(work) for k in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP")})
    env.update({"VMDFORCECPUCOUNT": "2", "VMDNOCUDA": "1", "OMP_NUM_THREADS": "2"})
    try:
        proc = subprocess.Popen(
            [
                str(exe),
                "-dispdev",
                "text",
                "-size",
                "2000",
                "1500",
                "-startup",
                "empty.tcl",
                "-e",
                "render.tcl",
            ],
            cwd=work,
            env=env,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
        )
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                proc.kill()
            else:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait(timeout=5)
            raise RuntimeError("VMD 渲染超时，已中止。可使用内建结构图。") from None
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("VMD 启动或停止失败，请检查本机程序配置。") from exc
    if code:
        raise RuntimeError("VMD 未正常退出。请核对本地许可、Tcl 和 TachyonInternal 支持。")


def _executable(executable, timeout):
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("VMD 时限为 1 至 600 秒。")
    exe = Path(executable or "")
    if (
        not exe.is_absolute()
        or ".." in exe.parts
        or str(exe).startswith(("//", "\\\\"))
        or (os.name == "nt" and exe.suffix.lower() != ".exe")
        or not exe.is_file()
        or not os.access(exe, os.X_OK)
    ):
        raise RuntimeError("未配置本地 VMD 可执行文件。可使用内建结构图和 VMD 脚本。")
    return exe


def _ray_image(exe, folder, timeout, view, name, xyz):
    script = (
        "if {[catch {\n"
        + view
        + "display update\nrender TachyonInternal frame.tga {}\n} reason]} { puts stderr $reason }\nquit\n"
    )
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        work = Path(temp).absolute()
        (work / "empty.tcl").touch()
        (work / "render.tcl").write_text(script, encoding="ascii")
        (work / name).write_bytes(xyz)
        _execute(exe, work, timeout)
        tga = work / "frame.tga"
        if (
            not tga.is_file()
            or tga.is_symlink()
            or tga.stat().st_nlink != 1
            or tga.stat().st_size > 48_000_000
        ):
            raise RuntimeError("VMD 未生成有效 TGA。请检查 TachyonInternal 渲染器。")
        try:
            with Image.open(tga, formats=["TGA"]) as image:
                if min(image.size) < 64 or image.width * image.height > 12_000_000:
                    raise RuntimeError("VMD 输出图像尺寸异常。")
                rgb = image.convert("RGB")
                if all(low == high for low, high in rgb.getextrema()):
                    raise RuntimeError("VMD 输出为空白图像。")
                return rgb
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise RuntimeError("无法解码 VMD 输出图像。") from exc


def run_vmd(structure, out_dir, *, executable, timeout=120):
    exe = _executable(executable, timeout)
    out = Output(out_dir)
    sid = system_id(structure["id"])
    rgb = _ray_image(
        exe,
        out.folder,
        timeout,
        view_script(structure),
        f"{sid}.xyz",
        xyz_text(structure).encode("ascii"),
    )
    data = io.BytesIO()
    rgb.save(data, format="PNG", dpi=(300, 300))
    path = sid + "-vmd.png"
    title = structure["name"] + " · VMD"
    out.add(sid, path, title, data.getvalue())
    out.figures.append(
        {
            "system_id": sid,
            "path": path,
            "title": title,
            "caption": "VMD / TachyonInternal 渲染项目输入几何或 SMILES 初猜，未使用计算后几何。量取请使用三维坐标。",
            "analysis": describe(structure, measure_geometry(structure)),
        }
    )
    return out.result()
