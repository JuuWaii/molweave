"""Compare CTAB records at their original indices after isolated single-record checks."""

from __future__ import annotations

import json
from hashlib import sha256

from . import __version__, molfile
from .attribution import SOURCE
from .storage import Conflict

METHOD = "molweave-sdf-group-v1"
WARNINGS = (
    "按原文件条号取帧，XYZ 使用 Å 和原坐标数字，未重排、补氢、对齐或优化。",
    "逐号核对显式图不能排除等价原子交换；请逐帧核对立体化学、成键、氢完整性和坐标单位。",
    "全部帧须对应同一非周期体系与电子态。构型顺序不代表时间、反应路径或布居。",
)


def fingerprint(value):
    """SHA-256 of sorted compact UTF-8 JSON. Array order always matters."""
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def _graph(block, version, atoms, bonds):
    # Only the two endpoint numbers on unmarked, non-dative bonds commute.
    # Input atom numbers never change. Dative bonds run from donor to acceptor.
    edges = []
    marked = any(a.stereo for a in atoms)
    for bond in bonds:
        a, b = bond.start, bond.end
        if bond.order != 9 and not bond.wedge and a > b:
            a, b = b, a
        edges.append({"a": a, "b": b, "order": bond.order, "wedge": bond.wedge})
        marked |= bool(bond.wedge)
    chiral = int(block[0][12:15].strip() or 0)
    if version == "V3000":
        chiral = int(block[2].split()[-1])
    return {
        "chiral_flag": chiral,
        "stereo_format": version if marked or chiral else "",
        "atoms": [
            {"element": a.symbol, "formal_charge": a.charge, "valence": a.valence, "parity": a.stereo}
            for a in atoms
        ],
        "bonds": sorted(edges, key=lambda b: (min(b["a"], b["b"]), max(b["a"], b["b"]))),
    }


def _difference(ref, current):
    if len(ref["atoms"]) != len(current["atoms"]):
        return "原子数"
    for i, (a, b) in enumerate(zip(ref["atoms"], current["atoms"], strict=True), 1):
        for key, label in (
            ("element", "元素或编号"),
            ("formal_charge", "形式电荷"),
            ("valence", "价态标记"),
            ("parity", "立体标记"),
        ):
            if a[key] != b[key]:
                return f"原子 {i} 的{label}"
    if len(ref["bonds"]) != len(current["bonds"]):
        return "显式键数"
    for a, b in zip(ref["bonds"], current["bonds"], strict=True):
        if a != b:
            pair = f"原子 {a['a']}–{a['b']} 的"
            if {a["a"], a["b"]} != {b["a"], b["b"]}:
                return pair + "连接关系或原子编号"
            if a["order"] != b["order"]:
                return pair + "键级或键型"
            if a["order"] == 9:
                return pair + "配位键方向"
            return pair + "楔形键标记或方向"
    if ref != current:
        return "手性标记或立体信息格式"
    return ""


def assemble(info, records, rows, positions):
    """Re-read bounded ASCII columns only. No native file reader or coordinate formatting."""
    frames, mapping, notes = [], [], []
    reference = None
    for index, position in enumerate(positions, 1):
        prefix = f"原第 {position} 条："
        if position > len(records):
            raise ValueError(prefix + "超出文件内的记录数。")
        row = rows[position - 1]
        if not row.valid:
            raise ValueError(prefix + row.error)
        if row.atom_count < 2:
            raise ValueError(prefix + "构型统计至少需要两个原子。")
        try:
            block, _ = molfile._structure(records[position - 1][0], "sdf")
            version, atoms, bonds = molfile._parse(block)
        except molfile._Invalid:
            raise Conflict(prefix + "结构与预览不一致。") from None
        xyz = molfile._xyz(atoms)
        if (
            row.version != version
            or row.xyz_sha256 != sha256(xyz.encode("ascii")).hexdigest()
            or row.atom_count != len(atoms)
            or row.bond_count != len(bonds)
            or row.formal_charge != sum(a.charge for a in atoms)
        ):
            raise Conflict(prefix + "结构与预览不一致。")
        current = _graph(block, version, atoms, bonds)
        if version == "V3000" and int(block[0][12:15].strip() or 0) and not current["chiral_flag"]:
            raise ValueError(prefix + "外层手性标记与 V3000 COUNTS 不一致，请核对原件。")
        if reference is None:
            reference = current
        elif issue := _difference(reference, current):
            raise ValueError(prefix + f"{issue}与首帧（原第 {positions[0]} 条）不同，未组帧。")
        frames.append({"frame": index, "position": position, "xyz": xyz})
        mapping.append(
            {
                "frame": index,
                "position": position,
                "version": version,
                "record_sha256": row.record_sha256,
                "xyz_sha256": row.xyz_sha256,
            }
        )
        notes.extend(row.warnings)
    if len({m["xyz_sha256"] for m in mapping}) < len(mapping):
        notes.append("有原条号不同但 XYZ 完全相同的帧，已按原选择保留，请核对重复构型。")
    first = rows[positions[0] - 1]
    receipt = {
        **info,
        "method": METHOD,
        "software": "MolWeave",
        "version": __version__,
        "source": SOURCE,
        "units": "angstrom",
        "frame_count": len(mapping),
        "atom_count": first.atom_count,
        "bond_count": first.bond_count,
        "fragment_count": first.fragment_count,
        "formula": first.formula,
        "formal_charge": first.formal_charge,
        "graph": reference,
        "graph_sha256": fingerprint(reference),
        "xyz_sha256": sha256(xyz_bytes(frames)).hexdigest(),
        "frames": mapping,
        "warnings": list(dict.fromkeys((*WARNINGS, *notes))),
    }
    return {"frames": frames, "receipt": receipt}


def xyz_bytes(frames):
    return "".join(f["xyz"] for f in frames).encode("ascii")


def example():
    """Fixed ethanol teaching geometries. RDKit seed 43, C1-C2-O3-H9 set by hand."""
    hydrogen = (
        "    1.3105   -1.4069    0.5303",
        "    1.3511   -0.9401   -1.0006",
        "    2.3156   -0.2477    0.0733",
    )
    return "".join(
        f"""MolWeave ethanol {i}
     RDKit          3D
Teaching coordinates in angstrom. Not optimized.
  9  8  0  0  0  0  0  0  0  0999 V2000
   -0.9730   -0.2168   -0.0046 C   0  0
    0.4244    0.3372    0.2014 C   0  0
    1.3941   -0.6069   -0.0607 O   0  0
   -1.0023   -1.0561   -0.7270 H   0  0
   -1.6018    0.6487   -0.3219 H   0  0
   -1.2747   -0.6107    0.9947 H   0  0
    0.5874    1.2450   -0.4284 H   0  0
    0.5597    0.6759    1.2544 H   0  0
{xyz} H   0  0
  1  2  1  0
  2  3  1  0
  1  4  1  0
  1  5  1  0
  1  6  1  0
  2  7  1  0
  2  8  1  0
  3  9  1  0
M  END
$$$$
"""
        for i, xyz in enumerate(hydrogen, 1)
    ).encode("ascii")
