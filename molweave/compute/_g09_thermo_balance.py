"""Propagate printed half-units, keeping decimal identities separate from RRHO estimates."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ._common import EH_KJ
from ._g09_thermo_table import InvalidThermo, require

D = Decimal
CAL = D("4.184")
R = D("1.380649e-23") * D("6.02214076e23")
# This is an explicit *comparison policy*, not a measurement uncertainty.
# Permit older conversion constants only in unit/model comparisons.
LEGACY = D("0.000003")
EH = D(str(EH_KJ))
_ZERO = D(0)


@dataclass(frozen=True)
class Amount:
    value: Decimal
    error: Decimal = _ZERO
    lines: tuple[int, ...] = ()

    def __add__(self, b):
        return Amount(self.value + b.value, self.error + b.error, self.lines + b.lines)

    def __sub__(self, b):
        return Amount(self.value - b.value, self.error + b.error, self.lines + b.lines)

    def __mul__(self, b):
        bound = abs(self.value) * b.error + abs(b.value) * self.error + self.error * b.error
        return Amount(self.value * b.value, bound, self.lines + b.lines)

    def by(self, factor, *, legacy=False):
        return self * Amount(factor, abs(factor) * LEGACY if legacy else D(0))


def printed(item):
    x = D(item["printed"])
    return Amount(x, D("0.5").scaleb(x.as_tuple().exponent), (item["line"],))


def compare(out, key, label, unit, left, right, *, hint="请核对原件、单位和计算设置。"):
    delta = left - right
    lines = list(dict.fromkeys(delta.lines))
    if abs(delta.value) > delta.error:
        where = "、".join(str(i) for i in lines[:4]) + (" 等" if len(lines) > 4 else "")
        raise InvalidThermo(
            f"第 {where} 行，{label} 未通过。差 {float(delta.value):.7g} {unit}，容许 ±{float(delta.error):.7g} {unit}。{hint}"
        )
    out.append(
        {
            "key": key,
            "label": label,
            "left": float(left.value),
            "right": float(right.value),
            "delta": float(delta.value),
            "tolerance": float(delta.error),
            "unit": unit,
            "lines": lines,
            "ok": True,
        }
    )


def _sum_rows(rows, checks):
    for key, label, unit in (
        ("energy", "E(Thermal)", "kcal/mol"),
        ("cv", "Cv", "cal/(mol·K)"),
        ("entropy", "S", "cal/(mol·K)"),
    ):
        total, *parts = [printed(row[key]) for row in rows]
        compare(
            checks, "sum_" + key, label + " 总计 = 四分项之和", unit, total, sum(parts, Amount(D(0)))
        )
        require(parts[0].value == 0, "闭壳层单重态的电子热量、Cv 和电子熵须为零。", rows[1]["line"])
        require(
            all(v.value >= 0 for v in (total, *parts)),
            "普通气相 RRHO 分项出现负数，不在本工具适用范围。",
            total.lines[0],
        )


def _zpe_checks(aux, corr, extra):
    if aux["zpe"]:
        j, k = map(printed, aux["zpe"])
        compare(extra, "zpe_units", "零点能 J/mol = 打印 kcal/mol × 4184", "J/mol", j, k.by(CAL * 1000))
        compare(
            extra,
            "zpe_joule",
            "打印零点能 = 零点校正换算",
            "J/mol",
            j,
            corr["zpe"].by(EH * 1000, legacy=True),
        )
    for name, k in (("ZeroPoint", "zpe"), ("Thermal", "e")):
        if name in aux["packed"]:
            compare(
                extra,
                "archive_" + k,
                f"末尾归档 {name} = 正文校正",
                "Eh",
                printed(aux["packed"][name]),
                corr[k],
            )


def audit(view, aux):
    """Check the arithmetic actually printed, without replacing a single source value."""
    checks, extra = [], []
    view.update(checks=checks, supplemental=extra)
    scf = printed(view["scf"])
    corr = {}
    totals = {}
    bottom, top = scf.value - scf.error, scf.value + scf.error
    for item in view["terms"]:
        k = item["key"]
        c = corr[k] = printed(item["correction"])
        total = totals[k] = printed(item["total"])
        item["correction_kj_mol"] = float(c.value * EH)
        compare(
            checks,
            "total_" + k,
            item["label"] + " 总量 = SCF + 校正",
            "Eh",
            total,
            scf + c,
            hint="内能校正已含 ZPE，不能再加一次。请核对是否使用了同一份 SCF 和正确的校正行。",
        )
        implied = total - c
        bottom = max(bottom, implied.value - implied.error)
        top = min(top, implied.value + implied.error)
        require(
            bottom <= top,
            "四个总量反推的 SCF 在打印范围内没有共同取值，请核对原文件。",
            item["total"]["line"],
        )
    require(0 < corr["zpe"].value <= corr["e"].value, "零点校正须为正且不能高于热内能校正。")
    _zpe_checks(aux, corr, extra)
    rows = view["components"]
    _sum_rows(rows, checks)
    compare(
        checks,
        "thermal_energy",
        "E(Thermal) 总计 = 内能校正换算",
        "kcal/mol",
        printed(rows[0]["energy"]),
        corr["e"].by(EH / CAL, legacy=True),
    )
    t = printed(view["temperature"])
    rt = t.by(R / 1000, legacy=True)
    ts = (t * printed(rows[0]["entropy"])).by(CAL / 1000)
    view.update(rt_kj_mol=float(rt.value), ts_kj_mol=float(ts.value))
    for key, label, values in (("correction", "校正", corr), ("total", "总量", totals)):
        compare(
            checks,
            key + "_rt",
            label + " H − E = RT",
            "kJ/mol",
            (values["h"] - values["e"]).by(EH, legacy=True),
            rt,
        )
        compare(
            checks,
            key + "_ts",
            label + " H − G = T × 总熵",
            "kJ/mol",
            (values["h"] - values["g"]).by(EH, legacy=True),
            ts,
        )
