"""Read a single CP2K Quickstep evaluation, without guessing missing records."""

from __future__ import annotations

import math
import re
from decimal import Decimal

MAX_LOG = 10 * 1024**2
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[EeDd][+-]?[0-9]+)?")
_ENERGY = re.compile(
    r"ENERGY\|\s*Total\s+FORCE_EVAL\s*\(\s*(?:QS|Quickstep)\s*\)\s+energy\s*"
    r"(?:\[(?:a\.?u\.?|hartree|Eh|Ha)\]|\(a\.?u\.?\))\s*:?\s*(\S+)",
    re.IGNORECASE,
)
_FORCE = re.compile(
    r"(FORCES\|\s*)?Atomic forces(?: in)?\s*\[(a\.?u\.?|hartree/bohr|Eh/bohr|Ha/bohr)\]\s*:?",
    re.IGNORECASE,
)
_CONVERGED = re.compile(r"\**\s*SCF run converged(?: in\s+([0-9]{1,7})\s+steps?)?\s*\**", re.IGNORECASE)
_UNCONVERGED = re.compile(
    r"\b(?:outer\s+)?SCF(?:\s+(?:run|loop|has|was|is|did|convergence))?\s+"
    r"(?:NOT\s+converge[d]?|fail(?:ure|ed)|unconverged)\b",
    re.IGNORECASE,
)
_FATAL = re.compile(
    r"\[\s*ABORT\s*\]|\bMPI_ABORT\b|^\**\s*(?:ABORT(?:ED)?|FATAL ERROR|ERROR STOP|"
    r"SEGMENTATION FAULT|Program received signal)\b|^ERROR\s*[|:]|^\*+\s*ERROR\b",
    re.IGNORECASE,
)
_HISTORY = re.compile(
    r"Step\s+Update method\s+Time\s+Convergence\s+Total energy\s+Change", re.IGNORECASE
)
_END = re.compile(r"[ *]*PROGRAM ENDED AT\b", re.IGNORECASE)
_START = re.compile(r"[ *]*PROGRAM STARTED AT\b", re.IGNORECASE)


def _real(token: str) -> float:
    if len(token) <= 48 and _NUMBER.fullmatch(token):
        number = token.lower().replace("d", "e")
        n = float(number)
        underflow = n == 0 and re.search("[1-9]", number.partition("e")[0])
        if not underflow and math.isfinite(n) and abs(n) <= 1e10:
            return n
    raise ValueError("数值缺失、溢出或超出可解析范围。")


def _rounding(token: str) -> float:
    """Absolute half-place of an already validated, nonzero printed component."""
    exponent = Decimal(token.lower().replace("d", "e")).as_tuple().exponent
    return 0.5 * 10.0**exponent


def _forces(lines, begin, end):
    """2025.1 prints index, components, norm. Older versions print index, kind, element, components."""
    header = _FORCE.fullmatch(lines[begin])
    if not header:
        raise ValueError("不支持此原子力表头或单位，请使用 Eh/bohr 或原子单位。")
    modern = bool(header[1])
    vectors = []
    summed = False
    for line in lines[begin + 1 : end]:
        if not line:
            continue
        if modern:
            if not line.upper().startswith("FORCES|"):
                break
            line = line[7:].strip()
        parts = line.split()
        if not vectors and parts and parts[0].lower() in ("#", "atom"):
            continue
        if modern and line.lower().startswith("sum "):
            if summed or len(parts) != 4:
                break
            list(map(_real, parts[1:]))
            summed = True
            continue
        if modern and summed and line.lower().startswith("total atomic force "):
            if len(parts) != 4 or _real(parts[-1]) < 0:
                break
            return vectors
        if not modern and line.upper().startswith("SUM OF ATOMIC FORCES "):
            if len(parts) not in (7, 8):
                break
            list(map(_real, parts[4:]))
            return vectors
        if (
            summed
            or len(parts) != (5 if modern else 6)
            or parts[0] != str(len(vectors) + 1)
            or len(vectors) >= 20000
        ):
            break
        if modern:
            row = list(map(_real, parts[1:]))
            norm = math.hypot(*row[:3])
            # The printed |f| is an independent consistency check. Allow for NDIGITS rounding.
            tol = sum(_rounding(t) for t, v in zip(parts[1:], row) if v)
            if row[3] < 0 or not math.isclose(norm, row[3], rel_tol=1e-14, abs_tol=tol):
                break
            vectors.append(row[:3])
        else:
            if not (parts[1].isdigit() and re.fullmatch(r"[A-Za-z]{1,3}", parts[2])):
                break
            vectors.append(list(map(_real, parts[3:])))
    raise ValueError("原子力表缺行、编号异常或缺少汇总行，未提取力。")


def _history(lines, begin, end, steps):
    energies = []
    for line in lines[begin + 1 : end]:
        if not line or not line[0].isdigit():
            continue
        # Step, method (may span words), parameter, time, convergence, energy, change.
        parts = line.split()
        if len(parts) < 7 or parts[0] != str(len(energies) + 1) or len(energies) >= 10000:
            return None
        try:
            _, _, _, energy, _ = map(_real, parts[-5:])
        except ValueError:
            return None
        energies.append(energy)
    return energies if energies and len(energies) == steps else None


def _scan(lines):
    positions, bases, functionals, potentials = {}, [], [], []
    metadata = {}
    for i, line in enumerate(lines):
        if not line:
            continue
        upper = line.upper()
        key = None
        if _START.match(line):
            key = "start"
        elif _END.match(line):
            key = "end"
        elif upper.startswith("CP2K|"):
            metadata["cp2k"] = True
            if m := re.match(
                r"CP2K\|\s*version string:\s*CP2K version\s+([\d.]{1,24})", line, re.IGNORECASE
            ):
                key = "version"
                metadata["version"] = m[1]
        elif m := re.fullmatch(r"GLOBAL\|\s*Run type\s+(\w+)", line, re.IGNORECASE):
            key = "run_type"
            metadata[key] = m[1].upper()
        elif m := re.fullmatch(r"-\s*Atoms:\s*(\d{1,9})", line, re.IGNORECASE):
            key = "atom_count"
            metadata[key] = int(m[1])
        elif m := re.fullmatch(
            r"DFT\|\s*(Charge|Multiplicity)\s+([+-]?[0-9]{1,8})", line, re.IGNORECASE
        ):
            key = m[1].lower()
            metadata[key] = int(m[2])
        elif m := re.fullmatch(r"QS\|\s*Method:\s*([\w-]{1,30})", line, re.IGNORECASE):
            metadata["qs"] = m[1]
        elif m := re.fullmatch(r"FUNCTIONAL\|\s*([A-Za-z0-9_+-]{1,30}):", line, re.IGNORECASE):
            if len(functionals) < 8 and m[1] not in functionals:
                functionals.append(m[1])
        elif m := re.match(r"vdW POTENTIAL\|\s*(DFT-D[234](?:\(BJ\))?)\b", line, re.IGNORECASE):
            metadata["dispersion"] = m[1]
        elif m := re.fullmatch(r"GTH Potential information for\s+([\w+-]{1,64})", line, re.IGNORECASE):
            if len(potentials) < 32 and m[1] not in potentials:
                potentials.append(m[1])
        elif m := re.fullmatch(
            r"Orbital Basis Set\s+([A-Za-z0-9_+*.,()/-]{1,80})", line, re.IGNORECASE
        ):
            if len(bases) < 16 and m[1] not in bases:
                bases.append(m[1])
        elif upper == "SCF WAVEFUNCTION OPTIMIZATION":
            key = "scf_start"
        elif _HISTORY.fullmatch(line):
            key = "history"
        elif m := _CONVERGED.fullmatch(line):
            key = "scf"
            if m[1]:
                metadata["scf_steps"] = int(m[1])
        elif re.match(r"ENERGY\|\s*TOTAL\s+FORCE_EVAL\b", upper) and not re.search(
            r"\)\s*(?:FREE ENERGY|GAP)\b", upper
        ):
            key = "energy"
        elif re.match(r"(?:FORCES\|\s*)?ATOMIC FORCES\b", upper):
            key = "forces"
        elif m := re.fullmatch(
            r"The number of warnings for this run is\s*:\s*(\d{1,8})", line, re.IGNORECASE
        ):
            metadata["warnings"] = int(m[1])
        if _UNCONVERGED.search(line):
            metadata["unconverged"] = True
        if _FATAL.search(line):
            metadata["fatal"] = True
        if key is not None:
            if key in positions:
                metadata["multiple"] = True
            positions[key] = i
    metadata["bases"] = bases
    metadata["potentials"] = potentials
    metadata["functionals"] = functionals
    return positions, metadata


def parse_cp2k_log(text: str, *, system_id: str = "s1") -> dict:
    """Only an unambiguous single-point record with positive SCF and end evidence can succeed."""
    if not isinstance(system_id, str) or not re.fullmatch("s[1-8]", system_id):
        raise ValueError("体系编号应为 s1 至 s8。")
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise ValueError("请提供非空 CP2K 输出文本。")
    if len(text) > MAX_LOG or len(text.encode("utf-8")) > MAX_LOG:
        raise ValueError("CP2K 日志上限为 10 MiB。")
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if text.count("\n") > 250000:
        raise ValueError("CP2K 日志行数过多。")
    lines = [s.strip() for s in text.split("\n")]
    if any(len(line) > 16384 for line in lines):
        raise ValueError("CP2K 日志存在超长行。")
    pos, data = _scan(lines)
    if not (
        data.get("cp2k")
        or {"run_type", "energy", "scf_start", "forces", "scf"} & pos.keys()
        or data.get("unconverged")
    ):
        raise ValueError("未识别 CP2K 输出，请核对引擎和日志格式。")

    errors, issues, warnings = [], [], []
    method = "Quickstep" if "qs" in data else "未识别"
    if "qs" in data:
        method += " / " + data["qs"]
    if data["functionals"]:
        method += "（日志列出 " + "、".join(data["functionals"]) + "）"
    if "dispersion" in data:
        method += " + " + data["dispersion"]
    basis = "、".join(data["bases"]) or "未识别"
    if data["potentials"]:
        basis += " / " + "、".join(data["potentials"])
    result = {
        "engine": "cp2k",
        "system_id": system_id,
        "method": method,
        "basis": basis,
        "values": [],
        "evidence_lines": {k: v + 1 for k, v in pos.items()},
    }
    for key in ("version", "run_type", "scf_steps", "atom_count", "charge", "multiplicity"):
        if key in data:
            result[key] = data[key]
    unsupported = data.get("run_type", "ENERGY") not in {"ENERGY", "ENERGY_FORCE"}
    order = [
        pos[k]
        for k in (
            "start",
            "version",
            "run_type",
            "scf_start",
            "history",
            "scf",
            "energy",
            "forces",
            "end",
        )
        if k in pos
    ]
    mixed = data.get("multiple") or order != sorted(order)
    if mixed or unsupported:
        issues.append("仅支持单次 ENERGY 或 ENERGY_FORCE。检测到多段、顺序异常或其他任务，未拼接数据。")
    if data.get("fatal"):
        errors.append("CP2K 异常终止，请核对原始日志。")
    if data.get("unconverged"):
        errors.append("SCF 未收敛，不能采信能量和力。")
        result["scf_converged"] = False
    elif "scf" not in pos or data.get("scf_steps") == 0 or mixed:
        issues.append("无法确认单次 SCF 收敛。")
        result["scf_converged"] = None
    else:
        result["scf_converged"] = True
    result["normal_termination"] = bool("end" in pos and not mixed and not data.get("fatal"))
    if not result["normal_termination"]:
        issues.append("缺少可信的 PROGRAM ENDED AT 结束标记，日志可能截断。")
    energy = None
    if "energy" in pos and (m := _ENERGY.fullmatch(lines[pos["energy"]])):
        try:
            energy = _real(m[1])
        except ValueError as exc:
            errors.append(f"总能异常。{exc}")
    else:
        issues.append("未找到以 Hartree 或原子单位记录的 Quickstep FORCE_EVAL 总能。")

    if not (errors or issues):
        result.update(energy_eh=energy)
        result["values"].append({"label": "FORCE_EVAL 总能", "value": energy, "unit": "Eh"})
        if result["method"] == "未识别":
            result["method"] = "Quickstep（泛函未识别）"
        if "history" in pos:
            history = _history(lines, pos["history"], pos["scf"], data.get("scf_steps"))
            if history is not None:
                result["scf_history_eh"] = history
            else:
                warnings.append("SCF 迭代表缺项或步数不符，未生成能量历程。")
        if "forces" in pos:
            try:
                vectors = _forces(lines, pos["forces"], pos["end"])
                if not vectors or len(vectors) != data.get("atom_count", len(vectors)):
                    raise ValueError("力表与原子数不一致，未提取力。")
                result.update(force_vectors_au=vectors, atom_count=len(vectors))
                norms = [math.hypot(*v) for v in vectors]
                result["max_force_au"] = max(norms)
                result["values"].append(
                    {"label": "最大单原子力模", "value": max(norms), "unit": "Eh/bohr"}
                )
            except ValueError as exc:
                issues.append(f"无法核验原子力。{exc}")
        elif data.get("run_type") == "ENERGY_FORCE":
            issues.append("缺少原子力表，请核查 FORCE_EVAL / PRINT / FORCES ON 与输出文件。")
        else:
            warnings.append("日志未提供原子力。")
    if data.get("warnings"):
        warnings.append(f"CP2K 报告 {data['warnings']} 条警告，请查阅原文。")
    if not data["bases"] or not data["functionals"]:
        warnings.append("日志未充分列明泛函或轨道基组，请核对原始输入。")
    warnings.append(
        "单点 SCF 收敛不能证明几何最优或参数已收敛。比较前核对组分、赝势、基组、色散、晶胞与 k 点。"
    )
    status = "failed" if errors else "partial" if issues else "success"
    summary = "CP2K 单点 SCF 收敛，程序正常结束。"
    if errors or issues:
        summary = "CP2K " + ("失败。" if errors else "记录不完整。") + (errors or issues)[0]
    result.update(status=status, summary=summary, warnings=errors + issues + warnings)
    return result
