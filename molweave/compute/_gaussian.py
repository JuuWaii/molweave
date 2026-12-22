"""Read selected Gaussian printout records without interpreting input or archives."""

import math
import re

from ._common import EH_KJ, ELEMENTS, MAX_LOG, valid_id, value

_NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EDed][+-]?\d+)?"
_NORMAL = re.compile(r"^Normal termination of Gaussian(?:\s|$)", re.IGNORECASE)
_LINK = re.compile(r"^(?:--Link1--|Link1:\s*Proceeding|Entering Gaussian System)", re.IGNORECASE)
_ROUTE = re.compile(r"^#(?:[PpNnTt]?\s|[PpNnTt]?[a-zA-Z]+/)")
_SCF = re.compile(rf"^SCF Done:\s+E\(([\w+.-]+)\)\s*=\s*({_NUM})\s+A\.U\.", re.IGNORECASE)
_EXCITED = re.compile(
    rf"^Excited State\s+(\d+)\s*:.*?\s+({_NUM})\s+eV\s+({_NUM})\s+nm\s+f=\s*({_NUM})(?:\s|$)",
    re.IGNORECASE,
)
_ORIENT = re.compile(r"^(Standard|Input|Z-Matrix) orientation:\s*$", re.IGNORECASE)
_THERMO = {
    "Zero-point correction": "零点校正",
    "Thermal correction to Energy": "热能校正",
    "Thermal correction to Enthalpy": "焓校正",
    "Thermal correction to Gibbs Free Energy": "吉布斯自由能校正",
    "Sum of electronic and zero-point Energies": "电子能与零点能之和",
    "Sum of electronic and thermal Energies": "含热校正的内能",
    "Sum of electronic and thermal Enthalpies": "含热校正的焓",
    "Sum of electronic and thermal Free Energies": "含热校正的吉布斯自由能",
}
_ERRORS = {
    "error termination": "Gaussian 异常终止",
    "convergence failure": "自洽场或迭代收敛失败",
    "scf has not converged": "SCF 未收敛",
    "scf failed to converge": "SCF 未收敛",
    "scf not converged": "SCF 未收敛",
    "scf convergence failure": "SCF 未收敛",
    "scf is not converged": "SCF 未收敛",
    "convergence criterion not met": "未达到收敛判据",
    "optimization stopped": "优化中止",
    "number of steps exceeded": "优化步数超限",
    "error: segmentation": "进程内存访问异常",
    "erroneous write": "临时文件写入异常",
    "galloc:": "分配内存异常",
    "qperr": "输入路由语法异常",
}


def _number(token):
    if len(token) > 48 or not re.fullmatch(_NUM, token):
        raise ValueError
    n = float(token.replace("D", "E").replace("d", "e"))
    if (
        not math.isfinite(n)
        or abs(n) > 1e20
        or (n == 0 and re.search("[1-9]", re.split("[EeDd]", token)[0]))
    ):
        raise ValueError
    return n


def _is_route(line):
    return bool(_ROUTE.match(line)) and not line.upper().startswith("# OF ") and "\\" not in line


def _sections(lines):
    """Split at actual job boundaries. Never borrow a termination from another job."""
    start = None
    closed = routed = False
    for i, line in enumerate(lines):
        if not line:
            continue
        route = _is_route(line)
        if start is not None and (
            closed or (_LINK.match(line) and (routed or i > start + 1)) or (route and routed)
        ):
            yield start, lines[start:i]
            start = None
            closed = routed = False
        if start is None:
            start = i
        if route:
            routed = True
        if _NORMAL.match(line):
            closed = True
    if start is not None:
        yield start, lines[start:]


def _route(lines):
    for i, line in enumerate(lines):
        if not _is_route(line):
            continue
        text = line
        # Gaussian echoes long routes at fixed width, even in the middle of a word.
        for extra in lines[i + 1 : i + 17]:
            if not extra or extra.startswith("---") or len(line) < 68:
                break
            text += (" " if len(line) < 70 else "") + extra
            line = extra
        return text[:2048]
    return ""


def _geometry(lines, i):
    header = lines[i + 1 : i + 8]
    divisions = [j for j, text in enumerate(header) if text.startswith("-----")]
    if len(divisions) < 2 or not any("angstrom" in s.lower() for s in header[: divisions[1]]):
        raise ValueError
    atoms = []
    for j in range(i + 2 + divisions[1], len(lines)):
        if lines[j].startswith("-----") and atoms:
            return atoms
        cols = lines[j].split()
        if len(cols) not in (5, 6) or int(cols[0]) != len(atoms) + 1:
            raise ValueError
        z = int(cols[1])
        if not 0 < z < len(ELEMENTS) or len(atoms) >= 20000:
            raise ValueError
        xyz = [_number(k) for k in cols[-3:]]
        if any(abs(v) > 1e6 for v in xyz):
            raise ValueError
        atoms.append((ELEMENTS[z], *xyz))
    raise ValueError


def _modes(atoms):
    """Count unprojected vibrational degrees of freedom using an Å linearity tolerance."""
    if len(atoms) == 1:
        return 0
    first = atoms[0][1:]
    vectors = [[x - y for x, y in zip(a[1:], first)] for a in atoms[1:]]
    axis = max(vectors, key=lambda v: math.hypot(*v))
    size = math.hypot(*axis)
    if size == 0:
        raise ValueError
    for v in vectors:
        cross = [v[i - 1] * axis[i - 2] - v[i - 2] * axis[i - 1] for i in range(3)]
        if math.hypot(*cross) / size > 1e-4:
            return 3 * len(atoms) - 6
    return 3 * len(atoms) - 5


def _atom_table(lines, index, natoms, forces):
    start = index + (3 if forces else 2)
    rows = []
    for i in range(start, len(lines)):
        line = lines[i]
        if line.startswith("-----" if forces else "Sum of Mulliken"):
            if not rows or (natoms and len(rows) != natoms):
                raise ValueError
            return rows
        cols = line.split()
        if not cols or int(cols[0]) != len(rows) + 1 or len(rows) >= 20000:
            raise ValueError
        if forces and len(cols) == 5 and 0 < int(cols[1]) < len(ELEMENTS):
            rows.append([_number(x) for x in cols[2:]])
        elif not forces and len(cols) in (3, 4) and cols[1] in ELEMENTS:
            rows.append(_number(cols[2]))
        else:
            raise ValueError
    raise ValueError


def _step(lines, offset, next_freq, preceding_ts):
    route = _route(lines)
    lower = route.lower()
    opt = bool(re.search(r"\bopt(?:imize)?\b", lower))
    ts = opt and bool(re.search(r"\b(?:ts|qst[23])\b", lower))
    freq = bool(re.search(r"\bfreq(?:uencies)?\b", lower))
    irc = bool(re.search(r"\birc\b", lower))
    cp = bool(re.search(r"\bcounterpoise\b", lower))
    td = bool(re.search(r"\b(?:td|cis|tda)\b", lower))
    method_match = re.search(r"(?:^|\s)([\w+.\-(),=]+)/([\w+*.,()\-]+)", route)
    method, basis = method_match.groups() if method_match else ("", "")
    casscf = "casscf" in method.lower()
    mc_converged = False
    normal = any(_NORMAL.match(line) for line in lines)
    errors, issues, warnings, values = [], [], [], []
    evidence = {}
    result = {
        "method": method,
        "basis": basis,
        "values": values,
        "warnings": warnings,
        "normal_termination": normal,
        "evidence_lines": evidence,
    }
    energies, thermo, cp_data = {}, {}, {}
    modes, ir, raman, excited, nmr, directions = [], [], [], [], [], []
    orbitals = {}
    history = []
    tables = {}
    convergence = {}
    active = 0
    natoms = orient = None
    opt_done = irc_done = False
    irc_points = {}
    for i, line in enumerate(lines):
        if not line:
            continue
        ln = offset + i + 1
        low = line.lower()
        for key, reason in _ERRORS.items():
            if key in low and reason not in errors:
                errors.append(reason)
                evidence["error"] = ln
        if _NORMAL.match(line):
            evidence["termination"] = ln
        if low.startswith("optimization completed"):
            opt_done = True
            evidence["optimization"] = ln
        if low.startswith("reaction path calculation complete"):
            irc_done = True
            evidence["irc"] = ln
        if low.startswith(("maximum number of points", "maxpoints reached")) and irc:
            issues.append("IRC 达到点数上限，未证实抵达极小点。")
        if m := re.match(r"Calculation of (FORWARD|REVERSE) path complete", line, re.IGNORECASE):
            directions.append(m[1].lower())
        if m := re.match(r"Point Number:\s*(\d{1,6})\s+Path Number:\s*([12])\b", line, re.IGNORECASE):
            irc_points[m[2]] = max(int(m[1]), irc_points.get(m[2], 0))
        if _ORIENT.match(line):
            orient = i
        if low.startswith("center") and "forces (hartrees/bohr)" in low:
            tables["force_vectors_au"] = i
        if low in (
            "mulliken charges:",
            "mulliken atomic charges:",
            "mulliken charges and spin densities:",
        ):
            tables["mulliken_charges_e"] = i
        if not basis and (m := re.match(r"Standard basis:\s+([\w+*.,()\-]+)", line, re.IGNORECASE)):
            basis = m[1]
        try:
            if m := re.match(r"NAtoms=\s*(\d+)", line):
                natoms = int(m[1])
            if "charge" not in result and (
                m := re.match(r"Charge\s*=\s*([+-]?\d+)\s+Multiplicity\s*=\s*(\d+)", line)
            ):
                result["charge"], result["multiplicity"] = int(m[1]), int(m[2])
                if result["multiplicity"] < 1:
                    raise ValueError
            if low.startswith("scf done:"):
                energies.clear()
                m = _SCF.match(line)
                if not m:
                    raise ValueError
                energies = {"SCF": _number(m[2])}
                evidence["SCF"] = ln
                history.append(energies["SCF"])
                tables.clear()
                result["scf_method"] = m[1]
                orbitals.clear()
                excited.clear()
                if not method:
                    method = m[1]
            if casscf and (m := re.match(r"ITN=\s*\d+\s+MaxIt=\s*\d+\s+E=\s*(\S+)\s+DE=", line)):
                mc_converged = False
                energies["MCSCF"] = _number(m[1])
                evidence["MCSCF"] = ln
            if casscf and low.startswith("mcscf converged."):
                mc_converged = True
                evidence["MCSCF_convergence"] = ln
            if "\\" not in line and (
                m := re.search(
                    r"\b(EUMP2|E2\(MP2\)|CCSD\(T\)|E\(CORR\))\s*=\s*(\S+)", line, re.IGNORECASE
                )
            ):
                name = m[1].upper()
                energies[name] = _number(m[2])
                evidence[name] = ln
            if m := re.match(r"(Frequencies|IR Inten|Raman Activ)\s+--\s+(.*)$", line, re.IGNORECASE):
                nums = [_number(x) for x in m[2].split()]
                if not 1 <= len(nums) <= 3:
                    raise ValueError
                if low.startswith("frequencies"):
                    evidence.setdefault("frequencies", ln)
                    active = len(nums)
                    modes.extend(nums)
                else:
                    target = ir if low.startswith("ir ") else raman
                    if min(nums) < 0 or len(nums) != active or len(target) != len(modes) - active:
                        raise ValueError
                    target.extend(nums)
            if low.startswith("excited state ") and re.match(
                r"^Excited State\s+\d+\s*:", line, re.IGNORECASE
            ):
                m = _EXCITED.match(" ".join(line.split()))
                if not m:
                    raise ValueError
                state = int(m[1])
                ev, nm, f = map(_number, m.groups()[1:])
                if state == 1:
                    excited.clear()
                    evidence["excited_states"] = ln
                if state != len(excited) + 1 or min(ev, nm) <= 0 or f < 0:
                    raise ValueError
                excited.append(
                    {"state": state, "energy_ev": ev, "wavelength_nm": nm, "oscillator_strength": f}
                )
            if m := re.match(r"^(\d+)\s+([A-Z][a-z]?)\s+Isotropic\s*=\s*(\S+)", line):
                nmr.append({"atom": int(m[1]), "element": m[2], "shielding_ppm": _number(m[3])})
                evidence.setdefault("nmr", ln)
            if m := re.match(r"(Alpha|Beta)\s+(occ|virt)\. eigenvalues --(.*)$", line):
                nums = [_number(x) for x in re.sub(r"(?<=\d)-", " -", m[3]).split()]
                if not nums:
                    raise ValueError
                if m[2] == "occ":
                    orbitals[m[1] + " HOMO"] = nums[-1]
                else:
                    orbitals.setdefault(m[1] + " LUMO", nums[0])
            if (
                low.startswith("x=")
                and "tot=" in low
                and i
                and "dipole moment" in lines[i - 1].lower()
                and "debye" in lines[i - 1].lower()
            ):
                result["dipole_debye"] = _number(line.split()[-1])
                evidence["dipole"] = ln
            if (
                m := re.match(r"Isotropic polarizability for W=\s*(\S+)\s+(\S+)\s+Bohr\*\*3", line)
            ) and _number(m[1]) == 0:
                result["polarizability_bohr3"] = _number(m[2])
                evidence["polarizability"] = ln
            if m := re.match(r"(Maximum|RMS)\s+(Force|Displacement)\s+(\S+)\s+(\S+)\s+(YES|NO)", line):
                convergence[f"{m[1]} {m[2]}"] = {
                    "value": _number(m[3]),
                    "threshold": _number(m[4]),
                    "met": m[5] == "YES",
                    "unit": "Eh/bohr" if m[2] == "Force" else "bohr",
                }
            key, sep, raw = line.partition("=")
            if sep and key.strip() in _THERMO:
                label = _THERMO[key.strip()]
                thermo[label] = _number(raw.split()[0])
                evidence[label] = ln
            if m := re.match(
                r"Temperature\s+(\S+) Kelvin\.\s+Pressure\s+(\S+) Atm", line, re.IGNORECASE
            ):
                result["temperature_k"], result["pressure_atm"] = map(_number, m.groups())
            if m := re.match(
                r"(?:Counterpoise:?\s+)?(corrected energy|BSSE energy|sum of fragments)\s*=\s*(\S+)",
                line,
                re.IGNORECASE,
            ):
                cp = True
                cp_data[m[1].lower()] = _number(m[2])
                evidence["counterpoise"] = ln
        except (ValueError, IndexError):
            if "malformed" not in evidence:
                issues.append(f"第 {ln} 行数值或记录格式异常，未确认完整性。")
                evidence["malformed"] = ln
        if max(len(modes), len(excited), len(nmr), len(directions), len(issues)) > 20000:
            raise ValueError("单步记录过多，请分段导入。")

    result.update(method=method or "unknown", basis=basis or "unknown")
    if not normal:
        issues.append("缺少本步 Gaussian 正常终止标志。")
    if not basis:
        warnings.append("未识别基组，请查原始输入。")
    if "SCF" not in energies and not cp and not casscf:
        issues.append("缺少可识别的电子能记录。")
    if not cp and not irc:
        if "SCF" in energies:
            values.append(value("SCF 总能", energies["SCF"]))
            result["energy_eh"] = energies["SCF"]
        for key in ("EUMP2", "E2(MP2)", "E(CORR)", "CCSD(T)"):
            if key in energies:
                values.append(value(key, energies[key]))
        if casscf:
            if mc_converged and "MCSCF" in energies:
                result["energy_eh"] = energies["MCSCF"]
                values.append(value("CASSCF 收敛末次迭代能", energies["MCSCF"]))
                warnings.append("请核对活性空间和电子态选择。")
            else:
                issues.append("缺少明确的 MCSCF 收敛与末次迭代能量。")
        elif "mp2" in method.lower():
            if any(key in energies for key in ("EUMP2", "E2(MP2)")):
                result["energy_eh"] = energies.get("EUMP2", energies.get("E2(MP2)"))
            else:
                issues.append("未找到 MP2 末能量，SCF 仅为参考。")
        elif "ccsd" in method.lower():
            key = "CCSD(T)" if "ccsd(t" in method.lower() else "E(CORR)"
            if key in energies:
                result["energy_eh"] = energies[key]
            else:
                issues.append("缺少相应耦合簇能量。")
        if "dipole_debye" in result:
            values.append(value("偶极矩", result["dipole_debye"], "D"))
        if "polarizability_bohr3" in result:
            values.append(value("静态各向同性极化率", result["polarizability_bohr3"], "bohr³"))
        elif re.search(r"\bpolar\b", lower):
            issues.append("未识别静态各向同性极化率。")
        for label, energy in orbitals.items():
            values.append(value(label, energy))
    if cp:
        _counterpoise(result, cp_data, issues)
    if irc:
        result["irc"] = {
            "directions_completed": directions,
            "complete": irc_done,
            "last_point_by_path": irc_points,
            "endpoints_verified": False,
        }
        if not irc_done or not {"forward", "reverse"} <= set(directions):
            issues.append("未识别完整双向 IRC 路径。")
        if "SCF" in energies:
            values.append(value("末路径点 SCF 能", energies["SCF"]))
        warnings.append("需分别优化和鉴定双向端点并比对预期连接关系，日志终止不能验证 IRC 归属。")
    for label, val in thermo.items():
        values.append(value(label, val))
    if opt:
        result["optimization_converged"] = opt_done and not errors
        if convergence:
            result["optimization_criteria"] = convergence
        if opt_done and any(not c["met"] for c in convergence.values()):
            warnings.append("程序报告优化结束，但末次判据含 NO，请复核梯度和位移。")
        if 1 < len(history) <= 10000 and not cp:
            result["scf_history_eh"] = history
        if not opt_done:
            issues.append("未见 Optimization completed，不能确认优化收敛。")
    if orient is not None and not cp:
        try:
            atoms = _geometry(lines, orient)
            if natoms and len(atoms) != natoms:
                raise ValueError
            natoms = len(atoms)
            result["xyz"] = f"{natoms}\nGaussian last orientation (Angstrom)\n" + "".join(
                f"{el} {x:.10f} {y:.10f} {z:.10f}\n" for el, x, y, z in atoms
            )
            evidence["xyz"] = offset + orient + 1
            if modes:
                result["expected_modes"] = _modes(atoms)
        except ValueError:
            issues.append("最后一张坐标表不完整、含虚中心或单位未知，未采用此前几何。")
    if natoms:
        result["atom_count"] = natoms
    if not cp:
        for name, index in tables.items():
            try:
                result[name] = _atom_table(lines, index, natoms, name == "force_vectors_au")
                evidence[name] = offset + index + 1
            except ValueError:
                warnings.append(f"第 {offset + index + 1} 行起的原子数据表不完整，已略过该表。")
    if modes:
        result.update(frequencies=modes, imaginary_count=sum(n < 0 for n in modes))
        values.extend(
            [
                value("最低振动频率", min(modes), "cm⁻¹"),
                value("虚频数", result["imaginary_count"], "个"),
            ]
        )
        if "projected" in lower:
            warnings.append("投影振动的模式数与常规频率不同，请核对约束。")
        elif ("expected_modes" in result and len(modes) != result["expected_modes"]) or (
            natoms and len(modes) not in (3 * natoms - 6, 3 * natoms - 5)
        ):
            issues.append("振动模式数与几何或原子数不符，检查截断或约束。")
        for key, data in (("ir_intensities", ir), ("raman_activities", raman)):
            if data and len(data) == len(modes):
                result[key] = data
            elif data:
                issues.append("振动强度与频率不配对，已省略该组强度。")
        if "raman" in lower and "noraman" not in lower and not raman:
            issues.append("请求了 Raman，未找到活性数据。")
        if ts or preceding_ts:
            if result["imaginary_count"] != 1:
                issues.append("过渡态应有且仅有一个虚频，本步不符合。")
            else:
                warnings.append("仅有一个虚频，仍需核对振型和双向 IRC 端点，尚未验证过渡态。")
        elif result["imaginary_count"]:
            warnings.append("存在虚频，不能直接作为稳定极小点，须核对振型和几何。")
    elif (freq or ts) and not next_freq:
        issues.append("缺少振动频率，无法作驻点鉴定。")
    if excited:
        result["excited_states"] = excited
        values.extend(
            [
                value("首个激发态能量", excited[0]["energy_ev"], "eV"),
                value("首个激发态波长", excited[0]["wavelength_nm"], "nm"),
            ]
        )
    nstates = re.search(r"\bnstates\s*=\s*(\d{1,6})", lower)
    if td and (not excited or (nstates and len(excited) != int(nstates[1]))):
        issues.append("激发态数量不足或与请求不符。")
    if nmr:
        result["nmr"] = nmr
        values.append(value("首个核的各向同性屏蔽", nmr[0]["shielding_ppm"], "ppm"))
        warnings.append("核屏蔽常数需经参照物换算才能给出化学位移。")
    elif re.search(r"\bnmr\b", lower):
        issues.append("未找到 NMR 屏蔽常数。")
    warnings.extend(errors + issues)
    result["status"] = "failed" if errors or not evidence else "partial" if issues else "success"
    return result, ts


def _counterpoise(result, data, issues):
    # Gaussian's last SCF can belong to a single fragment. Only use CP summary energies.
    values = result["values"]
    if not {"corrected energy", "bsse energy", "sum of fragments"} <= data.keys():
        issues.append("CP 汇总不完整，末次片段 SCF 不能充当复合物能量。")
        return
    corrected, bsse = data["corrected energy"], data["bsse energy"]
    cp = corrected - data["sum of fragments"]
    result.update(
        energy_eh=corrected,
        interaction_kj_mol=(cp - bsse) * EH_KJ,
        interaction_cp_kj_mol=cp * EH_KJ,
        bsse_kj_mol=bsse * EH_KJ,
    )
    values.extend(
        [
            value("CP 校正后总能", corrected),
            value("BSSE", bsse),
            value("CP 校正相互作用能", cp * EH_KJ, "kJ/mol"),
        ]
    )


def parse_gaussian_log(text: str, *, system_id: str = "s1") -> dict:
    """Parse non-executable text. Top-level data describe only the last job."""
    valid_id(system_id)
    if not isinstance(text, str) or not text.strip() or "\0" in text:
        raise ValueError("请提供非空的 Gaussian 文本日志。")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_LOG or len(text.encode("utf-8")) > MAX_LOG or text.count("\n") > 500000:
        raise ValueError("日志过大，请分步导入。")
    lines = [line.strip() for line in text.lstrip("\ufeff").split("\n")]
    if any(len(line) > 32768 for line in lines):
        raise ValueError("日志行过长，请确认是 Gaussian 文本输出。")
    sections = list(_sections(lines))
    if not sections or len(sections) > 64:
        raise ValueError("请导入 1 至 64 个 Gaussian 作业步骤。")
    routes = [_route(part).lower() for _, part in sections]
    steps, previous_ts = [], False
    for i, (offset, part) in enumerate(sections):
        paired = i + 1 < len(sections) and bool(
            re.search(r"\bfreq\b", routes[i + 1])
            and ("geom=allcheck" in routes[i + 1] or sections[i + 1][1][0].lower().startswith("link1:"))
        )
        step, ts = _step(part, offset, paired, previous_ts)
        steps.append(step)
        previous_ts = ts and paired
    last = steps[-1]
    result = dict(last, engine="gaussian", system_id=system_id, step_count=len(steps))
    if len(steps) > 1:
        result["steps"] = steps
        result["warnings"] = [
            f"第 {i} 步：{w}" for i, step in enumerate(steps, 1) for w in step["warnings"]
        ]
        if any(step["status"] != "success" for step in steps) and last["status"] != "failed":
            result["status"] = "partial"
        result["warnings"].append("多步日志的汇总值仅来自末步，请逐步核对方法、结构及收敛。")
    label = {"success": "正常终止", "partial": "证据不完整", "failed": "失败或无法识别"}[
        result["status"]
    ]
    result["summary"] = f"Gaussian 共 {len(steps)} 步，{label}。"
    if "imaginary_count" in last:
        result["summary"] += (
            f"末步有 {len(last['frequencies'])} 个模式，{last['imaginary_count']} 个虚频。"
        )
    return result
