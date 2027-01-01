"""Offline, independently selected bibliographic copies. Never mutate the evidence records."""

from __future__ import annotations

from hashlib import sha256

from molweave.literature import reference_key
from molweave.literature._europe_doi import IDENTITY
from molweave.literature.export import bibliography_exportable
from molweave.literature.records import LABELS, domestic_directory, journal_origin, ordinary_only
from molweave.literature.stored import matches_location

from ._fields import FIELDS, identifier, plain, project_fields, validate
from .stored import apply_stored, check_stored, view

__all__ = [
    "apply_stored",
    "check_stored",
    "compare",
    "doi_source",
    "make_record",
    "reuse_record",
    "stored_view",
]

_SECONDARY = ("openalex", "europe_pmc")


def _sources(record):
    """Only retain fixed service identifiers, never query strings, links or user-defined labels."""
    result = []
    labels = record.get("sources")
    if not isinstance(labels, list):
        labels = []
    rows = record.get("source_records")
    if not isinstance(rows, list):
        rows = []
    for value in [
        record.get("source"),
        *labels,
        *(row.get("source") for row in rows if isinstance(row, dict)),
    ]:
        if (
            isinstance(value, str)
            and (value in LABELS or value in {"manual", "reuse"})
            and value not in result
        ):
            result.append(value)
    return result


def _candidate(reference):
    if not isinstance(reference, dict):
        raise ValueError("请先选择普通未核实候选。")  # noqa: TRY004 - public validation error
    rows = reference.get("source_records") or []
    if (
        ordinary_only(reference)
        or any(reference.get(key) for key in ("verified", "method_verified", "builtin"))
        or reference.get("user_review") is not None
        and reference.get("user_review") is not False
        or (reference.get("pmcid") and reference.get("metadata_verified"))
        or not isinstance(reference.get("sources", []), list)
        or "builtin" in _sources(reference)
        or not isinstance(rows, list)
        or any(not isinstance(r, dict) or r.get("source") == "builtin" for r in rows)
    ):
        raise ValueError("仅可校补未核实的原始候选，不能改动内置、已核实或已校补的记录。")
    return project_fields(reference, partial=True)


def doi_source(reference):
    """Allow one missing DOI on a visible, saved ordinary copy. Not a general recopy API."""
    if ordinary_only(reference):
        check_stored(reference)
        if (
            not str(reference.get("id", "")).startswith("bib-")
            or reference.get("curation", {}).get("kind") not in {"manual", "corrected", "reused"}
            or reference.get("bibliography_exportable") is not True
            or reference.get("verified") is not False
            or reference.get("method_verified") is not False
            or reference.get("user_review")
            or reference.get("builtin")
        ):
            raise ValueError("请先核对原普通书目及其来源。")
        original = project_fields(reference)
    else:
        original = _candidate(reference)
    if original["doi"]:
        raise ValueError("此条目已有 DOI。请直接核对原刊，不可用另一条替换。")
    if original["document_type"] in {"thesis", "conference", "book"}:
        raise ValueError("这里只查期刊论文，请核对文献类型。")
    return original


def stored_view(reference):
    return view(reference, _candidate(reference))


def _option(source, record, identity=None, *, incomplete=False):
    if record is None:
        note = f"{LABELS[source]} 暂无可用题录。"
    elif not record["authors"]:
        note = f"{LABELS[source]} 未提供可用作者，请对照原文补全。"
    elif not all(record[k] for k in ("title", "journal", "date")):
        note = f"{LABELS[source]} 的题名、载体或日期不完整，请对照原文补全。"
    elif incomplete:
        note = "题录不完整，即使已有作者也须对照原文逐人核对。"
    else:
        note = ""
    option = {"source": source, "record": record, "warning": note}
    if source == "europe_pmc" and record:
        if not isinstance(identity, str) or not IDENTITY.fullmatch(identity):
            raise ValueError("无法核对 Europe PMC 记录号。")
        option["identity"] = identity
    elif identity is not None:
        raise ValueError("比对记录号不属于此来源。")
    return option


def compare(reference: dict, *, options: dict[str, dict | None]) -> dict:
    """Compare independently retrieved records without mixing, translating or reordering fields."""
    original = _candidate(reference)
    if not original["doi"]:
        raise ValueError("双源比对需要原始 DOI。无 DOI 时可以离线校补。")
    if (
        not isinstance(options, dict)
        or options.keys() - {"crossref", *_SECONDARY}
        or all(s in options for s in _SECONDARY)
    ):
        raise ValueError("请在 Crossref 之外只选 OpenAlex 或 Europe PMC。")
    views = []
    secondary = "europe_pmc" if "europe_pmc" in options else "openalex"
    for source in ("crossref", secondary):
        data = options.get(source)
        record = None
        if data is not None:
            record = _candidate(data)
            reported = data.get("sources", [data.get("source")])
            if (
                reported != [source]
                or data.get("source", source) != source
                or any(
                    row.get("source") != source
                    or (
                        row.get("doi")
                        and project_fields({"doi": row["doi"]}, partial=True)["doi"] != original["doi"]
                    )
                    for row in data.get("source_records") or []
                )
            ):
                raise ValueError("比对题录来源不一致，请重新查询。")
            if record["doi"] != original["doi"]:
                raise ValueError("来源返回的 DOI 与原题录不一致。")
        identity = data.get("source_id") if data and source == "europe_pmc" else None
        if data and source == "europe_pmc":
            rows = data.get("source_records") or []
            if (
                len(rows) != 1
                or rows[0].get("source_id") != identity
                or rows[0].get("mode") != "doi"
                or rows[0].get("upstream") != source
                or rows[0].get("doi") != original["doi"]
                or rows[0].get("metadata_url") != data.get("metadata_url")
                or not matches_location(rows[0], source, "doi", original["doi"])
            ):
                raise ValueError("Europe PMC 的来源与精确 DOI 记录无法对应。")
        views.append(
            _option(source, record, identity, incomplete=bool(data and data.get("metadata_incomplete")))
        )
    differences = [
        k for k in FIELDS if any(v["record"] and v["record"][k] != original[k] for v in views)
    ]
    warnings = [v["warning"] for v in views if v["warning"]]
    if "authors" in differences:
        warnings.append("不同来源的作者信息存在差异，请逐一核对姓名和署名顺序。")
    if secondary == "europe_pmc" and views[1]["record"]:
        europe = views[1]["record"]
        if europe["pages"]:
            warnings.append(
                "Europe PMC 的 pageInfo 保留在页码栏。单个数字也可能是首页或文章号，请依据原刊分栏，保留前导零。"
            )
        if "date" in differences:
            warnings.append("首发与印刷日期或精度可能不同。请按原刊核对，缺月或日时保留已知精度。")
        if "title" in differences:
            warnings.append("题名含字母间距、标点或文字差异，核对原刊后再逐项采用。")
    return {"original": original, "options": views, "differences": differences, "warnings": warnings}


def _options(comparison, original):
    # The application's confirmation token protects provenance. Re-project even these snapshots
    # so a new upstream field or diagnostic can never become part of the saved bibliography.
    if comparison is None:
        return []
    if (
        not isinstance(comparison, dict)
        or not original
        or not original["doi"]
        or comparison.get("original") != original
    ):
        raise ValueError("比对结果与当前原始题录不一致，请重新比对。")
    options = comparison.get("options")
    if (
        not isinstance(options, list)
        or len(options) != 2
        or not isinstance(options[1], dict)
        or options[1].get("source") not in _SECONDARY
    ):
        raise ValueError("比对结果不完整。")
    result = []
    for source, item in zip(("crossref", options[1]["source"]), options, strict=True):
        if not isinstance(item, dict) or item.get("source") != source or "record" not in item:
            raise ValueError("比对结果的来源无效。")
        record = item["record"]
        if record is not None:
            record = validate(record, partial=True)
            if record["doi"] != original["doi"]:
                raise ValueError("比对结果与当前 DOI 不一致。")
        partial = comparison.get("source_status", {}).get(source) == "partial"
        result.append(_option(source, record, item.get("identity"), incomplete=partial))
    return result


def _ordinary(fields, plan_id, sources, curation):
    """Construct from a whitelist. Never copy a project reference and try to delete private keys."""
    note = "普通书目，未核实原文方法与分区，不作为严格参考文献。"
    record = {
        **fields,
        "id": "bib-" + sha256(reference_key(fields).encode()).hexdigest()[:20],
        "plan_id": identifier(plan_id),
        "year": int(fields["date"][:4]),
        "issns": [fields["issn"]] if fields["issn"] else [],
        "sources": sources,
        "curation": curation,
        "verified": False,
        "metadata_verified": False,
        "method_verified": False,
        "scie": False,
        "eligible": {"jcr": False, "cas": False},
        "rankings": {"jcr": [], "cas": []},
        "coverage": "candidate",
        "bibliography_exportable": True,
        "candidate_exportable": False,
        "metadata_incomplete": False,
        "country": "unknown",
        "domestic": None,
        "relevance": note,
        "evidence": "",
        "source_records": [],
    }
    journal_origin(record, domestic_directory())
    # A directory URL is not part of a reused record. Classification here is local only.
    record.pop("domestic_evidence", None)
    return record


def make_record(
    fields: dict,
    *,
    plan_id: str,
    reference: dict | None = None,
    comparison: dict | None = None,
    basis: str,
    add_missing_doi: bool = False,
) -> dict:
    """Build a new ordinary citation. The caller checks project authorization and duplication."""
    original = None
    ref_id = None
    sources = []
    if reference is not None:
        original = doi_source(reference) if add_missing_doi else _candidate(reference)
        if reference.get("plan_id", plan_id) != plan_id:
            raise ValueError("请选择当前方案中的候选。")
        ref_id = identifier(reference.get("id"))
        sources = _sources(reference)
    if not isinstance(fields, dict):
        raise ValueError("请提供普通题录字段。")  # noqa: TRY004 - public validation error
    if reference and reference.get("metadata_incomplete") and "authors" not in fields:
        raise ValueError("原始作者可能不完整，请明确填写并确认署名顺序。")
    values = validate({**(original or {}), **fields})
    if add_missing_doi and (not original or not values["doi"] or comparison):
        raise ValueError("仅可给无 DOI 的普通书目补入经本人核对的 DOI。")
    if original and original["doi"] and values["doi"] != original["doi"]:
        raise ValueError("校补不能更换或清空原 DOI。")
    details = {
        "kind": "corrected" if original else "manual",
        "reference_id": ref_id,
        "original": original,
        "options": _options(comparison, original),
        "basis": plain(basis, required=True, limit=1000),
    }
    return _ordinary(values, plan_id, [s for s in sources if s != "manual"] + ["manual"], details)


def reuse_record(reference: dict, *, plan_id: str) -> dict:
    """Copy only complete public metadata into an independent, unverified bibliography record."""
    if (
        not isinstance(reference, dict)
        or reference.get("bibliography_exportable", True) is not True
        or reference.get("metadata_incomplete")
        or reference.get("metadata_conflict")
    ):
        raise ValueError("仅可复用字段完整、可导出普通书目的记录。")
    check_stored(reference)
    values = project_fields(reference)
    year = values["date"][:4]
    if str(reference.get("year", year)) != year or not bibliography_exportable(
        {**values, "year": year}
    ):
        raise ValueError("题录年份不一致或缺少必要字段，无法复用。")
    sources = [s for s in _sources(reference) if s != "reuse"]
    return _ordinary(values, plan_id, [*sources, "reuse"], {"kind": "reused"})
