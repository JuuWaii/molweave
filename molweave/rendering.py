"""Provenance checks at the local visualization boundary."""

import os
import re
from pathlib import Path

from . import difference, lithium, visual
from .storage import Conflict, safe_path
from .visual.vmd import view_script

SETTINGS = {"vmd": "MOLWEAVE_VMD_EXE", "pymol": "MOLWEAVE_PYMOL_PYTHON"}
COMPARISON = "外部对照·非所选方案"


def executable(engine):
    value = os.environ.get(SETTINGS[engine], "")
    path = Path(value)
    if (
        value.startswith(("//", "\\\\"))
        or not path.is_absolute()
        or ".." in path.parts
        or os.name == "nt"
        and path.suffix.lower() != ".exe"
    ):
        return None
    if not hasattr(visual, "run_" + engine):
        return None
    # A Python in a venv may be a link. Do not resolve it out of the configured environment.
    return path if path.is_file() and os.access(path, os.X_OK) else None


def capabilities():
    vmd, pymol = executable("vmd"), executable("pymol")
    return {
        "vmd": {
            "available": bool(vmd),
            "detail": "已配置本机 VMD，将渲染输入几何。"
            if vmd
            else "可下载 VMD 脚本，或由本机管理员配置 MOLWEAVE_VMD_EXE。",
        },
        "pymol": {
            "available": bool(pymol),
            "detail": "将渲染输入几何和可用的本机 PySCF 网格。"
            if pymol
            else "可选。本机管理员可设置 MOLWEAVE_PYMOL_PYTHON。",
        },
    }


def grids(store, p, sid):
    """Never mix runs, accept an uploaded field or substitute an unrelated project's output."""
    run = next(
        (
            r
            for r in reversed(p["results"])
            if r["system_id"] == sid
            and r["source"] == "pyscf"
            and r["engine"] == "pyscf"
            and r["plan_id"] == p["selected_plan_id"]
            and r["status"] == "success"
        ),
        None,
    )
    if run is None:
        return {}, None
    lithium.verify_project(store, p)
    rid = run["run_id"]
    difference.verify(store, p, run_id=rid)
    fields = {}
    for f in p["files"]:
        if (
            f.get("run_id") != rid
            or f["kind"] != "cube"
            or f.get("scope") != "result"
            or f.get("system_id") != sid
        ):
            continue
        quantity = f.get("quantity")
        if quantity == "difference" and "density_difference" in run:
            continue  # This signed field must never be presented as total density or a HOMO.
        attr = {"density": "density", "orbital": "homo"}.get(quantity)
        if (
            not attr
            or quantity in fields
            or attr not in run.get("cube_fields", {})
            or f["path"] != f"results/{rid}/output/{sid}-pyscf-{attr}.cube"
        ):
            raise Conflict("本轮 PySCF 网格归属不符，请重新计算")
        fields[quantity] = store.file(p, f)
    return fields, rid if fields else None


def render(store, p, engine, bundle, rid):
    exe = executable(engine)
    if not exe:
        raise Conflict("请核对本地渲染程序的配置")
    for s in p["structures"]:
        sid = s["id"]
        fields, source_id = grids(store, p, sid) if engine == "pymol" else ({}, None)

        def draw(out, s=s, fields=fields, source_id=source_id):
            if engine == "pymol":
                info = visual.run_pymol(s, out, executable=exe, timeout=120, fields=fields or None)
            else:
                info = visual.run_vmd(s, out, executable=exe, timeout=120)
            for fig in info["figures"]:
                fig["geometry_source"] = "input"
                fig["field_run_id"] = source_id
                if source_id:
                    fig["caption"] += f" 关联 PySCF 记录 {source_id}。"
            return info

        bundle.collect(f"results/{rid}/{engine}/{sid}", "result", draw, run_id=rid)


def result_plots(p, plan, results, out):
    """Provide a matching local VMD script next to each validated output XYZ."""
    info = visual.render_results(p, plan, results, out)
    paths = {f["path"] for f in info["files"]}
    for f in list(info["files"]):
        name = f["path"]
        if not re.fullmatch(r"s[1-8]-r[1-9][0-9]*-frame\.xyz", name):
            continue
        sid = f["system_id"]
        tcl = name.removesuffix(".xyz") + "-view.tcl"
        if tcl in paths or name.removesuffix(".xyz") + ".tcl" in paths:
            continue
        old = next((st for st in p["structures"] if st["id"] == sid), None)
        if not old or old.get("cell"):
            continue
        xyz = safe_path(out, name).read_text("utf8")
        st = visual.prepare_structure({"id": sid, "format": "xyz", "text": xyz, "name": sid})
        if [a["element"] for a in st["atoms"]] != [a["element"] for a in old["atoms"]]:
            continue
        script = view_script(st).replace(sid + ".xyz", name)
        with (out / tcl).open("x", encoding="ascii") as fp:
            fp.write(script)
        info["files"].append(
            {"path": tcl, "label": "日志输出坐标的 VMD 脚本", "kind": "tcl", "system_id": sid}
        )
    return info


def comparison_plots(p, result, out):
    """Plot only a validated external record. Its parser verdict belongs to the log alone."""
    if not result.get("comparison") or result.get("parser_status") != "success":
        raise ValueError("对照日志未通过完整性核验")
    target = {
        "id": "external-" + result["run_id"],
        "system_ids": [result["system_id"]],
        "method": result["method"],
        "basis": result["basis"],
    }
    standalone = dict(result, plan_id=target["id"], status=result["parser_status"])
    info = result_plots(p, target, [standalone], out)
    if not info["figures"] or not any(f["path"].endswith("-frame.xyz") for f in info["files"]):
        raise ValueError("缺少有效的对照几何或可绘制的数据")
    for fig in info["figures"]:
        fig["title"] = f"{COMPARISON} · {fig['title']}"
        fig["caption"] = f"{COMPARISON}。{fig['caption']}"
    for f in info["files"]:
        f["label"] = f"{COMPARISON} · {f['label']}"
    return info
