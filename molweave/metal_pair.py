"""One explicit operation on an approved worksheet. No change to the manual plan."""

from __future__ import annotations

import re
import threading
import time
import unicodedata
from typing import Literal

from pydantic import Field

from . import complete_model, metal_spin
from . import metal_pair_store as records
from . import metal_spin_api as sheet
from .compute import _metal_pair as calc
from .compute import _metal_worker as worker
from .compute import _process
from .sdf_group import fingerprint
from .storage import Conflict, Forbidden, uid

KIND = "metal-pair"
BAD = "请重新核对本次两态试算的方法、准备单与原项目。"
WARNINGS = [
    "只按已核对的气相固定结构作初筛。两态各有独立 atom 初猜，收敛不保证得到最低电子解。",
    "def2-SVP 与密度拟合控制计算成本。没有显式色散修正、几何优化、溶剂或热修正，不能判定基态。",
    "ΔE = E(M=5) − E(M=1)。五重态 UKS 可能混入其他自旋，须核对 ⟨S²⟩、轨道占据及模型适用性。",
]


class Preview(sheet.Preview):
    method: Literal["pbe0", "pbe"]
    worksheet_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


class Run(Preview, complete_model.Ticket):
    confirmed: bool


class Result(sheet.Inspect):
    run_id: str = Field(pattern=r"^[a-f0-9]{12}$")


class Cancel(Result):
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")


def current(p, q):
    if p["updated_at"] != q.updated_at or p["selected_plan_id"] != q.plan_id:
        raise Conflict(sheet.STALE)
    if q.plan_id != "metal-dft":
        raise metal_spin.Invalid("本机两态试算只从已选的金属 DFT 规划进入。其他规划可沿用准备单。")


def installation():
    """Bind the configured interpreter without running an import or exposing a path."""
    try:
        exe = _process.executable("pyscf")
        st = exe.stat()
        return exe, fingerprint([str(exe), st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size])
    except (OSError, RuntimeError):
        return None


def structure_for_pair(store, p):
    structure = metal_spin.inspect(store, p)
    comment = unicodedata.normalize("NFKC", p["systems"][0]["text"].strip("\r\n").splitlines()[1])
    if re.search(
        r"(?i)\b(?:lattice|pbc|properties|cell|box|extxyz|bohr|nm|pm|a\.u\.?|fractional|fragment|solvent|pcm|smd|periodic)\b|晶格|晶胞|分片|溶剂|周期|玻尔|纳米|分数坐标",
        comment,
    ):
        raise metal_spin.Invalid(
            "请检查 XYZ 注释。试算只用普通气相整分子笛卡尔 Å 坐标，不接受晶胞、分片、溶剂或其他单位。"
        )
    return structure


def model(structure, choice, method):
    metal_spin.prepare(structure, choice)
    atoms = [[a["element"], [a["x"], a["y"], a["z"]]] for a in structure["atoms"]]
    try:
        waters = worker.waters(atoms)
    except ValueError as err:
        raise metal_spin.Invalid(str(err)) from None
    if structure["charge"] != 2 or structure["electrons"] != 84 or choice.oxidation != 2:
        raise metal_spin.Invalid("请核对总电荷 +2、84 电子和中心 Fe(II) 形式价态。可保留通用准备单。")
    if {o["oxygen"] for o in waters} != set(choice.donors) or not choice.closed_shell_ligands:
        raise metal_spin.Invalid("请核实六个水的 O 均为供体，且配体均为中性闭壳层。")
    if set(choice.multiplicities) != {1, 5}:
        raise metal_spin.Invalid("本机仅试算 M=1 与 M=5 这一对。请另行核对选择。")
    return atoms, {
        "method": method,
        "settings": worker.settings(method),
        "waters": waters,
        "xyz_sha256": structure["xyz_sha256"],
        "source_sha256": structure["source_sha256"],
        "warnings": [*structure["warnings"], *WARNINGS],
    }


def _check(store, p, q, previews):
    current(p, q)
    choice = metal_spin.Selection.model_validate(
        q.model_dump(include=set(metal_spin.Selection.model_fields))
    )
    proof = {
        "snapshot": fingerprint(p),
        "selection": choice.model_dump(),
        "source_sha256": q.source_sha256,
    }
    previews.verify(sheet.KIND, p, proof, q.worksheet_id)
    structure = structure_for_pair(store, p)
    if structure["source_sha256"] != q.source_sha256:
        raise Conflict(sheet.STALE)
    atoms, view = model(structure, choice, q.method)
    _, archive = records.history(store, p, reserve=True)
    engine = installation()
    binding = {
        "worksheet": q.worksheet_id,
        "proof": proof,
        "view": view,
        "engine": engine and engine[1],
        "archive": archive,
    }
    if fingerprint(store.load(p["id"])) != proof["snapshot"]:
        raise Conflict(sheet.STALE)
    metal_spin.verify_files(store, p)
    return choice, atoms, view, engine, binding


def preview(store, p, q, previews):
    _, _, view, engine, binding = _check(store, p, q, previews)
    if engine is None:
        return {
            **view,
            "ready": False,
            "preview_id": None,
            "expires_in": 0,
            "detail": "未指定有效的 MOLWEAVE_PYSCF_PYTHON。请使用含 PySCF 2.15.0 的受信任本机环境。仍可下载准备包和复核历史。",
        }
    previews.verify(sheet.KIND, p, binding["proof"], q.worksheet_id)
    key = previews.issue(KIND, p, binding, scope=(KIND, p["id"]))["preview_id"]
    return {
        **view,
        "ready": True,
        "preview_id": key,
        "expires_in": previews.TTL,
        "detail": "已指定本机独立 Python，尚未启动。授权后核验 PySCF 2.15.0 与实际基组。每项目最多 16 批，失败与取消也会登记。",
    }


class Task:
    """A fixed request and a cancellation boundary immediately before publication."""

    def __init__(self, q, choice, atoms, engine, binding):
        self.id = uid()[:12]
        self.updated_at = q.updated_at
        self.choice = choice
        self.snapshot = binding["proof"]["snapshot"]
        self.archive = binding["archive"]
        self.engine = engine
        self.data = worker.job(atoms, q.method, q.source_sha256, binding["view"]["xyz_sha256"], self.id)
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.saving = False
        self.step = None
        self.message = "两态试算未完整完成。"

    def cancel(self):
        with self.lock:
            if self.saving or self.stop.is_set():
                return False
            self.stop.set()
            return True

    def progress(self, item):
        if self.stop.is_set():
            item["message"] = "正在取消两态试算，不采纳能量。"
        elif self.saving:
            item["message"] = "正在核查原件并保存。"
        elif self.step:
            item["message"] = (
                f"本机两态 · 第 {1 if self.step == 1 else 2}/2 项 · M={self.step} 计算与核验中"
            )
        return item

    def check(self, store, p):
        if self.snapshot != fingerprint(store.load(p["id"])) or self.engine != installation():
            raise Conflict("原项目或引擎配置已变化，请重新预览。")
        s = structure_for_pair(store, p)
        atoms, view = model(s, self.choice, self.data["method"])
        if self.archive != records.history(store, p, reserve=True)[1] or worker.encode(
            self.data
        ) != worker.encode(
            worker.job(atoms, view["method"], s["source_sha256"], s["xyz_sha256"], self.id)
        ):
            raise Conflict(sheet.STALE)


def authorize(store, p, q, previews):
    if not q.confirmed:
        raise Forbidden("请单独确认本机串行运行两态，保存坐标和记录。")
    choice, atoms, _, engine, binding = _check(store, p, q, previews)
    if not engine:
        raise Conflict("引擎不可用，请重新预览。")
    previews.verify(KIND, p, binding, q.preview_id)
    task = Task(q, choice, atoms, engine, binding)
    previews.consume(KIND, p, binding, q.preview_id)
    previews.consume(sheet.KIND, p, binding["proof"], q.worksheet_id)
    return task


def run(store, p, task):
    task.check(store, p)
    reason, files = "cancelled", {}
    if not task.stop.is_set():
        deadline = time.monotonic() + task.data["settings"]["timeout_seconds"]
        try:
            reason, files = calc.execute(
                task.data,
                task.engine[0],
                task.stop.is_set,
                lambda m: setattr(task, "step", m),
                deadline,
            )
            if reason == "success":
                calc.verify(task.data, files)
            elif reason not in calc.REASONS:
                reason = "invalid"
        except (OSError, RuntimeError):
            reason = "process"
        except (ValueError, LookupError, TypeError, AttributeError, ArithmeticError, RecursionError):
            reason = "invalid"
    with task.lock:
        task.saving = True
        if task.stop.is_set():
            reason = "cancelled"
    records.publish(
        store,
        p,
        task.data,
        task.choice,
        reason,
        files if reason == "success" else {},
        lambda: task.check(store, p),
    )
    task.message = calc.REASONS[reason]
    return reason == "success"


def result(store, p, q):
    return validated(store, p, q)[0]


def validated(store, p, q):
    """One replay path for the original view and offline reviews. Keep evidence local."""
    current(p, q)
    s = structure_for_pair(store, p)
    row, files = records.load(store, p, q.run_id)
    try:
        choice = metal_spin.Selection.model_validate(row["selection"])
        atoms, view = model(s, choice, row["method"])
        worker.require(all(row[k] == view[k] for k in ("source_sha256", "xyz_sha256")))
        data = worker.job(atoms, row["method"], s["source_sha256"], s["xyz_sha256"], q.run_id)
        read = calc.verify(data, files)
    except (ValueError, LookupError, TypeError, AttributeError, ArithmeticError, RecursionError):
        raise Conflict(records.DAMAGED) from None
    if read["observations"]["occupation_warnings"]:
        view["warnings"].insert(
            0, "迭代中曾出现 HOMO / LUMO 占据或近简并警告。请检查电子解，不能据此认定最终的轨道排序。"
        )
    if read["observations"]["no_openmp"]:
        view["warnings"].append("本次 PySCF 报告没有 OpenMP 支持。运行已按单线程设置。")
    if abs(read["states"][1]["s2_deviation"]) > 1e-8:
        view["warnings"].insert(
            0, "五重态 ⟨S²⟩ 偏离目标 6，存在自旋污染迹象。偏差不能直接换算为能量误差。"
        )
    metal_spin.verify_files(store, p)
    if fingerprint(store.load(p["id"])) != fingerprint(p) or records.load(store, p, q.run_id) != (
        row,
        files,
    ):
        raise Conflict(sheet.STALE)
    result_view = {
        **view,
        **read,
        "selection": row["selection"],
        "created_at": row["created_at"],
        "run_id": q.run_id,
        "record_sha256": worker.digest(worker.encode(row)),
    }
    return result_view, row, files
