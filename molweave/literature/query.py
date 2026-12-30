"""Local search vocabulary, disclosure and validation. No network or raw structure export."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from ..chemistry.surface import public_topics
from .journal import journal_filter
from .online import DOMESTIC_SOURCES, METHODS, TOPICS, UPSTREAMS, endpoint, parameters, query_suffix

SOURCES = tuple(UPSTREAMS)

# Match longer names first. A known name may generate a public term, but a
# free-form project title, structure text or internal sample name never does.
_SYSTEMS = {
    "water dimer": ("水二聚体", "水二聚", "二聚水", "(H2O)2"),
    "water cluster": ("水簇", "水团簇"),
    "methyl radical": ("甲基自由基",),
    "diglyme": ("二甘醇二甲醚", "二乙二醇二甲醚", "双甘醇二甲醚", "diethylene glycol dimethyl ether"),
    "glyme": ("乙二醇二甲醚", "1,2-dimethoxyethane"),
    "lithium ion": ("锂离子", "Li+", "lithium-ion"),
    "sodium ion": ("钠离子", "Na+"),
    "lithium salt": ("锂盐",),
    "lithium chloride": ("氯化锂", "LiCl"),
    "LiTFSI": ("双三氟甲基磺酰亚胺锂", "双三氟甲烷磺酰亚胺锂"),
    "LiPF6": ("六氟磷酸锂",),
    "LiFePO4": ("磷酸铁锂",),
    "LiCoO2": ("钴酸锂",),
    "lithium acetate": ("乙酸锂", "醋酸锂"),
    "lithium": ("金属锂",),
    "polyether": ("聚醚",),
    "lithium sulfur battery": ("锂硫电池",),
    "electrolyte": ("电解液", "电解质"),
    "ethylene carbonate": ("碳酸乙烯酯",),
    "dimethyl carbonate": ("碳酸二甲酯",),
    "carbon dioxide": ("二氧化碳", "CO2"),
    "carbon monoxide": ("一氧化碳",),
    "water": ("水分子", "水溶液", "H2O"),
    "methanol": ("甲醇",),
    "ethanol": ("乙醇",),
    "acetone": ("丙酮",),
    "propan-1-ol": ("正丙醇",),
    "isopropanol": ("异丙醇",),
    "acetonitrile": ("乙腈",),
    "dimethyl sulfoxide": ("二甲基亚砜", "DMSO"),
    "tetrahydrofuran": ("四氢呋喃", "THF"),
    "ethyl acetate": ("乙酸乙酯",),
    "acetic acid": ("乙酸", "醋酸"),
    "formic acid": ("甲酸",),
    "acetate": ("醋酸根", "乙酸根"),
    "citric acid": ("柠檬酸",),
    "squaric acid": ("方酸",),
    "methane": ("甲烷",),
    "ethane": ("乙烷",),
    "propane": ("丙烷",),
    "isobutane": ("异丁烷",),
    "butane": ("正丁烷", "丁烷", "n-butane"),
    "cyclohexane": ("环己烷",),
    "ethylene": ("乙烯",),
    "benzene dimer": ("苯二聚体",),
    "styrene": ("苯乙烯",),
    "chlorobenzene": ("氯苯",),
    "p-chlorophenol": ("对氯苯酚", "4-chlorophenol"),
    "benzoic acid": ("苯甲酸",),
    "terephthalic acid": ("对苯二甲酸",),
    "benzene": ("苯分子",),
    "toluene": ("甲苯",),
    "p-nitrophenol": ("对硝基苯酚", "4-nitrophenol"),
    "phenol": ("苯酚",),
    "aniline": ("苯胺",),
    "naphthalene": ("萘分子",),
    "pyrene dimer": ("芘二聚体",),
    "anthracene": ("蒽分子",),
    "caffeine": ("咖啡因",),
    "aspirin": ("阿司匹林", "乙酰水杨酸"),
    "urea": ("尿素",),
    "ammonia": ("氨分子", "NH3"),
    "ammonium": ("铵离子",),
    "sodium chloride": ("氯化钠", "NaCl"),
    "polyethylene glycol": ("聚乙二醇", "PEG"),
    "polyethylene oxide": ("聚氧化乙烯", "聚环氧乙烷", "PEO"),
    "polyethylene": ("聚乙烯",),
    "polyvinyl chloride": ("聚氯乙烯", "PVC"),
    "polyethylene terephthalate": ("聚对苯二甲酸乙二醇酯", "PET"),
    "polylactic acid": ("聚乳酸", "PLA"),
    "polypropylene": ("聚丙烯",),
    "PMMA": ("聚甲基丙烯酸甲酯", "有机玻璃", "poly(methyl methacrylate)"),
    "polystyrene": ("聚苯乙烯",),
    "polyurethane": ("聚氨酯",),
    "conjugated polymer": (
        "共轭高分子",
        "共轭聚合物",
        "conjugated polymers",
        "conjugated macromolecule",
    ),
    "cellulose": ("纤维素",),
    "graphene oxide": ("氧化石墨烯",),
    "graphene": ("石墨烯",),
    "graphite": ("石墨",),
    "carbon nanotube": ("碳纳米管",),
    "silicon": ("金刚石型硅", "晶体硅", "硅晶体", "单晶硅"),
    "silica": ("二氧化硅", "SiO2"),
    "alumina": ("氧化铝", "Al2O3"),
    "titanium dioxide": ("二氧化钛", "TiO2"),
    "zinc oxide": ("氧化锌", "ZnO"),
    "indium oxide": ("氧化铟", "In2O3"),
    "tungsten trioxide": ("三氧化钨", "WO3"),
    "metal oxide": ("金属氧化物", "metal oxides"),
    "boron nitride": ("氮化硼",),
    "molybdenum disulfide": ("二硫化钼", "MoS2"),
    "copper surface": ("铜表面", "铜晶面"),
    "iron complex": ("铁配合物", "铁络合物"),
    "iron(II)": ("铁(II)", "二价铁", "亚铁配合物", "亚铁络合物", "Fe(II)", "ferrous complex"),
    "iron(III)": ("铁(III)", "三价铁", "Fe(III)", "ferric complex"),
    "six-coordinate": ("六配位", "六配位的", "six coordinate", "hexacoordinate"),
    "copper zinc": (
        "铜锌",
        "锌铜",
        "铜-锌",
        "Cu-Zn",
        "CuZn",
        "Cu/Zn",
        "Cu(II)-Zn(II)",
        "copper-zinc",
        "zinc-copper",
    ),
    "binuclear complex": (
        "双核配合物",
        "双核络合物",
        "binuclear complexes",
        "dinuclear complex",
        "dinuclear complexes",
    ),
    "copper complex": ("铜配合物",),
    "zinc complex": ("锌配合物",),
    "metal organic framework": ("金属有机框架", "金属有机骨架", "MOF"),
    "zeolite": ("沸石",),
    "perovskite": ("钙钛矿",),
    "organic thin film": ("有机薄膜",),
    "fullerene": ("富勒烯",),
}
_EXACT = {
    "水": "water",
    "苯": "benzene",
    "蒽": "anthracene",
    "芘": "pyrene",
    "萘": "naphthalene",
    "硅": "silicon",
    "铜": "copper",
    "金": "gold",
    "银": "silver",
    "铂": "platinum",
    "铁": "iron",
    "氨": "ammonia",
    "锂": "lithium",
    "氮气": "nitrogen",
    "氢气": "hydrogen",
}
_DEFECTS = {
    "oxygen vacancy": ("氧空位", "氧缺位", "oxygen vacancies"),
    "aluminum doping": (
        "铝掺杂",
        "掺铝",
        "Al 掺杂",
        "Al掺杂",
        "Al-doped",
        "aluminium-doped",
        "aluminum-doped",
    ),
    "doping": ("掺杂", "doped", "dopant"),
    "carrier concentration": ("载流子浓度", "载流子密度", "carrier density"),
}
# Specific mechanisms precede broad plan keywords such as "electronic structure".
_MECHANISMS = {
    "lithium coordination": ("锂离子配位", "聚醚对锂离子的配位", "锂配位"),
    "coordination": ("配位",),
    "spin crossover": ("自旋交叉", "自旋态交叉"),
    "spin state": ("高自旋", "低自旋", "自旋态", "high-spin", "low-spin"),
    "magnetic exchange": ("磁交换", "交换耦合", "exchange coupling"),
    "ion pair dissociation": ("离子对解离", "ion-pair dissociation"),
    "conjugation length": ("共轭长度",),
    "excited state": ("激发态",),
    "cis-trans isomerization": ("顺反异构化", "顺反异构", "cis-trans isomerisation"),
    "keto-enol tautomerism": ("酮烯醇互变", "酮-烯醇互变"),
    "proton transfer": ("质子转移",),
    "electron transfer": ("电子转移",),
    "charge transfer": ("电荷转移",),
    "hydrogen bonding": ("氢键", "hydrogen bond"),
    "pi stacking": ("π-π", "π–π", "堆积", "π stacking"),
    "adsorption": ("吸附",),
    "conformational analysis": ("构象", "conformer"),
    "kinetic isotope effect": ("同位素效应",),
    "transition state": ("过渡态", "反应势垒"),
    "intrinsic reaction coordinate": ("IRC",),
    "infrared spectroscopy": ("红外", "IR spectroscopy"),
    "Raman spectroscopy": ("拉曼",),
    "fluorescence": ("发光", "荧光"),
    "NMR": ("核磁",),
    "pKa": ("酸度", "酸碱解离", "去质子化"),
    "solvation free energy": ("溶剂化自由能",),
    "redox potential": ("氧化还原电位",),
    "radial distribution function": ("径向分布函数", "RDF"),
    "glass transition": ("玻璃化",),
    "ionic conductivity": ("电导率", "离子传输"),
    "wettability": ("润湿", "接触角"),
    "defect formation energy": ("缺陷形成能",),
    "band structure": ("能带",),
    "electronic structure": ("电子性质", "电子结构"),
    "frontier molecular orbitals": ("前线轨道", "HOMO", "LUMO"),
    "spin density": ("自旋密度",),
    "vibrational frequency": ("振动频率",),
}
_FORMULA = re.compile(r"(?:[A-Z][a-z]?\d{0,3}){1,18}[+-]?")
_SYMBOLS = (
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr "
    "Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd "
    "In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf "
    "Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm "
    "Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og "
)
_ELEMENTS = frozenset(_SYMBOLS.split())
_SPECIAL = re.compile(
    r"(?<![a-zA-Z0-9])(?:[A-Z][a-z]?\(\d{3}\)|(?:MOF|ZIF|UiO|MIL)-\d{1,4})(?![a-zA-Z0-9])"
)


def _unique(terms):
    found = {}
    for term in terms:
        if term:
            found.setdefault(term.casefold(), term)
    return list(found.values())


def _system_label(text):
    # Do not let compatibility normalization turn CO² into CO2.
    return unicodedata.normalize("NFKC", re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+", r"^\g<0>", text))


def _names(text, vocabulary):
    # Disjoint matches avoid e.g. "methanol" in "ethanol" or "ethanol" in a polymer name.
    text = _system_label(text) if vocabulary is _SYSTEMS else unicodedata.normalize("NFKC", text)
    text = text.translate(str.maketrans("‐‑–−", "----"))
    matches = []
    for term, aliases in vocabulary.items():
        for alias in (term, *aliases):
            pattern = re.escape(alias)
            if alias.isascii():
                pattern = rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])"
            formula = vocabulary is _SYSTEMS and _formula(alias)
            if formula:
                # A molecule alias is not a case-insensitive English noun (CO₂ ≠ Co₂).
                pattern += r"(?![+^]|-(?![A-Za-z])|\.\d)"
            match = re.search(pattern, text, flags=0 if formula else re.IGNORECASE)
            if match:
                matches.append((match.start(), match.end(), term))
    chosen = []
    for a, b, term in sorted(matches, key=lambda m: m[0] - m[1]):
        if not any(a < end and b > start for start, end, _ in chosen):
            chosen.append((a, b, term))
    return _unique(term for _, _, term in sorted(chosen))


def _formula(term):
    return (
        len(term) <= 60
        and _FORMULA.fullmatch(term)
        and all(element in _ELEMENTS for element in re.findall("[A-Z][a-z]?", term))
    )


def _systems(project):
    names = []
    structures = {s.get("id"): s for s in project.get("structures", []) if isinstance(s, dict)}
    for system in project.get("systems", [])[:8]:
        if not isinstance(system, dict):
            continue
        text = _system_label(str(system.get("name", ""))).strip()
        labels = [_EXACT[text]] if text in _EXACT else _names(text, _SYSTEMS)
        # In expressions like "THF 中的氯化锂", the solute should anchor title search.
        if "中的" in text and len(labels) > 1:
            solute = _names(text.rsplit("中的", 1)[1], _SYSTEMS)
            labels = _unique([*solute, *labels])
        if "/" in text:
            labels.extend(_EXACT[c] for c in re.split(r"[/\s]+", text) if c in _EXACT)
        special = _SPECIAL.findall(text)
        if special:
            labels = [s for s in labels if s != "metal organic framework"] + special
        if not labels and any(c.isdigit() for c in text) and _formula(text):
            labels = [text]
        if not labels and system.get("format") == "description":
            labels = _names(str(system.get("text", ""))[:500], _SYSTEMS)
        if not labels:
            struct = structures.get(system.get("id"), {})
            formula = str(struct.get("formula", ""))
            if _formula(formula):
                labels = [formula]
        names.extend(labels)
    return _unique(names)


def _structures(project):
    return {
        s.get("text", "").strip()
        for s in project.get("systems", [])
        if isinstance(s, dict) and s.get("format") in {"smiles", "xyz", "pdb", "cif", "poscar"}
    }


def _private_text(term, normalized, raw_structures):
    return (
        re.search(
            r"(?i)(?:api[ _-]?key|authorization|bearer |access[ _-]?token|password|sk-[a-z0-9]{12,}|gh[pousr]_[a-z0-9]{10,}"
            r"|\b(?:mailto|e-?mail|orcid|user[ _-]?(?:id|name)|session[ _-]?id|api[ _-]?token)\b"
            r"|\b[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9X]\b|%40)",
            normalized,
        )
        or re.search(
            r"(?i)(?:^|\s)/(?:\w+/)+|\.(?:xyz|pdb|cif|sdf|mol2?|log|gjf|key|pem|txt|pdf)$",
            term.strip(),
        )
        or term.strip() in raw_structures
        or any(len(raw) >= 3 and raw in term.split() for raw in raw_structures)
        or re.search(r"(?i)\b[A-Z][a-z]?\s+(?:[-+]?\d+(?:\.\d*)?\s+){2}[-+]?\d", term)
        or re.search(r"(?i)(?:^|\s)(?:SMILES|InChI)(?:\s|$)", term)
    )


def _validate_terms(terms, project, sources):
    if not isinstance(terms, list) or not 1 <= len(terms) <= 12:
        raise ValueError("请输入 1 至 12 个公开检索词")
    raw_structures = _structures(project)
    match_journal = None
    if {"cnjournals", "cn_crossref", "cn_doaj"}.intersection(sources):
        from molweave.cnjournals import match_journal
    clean = []
    for term in terms:
        normalized = unicodedata.normalize("NFKC", term).strip() if isinstance(term, str) else ""
        title = (
            normalized[1:-1].strip()
            if normalized.startswith("《") and normalized.endswith("》")
            else normalized
        )
        known_title = match_journal(term) if match_journal else None
        canonical = (
            known_title["issn"]
            if known_title
            and re.fullmatch(r"(?i)(?:[ep]?ISSN\s*:?\s*)?[0-9]{4}-?[0-9]{3}[0-9x]", title)
            else None
        )
        if (
            not isinstance(term, str)
            or not 1 <= len(term) <= 96
            or not any(c.isalnum() for c in term)
            or any(unicodedata.category(c) in {"Cc", "Cs", "Cf", "Zl", "Zp"} for c in term)
            or (not known_title and re.search(r'[:@"<>\\`{}|;&?#=]|\.\.|//', normalized))
            or _private_text(term, normalized, raw_structures)
        ):
            raise ValueError(
                "每个检索词限 1 至 96 字的公开化学术语，不能包含结构、链接、文件、凭据或控制字符"
            )
        clean.append(canonical or " ".join(term.split()))
    from .matching import key

    # Do not collapse older, independently sent spellings such as Pt(111)
    # and Pt (111). A new query can distinguish CO and Co, even in phrases.
    distinct = {}
    for term in clean:
        distinct.setdefault((term.casefold(), key(term)), term)
    return list(distinct.values())


def _date_option(value, default):
    if value is None:
        return default
    if type(value) is date:
        return value
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("日期须为 YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("检索日期无效") from exc


def validate_page(page, sources):
    if type(page) is not int or not 1 <= page <= 10:
        raise ValueError("页码须为 1 至 10 的整数。")
    if page > 1 and "europe_pmc" in sources:
        raise ValueError("Europe PMC 仅可查第一页。请取消 Europe PMC 后重新预览，或返回第一页。")


def build_preview(
    project,
    plan,
    topics,
    method,
    *,
    terms,
    sources,
    date_from,
    date_to,
    limit,
    start,
    today,
    page=1,
    journal_issn=None,
    openalex_journals_only=False,
    include_partial_dates=False,
):
    sources = list(SOURCES[:2]) if sources is None else sources
    if (
        not isinstance(sources, list)
        or not 1 <= len(sources) <= len(SOURCES)
        or not all(s in SOURCES for s in sources)
        or len(set(sources)) != len(sources)
    ):
        raise ValueError(f"请选择 1 至 {len(SOURCES)} 个有效检索入口，不可重复")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("每个来源的题录数量须为 1 至 50 的整数")
    domestic = any(s in DOMESTIC_SOURCES for s in sources)
    if type(include_partial_dates) is not bool:
        raise ValueError("日期不确定候选选项必须为布尔值")
    if include_partial_dates and not domestic:
        raise ValueError("请先选择至少一个国内期刊入口，或关闭日期不确定候选选项。")
    scope = journal_filter(journal_issn, sources)
    if type(openalex_journals_only) is not bool:
        raise ValueError("OpenAlex 仅期刊选项必须为布尔值。")
    if openalex_journals_only and "openalex" not in sources:
        raise ValueError("请先选择通用 OpenAlex，或关闭只查期刊论文和综述。")
    alex_scope = {"openalex_journals_only": True} if openalex_journals_only else {}
    validate_page(page, sources)
    first, last = _date_option(date_from, start), _date_option(date_to, today)
    if not date(1000, 1, 1) <= first <= last <= today:
        raise ValueError("请确认起止日期顺序，结束日期不得晚于今天")
    warnings = []
    if include_partial_dates:
        warnings.append(
            "仅限国内期刊入口已返回的本页。只给年或年月且与检索范围部分重叠的记录，"
            "将标为日期不确定的候选，不能据此核准发表日或严格引用。"
            "不扩大上游日期范围，不补查其他页，通用入口沿用原规则。"
        )
    if scope:
        warnings.append(
            f"限定 ISSN {scope['journal_issn']}，只保留题录中明确列出该号的文章。"
            "同刊的其他纸本或电子刊号不自动替代，命中不代表方法、收录或分区已核实。"
        )
    if "openalex" in sources and (scope or alex_scope):
        detail = "通用 OpenAlex 只保留主来源为期刊的论文和综述。"
        if scope:
            detail += "单刊查询须在主来源的 ISSN 列表中命中，不使用 ISSN-L 或其他收录位置。"
        warnings.append(detail)
    surface = public_topics(plan)
    systems = surface if surface is not None else _systems(project)
    defect_terms = _unique(
        [
            term
            for label in [
                str(project.get("direction", ""))[:1200],
                *(
                    str(item.get("name", ""))[:500]
                    for item in project.get("systems", [])[:8]
                    if isinstance(item, dict)
                ),
            ]
            for term in _names(label, _DEFECTS)
        ]
    )
    mechanisms = _unique(
        [
            *defect_terms,
            *_names(str(project.get("direction", ""))[:1200], _MECHANISMS),
            *(TOPICS[t] for t in topics),
        ]
    )
    if not systems:
        # A mechanism-only label is not evidence of a particular chemical system.
        named = [
            term
            for item in project.get("systems", [])[:8]
            if isinstance(item, dict)
            for term in _names(str(item.get("name", ""))[:500], _MECHANISMS)
        ]
        mechanisms = _unique([*named, *mechanisms])
    if surface is not None:
        mechanisms = ["adsorption", "periodic DFT"]
        warnings.append(
            "表面吸附词只取自有限公开词表，请核对基底、晶相、晶面与吸附物。CO 指一氧化碳，Co 表示钴。"
        )
    known_method = method if method in METHODS else ""
    solvent = ""
    if plan.get("id") == "xtb-alpb":
        mechanisms = _unique(["ALPB", "implicit solvation", *mechanisms])
        # A solvent field can contain a private, free-form label. Only the
        # fixed vocabulary of the paired plan may enter suggested terms.
        code = plan.get("solvent")
        if code in (
            "water",
            "acetonitrile",
            "methanol",
            "ethanol",
            "acetone",
            "dmso",
            "thf",
            "toluene",
        ):
            solvent = code
        warnings.append(
            "请核对原文是否在同一几何上比较真空与 ALPB 能量。仅有气相 GFN2-xTB、"
            "其他溶剂模型或分别优化的结果不足以验证这一步。"
        )
    if plan.get("id") == "li-pbe0-svp":
        warnings.append(
            "请逐篇核对单锂含氧簇的气相 RKS 单点与基组。相同方法用于其他体系仅可作为阅读候选。"
        )
    if plan.get("id") == "li-cp-pbe0-svp":
        warnings.append(
            "请核实气相 Li⁺ 与中性配体整体的固定几何反平衡校正。仅有 PBE0 单点或不同分片的论文不足以支持这一步。"
        )
    if known_method == "ETKDGv3 + MMFF94s":
        known_method = "ETKDGv3"
    if terms is None:
        suggested = _unique([*systems[:3], *mechanisms[: 1 if systems else 2], known_method])
        if plan.get("id") == "xtb-alpb":
            suggested = _unique([*systems[:3], "ALPB", known_method, solvent, "implicit solvation"])
        if plan.get("id") == "li-pbe0-svp":
            suggested = ["lithium ion", "gas phase", "single point energy", "PBE0", "def2-SVP"]
        if plan.get("id") == "li-cp-pbe0-svp":
            suggested = [
                "lithium ion",
                "counterpoise correction",
                "interaction energy",
                "PBE0",
                "def2-SVP",
            ]
        if known_method == "HSE06" or "defect" in topics:
            focus = [
                *defect_terms,
                *(TOPICS[t] for t in topics if t in ("vacancy", "doping", "carriers", "electronic")),
            ]
            suggested = _unique([*systems[:3], *focus, *mechanisms[:1], known_method])
        if surface is not None:
            suggested = _unique([*surface, "adsorption", known_method])
        terms = suggested or ["computational chemistry"]
    if not systems:
        warnings.append("未识别出可公开的体系词，请在预览中确认通用名称或分子式。")
    from .matching import CO_NOTE, mentions_co

    terms = _validate_terms(terms, project, sources)
    if mentions_co(terms):
        warnings.append(CO_NOTE)
    if any(_formula(word) and any(c.isdigit() for c in word) for word in (*systems, *terms)):
        warnings.append(
            "分子式只反映元素组成，不能唯一确定异构体、团簇或配位方式。"
            "请按实际体系在本机词表选用通用名，或手填可公开的主题词后重新预览。"
        )
    if first < start:
        warnings.append("可将各年份的完整题录选入普通书目并导出 RIS 或 ENW。仅严格参考文献限定近两年。")
    if page > 1:
        warnings.append(
            f"本次仅请求各来源第 {page} 页，每页最多 {limit} 条。上游排序会变化，可能跨页重复或遗漏。"
        )
    queries = []
    for source in sources:
        if source in DOMESTIC_SOURCES:
            from molweave import cnjournals

            if source == "cn_doaj":
                preview = cnjournals.preview_doaj
            elif source == "cn_crossref":
                preview = cnjournals.preview_crossref
            else:
                preview = cnjournals.preview
            query = preview(
                list(terms),
                first.isoformat(),
                last.isoformat(),
                limit,
                **({"page": page} if page > 1 else {}),
            )
            upstream = UPSTREAMS[source]
            queries.append({**query, "upstream": upstream, "page": page, "limit": limit})
            name = {"crossref": "Crossref", "openalex": "OpenAlex", "doaj": "DOAJ"}[upstream]
            warnings.append(
                f"国内期刊（{name}）与通用 {name} 共享数据和限额。重复命中只计一条，失败不自动切换来源。"
            )
            continue
        current_scope = {**scope, **alex_scope} if source == "openalex" else scope
        params = parameters(source, terms, first, last, limit, page=page, **current_scope)
        suffix = query_suffix(source, params)
        if len(suffix) > 7500:
            raise ValueError("检索式编码后过长，请减少关键词")
        query = " · ".join(
            f"{k}={v}" for k, v in params.items() if k not in {"select", "resultType", "format"}
        )
        target = endpoint(source)
        if source == "doaj":
            warnings.append(
                "DOAJ 首词查题名，其余词至少一个匹配题名或摘要。服务端按年筛选，"
                "仅查所选页，返回后按日期精度检查范围。期刊语种不代表文章语种。"
            )
        queries.append(
            {
                "source": source,
                "upstream": UPSTREAMS[source],
                "page": page,
                "limit": limit,
                **current_scope,
                "query": f"GET {target} · {query}",
                "params": params,
                "endpoint": target,
                "url": target + suffix,
            }
        )
    return {
        "terms": terms,
        "sources": list(sources),
        "upstreams": _unique(UPSTREAMS[s] for s in sources),
        "queries": queries,
        "warnings": warnings,
        "date_from": first.isoformat(),
        "date_to": last.isoformat(),
        **({"include_partial_dates": include_partial_dates} if domestic else {}),
        "limit": limit,
        "page": page,
        **scope,
        **alex_scope,
        "systems": systems,
        "mechanisms": mechanisms,
        "method": known_method,
        "rationale": "默认词参考体系通用名或分子式、机理和所选方法。本次按检索框中的词和顺序预览。"
        "仅发送预览中列明的检索参数。通用 Crossref 额外按首词匹配标题，"
        "Europe PMC 和通用 OpenAlex 要求首词及至少一个其余词（如有）。"
        "若结果太少，可将通用体系名放在首行，化学式或罕见名称可能减少召回。",
    }
