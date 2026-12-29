"""Read one ordinary gas-phase Gaussian 09 RRHO section. No original lines leave this reader."""

from __future__ import annotations

import re

from . import _g09_pair as pair
from . import _g09_vibrations as vibrations


class InvalidThermo(ValueError):
    """Only fixed diagnostics and validated row numbers are suitable for display."""


def require(ok, reason, line=None):
    if not ok:
        where = f"第 {line} 行附近，" if line else ""
        raise InvalidThermo(where + reason)


_TERMS = (
    ("zpe", "零点能 ZPE", "Zero-point correction", "zero-point Energies"),
    ("e", "内能 E", "Thermal correction to Energy", "thermal Energies"),
    ("h", "焓 H", "Thermal correction to Enthalpy", "thermal Enthalpies"),
    ("g", "吉布斯自由能 G", "Thermal correction to Gibbs Free Energy", "thermal Free Energies"),
)
_COMPONENTS = (
    ("total", "总计", "Total"),
    ("electronic", "电子", "Electronic"),
    ("translation", "平动", "Translational"),
    ("rotation", "转动", "Rotational"),
    ("vibration", "振动", "Vibrational"),
)
# Bounded regular expressions on stripped individual lines, with no catch-all fields.
_TEMP = re.compile(
    r"Temperature ([0-9]{1,4}\.[0-9]{3,6}) Kelvin\. Pressure ([0-9]{1,3}\.[0-9]{5,8}) Atm\.",
    re.ASCII | re.IGNORECASE,
)
_SYM = re.compile(
    r"Rotational symmetry number ([1-9][0-9]{0,2}(?:\.0{0,5})?)", re.ASCII | re.IGNORECASE
)
_TERM = r"([+-]?[0-9]{1,8}\.[0-9]{6,12})"
_COLUMN = r"([+-]?[0-9]{1,6}\.[0-9]{3,8})"
_COMPONENT = re.compile(
    r"(?i)^(Total|Electronic|Translational|Rotational|Vibrational) (?=[-+.0-9*]|nan\b|inf\b)"
)
_SPECIAL = re.compile(
    r"(?i)\b(?:anharmonic(?:ity)?|hindered[ -]?(?:rotors?|rotation)|quasi[ -]?(?:harmonic|rrho)|qrrho|"
    r"readisotopes|readfc|isotopically substituted|counterpoise|solvation model|"
    r"frequenc(?:y|ies) scal\w*|scal(?:e|ing|ed) (?:factors?|frequenc\w*)|"
    r"imaginary frequenc\w*|vibrational scaling|(?:freq)?scale(?=\s*=))\b"
)
# Signatures besides the mandatory rows are checked if actually printed.
_INDEX = re.compile(
    r"^(?:(?P<section>-+ Thermochemistry -+)|(?P<temp>Temperature\b|Pressure\b)|"
    r"(?P<sym>Rotational symmetry\b)|"
    r"(?P<terms>Zero[- ]point correction\b|Thermal correction\b|Sum of electronic\b)|"
    r"(?P<header>E ?\(Thermal\))|(?P<units>kcal/mol\b)|"
    r"(?P<zpe>Zero[- ]point vibrational energy\b)|(?P<kcal>[+\-0-9.]+ \(kcal/mol\))|"
    r"(?P<rt>Rotational temperatures?\b)|(?P<vt>Vibrational temperatures?\b)|"
    r"(?P<single>Vibration [0-9]+\b)|(?P<partition>Q Log10\(Q\) Ln\(Q\)))",
    re.ASCII | re.IGNORECASE,
)


def _index(lines):
    index = {key: [] for key in _INDEX.groupindex}
    for i, s in enumerate(lines):
        m = _INDEX.match(s)
        if m:
            index[m.lastgroup].append(i)
        if _SPECIAL.search(s):
            raise InvalidThermo(
                f"第 {i + 1} 行附近有特殊模型、缩放或虚频提示。只核对普通未缩放谐振结果。"
            )
    for k, label in (
        ("section", "Thermochemistry 段"),
        ("temp", "温度与压力"),
        ("sym", "转动对称数"),
        ("header", "E (Thermal) 表头"),
        ("units", "热量表单位"),
    ):
        require(len(index[k]) == 1, f"需要唯一完整的{label}，请检查截断、拼接或重复。")
    for k in ("rt", "vt", "zpe", "kcal", "partition"):
        require(len(index[k]) <= 1, "额外热化学表或重复记录，请只选一份单作业输出。")
    require(len(index["terms"]) == 8, "需要四条校正及四条对应总量，不能缺项、重复或拼接。")
    return index


def reading(token, i):
    return {"printed": token, "line": i + 1, "value": float(token)}


def _terms(lines, rows):
    terms = []
    for j, (key, label, first, last) in enumerate(_TERMS):
        item = {"key": key, "label": label}
        for col, i, text in (
            ("correction", rows[j], first),
            ("total", rows[j + 4], "Sum of electronic and " + last),
        ):
            unit = r" \(Hartree/Particle\)" if j == 0 and col == "correction" else ""
            match = re.fullmatch(
                re.escape(text) + r" ?= ?" + _TERM + unit, lines[i], re.ASCII | re.IGNORECASE
            )
            require(match, f"{label}的校正或总量缺失、错位，或 Hartree 单位与打印精度不符。", i + 1)
            item[col] = reading(match[1], i)
        terms.append(item)
    return terms


def _cols(lines, i, name):
    m = re.fullmatch(
        re.escape(name) + " " + " ".join([_COLUMN] * 3), lines[i], re.IGNORECASE | re.ASCII
    )
    require(m, "热化学表须按原序给出能量、定容热容和熵三个数值，检查列宽、缺项与精度。", i + 1)
    return {k: reading(t, i) for k, t in zip(("energy", "cv", "entropy"), m.groups(), strict=True)}


def _components(lines, index, end, n):
    head = index["header"][0]
    units = index["units"][0]
    require(
        lines[head].lower() == "e (thermal) cv s"
        and lines[units].lower() == "kcal/mol cal/mol-kelvin cal/mol-kelvin"
        and units == head + 1,
        "需原表 E (Thermal) / CV / S 及 kcal/mol、cal/(mol·K)、cal/(mol·K) 单位。",
        head + 1,
    )
    last = units + 5
    stop = next(iter(index["partition"]), end)
    require(last < stop <= end, "能量、热容和熵表被截断或出现在错误位置。")
    # A subsequent Q / Log10(Q) / Ln(Q) table repeats names using
    # D-exponents. Never read those partition functions as thermal rows.
    for i, s in enumerate(lines):
        if units < i <= last or not _COMPONENT.match(s):
            continue
        if i > stop and re.match(r"^[A-Za-z]+ [+-]?[0-9]+\.[0-9]+[DE][+-][0-9]+ ", s):
            continue
        require(False, "发现重复、错位或不明的热化学分项，无法唯一核对。", i + 1)
    components = [
        {"key": k, "label": lb, "line": j + 1, **_cols(lines, j, name)}
        for j, (k, lb, name) in enumerate(_COMPONENTS, units + 1)
    ]
    partial = []
    require(len(index["single"]) <= n, "逐振型热量行多于实际振型。")
    for k, i in enumerate(index["single"], 1):
        require(i == last + k and i < stop, "逐振型热量行重复或错位。", i + 1)
        partial.append(_cols(lines, i, f"Vibration {k}"))
    # The next labeled numeric block, if present, must not add an
    # unexplained sixth thermal component. Blank lines and ordinary footer
    # text are harmless. The Q partition table has its own header.
    for j in range(last + 1 + len(partial), stop):
        require(
            not re.fullmatch(r"[a-zA-Z][a-zA-Z -]{0,50} " + " ".join([_COLUMN] * 3), lines[j]),
            "出现额外的热化学分项，请核对模型和输出格式。",
            j + 1,
        )
    return components, partial


def _temperatures(lines, index, start, stop, n, linear):
    rot = []
    if index["rt"]:
        i = index["rt"][0]
        m = re.fullmatch(
            r"Rotational temperatures? \(Kelvin\) (.+)", lines[i], re.IGNORECASE | re.ASCII
        )
        require(start < i < stop and m, "转动温度格式或次序不符。", i + 1)
        numbers = m[1].split()
        require(
            len(numbers) == (1 if linear else 3)
            and all(re.fullmatch(r"[0-9]{1,6}\.[0-9]{4,8}", v) for v in numbers),
            "转动温度的个数或精度与结构不符。",
            i + 1,
        )
        rot = [reading(v, i) for v in numbers]
    vib = []
    if index["vt"]:
        i = index["vt"][0]
        require(start < i < stop, "振动温度与校正段次序不符。", i + 1)
        m = re.fullmatch(r"Vibrational temperatures?: (.+)", lines[i], re.ASCII | re.IGNORECASE)
        require(m, "振动温度表头不完整。", i + 1)
        kelvin = False
        for j in range(i, stop):
            tokens = (m[1] if i == j else lines[j]).split()
            if tokens and tokens[0].lower() == "(kelvin)":
                require(not kelvin, "振动温度单位重复。", j + 1)
                kelvin = True
                tokens = tokens[1:]
            for v in tokens:
                require(
                    len(vib) < n and re.fullmatch(r"[0-9]{1,6}\.[0-9]{2,6}", v),
                    "振动温度数量、精度或列不符。",
                    j + 1,
                )
                vib.append(reading(v, j))
        require(kelvin and len(vib) == n, "振动温度须含 Kelvin 单位并逐项对应所有振型。", i + 1)
    return rot, vib


def _other_zpe(lines, index, start, stop):
    if not index["zpe"] and not index["kcal"]:
        return []
    require(index["zpe"] and index["kcal"], "J/mol 和 kcal/mol 零点能重复打印行不全。")
    i, j = index["zpe"][0], index["kcal"][0]
    first = re.fullmatch(
        r"Zero-point vibrational energy ([0-9]{1,10}\.[0-9]{1,7}) \(Joules/Mol\)",
        lines[i],
        re.IGNORECASE | re.ASCII,
    )
    second = re.fullmatch(r"([0-9]{1,8}\.[0-9]{4,8}) \(Kcal/Mol\)", lines[j], re.IGNORECASE | re.ASCII)
    require(
        start < i < j < stop and i + 1 == j and first and second,
        "零点能的重复打印单位、次序或精度不符。",
        i + 1,
    )
    return [reading(first[1], i), reading(second[1], j)]


def _archive(lines):
    # The vibration reader already validated this optional record's envelope.
    i = next((j for j, s in enumerate(lines) if s.startswith(("1\\1\\", "1|1|"))), None)
    if i is None:
        return {}
    j = next(j for j in range(i, len(lines)) if lines[j].endswith("@"))
    sep = lines[i][1]
    fields = "".join(lines[i : j + 1]).split(sep * 2, 4)[4].split(sep)
    result = {}
    for key in ("ZeroPoint", "Thermal"):
        matches = [s.partition("=")[2] for s in fields if s.lower().startswith(key.lower() + "=")]
        if matches:
            require(
                len(matches) == 1 and re.fullmatch(r"[+-]?[0-9]{1,8}\.[0-9]{6,14}", matches[0]),
                "末尾归档的热校正缺失、重复或格式异常。",
                i + 1,
            )
            result[key] = reading(matches[0], i)
    return result


def _modes(lines, original):
    counts = {}
    modes = []
    for row in original["modes"]:
        i = row["line"] - 1
        pos = counts.get(i, 0)
        counts[i] = pos + 1
        token = lines[i].partition("--")[2].split()[pos]
        nu = row["frequency_cm1"]
        require(nu > 0, "存在虚频或零波数。请回振动页查看位移，不将这份表作全正频谐振核对。", i + 1)
        modes.append(
            {
                "index": row["index"],
                "frequency_cm1": nu,
                "frequency_printed": token,
                "line": i + 1,
                "low": nu < 100,
            }
        )
    return modes


def read(raw):
    # Full independent Freq validator, including archive and SCF checks.
    source, orig = pair._read(pair._freq, raw, "Freq")
    return read_rows(vibrations._input(raw), source, orig)


def read_rows(raw_lines, source, orig):
    """Audit only the frequency section of an already verified job."""
    require(
        source["method"] in vibrations._METHODS
        and source["scf_method"] == "R" + source["method"]
        and source["multiplicity"] == 1,
        "仅支持常规受限 HF 或所列 DFT 的气相闭壳层单重态。",
    )
    require(
        len(source["energy_printed"].partition(".")[2]) >= 6,
        "SCF Done 需至少六位小数，无法按当前精度核对。",
    )
    modes = _modes(raw_lines, orig)
    lines = [" ".join(line.split()) for line in raw_lines]
    index = _index(lines)
    section = index["section"][0]
    temp = index["temp"][0]
    sym = index["sym"][0]
    rows = index["terms"]
    mass = [
        (i, s.split()[-1])
        for i, s in enumerate(lines)
        if s.startswith("Atom ") and "has atomic number" in s
    ]
    end = source["termination_line"] - 1
    require(
        section < temp < mass[0][0] <= mass[-1][0] < sym < rows[0]
        and rows[-1] < index["header"][0] < end
        and rows == list(range(rows[0], rows[0] + 8)),
        "温压、原子质量、转动对称数、四组校正与分项表须按原次序完整出现。",
    )
    tp = _TEMP.fullmatch(lines[temp])
    require(tp, "需要同一行的 Temperature（Kelvin）和 Pressure（Atm），至少三位和五位小数。", temp + 1)
    require(
        10 <= float(tp[1]) <= 3000 and 0.01 <= float(tp[2]) <= 100,
        "支持范围为 10–3000 K、0.01–100 atm。",
        temp + 1,
    )
    sm = _SYM.fullmatch(lines[sym])
    require(sm and float(sm[1]) <= 200, "转动对称数应为 1–200 的正整数。", sym + 1)
    terms = _terms(lines, rows)
    components, partial = _components(lines, index, end, len(modes))
    rot, vib = _temperatures(lines, index, sym, rows[0], len(modes), orig["linear"])
    extra = _other_zpe(lines, index, sym, rows[0])
    out = {
        k: source[k]
        for k in (
            "source_sha256",
            "synthetic",
            "revision",
            "method",
            "scf_method",
            "basis",
            "charge",
            "multiplicity",
            "atom_count",
            "orientation_line",
            "route_line",
            "charge_line",
            "basis_line",
            "termination_line",
            "settings",
        )
    }
    out.update(
        linear=orig["linear"],
        thermo_line=section + 1,
        frequency_line=orig["frequency_line"],
        scf=reading(source["energy_printed"], source["scf_line"] - 1),
        temperature=reading(tp[1], temp),
        pressure=reading(tp[2], temp),
        symmetry=reading(sm[1], sym),
        terms=terms,
        components=components,
        modes=modes,
        mode_count=len(modes),
        low_count=orig["low_count"],
    )
    # Preserve a pointer to the common low-mode warning, not the source text.
    out["vibration_warning_line"] = next(
        (
            j + 1
            for j in range(section, rows[0])
            if re.match(r"(?i)warning *-+ *explicit consideration", lines[j])
        ),
        None,
    )
    aux = {
        "rot": rot,
        "vib": vib,
        "partial": partial,
        "zpe": extra,
        "mass": [reading(t, i) for i, t in mass],
        "packed": _archive(raw_lines),
        "xyz": source["xyz"],
    }
    return out, aux
