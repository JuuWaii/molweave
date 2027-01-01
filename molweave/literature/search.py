"""Match individually checked method steps, independently of journal filters."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import UTC, date, datetime
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from .. import reference_day
from ..reference_day import window_start
from . import _openalex, matching, updates
from .export import bibliography_exportable, candidate_exportable
from .online import TOPICS, UPSTREAMS, crossref, doi_key, retrieve, validate_article_wait
from .query import build_preview, validate_page
from .rankings import JOURNALS, TableIndex, classify
from .records import (
    IMPORT_SOURCES,
    LABELS,
    classify_fields,
    difference_note,
    domestic_directory,
    journal_origin,
    merge_references,
    normalize_paper,
    ordinary_only,
    partial_date_note,
    reference_key,
    return_snapshot,
    source_snapshot,
)


class References(list):
    def __init__(self):
        super().__init__()
        self.warnings = []
        self.search_info = {}


@lru_cache(maxsize=1)
def _catalog():
    return json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))


def _dated(ref, today):
    start = window_start(today)
    raw = ref.get("date")
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise TypeError("请核对原题录的发表日期。")
    if raw:
        suffix = {4: "-01-01", 7: "-01", 10: ""}.get(len(raw))
        if suffix is None or date.fromisoformat(raw + suffix).isoformat() != raw + suffix:
            raise ValueError("请核对原题录的发表日期。")
        ref["year"] = int(raw[:4])
    else:
        ref["date"] = ""
    first, last = start.isoformat(), today.isoformat()
    ref["in_window"] = len(raw) == 10 and first <= raw <= last
    ref["date_status"] = reference_day.date_status(raw, first, last)


def _normalize(s):
    return re.sub(r"[-\s‐‑−–]", "", s.lower().replace("ω", "w"))


def _topics(plan):
    keywords = plan.get("keywords", [])
    if not isinstance(keywords, list) or not all(isinstance(k, str) for k in keywords):
        raise ValueError("检索词必须为字符串列表")
    if plan.get("id") == "li-pbe0-svp":
        return ["singlepoint"]
    if plan.get("id") == "li-cp-pbe0-svp":
        return ["cp", "singlepoint"]
    if plan.get("id") == "xtb-alpb":
        return ["alpb", "singlepoint"]
    aliases = {v.casefold(): k for k, v in TOPICS.items()}
    aliases.update(
        {
            "td-dft": "uv",
            "excited state": "uv",
            "chemical shift": "nmr",
            "giao": "nmr",
            "dipole moment": "electronic",
            "bsse": "cp",
            "reaction barrier": "transition",
            "reaction energy": "thermo",
            "hydrogen bonding": "hbond",
            "hydrogen bonds": "hbond",
            "irc": "irc",
            "noncovalent interactions": "noncovalent",
            "cluster": "cluster",
            "conformer": "conformer",
            "raman": "raman",
            "infrared": "ir",
            "nbo": "nbo",
            "nci": "nci",
            "wettability": "wet",
            "reaction kinetics": "kinetics",
            "deprotonation": "pka",
            "excited state relaxation": "fluorescence",
            "mmff94s": "sampling",
        }
    )
    topics = list(
        dict.fromkeys(
            aliases[k.strip().casefold()] for k in keywords if k.strip().casefold() in aliases
        )
    )
    # Coordination alone does not imply a transition metal. A specific metal
    # plan already covers the generic term and must keep its narrower evidence gate.
    if "metal" in topics and "coordination" in topics:
        topics.remove("coordination")
    if not topics:
        # Free text is never sent to a network service.
        direction = str(plan.get("direction", ""))
        for term, key in (
            ("氢键", "hbond"),
            ("非共价", "noncovalent"),
            ("过渡态", "transition"),
            ("构象", "conformer"),
            ("红外", "ir"),
            ("拉曼", "raman"),
            ("吸附", "adsorption"),
            ("核磁", "nmr"),
            ("几何", "geometry"),
            ("电子", "electronic"),
        ):
            if term in direction:
                topics.append(key)
    if plan.get("id") == "pbe0-svp" and "singlepoint" not in topics:
        topics.append("singlepoint")
    if plan.get("id") == "xtb-gfn2":
        topics.extend(t for t in ("singlepoint", "forces") if t not in topics)
    if (
        plan.get("id") == "defect-hse06"
        and {"periodic", "defect", "electronic"} <= set(topics)
        and "defect_states" not in topics
    ):
        topics.append("defect_states")
    return topics


def reference_view(project: dict) -> list[dict]:
    """Correct a generated legacy topic label without rewriting stored evidence."""
    rows = list(project.get("literature", []))
    for i, ref in enumerate(rows):
        note = ref.get("relevance", "")
        if (
            TOPICS["metal"] not in note
            or "builtin" not in ref.get("sources", [])
            or not ref.get("method_verified")
            or ref.get("user_review")
        ):
            continue
        plan = next((p for p in project.get("plans", []) if p.get("id") == ref.get("plan_id")), None)
        if not plan:
            continue
        missing = [TOPICS[t] for t in _topics(plan) if t not in ref.get("matched_topics", [])]
        if TOPICS["coordination"] in missing and "metal" not in ref.get("matched_topics", []):
            new = "。本条未核实 " + "、".join(missing) + "。"
            old = new.replace(TOPICS["coordination"], TOPICS["metal"])
            if old in note:
                rows[i] = {**ref, "relevance": note.replace(old, new, 1)}
    return rows


def _method(plan, topics):
    key = _normalize(plan.get("method", ""))
    mapped = {
        "pbe1pbe": "PBE0",
        "pbe0": "PBE0",
        "pbe": "PBE",
        "hse06": "HSE06",
        "pbed3": "PBE-D3",
        "quantumespresso·pbe": "PBE",
        "quantumespresso·pbe+d3": "PBE-D3",
        "pbe与pbe0+d3(bj)": "PBE0",
        "sacasscf/nevpt2": "SA-CASSCF/NEVPT2",
        "全原子md": "MD",
        "粗粒化md": "CG-MD",
        "etkdgv3+mmff94s": "ETKDGv3 + MMFF94s",
        "gw/bse": "GW/BSE",
        "gcmc": "GCMC",
        "md": "MD",
        "静电嵌入qm/mm": "QM/MM",
        "qm/mm": "QM/MM",
        "几何统计": "Rg",
        "等权kabsch对齐与rmsd": "RMSD",
        "rmsd": "RMSD",
        "rmsd分布与主成分分析": "RMSD",
        "b3lyp": "B3LYP",
        "wb97xd": "wB97XD",
        "mp2": "MP2",
        "hf": "HF",
        "hartreefock": "HF",
        "b3lypd3": "B3LYP-D3",
        "b3lypd3(bj)": "B3LYP-D3(BJ)",
        "gfn2xtb": "GFN2-xTB",
        "m062x": "M06-2X",
        "sapt2+3": "SAPT2+3",
        "tdb3lyp": "TD-B3LYP",
        "tdpbe0": "TD-PBE0",
        "tdwb97xd": "TD-wB97XD",
        "ccsd(t)": "CCSD(T)",
        "camb3lyp": "CAM-B3LYP",
        "tdcamb3lyp": "TD-CAM-B3LYP",
        "tddft": "TD-DFT",
        "dft": "DFT",
        "ub3lyp": "UB3LYP",
    }.get(key, "")
    if "uv" in topics and mapped in ("B3LYP", "wB97XD", "CAM-B3LYP", "PBE0"):
        return "TD-" + mapped
    return mapped


def _required(topics):
    for t in (
        "sampling",
        "pka",
        "redox",
        "nbo",
        "qtaim",
        "nci",
        "wet",
        "glass",
        "ion",
        "ion_solvation",
        "rdf",
        "exciton",
        "gcmc",
        "defect",
        "qmmm",
        "pca",
        "rmsd",
        "periodic",
        "shape",
        "raman",
        "irc",
        "uv",
        "nmr",
        "solvation",
        "metal",
        "coordination",
        "polymer",
        "md",
        "radical",
        "conformer",
        "ir",
        "transition",
        "thermo",
        "cp",
        "adsorption",
        "hbond",
    ):
        if t in topics:
            return {t}
    return set(topics)


def _analysis_step(actual, topics, plan):
    """Only individually documented analysis steps qualify independently of the functional."""
    if actual == "TST":
        return "kinetics" in topics
    if actual == "NBO / QTAIM":
        return bool({"nbo", "qtaim"}.intersection(topics))
    if actual == "NCI / QTAIM":
        return bool({"nci", "qtaim"}.intersection(topics))
    if actual == "RDG":
        return "nci" in topics
    return actual == {
        "pka-relative": "相对 pKa",
        "pka-cycle": "酸解离热力学循环",
        "redox-cycle": "参比电极换算",
        "redox-reorg": "四点法",
        "ion-shell-md": "锂离子 RDF",
    }.get(plan.get("id"))


def _match(paper, topics, method, basis, plan):
    alpb = plan.get("id") == "xtb-alpb"

    def score(step):
        supported = set(step["topics"])
        hits = set(topics) & supported
        actual = step["method"]
        exact_method = actual == method
        related_method = (
            actual in {method + "-D3", method + "-D3(BJ)"}
            or (method == "ETKDGv3 + MMFF94s" and actual == "ETKDG")
            or (method == "TD-DFT" and actual.startswith("TD-"))
            or (method == "DFT" and actual in {"B3LYP", "wB97XD", "PBE0", "PBE", "M06-2X", "PBE-D3"})
        )
        direct = bool(_required(topics) & hits and (exact_method or related_method))
        if plan.get("id") == "xtb-gfn2":
            # An optimisation or conformer search does not evidence a force evaluation.
            direct = exact_method and "singlepoint" in hits and bool(hits & {"forces", "polymer"})
        if "sampling" in topics and actual == "MMFF94":
            direct = False  # MMFF94 and MMFF94s differ.
        if method == "HF" and (plan.get("id") == "hf-sto3g" or plan.get("task") in ("sp", "cp")):
            direct = False
        if "cp" in topics and "cp" not in supported:
            direct = False
        if "singlepoint" in hits and plan.get("id") == "pbe0-svp":
            # This is evidence for the complex single point only. Counterpoise
            # needs its own method step, including the ghost-basis calculations.
            direct = exact_method
        if "aimd" in topics:
            direct = exact_method and "aimd" in hits and bool(hits & {"liquid", "ion", "wet"})
        elif "liquid" in topics and "rdf" in topics:
            direct = direct and "liquid" in hits
        if "periodic" in topics and "adsorption" in topics:
            direct = direct and {"periodic", "adsorption"}.issubset(hits)
        if "solvation" in topics and plan.get("continuum") not in (None, step.get("model")):
            direct = False
        if actual.startswith("HSE06"):
            # DOS after vacancy creation supports one electronic-structure step.
            # Neither an adjusted exchange fraction nor pristine ZnO verifies it.
            direct = (
                plan.get("id") == "defect-hse06"
                and exact_method
                and {"periodic", "defect_states"} <= hits
            )
        if alpb:
            # Gas-only force data, GBSA and separate geometry optimisations
            # cannot evidence this fixed-geometry, gas-to-ALPB comparison.
            direct = (
                exact_method
                and method == "GFN2-xTB"
                and plan.get("solvent_model", "ALPB") == "ALPB"
                and step.get("fixed_gas_alpb") is True
                and {"alpb", "singlepoint"} <= hits
            )
            return direct, exact_method, False, len(hits)
        matched_basis = bool(basis and _normalize(step["basis"]) == _normalize(basis))
        return direct or _analysis_step(actual, topics, plan), exact_method, matched_basis, len(hits)

    eligible_steps = [
        s
        for s in paper["support"]
        if (set(topics).intersection(s["topics"]) or (method == "HF" and s["method"] == "HF"))
        and (plan.get("id") not in {"li-pbe0-svp", "li-cp-pbe0-svp"} or s["method"] == "PBE0")
        and (s.get("model") == "ALPB") == alpb
        and (not s["method"].startswith("HSE06") or {"defect_states", "vacancy", "zno"} & set(topics))
    ]
    if not eligible_steps:
        return None
    step = max(eligible_steps, key=score)
    direct, exact, same_basis, hits = score(step)
    cited_method = step["method"] + (" / ALPB" if alpb else "")
    level = cited_method + (" / " + step["basis"] if step["basis"] else "")
    if plan.get("id") == "li-pbe0-svp":
        # The catalogue verifies a PBE0 single point on a different system.
        # Matching a method and basis alone cannot evidence this charged cluster.
        direct = False
        coverage, label = "candidate", "仅供参照单点方法。未核实单锂含氧簇的气相 RKS 步骤"
    elif plan.get("id") == "li-cp-pbe0-svp":
        direct = False
        coverage, label = (
            "candidate",
            "仅供参考 PBE0。未核实 Li⁺ 与中性配体整体的反平衡步骤或差分电子密度",
        )
    elif not direct:
        coverage, label = "candidate", "待核实，仅有方向或个别步骤相关，不作所选方法的合格证据"
    elif _analysis_step(step["method"], topics, plan):
        coverage, label = "analysis", "部分覆盖，仅支持该分析步骤，不作为所选电子结构方法或基组的证据"
    elif step["method"] == "ETKDGv3 + MMFF94s" and exact:
        coverage, label = "sampling", "嵌入算法与力场一致，仅支持构象预筛，不能据此确定热力学布居"
    elif step["method"] in {"RMSD", "Rg"}:
        coverage, label = "analysis", "部分覆盖，仅支持对应几何量，原子选择、权重与对齐方式需另核"
    elif alpb:
        coverage, label = "method", "部分覆盖，仅支持同一几何下的真空与 ALPB 能量对照"
    elif plan.get("id") == "xtb-gfn2":
        coverage, label = "method", "部分覆盖，仅支持文中明确使用的紧束缚步骤，计算引擎和适用体系另核"
    elif step["method"] == "HSE06":
        coverage, label = "method", "部分覆盖，仅支持周期缺陷电子态计算，材料、赝势、半芯态及浓度须另核"
    elif "cp" in topics and "cp" not in step["topics"]:
        coverage, label = "method", "部分覆盖，仅支持复合物固定几何单点的方法与基组，不覆盖反平衡步骤"
    elif same_basis and exact:
        coverage, label = "method_basis", "所列步骤的方法与基组一致，体系与其余设置另核"
    else:
        coverage, label = "method", "部分覆盖，支持所列方法步骤，基组、修正项或其余设置另核"
    if direct:
        missing = [TOPICS[t] for t in topics if t not in step["topics"]]
        if missing:
            label += "。本条未核实 " + "、".join(missing)
        if plan.get("task") == "qst2":
            label += "。仅支持过渡态或 IRC 分析，未核实 QST2 搜索步骤"
    return {
        "method_verified": direct,
        "coverage": coverage,
        "match_score": hits,
        "cited_method": cited_method,
        "cited_basis": step["basis"],
        "matched_topics": [t for t in topics if t in step["topics"]],
        "relevance": f"{label}。文中采用 {level}。{step['description']}",
    }


def _reference(paper, match, plan):
    ref = deepcopy({k: v for k, v in paper.items() if k != "support"})
    doi = ref["doi"]
    if "issns" not in ref:
        ref["issns"] = [ref["issn"]]
        if ref["issn"] == "1422-0067":
            ref["issns"].append("1661-6596")
    ref["issn"] = next((s for s in ref["issns"] if s in JOURNALS), next(iter(ref["issns"]), ""))
    ref.setdefault("pages", "")
    ref.update(
        id="ref-" + sha256(reference_key(ref).encode()).hexdigest()[:20],
        url="https://doi.org/" + doi if doi else "",
        plan_id=plan.get("id", ""),
        metadata_verified=bool(match),
        metadata_url=ref.get("metadata_url", "https://api.crossref.org/works/" + doi if doi else ""),
    )
    source = "builtin" if match else ref.pop("source", "crossref")
    ref["sources"] = [source]
    classify_fields(ref)
    mode = "builtin" if match else "import" if source in IMPORT_SOURCES else "keyword"
    ref["source_records"] = [
        {
            **source_snapshot(ref),
            "source": source,
            "mode": mode,
            "searched_at": ref["searched_at"],
            "position": ref.pop("position", 0),
            "source_id": ref.get("source_id", ""),
            "country": ref.get("country", "unknown"),
            "domestic": ref.get("domestic"),
            "equivalent_hits": ref.pop("equivalent_hits", []),
            "import_format": ref.get("import_format", ""),
            "metadata_url": ref["metadata_url"],
            "title_hits": ref.pop("title_hits", []),
            "abstract_hits": ref.pop("abstract_hits", []),
        }
    ]
    if match:
        ref.update(match)
        url = "https://pmc.ncbi.nlm.nih.gov/articles/" + ref["pmcid"] + "/"
        ref.update(
            full_text_url=url,
            article_evidence="Crossref 与原文题录、方法已对照 · 原文 "
            + url
            + " · 题录 "
            + ref["metadata_url"],
        )
    else:
        ref.update(
            method_verified=False,
            coverage="candidate",
            match_score=0,
            relevance=f"{LABELS[source]} 题录候选，未逐篇核实方向、计算方法和基组。",
            article_evidence=f"仅 {LABELS[source]} 题录 · " + (ref["metadata_url"] or "未提供题录链接"),
        )
    return ref


def apply_rankings(references: list[dict], rankings: dict, *, as_of: date | None = None) -> list[dict]:
    """Recheck previously returned references against today's window and active tables."""
    if not isinstance(rankings, dict) or not isinstance(references, list):
        raise ValueError("文献列表或分区表格式错误")  # noqa: TRY004 - public API contract
    results = References()
    today = as_of or reference_day.current()
    directory = domestic_directory()
    # Multiple records may refer to one journal in a large institutional CSV.
    try:
        tables = dict(rankings)
        for scheme in ("jcr", "cas"):
            rows = tables.get(scheme, ())
            if references and len(rows) > 64:
                tables[scheme] = TableIndex(rows)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("分区表字段不完整，请核对期刊表") from exc
    for item in references:
        ref = deepcopy(item)
        try:
            if ordinary_only(ref):
                raise ValueError("普通书目副本不能参与严格引用和分区核验。")
            classify_fields(ref)
            journal_origin(ref, directory)
            _dated(ref, today)
            classify(ref, tables, today)
            shared = {
                "crossref": "Crossref",
                "openalex": "OpenAlex",
                "doaj": "DOAJ",
            }
            for upstream, name in shared.items():
                if sum(UPSTREAMS.get(s) == upstream for s in ref["sources"]) > 1:
                    ref["evidence"] += f" · 通用与国内入口共享 {name} 上游，按同一题录处理"
            if ref["domestic_evidence"]:
                ref["evidence"] += " · " + ref["domestic_evidence"]
            if ref.get("domestic_conflict"):
                results.warnings.append("题录的刊名、ISSN 或国别冲突，未判定国内归属。")
            if ref["metadata_differences"]:
                ref["evidence"] += " · " + difference_note(ref)
            if ref.get("author_note"):
                ref["evidence"] += " · " + ref["author_note"]
            if "doaj" in ref["upstreams"]:
                ref["evidence"] += " · DOAJ 仅提供文章题录，期刊语种不代表文章语种。"
            pages = dict.fromkeys(
                f"{LABELS[r['source']]} 第 {r['page']} 页（每页 {r['limit']} 条）"
                + (f" 单刊 ISSN {r['journal_issn']}" if r.get("journal_issn") else "")
                + (
                    " 仅期刊论文和综述"
                    if r.get("source") == "openalex" and r.get("openalex_journals_only") is True
                    else ""
                )
                for r in ref["source_records"]
                if r.get("mode") == "keyword"
                and r.get("source") in UPSTREAMS
                and r.get("page")
                and r.get("limit")
            )
            if pages:
                ref["evidence"] += " · 题录检索页 " + "、".join(pages)
            if not ref["verified"] and (note := partial_date_note(ref)):
                ref["evidence"] += " · " + note
            ref["candidate_exportable"] = candidate_exportable(ref)
            ref["bibliography_exportable"] = bibliography_exportable(ref)
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError("缺少题录或分区证据字段，请重新检索或导入") from exc
        results.append(ref)
    results.sort(
        key=lambda r: (
            r["verified"],
            r["coverage"] in {"method_basis", "sampling"},
            r["method_verified"],
            r["match_score"],
            -r.get("provider_position", 0),
            r["date"],
        ),
        reverse=True,
    )
    return results


def preview_search(
    project: dict,
    plan: dict,
    *,
    terms: list[str] | None = None,
    sources: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 15,
    page: int = 1,
    journal_issn: str | None = None,
    openalex_journals_only: bool = False,
    include_partial_dates: bool = False,
    wait_seconds: int = 10,
    as_of: date | None = None,
) -> dict:
    """Build the actual provider parameters locally, before requesting permission."""
    if (
        not isinstance(project, dict)
        or not isinstance(plan, dict)
        or not isinstance(plan.get("method", ""), str)
    ):
        raise ValueError("请提供有效的项目与方案")  # noqa: TRY004 - public API contract
    validate_article_wait(wait_seconds, sources)
    today = as_of or reference_day.current()
    topics = _topics(plan)
    view = build_preview(
        project,
        plan,
        topics,
        _method(plan, topics),
        terms=terms,
        sources=sources,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        page=page,
        journal_issn=journal_issn,
        openalex_journals_only=openalex_journals_only,
        include_partial_dates=include_partial_dates,
        start=window_start(today),
        today=today,
    )
    view["wait_seconds"] = wait_seconds
    if wait_seconds == 30:
        view["warnings"].append(
            "仅本次查文在本机等待最多 30 秒，含排队、连接和读取。只请求这一个入口一次，不自动重发。"
        )
    return view


def local_candidate(item: dict, plan: dict, source: str):
    """Normalize one imported candidate without discarding its position in a batch."""
    if source not in LABELS or source == "builtin":
        raise ValueError("请提供有效题录来源")
    return _reference(normalize_paper(item, source), None, plan)


def normalize_references(
    records: list[dict],
    plan: dict,
    *,
    source: str,
    rankings: dict | None = None,
    as_of: date | None = None,
):
    """Convert local raw citations to candidates. Raw eligibility claims are ignored."""
    if source in ("auto", "mixed"):
        source = "import"
    if (
        not isinstance(records, list)
        or len(records) > 500
        or not isinstance(plan, dict)
        or not isinstance(source, str)
        or source not in LABELS
        or source == "builtin"
    ):
        raise ValueError("请提供有效来源、方案和不超过 500 条的题录")
    rows = []
    skipped = 0
    for item in records:
        try:
            rows.append(local_candidate(item, plan, source))
        except (AttributeError, TypeError, ValueError, OverflowError):
            skipped += 1
    if records and not rows:
        raise ValueError("没有可用的题录，请核对题名、刊名或载体和年份")
    result = apply_rankings(merge_references(rows), rankings or {}, as_of=as_of)
    if skipped:
        result.warnings.append(f"已跳过 {skipped} 条无效的题录。")
    if len(rows) > len(result):
        result.warnings.append(f"已合并 {len(rows) - len(result)} 条重复题录。")
    return result


def _describe(ref, preview, searched_at):
    ref["searched_at"] = searched_at
    ref["search_terms"] = preview["terms"][:]
    ref["search_systems"] = preview["systems"][:]
    ref["search_mechanisms"] = preview["mechanisms"][:]
    if "builtin" in ref["sources"]:
        return
    # Indexing tags for this query only. Never modify an existing project
    # citation when a later lookup happens to add language or country details.
    for key in ("country", "language", "domestic"):
        if ref.get(key) in (None, "", "unknown"):
            values = {r[key] for r in ref["source_records"] if r.get(key) not in (None, "", "unknown")}
            if len(values) == 1:
                ref[key] = values.pop()
    sources = LABELS
    evidence = []
    title_hits, abstract_hits, fragments = set(), set(), set()
    topics = {q["source"]: q.get("topics", preview["terms"]) for q in preview["queries"]}
    for record in ref["source_records"]:
        # Each title must contain a whole phrase on its own. Never pool text across
        # sources, score a journal filter, or lend an alternate title to this one.
        if record["title"] == ref["title"]:
            title_hits.update(record["title_hits"])
            fragments.update(
                matching.partial_hits(
                    matching.title_text(record), topics[record["source"]], record["title_hits"]
                )
            )
            abstract_hits.update(record["abstract_hits"])
        evidence.append(f"{sources[record['source']]} {record['date']} {record['metadata_url']}")
    title = [s for s in ref["search_terms"] if s in title_hits]
    abstract = [s for s in ref["search_terms"] if s in abstract_hits and s not in title_hits]
    ref["matched_terms"] = title + abstract
    partial = sorted(fragments)
    ref["partial_title_hits"] = partial
    ref["provider_position"] = min(
        (r["position"] for r in ref["source_records"] if r.get("position")), default=0
    )
    ref["match_score"] = 2 * len(title) + len(abstract)
    ref["match_score"] += min(3, len(partial))
    # Prioritise evidence for the requested chemical system over an isolated
    # functional name. This score never promotes a result to verified evidence.
    ref["match_score"] += 4 * len(set(ref["matched_terms"]) & set(preview["systems"]))
    reasons = []
    if title:
        reasons.append("标题命中 " + "、".join(title))
    if abstract:
        reasons.append("摘要命中 " + "、".join(abstract))
    if partial:
        reasons.append("标题仅部分命中短语中的词 " + "、".join(partial))
    translated = {
        word
        for row in ref["source_records"]
        if row["title"] == ref["title"]
        for word in row.get("equivalent_hits", [])
    }
    if translated:
        reasons.append("标题命中已预览的中文对应词 " + "、".join(sorted(translated)))
        ref["match_score"] += 2 * len(translated)
    if not reasons:
        reasons.append("检索服务返回的候选，未在可用标题或摘要中找到完整检索词")
    if any(r["title"] != ref["title"] for r in ref["source_records"]):
        reasons.append("同一条目有不同题名，只计与展示题名一致的来源。请在本次返回逐位置复核")
    if ref.get("metadata_conflict"):
        reasons.append("来源间的年份或期刊标识冲突，不能核准或导入")
    elif ref.get("metadata_incomplete"):
        reasons.append("题录缺项或过长被截断，不能核准或导入")
    ref["relevance"] = "。".join(reasons) + "。未核实所选方案的计算方法、基组及适用性。"
    ref["article_evidence"] = "仅题录 · " + " · ".join(evidence) + " · 检索于 " + searched_at


def _interactive(refs, plan, preview, warnings, *, openalex_api_key=None):
    searched_at = datetime.now(UTC).isoformat(timespec="seconds")
    providers = []
    rows_online = []
    checked = []
    warnings.extend(preview["warnings"])
    pages = retrieve(preview, **_openalex.options(openalex_api_key))
    for rows, status in pages:
        providers.append(status)
        if status["status"] != "ok":
            warnings.append(status["message"])
        for paper in rows:
            ref = _reference({**paper, "searched_at": searched_at}, None, plan)
            checked.append(ref.pop("abstract_checked", False))
            source = ref["source_records"][0]
            source.update(page=preview["page"], limit=preview["limit"])
            if "date_match" in ref:
                source["date_match"] = ref.pop("date_match")
            if "journal_issn" in preview:
                source["journal_issn"] = preview["journal_issn"]
            if source["source"] == "openalex" and preview.get("openalex_journals_only") is True:
                source["openalex_journals_only"] = True
            rows_online.append(ref)
    available = updates.screen(refs.values(), getattr(pages, "flags", {}))
    combined = merge_references([*available, *rows_online])
    refs.clear()
    count = 0
    for ref in combined:
        if any(source != "builtin" for source in ref.get("sources", [])):
            _describe(ref, preview, searched_at)
            count += 1
        refs[reference_key(ref)] = ref
    # The merged reference may be a different version (including a built-in one).
    # Keep the actual source positions and titles even when the project gained no new row.
    conflicts = {r["doi"] for r in combined if r.get("doi") and r.get("metadata_conflict")}
    return {
        **preview,
        "searched_at": searched_at,
        "providers": providers,
        "returned": count,
        "return_items": [
            return_snapshot(r, conflicts, abstract_checked=seen)
            for r, seen in zip(rows_online, checked, strict=True)
        ],
        "warnings": warnings[:],
    }


def search_literature(
    project: dict,
    plan: dict,
    *,
    online: bool = False,
    as_of: date | None = None,
    terms: list[str] | None = None,
    sources: list[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 15,
    page: int = 1,
    journal_issn: str | None = None,
    openalex_journals_only: bool = False,
    include_partial_dates: bool = False,
    wait_seconds: int = 10,
    openalex_api_key: str | None = None,
) -> list[dict]:
    if not isinstance(project, dict) or not isinstance(plan, dict) or type(online) is not bool:
        raise ValueError("请提供项目、方案和明确的联网选项")
    validate_article_wait(wait_seconds, sources)
    if wait_seconds == 30 and (not online or terms is None):
        raise ValueError("延长等待仅用于已预览并经授权的单入口主题查文。")
    if any(not isinstance(plan.get(k, ""), str) for k in ("method", "basis", "id")):
        raise ValueError("方案方法、基组和标识应为文本")
    if openalex_api_key is not None:
        _openalex.validate_openalex_key(openalex_api_key)
        if (
            not online
            or not isinstance(sources, list)
            or not any(s in _openalex.SOURCES for s in sources)
        ):
            raise ValueError("请先选择 OpenAlex 或国内 OpenAlex 并授权本次联网。")
    if journal_issn is not None and (not online or terms is None or sources is None):
        raise ValueError("单刊 ISSN 检索须先预览公开检索词和支持的来源，并授权本次联网。")
    if type(openalex_journals_only) is not bool:
        raise ValueError("OpenAlex 仅期刊选项必须为布尔值。")
    if openalex_journals_only and (not online or terms is None or sources is None):
        raise ValueError("只查期刊论文和综述须先预览检索词与通用 OpenAlex 来源，并单独授权本次联网。")
    if type(include_partial_dates) is not bool:
        raise ValueError("日期不确定候选选项必须为布尔值")
    if include_partial_dates and (not online or terms is None or sources is None):
        raise ValueError("保留日期不确定候选须先预览检索词与国内期刊来源，并单独授权本次联网。")
    validate_page(page, sources if isinstance(sources, list) else [])
    if page > 1 and (not online or terms is None or sources is None):
        raise ValueError("指定页码须先预览公开检索词与来源，并单独授权本次联网。")
    topics = _topics(plan)
    method = _method(plan, topics)
    today = as_of or reference_day.current()
    start = window_start(today)
    refs = {}
    warnings = []
    info = {}
    for paper in _catalog():
        if start <= date.fromisoformat(paper["date"]) <= today:
            match = _match(paper, topics, method, plan.get("basis", ""), plan)
            if match:
                refs[doi_key(paper["doi"])] = _reference(paper, match, plan)
    if online:
        if terms is None and sources is None and date_from is None and date_to is None and limit == 15:
            # Backwards-compatible controlled query, even if the project has a recognisable system.
            papers = crossref(topics, method, start, today, warnings)
            refs = {
                reference_key(r): r for r in updates.screen(refs.values(), getattr(papers, "flags", {}))
            }
            for paper in papers:
                raw = paper["date"]
                if start.isoformat()[: len(raw)] <= raw <= today.isoformat()[: len(raw)]:
                    ref = _reference(paper, None, plan)
                    key = reference_key(ref)
                    refs[key] = merge_references([refs[key], ref])[0] if key in refs else ref
        else:
            if terms is None or sources is None:
                raise ValueError("新检索须一并提供已预览的公开检索词和来源")
            preview = preview_search(
                project,
                plan,
                terms=terms,
                sources=sources,
                date_from=date_from,
                date_to=date_to,
                limit=limit,
                page=page,
                journal_issn=journal_issn,
                openalex_journals_only=openalex_journals_only,
                include_partial_dates=include_partial_dates,
                wait_seconds=wait_seconds,
                as_of=today,
            )
            info = _interactive(refs, plan, preview, warnings, openalex_api_key=openalex_api_key)
    result = apply_rankings(list(refs.values()), project.get("rankings", {}), as_of=today)
    result.search_info = info
    result.warnings.extend(warnings)
    if not any(r["verified"] for r in result):
        result.warnings.append("当前方向和方法尚无满足全部条件的近两年论文。待核实项不作为合格引用。")
    return result
