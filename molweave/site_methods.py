"""Replay two original CP2K reports. Always subtract PBE from PBE-D3 contrasts."""

from __future__ import annotations

import csv
import io
from decimal import Decimal, localcontext

from . import __version__, report_check, site_energy, site_report
from ._report_zip import Archive, Invalid, require
from .attribution import CREDIT, SOURCE, TERMS
from .storage import Conflict

METHODS = {"cp2k-pbe": "PBE", "cp2k-pbe-d3": "PBE-D3"}
_DIFFERENCE = "PBE-D3 − PBE"
_PARTS = (("a", "A − S − A′"), ("b", "B − S − B′"), ("guest_delta", "B′ − A′"), ("delta", "冻结片段差"))
_ARTIFACTS = (
    ("source", "原结构"),
    ("structure", "XYZ"),
    ("input", "输入"),
    ("output", "输出"),
    ("result", "结果"),
)


class _Window:
    """ZIP directory reader over a single bounded part of the original upload.

    Archive validates the central directory before ZipFile reads it. Member
    reads already use the memoryview. Never copy a second full ZIP to split it.
    """

    def __init__(self, raw):
        self.raw = raw
        self.pos = 0

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = (0, self.pos, len(self.raw))[whence] + offset
        if not 0 <= pos <= len(self.raw):
            raise OSError
        self.pos = pos
        return pos

    def seekable(self):
        return True

    def read(self, n=-1):
        start = self.pos
        self.pos = len(self.raw) if n < 0 else min(start + n, len(self.raw))
        return self.raw[start : self.pos].tobytes()


def _read(index, request, raw):
    # Keep only the selected evidence between replays. Neither project nor
    # archive is carried over, and the caller never supplies derived quantities.
    try:
        z = Archive(_Window(raw), raw)
        view, p = report_check.verified(z)
        require(request.plan_id == p["selected_plan_id"], "所选方法与原报告不符，请重新选择对应报告。")
        result, locations, _, points = site_report.replay(z, view, p, None, request)
        require(
            result["method"] == METHODS[request.plan_id]
            and bool(result["dispersion"]) == (request.plan_id == "cp2k-pbe-d3"),
            "方法或色散依据不足，请检查原始 CP2K 日志。",
        )
    except Invalid as exc:
        raise type(exc)(f"第 {index} 份报告未通过复核。{exc}") from None
    return {
        "index": index,
        "report": request.overview(view["report_version"]),
        "result": result,
        "locations": locations,
    }, points


def same_conditions(left, right, *, local=False):
    # Each replay has already required one invariant set of controls per run,
    # byte-for-byte cp2k_text decks and the logged q-specific basis and potential
    # per element. Ignore only provenance and the intended treatment difference.
    x, y = left[0], right[0]
    label = "两批结果" if local else "两份报告"
    require(x.lattice == y.lattice, f"{label}的晶格向量不相同。请核对实际输入中的晶胞。")
    ignored = {"plan_id", "run_id", "project_version", "method", "dispersion"}
    require(
        {k: v for k, v in x.common.items() if k not in ignored}
        == {k: v for k, v in y.common.items() if k not in ignored},
        "两次计算的 CP2K 版本、基组、k 点、网格或关键控制不同。请使用只改变色散处理的两次计算。",
    )
    if (
        x.sites.keys() != y.sites.keys()
        and x.sites.keys() == right[1].sites.keys()
        and y.sites.keys() == left[1].sites.keys()
    ):
        if local:
            raise Invalid("两边的 A、B 方向相反。请手动改选相同方向的成功批次，未自动翻转。")
        raise Invalid("两边的 A、B 方向相反。请核对并手动调整其中一边的 A、B 和对应客体，未自动翻转。")
    for a, b in zip(left, right, strict=True):
        role = {"GA": "A′", "GB": "B′"}.get(a.record["role"], a.record["role"])
        require(
            all(
                a.record[k] == b.record[k]
                for k in ("role", "charge", "multiplicity", "atom_count", "elements")
            )
            and a.sites.keys() == b.sites.keys(),
            f"角色 {role} 的元素、电子态或输入坐标不同。请核对两边的体系选择，不能平移、折回或按距离猜配。",
        )


def _change(pbe, d3):
    def subtract(a, b):
        return site_energy.energy_units(Decimal(b["exact_eh"]) - Decimal(a["exact_eh"]))

    # Same decimal budget as the one-method replay. No binary64 intermediate.
    with localcontext() as ctx:
        ctx.prec = site_energy.ENERGY_PRECISION
        frozen = None
        if pbe["frozen"]:
            frozen = {k: subtract(pbe["frozen"][k], d3["frozen"][k]) for k, _ in _PARTS}
        return {"delta": subtract(pbe["delta"], d3["delta"]), "frozen": frozen}


def _quantities(result):
    yield "B − A", result["delta"]
    if result["frozen"]:
        for key, label in _PARTS:
            yield label, result["frozen"][key]


def _outputs(reports, change, notes):
    """Fixed labels, bounded numeric tokens and generated member names only."""
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    headings = [
        "方法或方向",
        "角色或差值",
        "每胞 Eh",
        "原精度文本",
        "每胞 eV",
        "kJ/mol 计算胞",
        "整包 SHA-256",
        "报告版本",
        "运行",
        "体系",
        "能量行",
        "力表行",
        "最大力 Eh/bohr",
        "最大力原子序号",
        "登记 SHA-256",
        *(field for _, label in _ARTIFACTS for field in (f"{label}位置", f"{label} SHA-256")),
    ]
    writer.writerow(headings)
    lines = [
        f"机理谱 MolWeave {__version__} · 比较两种方法",
        "完整报告原件本机复核，未重跑求解器。能量按每计算胞，kJ/mol 按每摩尔计算胞。原子与日志行从 1 编号。",
        f"先按原日志十进制 Eh 求差。换算系数为 {reports[0]['result']['ev_per_eh']} eV/Eh、{reports[0]['result']['kj_mol_per_eh']} kJ/mol 每 Eh。",
    ]

    def differences(method, values):
        lines.append(method)
        for label, v in _quantities(values):
            # The text copy survives spreadsheet numeric conversion.
            writer.writerow(
                [
                    method,
                    label,
                    v["exact_eh"],
                    "Eh " + v["exact_eh"],
                    v["ev"],
                    v["kj_mol"],
                    *([""] * (len(headings) - 6)),
                ]
            )
            lines.append(f"{label}　" + site_report.format_energy(v))

    differences(_DIFFERENCE, change)
    for side in reports:
        info, r = side["report"], side["result"]
        check = "独立摘要一致" if info["compared"] else "未提供独立摘要"
        lines.extend(
            [
                "",
                f"第 {side['index']} 份完整报告 {info['version']} · {check} · SHA-256 {info['sha256']}",
                f"原项目版本 {r['project_version']} · 运行 {r['run_id']} · 登记 SHA-256 {r['registration_sha256']}",
                f"CP2K {r['version']} · {r['method']} / {r['basis']} · k 点 {r['k_mesh']} · 网格 {r['cutoff_ry']} / {r['rel_cutoff_ry']} Ry",
            ]
        )
        control = r["controls"]
        lines.append(
            f"{control['qs']} · {control['periodic']} 周期 · {control['scheme']} · "
            f"SCF 阈值 {control['eps_scf']} · 上限 {control['max_scf']} 步 · {control['algorithm']}"
        )
        differences(r["method"], r)
        for point, paths in zip(r["records"], side["locations"], strict=True):
            role = {"GA": "A′", "GB": "B′"}.get(point["role"], point["role"])
            e = point["energy_printed"]
            loc = point["evidence_lines"]
            writer.writerow(
                [
                    r["method"],
                    role,
                    e,
                    "Eh " + e,
                    "",
                    "",
                    info["sha256"],
                    info["version"],
                    "run " + r["run_id"],
                    point["system_id"],
                    loc["energy"],
                    loc["forces"],
                    point["max_force"],
                    " ".join(map(str, point["max_atoms"])),
                    r["registration_sha256"],
                    *(field for key, _ in _ARTIFACTS for field in (paths[key], point[key + "_sha256"])),
                ]
            )
            lines.append(
                f"{role} · {point['system_id']} · {e} Eh · 能量行 {loc['energy']} · 力表行 {loc['forces']}\n"
                f"{paths['output']} · SHA-256 {point['output_sha256']}"
            )
    lines.extend(["", *notes, CREDIT, SOURCE, TERMS, ""])
    return {"receipt": "\n".join(lines), "csv": "\ufeff" + stream.getvalue()}


def compare(requests, buffers):
    # Canonical computation order is independent of upload order and system IDs.
    by_method = {
        q.plan_id: (i, q, raw) for i, (q, raw) in enumerate(zip(requests, buffers, strict=True), 1)
    }
    pbe, left = _read(*by_method["cp2k-pbe"])
    d3, right = _read(*by_method["cp2k-pbe-d3"])
    same_conditions(left, right)
    a, b = pbe["result"], d3["result"]
    try:
        change = _change(a, b)
    except Conflict as exc:
        raise Invalid(str(exc)) from None
    notes = [
        "每项先在各方法内作差，再算 PBE-D3 − PBE。正值表示该项数值增大。kJ/mol 按每摩尔计算胞计。",
        "逐角色核对晶胞、元素与原位输入坐标（Å，12 位小数）。核对中性单重态、ENERGY_FORCE、三维周期、基组与势名称、k 点、网格及 SCF 控制。",
        "报告只反映指定几何与设置。网格、k 点等敏感性可能与差值变化相当，不能据此评判方法精度或位点热力学排序。",
        "原件内部一致不认证实际运行、软件编译或数据文件版本。未核验基组、赝势与色散参数文件本身。",
        *a["warnings"],
    ]
    if change["frozen"]:
        notes.insert(1, "冻结片段差 = (B − S − B′) − (A − S − A′) = 整胞差 − 同盒客体差。")
    reports = [pbe, d3]
    return {
        "version": __version__,
        "mode": "methods",
        "reports": reports,
        "change": change,
        "notes": notes,
        **_outputs(reports, change, notes),
    }
