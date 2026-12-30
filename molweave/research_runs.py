"""Research-plan status summaries. No user logs, comments or file names enter the text."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime

from . import force_records, forces, grid, report, schema_versions
from .research_ooxml import Section
from .storage import Conflict, encode

_EXPERIMENTS = {"grid": "实空间网格四点", "kpoints": "k 点三档", "volume": "等比例体积七点"}
_STATUS = {**report.STATUS, "cancelled": "已取消", "interrupted": "中断", "skipped": "未执行"}


def _identity(rid, stamp):
    if not re.fullmatch("[0-9a-f]{12}|[0-9a-f]{32}", rid):
        raise ValueError
    return datetime.fromisoformat(stamp).date().isoformat() + "　" + rid[:12]


def _quantity(store, p, row, attached):
    """Only quote values with a separate, intact calculation record."""
    if row["source"] in ("xtb", "cp2k") and row.get("force_vectors_au"):
        query = forces.Query(
            updated_at=p["updated_at"],
            **{
                key: row[key]
                for key in ("plan_id", "system_id", "engine", "run_id", "input_sha256", "output_sha256")
            },
        )
        verified, _ = force_records.read(store, p, query)
        unit = "Eh/胞" if verified["periodic"] else "Eh"
        return f"固定几何总能 {verified['energy_eh']:.10f} {unit}"
    if row["plan_id"] == report.neutral_cp.PLAN:
        # verified_records already replayed both the printed steps and this exact summary.
        return row["summary"]
    if row["source"] == "pyscf" and row.get("steps") and "energy_eh" in row:
        result = {
            key: value
            for key, value in row.items()
            if key not in ("source", "run_id", "plan_id", "recorded_at")
        }
        artifacts = [
            item
            for item in attached
            if item.get("system_id") == row["system_id"] and item["path"].endswith("-result.json")
        ]
        if not artifacts and p["version"] not in schema_versions(55):
            return ""
        (item,) = artifacts
        if store.file(p, item).read_bytes() != encode(result) + b"\n":
            raise ValueError
        total = row["energy_eh"]
        if not math.isfinite(total) or total != row["steps"][0]["energy_eh"]:
            raise ValueError
        return f"体系单点总能 {total:.10f} Eh"
    return ""


def _primary(store, p, plan):
    # A suffix alone is never evidence. Check the saved run against its action,
    # the same plan, each declared artifact and the program-specific verifiers.
    events = p["events"]
    start = max((i for i, e in enumerate(events) if e["action"] == "select"), default=-1)
    if start >= 0 and events[start].get("plan_id") != plan["id"]:
        raise ValueError
    current = events[start + 1 :]
    by_run = defaultdict(list)
    for row in p["results"]:
        by_run[row["run_id"]].append(row)
    if any(
        e.get("statuses") and e.get("action") in report.RUN_NAMES and e.get("run_id") not in by_run
        for e in current
    ):
        raise ValueError
    for rid, batch in by_run.items():
        actions = [event for event in current if event.get("run_id") == rid]
        attached = [
            item for item in p["files"] if item.get("run_id") == rid and item["scope"] == "result"
        ]
        if not actions and p["version"] not in schema_versions(55):
            yield ("旧记录", "未核实", "缺少对应运行事件，请在原项目核对。")
            continue
        (event,) = actions
        if event["plan_id"] != plan["id"] or event["statuses"] != [r["status"] for r in batch]:
            raise ValueError
        for row in batch:
            source, sid = row["source"], row["system_id"]
            if (
                row["plan_id"] != plan["id"]
                or source != event["action"]
                or sid not in {s["id"] for s in p["systems"]}
            ):
                raise ValueError
            label = report.RUN_NAMES[source]
            status = _STATUS[row["status"]]
            trace = _identity(rid, row["recorded_at"])
            if source == "import":
                status = "外部对照" if row.get("comparison") else "外部导入"
                parser_status = _STATUS[row.get("parser_status", row["status"])]
                check = (
                    "与方案或体系存在差异" if row.get("association") == "mismatch" else "须另核实际条件"
                )
                detail = f"原日志解析状态为{parser_status}，{check}。不计为本机运行。"
            elif source == "trajectory":
                detail = "仅统计输入构型，不能据此断言动力学过程。"
            elif row["status"] != "success":
                detail = "先核对诊断和收敛情况，暂不据此比较。"
            elif not attached:
                raise ValueError
            else:
                detail = _quantity(store, p, row, attached) or "请按记录号复核原始条件及输出。"
            yield (label + f"（{sid}）", status, trace + "　" + detail)


def _runs(store, p, plan):
    conformers, external, torsions, media, frontiers, surfaces, _, basis_runs = report.verified_records(
        store, p
    )
    yield from _primary(store, p, plan)
    for name, items in (("本机 PySCF 构象复算", conformers), ("本机 GFN2-xTB 刚性扭转扫描", torsions)):
        for item in items:
            yield (name, _STATUS[item["status"]], _identity(item["run_id"], item["recorded_at"]))
    for item in external:
        yield (
            "Gaussian 09 构象单点",
            "外部回读",
            _identity(item["run_id"], item["recorded_at"]) + "　日志一致性核对，不能认证外部执行。",
        )
    for item, _ in media:
        yield (
            "本机 GFN2-xTB 多介质对照",
            _STATUS[item["status"]],
            _identity(item["run_id"], item["started_at"]),
        )
    for item, _ in basis_runs:
        yield (
            "本机 PySCF 单锂换基组复算",
            "步骤完成",
            _identity(item["run_id"], item["created_at"])
            + f"　PBE0 气相固定构型，CP 相互作用能变化（def2-TZVP 减 def2-SVP）{item['delta_cp_kj_mol']:+.4f} kJ/mol。仅反映基组敏感性。",
        )
    for item, _ in frontiers:
        label = _identity(item["run_id"], item["created_at"])
        yield (
            "本机 PySCF 前线轨道",
            "步骤完成",
            label + f"　LUMO − HOMO 为 {item['gap_ev']:.5f} eV，不能直接当作吸收能。",
        )
    for item, _ in surfaces:
        yield (
            "本机 PySCF 分子表面静电势",
            "步骤完成",
            _identity(item["run_id"], item["created_at"])
            + f"　ρ = 0.001 e/bohr³ 格边采样范围 {item['minimum_au']:.5g} 至 {item['maximum_au']:.5g} Eh/e，不代表原子电荷。",
        )
    for scope, key in grid.INDEX.items():
        for item in p.get(key, []):
            query = grid.Result(plan_id=plan["id"], run_id=item["id"])
            query._scope = scope
            grid._read(store, p, query)
            origin = "外部回读" if "origin" in item else "本机"
            yield (
                "CP2K " + _EXPERIMENTS[scope],
                origin + " · " + _STATUS[item["status"]],
                _identity(item["id"], item["created_at"]),
            )


def section(store, p, plan, include):
    if not include:
        return Section(
            "实施安排", ["本稿未附项目记录。开展工作前请核对原项目中的准备进度、运行条件与输出。"]
        ), 0
    rows = list(_runs(store, p, plan))
    notes = []
    if not plan["ready"]:
        notes.append("当前仅供规划。请按所列条件补齐资料或另行设计验证。")
    elif any(f["scope"] == "plan" for f in p["files"]):
        notes.append("已生成方案输入。执行前请核对电子态、结构和程序设置。")
    else:
        notes.append("未单列方案输入文件。请在启动计算前核对程序设置与电子态。")
    if not rows:
        notes.append("未见本方案的计算或导入记录。请先取得可复核的输出，再填写定量结果。")
        return Section("实施进度与下一步", notes), 0
    notes.append(
        "逐条列出运行或导入状态。请用日期与记录号前 12 位在原项目查阅。步骤完成只描述该项记录，不代表整套方案已验证。不同方法或条件下的总能不可直接相减。"
    )
    if len({(r[0], r[2][:23]) for r in rows if r[0] != "旧记录"}) != sum(
        r[0] != "旧记录" for r in rows
    ):
        raise Conflict("运行编号存在歧义，请在原项目核对记录。")
    return Section(
        "实施进度与下一步",
        notes,
        rows=[("记录与体系", "状态", "原项目定位与复核要点"), *rows],
        widths=(2460, 1640, 5260),
    ), len(rows)
