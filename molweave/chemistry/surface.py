"""Bounded text cues for slab planning. Never build a structure or infer its state."""

from __future__ import annotations

import re
from dataclasses import dataclass
from unicodedata import normalize

from .context import Context

# Only literal public labels may reach search, irrespective of arbitrary system
# names, file contents or saved plan extras. In particular Co and CO differ.
_METALS = {
    "Pt": ("铂", r"铂|白金|\b(?:pt|platinum)\b"),
    "Pd": ("钯", r"钯|\b(?:pd|palladium)\b"),
    "Cu": ("铜", r"铜|\b(?:cu|copper)\b"),
    "Ni": ("镍", r"镍|\b(?:ni|nickel)\b"),
    "Ag": ("银", r"银|\b(?:ag|silver)\b"),
    "Au": ("金", r"(?<!合)(?:金(?=表面|基底|晶面|板层|\s*\()|金单晶)|\b(?:au|gold)\b"),
    "Fe": ("铁", r"铁|\b(?:fe|iron)\b"),
    "Co": ("钴", r"钴|\b(?:(?-i:Co)|cobalt)\b"),
    "Ru": ("钌", r"钌|\b(?:ru|ruthenium)\b"),
    "Rh": ("铑", r"铑|\b(?:rh|rhodium)\b"),
}
_OXIDES = {
    "TiO2": ("二氧化钛", r"二氧化钛|钛白粉|\b(?:tio2|titania|titanium dioxide)\b"),
    "ZnO": ("氧化锌", r"氧化锌|\b(?:zno|zinc oxide)\b"),
    "Al2O3": ("氧化铝", r"氧化铝|\b(?:al2o3|alumina|alumini?um oxide)\b"),
    "SiO2": ("二氧化硅", r"二氧化硅|\b(?:sio2|silica|silicon dioxide)\b"),
    "MgO": ("氧化镁", r"氧化镁|\b(?:mgo|magnesium oxide)\b"),
    "CeO2": ("二氧化铈", r"二氧化铈|\b(?:ceo2|ceria|cerium dioxide)\b"),
    "Fe2O3": ("三氧化二铁", r"三氧化二铁|\bfe2o3\b"),
    "CuO": ("氧化铜", r"氧化铜|\bcuo\b"),
}
_PHASES = {"anatase": ("锐钛矿", r"锐钛矿|\banatase\b"), "rutile": ("金红石", r"金红石|\brutile\b")}
# Finite vocabulary. A formula does not identify a carbonate polymorph.
_SUBSTRATES = {
    "silicon": (
        "硅",
        (
            r"(?:晶体|单晶|多晶)硅|硅单晶|(?<![\u3400-\u9fff])硅(?!酸|烷|胶|油|橡胶|氧)|"
            r"\b(?-i:Si)\b(?![- ]*(?:O[0-9]|C\b|N\b))|"
            r"\bsilicon\b(?![- ]*(?:di)?oxide|[- ]*(?:carbide|nitride|dioxide|oxynitride))"
        ),
    ),
    "calcium carbonate": ("碳酸钙", r"碳酸钙|\b(?-i:CaCO3)\b|\bcalcium carbonate\b"),
    "calcite": ("方解石", r"方解石|\bcalcite\b"),
}
_FACE_NAMES = {"silicon": "Si", "calcium carbonate": "CaCO3"}
_GUESTS = {
    "carbon monoxide": ("一氧化碳", r"一氧化碳|\bcarbon monoxide\b|(?-i:\bCO\b)"),
    "carbon dioxide": ("二氧化碳", r"二氧化碳|\b(?:carbon dioxide|co2)\b"),
    "water": ("水", r"(?<![脱防疏亲吸含废海])水(?!合|相|溶液|解|平|热|蒸气压)|\b(?:water|h2o)\b"),
    "hydrogen": ("氢气", r"氢气|氢分子|\bh2\b|\bmolecular hydrogen\b"),
    "methanol": ("甲醇", r"甲醇|\bmethanol\b"),
    "ethanol": ("乙醇", r"乙醇|\bethanol\b"),
}
_GUEST_ELEMENTS = {
    "carbon monoxide": "CO",
    "carbon dioxide": "CO",
    "water": "HO",
    "hydrogen": "H",
    "methanol": "CHO",
    "ethanol": "CHO",
}
# Parentheses are required. Exclude (000), version numbers, orbital labels
# and isolated numbers. A facet is attached to a search word only locally.
_FACE = r"\(\s*(?!0\s*0\s*0\s*\))([0-9])\s*([0-9])\s*([0-9])\s*\)"
_KNOWN = ("111", "100", "110", "101", "001", "011", "010", "211")
_LABELS = {**_METALS, **_OXIDES, **_PHASES, **_GUESTS, **_SUBSTRATES}
PUBLIC_ZH = {k: v[0] for k, v in _LABELS.items()}
PUBLIC_ZH["graphene"] = "石墨烯"
PUBLIC_ZH.update(
    {
        f"{k}({face})": f"{v[0]}({face})"
        for k, v in {**_METALS, **_OXIDES, **_PHASES}.items()
        for face in _KNOWN
    }
)
for _name, (_zh, _) in _SUBSTRATES.items():
    for _index in _KNOWN if _name == "silicon" else (*_KNOWN, "104"):
        PUBLIC_ZH[f"{_FACE_NAMES.get(_name, _name)}({_index})"] = f"{_zh}({_index})"

_PORE = r"孔[道隙内腔]|多孔|沸石|金属有机[骨框]架|\b(?:MOF|COF)s?\b|zeolite|porous|\bpores?\b"
_ADSORB = r"吸附|脱附|解吸|adsorp|adsorb|desorp|desorb|chemisorp|physisorp"
_SLAB = r"晶面|板层|表面|基底|衬底|薄膜|薄层|单层|石墨烯|\b(?:slabs?|surfaces?|facets?|substrates?|graphene|monolayer)\b"
_FINITE = (
    r"非周期|非晶胞|无周期|不考虑周期|有限(?:大小|尺寸)?(?:模型|体系|簇|团簇|片段|团聚体)|(?:截断|封端|嵌入|金属|分子)簇|"
    r"团簇|簇模型|纳米簇|非延展|non[ -]?periodic|finite (?:model|system|fragment|slab)|"
    r"\b(?:nano)?clusters?\b|capped fragment|truncated model"
)
_MOLECULAR = (
    r"配合物|络合物|配位[簇物]|配位化合物|孤立分子模型|"
    r"\b(?:complex(?:es)?|organometallic)\b"
)
_FLAGS = re.IGNORECASE | re.ASCII


@dataclass(frozen=True)
class Surface:
    kind: str = ""
    topics: tuple[str, ...] = ()
    material: str = ""
    face: bool = False
    guest: bool = False
    # Only named species imply elements. A phase alone need not identify a composition.
    required: frozenset[str] = frozenset()


def _named(labels, vocabulary):
    return [k for k, (_, pattern) in vocabulary.items() if re.search(pattern, labels, _FLAGS)]


def _facet(label, fields):
    pattern = _LABELS[label][1]
    found = {
        "".join(m.groups())
        for text in fields
        for m in re.finditer(
            rf"(?:{pattern})[\s–—-]{{0,8}}(?:的|表面|晶面)?\s{{0,8}}{_FACE}", text, _FLAGS
        )
    }
    if len(found) == 1:
        term = f"{_FACE_NAMES.get(label, label)}({next(iter(found))})"
        if term in PUBLIC_ZH:
            return term
    return label


def classify(c: Context, *, cell: bool, polymer: bool) -> Surface:
    """Use independent evidence for a solid and the question. Never inspect coordinate headers."""
    labels = c.surface_labels
    if c.extended_surface_terms:
        labels = tuple(re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+", r"^\g<0>", s) for s in labels)
    fields = tuple(normalize("NFKC", label) for label in labels)
    if not fields:
        return Surface()  # Retain saved recipes through 0.90.

    if c.extended_surface_terms:
        # Keep Co₂ distinct from CO₂, co- prefixes from the metal and
        # explicitly charged tokens from the neutral molecule.
        fields = tuple(
            re.sub(
                r"\b(?:(?:Co2|co2|cO2)\b|(?:CO2?|Co)\b(?=[+‐‑‒–—−^-]|\.\d))",
                " ",
                label,
                flags=re.ASCII,
            )
            for label in fields
        )
    text = " ".join(fields)

    def has(pattern):
        return bool(re.search(pattern, text, _FLAGS))

    roles = c.roles
    faces = {"".join(m.groups()) for s in fields for m in re.finditer(_FACE, s)}
    face = bool(faces)
    slab = "surface" in roles or has(_SLAB)
    guest_role = "adsorbate" in roles and not (roles & {"complex", "polymer"})
    no_adsorption = has(r"非吸附|不(?:含|考虑|研究|涉及)吸附|\b(?:no|without) adsorption\b")
    uptake = (has(_ADSORB) or guest_role) and not no_adsorption
    if has(_FINITE):
        return Surface("finite")
    if has(_PORE) and not polymer:
        return Surface("pore")
    bulk = has(r"体相|块体|\bbulk\b")
    hydroxylation = has(r"羟基化|hydroxylation")
    if not (face or slab or uptake or bulk or hydroxylation or polymer):
        return Surface()
    if polymer:
        return Surface("molecule")
    if not (cell or "surface" in roles):
        # A gas-phase reference or a dimer adsorbed on an explicit face
        # does not turn the entire study into a free molecular complex.
        if has(_MOLECULAR) or ("complex" in roles and not (slab or face)):
            return Surface("molecule")
        if not (face and uptake) and has(
            r"二聚体|分子二聚|\bdimers?\b|气相分子(?!参照|作为?参照|为参照)"
        ):
            return Surface("molecule")

    phases = _named(text, _PHASES)
    oxides = _named(text, _OXIDES)
    supports = _named(text, _SUBSTRATES) if c.extended_surface_terms else []
    oxide = bool(oxides or phases or has(r"氧化物|氧化[锌钛铝铁钴铜镍锡镓铈锆锰]|\boxides?\b"))
    metals = [] if oxide else _named(text, _METALS)
    if not oxide and not metals:
        # A labelled, pure-element substrate can inform the name, never the
        # face, oxidation state or identity of a guest in a combined structure.
        for system in c.systems:
            if system["role"] == "surface":
                elements = {atom["element"] for atom in system["atoms"]}
                if len(elements) == 1 and elements <= _METALS.keys():
                    metals.append(elements.pop())
    metal = bool(metals or has(r"金属(?!氧化物|有机)|\bmetal(?:lic)?\b"))
    material = "oxide" if oxide else "metal" if metal else ""
    if (bulk and not (face or slab) and (cell or material or "bulk" in roles or has(r"\bbulk\b"))) or (
        not c.has(_ADSORB) and c.has(r"体相|块体|\bbulk\b") and (material or cell)
    ):
        return Surface("bulk")
    guests = _named(text, _GUESTS)
    explicit_solid = (
        "surface" in roles
        or face
        or cell
        or guest_role
        or material
        or supports
        or has(
            r"固体|晶体|晶格|晶面|基底|衬底|板层|石墨烯|二维材料|solid.state|crystal|graphene|\b(?:facets?|slabs?|substrates?)\b"
        )
    )
    if not explicit_solid and has(r"分子表面|molecular surface|分子对"):
        return Surface("molecule")
    site = has(
        r"位点|羟基化|解离|覆盖度|频移|hydroxylation|dissociat|coverage|\bsites?\b|frequency shift"
    )
    # An isolated “surface”, “water” or “(111)” cannot identify an adsorption study.
    # A material/guest pair may be the subject of a different question.
    # Require uptake, an explicit site question or a described surface complex.
    other_property = c.has(
        r"能带|带隙|晶格常数|弹性|态密度|表面能|表面张力|光吸收|吸收光?谱|静电[势位]|"
        r"band gap|surface energy|optical absorption|absorption spectr|lattice constant|electrostatic potential|\b(?:esp|mep)\b"
    )
    implied = (
        explicit_solid
        and (slab or face)
        and not other_property
        and (site or (guests and (material or face)))
    )
    if not no_adsorption and (
        (uptake and (slab or explicit_solid)) or (oxide and hydroxylation) or implied
    ):
        # Do not silently privilege the first facet in "Pt(111) and (100)".
        substrates = [_facet(k, fields) if len(faces) == 1 else k for k in [*oxides, *metals, *phases]]
        for name in supports:
            label = _facet(name, fields) if len(faces) == 1 else name
            # If both labels are given, keep the specific phase and any explicit
            # formula/facet pair. Do not transfer a facet across unrelated words.
            if label == "calcium carbonate" and "calcite" in supports:
                continue
            substrates.append(label)
        if has(r"石墨烯|\bgraphene\b"):
            substrates.append("graphene")
        topics = tuple(dict.fromkeys([*substrates, *guests]))[:4]
        required = frozenset(
            el for name in (*oxides, *metals) for el in re.findall("[A-Z][a-z]?", name)
        )
        if "silicon" in supports:
            required |= {"Si"}
        if "calcium carbonate" in supports:
            required |= {"Ca", "C", "O"}
        required |= frozenset(el for guest in guests for el in _GUEST_ELEMENTS[guest])
        return Surface("adsorption", topics, material, face, bool(guests), required)
    if not explicit_solid and uptake:
        return Surface("molecule")
    if (slab and material) or (face and (slab or material)):
        return Surface("facet", material=material, face=face)
    return Surface()


def public_topics(plan: dict) -> list[str] | None:
    """Never interpolate fields from a saved plan into outbound queries."""
    if plan.get("surface_study") and plan.get("id") in ("cp2k-pbe-d3", "cp2k-pbe", "pw-pbe"):
        return [w for w in plan["keywords"] if w in PUBLIC_ZH][:4]
    return None


def study_card(signal: Surface, c: Context) -> dict:
    identified = (
        "输入含晶面指数和吸附线索，请核对晶相、表面终止及重构。"
        if signal.face
        else "输入提示固体基底与吸附问题，请指定晶相、晶面指数与表面终止。"
    )
    guest = "" if signal.guest else "另请明确吸附物组成和参照态。"
    substrate = {
        "metal": "按金属基底核对费米面、占据展宽、空轨道及致密面内 k 点，检查磁性与屏蔽效应。固定整数占据模板不适用。",
        "oxide": "按氧化物核对晶相、终止面、缺陷与质子化。检查价态、自旋及局域化，不能从材料名直接指定磁序或 U 值。",
        "": "先辨别基底与电子态。金属需核对占据展宽和费米面，氧化物需检查终止面、缺陷与局域化。",
    }[signal.material]
    follow = []
    if c.has(r"羟基|解离|水解|hydroxyl|dissociat|hydrolys", all_text=True):
        follow.append(
            "比较分子吸附与解离时，逐一追踪氢和其他原子。羟基化若改变计量，先配平交换物种及参照，再比较能量。"
        )
    if c.has(r"频移|振动|红外|拉曼|波数|\bir\b|ftir|vibrat|frequen|infrared|raman", all_text=True):
        target = "红外频移" if c.has(r"红外|\bir\b|ftir|infrared", all_text=True) else "振动频移"
        follow.append(
            f"{target}要另做振动分析。分别松弛吸附态与孤立参照，核对约束、位移和振型归属，再比较对应波数。单点能与力不能给出频移。"
        )
    return {
        "reason": identified + "先按周期板层规划。" + guest,
        "substrate": substrate,
        "references": [
            {
                "label": "吸附态",
                "detail": "列出每个位点和初始取向，固定超胞、覆盖度及固定层规则，松弛后核对最终位点。",
            },
            {
                "label": "清洁表面",
                "detail": "采用同一板层的晶胞、层数、终止、约束与 k 点，明确弛豫口径。",
            },
            {
                "label": "孤立吸附物",
                "detail": "沿用同一理论级别，单独核对气相电荷、自旋、盒长及周期镜像误差。",
            },
        ],
        "comparison": "含 n 个相同吸附物时，平均 E吸附 = [E(吸附态) − E(清洁表面) − nE(孤立客体)]/n。负值表示相对所选参照电子能降低。同计量、同覆盖度下，位点差取 E吸附(B) − E吸附(A)。",
        "limit": "三份参照统一泛函、色散、基组与赝势，核查局域基组 BSSE。单点不含热修正，吸附电子能不能直接当作吸附自由能。",
        "follow_up": follow,
    }
