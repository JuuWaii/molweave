"""Validate a narrow projection of Compound metadata and one explicitly requested 3D record."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from . import __version__, molfile, molfile_import, storage
from . import pubchem_http as http
from .assistant._protocol import decode
from .chemistry.context import validate_scope
from .literature.query import _validate_terms
from .review_archive import review_zip

INVALID = "请只输入一个公开化合物名称（1–80 字）或一个 PubChem CID（1–9 位正整数）。不要提交结构、网址、路径、凭据或私有内容。"
NOT_FOUND = "未找到记录。PubChem 可能不识别该名称。请核实已知 CID、通用英文名，或改用本机 MOL / SDF。未翻译或转查其他来源。"
NO_MODEL = "未取得该 CID 的单个三维模型。请核对 CID 或使用已核实的本机 MOL / SDF。不会改取二维结构。"
_MISSING = "本条缺少可核对的单一小分子身份信息，暂不能下载三维模型。请核实 CID 或自行导入本机结构。"
_SCOPE = re.compile(
    r"蛋白|核酸|多肽|抗体|病毒|毒素|毒剂|炸药|爆炸物|生物武器|生物活性|致病|病菌|"
    r"protein|antibody|pathogen|peptide|bioweapon|toxin|explosive|\b(?:dna|rna|enzyme|virus|viral)\b",
    re.IGNORECASE,
)
_NAME = re.compile(r"[A-Za-z0-9\u3400-\u9fffα-ωΑ-Ωà-öø-ÿ'′() \[\]+,\-·]+")
# Exclude unlabelled structural notation as well as explicit "SMILES ...".
# This is only a backstop. The user must still check the exact public name.
_NOTATION = re.compile(r"(?:[A-Z][a-z]?+|[bcnops0-9+() \[\]-])+")
_FORMULA = re.compile(r"((?:[A-Z][a-z]?[0-9]{0,3})+)(?:([+-])([1-9][0-9]?)?)?")
_KEY = re.compile("[A-Z]{14}-[A-Z]{10}-[A-Z]")
_SMILES = re.compile(r"[A-Za-z0-9+\-=#@()/\\\[\].]+")
_MODEL = (
    "PubChem3D 提供模型构象，不能据此认定溶液构型、实验坐标或最低能结构。",
    "核对质子化、互变异构、立体、显式氢、总电荷和自旋多重度。净电荷与分子式不能确定电子态。",
)


def query(mode, text):
    if mode not in ("name", "cid") or not isinstance(text, str) or not 1 <= len(text) <= 80:
        raise ValueError(INVALID)
    if mode == "cid":
        if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
            raise ValueError(INVALID)
    else:
        if (
            text != text.strip()
            or not _NAME.fullmatch(text)
            or _KEY.fullmatch(text)
            or (
                _NOTATION.fullmatch(text)
                and all(t in molfile._ELEMENTS for t in re.findall("[A-Z][a-z]?", text))
            )
            or not re.search("[A-Za-z\u3400-\u9fff]", text)
            or _SCOPE.search(text)
            or re.search(
                r"(?i)token|password|passwd|api[ -]?key|secret|密钥|口令|密码|[a-f0-9]{32}", text
            )
            or re.search(r"[A-Za-z\u3400-\u9fff]{2},\s*[A-Za-z\u3400-\u9fff]{2}", text)
        ):
            raise ValueError(INVALID)
        try:
            _validate_terms([text], {}, ())
            validate_scope(text)
        except ValueError:
            raise ValueError(INVALID) from None
    return {"mode": mode, "query": text, "requests": http.identity_requests(mode, text)}


def _array(body, parent, child):
    try:
        if type(body) is not bytes or not 0 < len(body) <= http.MAX_JSON:
            raise http.BadReply
        reply = decode(body.decode("utf-8"))
        rows = reply[parent][child]
        if reply.keys() != {parent} or reply[parent].keys() != {child} or not isinstance(rows, list):
            raise http.BadReply
        return rows
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise http.BadReply from None


def _cid(value):
    if type(value) is not int or not 1 <= value <= 999_999_999:
        raise http.BadReply
    return value


def identifiers(body):
    ids = _array(body, "IdentifierList", "CID")
    if len(ids) > 8:
        raise ValueError("名称返回超过 8 个 CID。未取属性，请核实名称或改用单个 CID。")
    if len({_cid(v) for v in ids}) != len(ids):
        raise http.BadReply
    return ids


def _text(row, field, maximum, pattern=None):
    value = row.get(field)
    if value is None or value == "":
        return ""
    if (
        not isinstance(value, str)
        or len(value) > maximum
        or value != value.strip()
        or not value.isprintable()
        or any(c in value for c in "<>{}|`")
        or (pattern and not pattern.fullmatch(value))
    ):
        raise http.BadReply
    if field in ("SMILES", "ConnectivitySMILES") and (
        value[0] in "/\\." or value[-1] in "/\\." or ".." in value
    ):
        raise http.BadReply
    if field == "IUPACName":
        if re.search(r"(?i)[:/\\@;]|api[ _-]?key|token|password|bearer|sk-[a-z0-9]{12,}", value):
            raise http.BadReply
        validate_scope(value)
        if _SCOPE.search(value):
            raise ValueError("仅支持普通非生物物化小分子，请核对适用范围。")
    return value


def _composition(formula, charge):
    match = _FORMULA.fullmatch(formula)
    elements = Counter()
    if not match:
        return elements
    main, sign, n = match.groups()
    if sign and charge is not None and int(sign + (n or "1")) != charge:
        raise http.BadReply
    for symbol, count in re.findall(r"([A-Z][a-z]?)([0-9]*)", main):
        if symbol not in molfile._ELEMENTS or count.startswith("0") or symbol in elements:
            raise http.BadReply
        elements[symbol] = int(count or "1")
    return elements


def _row(raw):
    cid = _cid(raw.get("CID"))
    formula = _text(raw, "MolecularFormula", 192, _FORMULA)
    charge = raw.get("Charge")
    if charge is not None and (type(charge) is not int or abs(charge) > 99):
        raise http.BadReply
    elements = _composition(formula, charge)
    name = _text(raw, "IUPACName", 512)
    smiles = _text(raw, "SMILES", 512, _SMILES)
    plain = _text(raw, "ConnectivitySMILES", 512, _SMILES)
    key = _text(raw, "InChIKey", 27, _KEY)
    available = bool(elements and charge is not None and smiles and plain and key)
    warnings = []
    if not available:
        warnings.append(_MISSING)
    if (
        "." in smiles
        or "." in plain
        or sum(elements.values()) > 128
        or not elements.keys() <= {"H", "B", "C", "N", "O", "F", "Si", "P", "S", "Cl", "Br", "I"}
    ):
        available = False
        warnings.append("仅支持单片、最多 128 个显式原子的常规小分子（H B C N O F Si P S Cl Br I）。")
    if not name:
        warnings.append("未返回 IUPAC 名，请仔细核实 CID 和结构身份。")
    return {
        "cid": cid,
        "formula": formula,
        "charge": charge,
        "iupac_name": name,
        "smiles": smiles,
        "connectivity_smiles": plain,
        "inchikey": key,
        "available": available,
        "warnings": warnings,
    }


def identities(body, ids):
    rows = _array(body, "PropertyTable", "Properties")
    if len(rows) != len(ids) or any(not isinstance(row, dict) for row in rows):
        raise http.BadReply
    result = {_cid(row.get("CID")): _row(row) for row in rows}
    if result.keys() != set(ids):
        raise http.BadReply
    return [result[cid] for cid in ids]


def _properties(raw, cid):
    lines = raw.replace(b"\r\n", b"\n").decode("ascii").split("\n")
    if (
        len(lines) < 6
        or lines[0].strip() != str(cid)
        or lines[1][20:22] != "3D"
        or lines[2].strip()
        or len(lines[1]) > 100
        or not re.fullmatch(r"[-A-Za-z0-9 ._]+", lines[1])
    ):
        raise ValueError("SDF 标题 CID、文件头或明确的 3D 标识与本次请求不符。" + NO_MODEL)
    # The original attachment is kept intact. Never interpret arbitrary properties.
    props = {}
    current = None
    for line in lines[next(i for i, x in enumerate(lines) if x.rstrip() == "M  END") + 1 :]:
        if not line.strip():
            current = None
        elif line.startswith(">"):
            tag = re.fullmatch(r"> +<(PUBCHEM_[A-Z0-9_]{1,80})> *", line)
            if not tag or current or tag[1] in props:
                raise ValueError(NO_MODEL)
            current = tag[1]
            props[current] = []
        elif (
            current is None
            or not line.isprintable()
            or len(line) > 4096
            or re.search(r"(?i)[<>]|://|api[ _-]?key|token|password|bearer|sk-[a-z0-9]{12,}", line)
        ):
            raise ValueError(NO_MODEL)
        else:
            props[current].append(line.strip())
    types = props.get("PUBCHEM_COORDINATE_TYPE", [])
    if (
        props.get("PUBCHEM_COMPOUND_CID") != [str(cid)]
        or "2" not in types
        or "1" in types
        or any(not t.isdecimal() for t in types)
        or len(types) != len(set(types))
        or props.get("PUBCHEM_COMPONENT_COUNT", ["1"]) != ["1"]
        or props.get("PUBCHEM_ISOTOPIC_ATOM_COUNT", ["0"]) != ["0"]
    ):
        raise ValueError("SDF 中的 CID、三维坐标类型、组分数或同位素记录与所选身份不符。")
    return props


def structure(data, row):
    cid = row["cid"]
    if type(data) is not bytes or not 0 < len(data) <= http.MAX_SDF:
        raise http.BadReply
    if re.search(rb"[^ -~\r\n]|\r(?!\n)", data):
        raise ValueError("SDF 含控制符或不支持的编码。请改用已核实的本机 MOL / SDF。")
    try:
        info, records = molfile._split(data, "sdf")
        if len(records) != 1 or not records[0][1]:
            raise ValueError
        raw = records[0][0]
        block, marked = molfile._structure(raw, "sdf")
        version, atoms, bonds = molfile._parse(block)
        molfile._geometry(atoms, bonds, marked)
    except (molfile._Invalid, ValueError, IndexError, OverflowError):
        raise ValueError("需要一条完整、无重叠的显式三维 SDF，已拒绝二维、无效或截断的记录。") from None
    props = _properties(raw, cid)
    heavy = [str(sum(a.symbol != "H" for a in atoms))]
    if (
        not marked
        or version != "V2000"
        or not row["available"]
        or Counter(a.symbol for a in atoms) != _composition(row["formula"], row["charge"])
        or sum(a.charge for a in atoms) != row["charge"]
        or props.get("PUBCHEM_HEAVY_ATOM_COUNT", heavy) != heavy
    ):
        raise ValueError("SDF 类型、实际元素数、氢或原子形式电荷与选中身份不一致。")
    table = molfile.Chem.GetPeriodicTable()
    for bond in bonds:
        if not 1 <= bond.start <= len(atoms) or not 1 <= bond.end <= len(atoms):
            raise ValueError(NO_MODEL)
        a, b = atoms[bond.start - 1], atoms[bond.end - 1]
        size = table.GetRcovalent(a.symbol) + table.GetRcovalent(b.symbol)
        if not 0.5 * size <= math.dist(a.xyz, b.xyz) <= 1.55 * size:
            raise ValueError("显式键两端的三维距离异常，请核对结构是否断裂和坐标单位。")
    identity = {k: row[k] for k in ("smiles", "connectivity_smiles", "inchikey")}
    try:
        checked = molfile_import._result(data, info, records, 1, identity=identity)
    except RuntimeError:
        raise ValueError(
            "三维键表、显式氢、价态、立体或 InChIKey 未通过隔离核验。请检查本机安装或改用已核实的本机结构。"
        ) from None
    record = checked.record.model_dump()
    if record["fragment_count"] != 1 or checked.xyz != molfile._xyz(atoms):
        raise ValueError("结构含多个分片或原编号、坐标不一致。")
    sdf_sha = info["file_sha256"]
    xyz = checked.xyz.replace(
        "MolWeave XYZ (Angstrom)", f"PubChem CID {cid} | 3D model | Angstrom | SDF SHA-256={sdf_sha}", 1
    )
    record["xyz_sha256"] = hashlib.sha256(xyz.encode("ascii")).hexdigest()
    return {
        "cid": cid,
        "source_url": http.structure_url(cid),
        "sdf_sha256": sdf_sha,
        "xyz_sha256": record["xyz_sha256"],
        "xyz": xyz,
        "record": record,
        "warnings": list(_MODEL),
    }


def archive(view, row, sdf, timestamp):
    source = {
        "software": "MolWeave",
        "version": __version__,
        "provider": "PubChem PUG REST",
        "retrieved_at": timestamp,
        "identity": row,
        "source_url": view["source_url"],
        "sdf_sha256": view["sdf_sha256"],
        "xyz_sha256": view["xyz_sha256"],
        "record": view["record"],
        "method": molfile.METHOD,
        "rdkit_version": molfile.rdBase.rdkitVersion,
        "units": "angstrom",
        "warnings": view["warnings"],
    }
    guide = f"""机理谱 {__version__} · PubChem CID {row["cid"]} · 本机结构核对
structure.sdf 为请求 3D 返回的原始字节，含 PubChem 属性。structure.xyz 仅保留原顺序、元素和 Å 坐标。
source.json 含返回的身份、核对方式、UTC 取回时间及摘要，SHA256SUMS 可核对包内文件。请先确认分享权限。
{chr(10).join(_MODEL)}
未补氢，未重新嵌入、优化或指定电荷和自旋。XYZ 不携带键表、立体标志或属性。核对不等于验证来源真伪或使用许可。
数据来源 https://pubchem.ncbi.nlm.nih.gov/compound/{row["cid"]}
结构请求 {view["source_url"]}
接口 https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest
方法 https://pubmed.ncbi.nlm.nih.gov/29718389/ 及 https://doi.org/10.1186/1758-2946-3-32
软件许可只适用于软件。引用或再分发前请核实 PubChem 数据来源及相应授权。"""
    return review_zip(
        {
            "structure.sdf": sdf,
            "structure.xyz": view["xyz"].encode("ascii"),
            "source.json": storage.encode(source),
            "README.txt": guide.encode(),
        },
        "pubchem-3d",
        cid=row["cid"],
        sdf_sha256=view["sdf_sha256"],
        xyz_sha256=view["xyz_sha256"],
    )
