"""UTF-8 EndNote Tagged and RIS. Notes keep the claim and its evidence together."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from ..citation_tags import BIBLIOGRAPHY, CANDIDATES, LIBRARY_TAGS
from .online import UPSTREAMS, doi_key
from .records import LABELS, ordinary_only, reference_key


def _line(value):
    # Untrusted CSV and external title data must never start a new tag.
    return " ".join(str(value or "").replace("\x00", "").split())


def _published(row):
    """Export only a supplied, valid month or day consistent with the record's year."""
    raw = row.get("date")
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?", raw):
        return ""
    try:
        date.fromisoformat(raw + "-01" if len(raw) == 7 else raw)
    except ValueError:
        return ""
    return raw if raw[:4] == _line(row["year"]) else ""


def _stored_provider(row):
    """Shared exports identify the selected public channel, never the local audit snapshot."""
    audit = row.get("curation")
    if not isinstance(audit, dict) or audit.get("kind") != "corrected":
        return ""
    stored = audit.get("stored_source")
    source = stored.get("source") if isinstance(stored, dict) else None
    if isinstance(source, str) and source in UPSTREAMS and row.get("sources") == [source, "manual"]:
        return LABELS[source]
    return ""


def _wos_serials(row):
    """Preserve a labelled WoS pair on its own citation, never borrow identifiers."""
    if row.get("import_format") != "wos" or ordinary_only(row):
        return ()
    from .journal import journal_code

    try:
        codes = tuple(journal_code(row.get(f)) for f in ("print_issn", "electronic_issn"))
    except ValueError:
        return ()
    if list(codes) == row.get("issns") and codes[0] != codes[1] and row.get("issn") in codes:
        return codes
    return ()


def _record(
    r, doi, *, candidate=False, general=False, merged=False, citation_label="", legacy_tags=False
):
    pages = _line(r.get("pages") or r.get("page"))
    number = _line(r.get("article_number"))
    pieces = re.split(r"\s*[-–—]\s*", pages, maxsplit=1)
    url = "https://doi.org/" + doi if doi else ""
    if not url and not ordinary_only(r):
        for row in r.get("source_records", []):
            if row.get("source") in ("doaj", "cn_doaj") and re.fullmatch(
                r"https://doaj\.org/article/[a-fA-F0-9]{32}", row.get("metadata_url", "")
            ):
                url = row["metadata_url"]
                break
    typ = r.get("document_type", "journal-article")
    ris_type, enw_type, ris_field, enw_field = {
        "book": ("BOOK", "Book", "PB", "I"),
        "thesis": ("THES", "Thesis", "PB", "I"),
        "conference": ("CPAPER", "Conference Paper", "T2", "B"),
        "other": ("GEN", "Generic", "T2", "B"),
    }.get(typ, ("JOUR", "Journal Article", "JF", "J"))
    note = " · ".join(filter(None, [_line(r.get(k)) for k in ("plan_id", "relevance", "evidence")]))
    marker = CANDIDATES if candidate else ""
    stored = _stored_provider(r) if general else ""
    # Precision belongs to the final row, independent of how it entered this
    # library. Never borrow dates or languages from the audit/source history.
    published = _published(r)
    language = r["language"] if r.get("language") in ("zh", "en") else ""
    if candidate:
        note = f"{marker}，不属于合格参考文献。建议单独导入临时库。{note}"
    if citation_label and general:
        marker = BIBLIOGRAPHY
        note = "本组仅作补读，不作为严格引用或分区依据。"
    elif merged:
        marker = BIBLIOGRAPHY
        note = "跨项目合并的普通书目。请对照原文核查，不作为严格引用或分区依据。"
    elif general:
        marker = BIBLIOGRAPHY
        if ordinary_only(r):
            # Keep audit notes and source alternatives in the project, not in shared libraries.
            audit = r.get("curation") or {}
            action = {"manual": "人工新建", "corrected": "人工校补", "reused": "跨项目复用"}.get(
                audit.get("kind"), "独立副本"
            )
            note = f"{marker}，{action}。未核实原文方法及分区，不作为严格引用。"
            compared = [
                LABELS[row["source"]]
                for row in audit.get("options", [])
                if row.get("record") and row.get("source") in ("crossref", "openalex", "europe_pmc")
            ]
            if compared:
                note += " · 比对来源 " + " / ".join(compared)
            if stored:
                note += " · 校补采用已存来源 " + stored
        else:
            status = "另有经核查的方法步骤" if r.get("verified") else "未核实或不符合严格筛选"
            note = f"{marker}，{status}。此处为独立书目，不作为严格引用。{note}"
    sources = r.get("sources") or []
    if ordinary_only(r):
        sources = [
            s for s in sources if isinstance(s, str) and (s in LABELS or s in ("manual", "reuse"))
        ]
    if citation_label:
        note = " · ".join(filter(None, [citation_label, note]))
    if sources and not stored:
        note += " · 来源 " + " / ".join(sources)
    if r.get("search_terms") and not ordinary_only(r):
        note += " · 检索词 " + " | ".join(r["search_terms"])
        note += " · 检索时间 " + _line(r.get("searched_at"))
    authors = [_line(a) for a in r["authors"]]
    serials = _wos_serials(r) or (r.get("issn"),)
    # Older projects can contain earlier list labels alongside real keywords.
    # Filter after tag sanitization, without changing the stored evidence.
    # Only the receipt checker can request the historical byte representation.
    keywords = r.get("keywords", [])
    if not legacy_tags:
        keywords = [v for v in keywords if _line(v) not in LIBRARY_TAGS]
    ris = [
        ("TY", ris_type),
        *(("AU", a) for a in authors),
        ("PY", r["year"]),
        ("DA", published),
        ("LA", language),
        ("TI", r["title"]),
        (ris_field, r["journal"]),
        ("VL", r.get("volume")),
        ("IS", r.get("issue")),
        ("SP", pieces[0]),
        ("EP", pieces[1] if len(pieces) == 2 else ""),
        ("C7", number),
        *(("SN", code) for code in serials),
        ("DO", doi),
        ("UR", url),
        ("KW", marker),
        *(("KW", v) for v in keywords),
        ("N1", note),
    ]
    enw = [
        ("0", enw_type),
        *(("A", a) for a in authors),
        ("D", r["year"]),
        ("8", published),
        ("G", language),
        ("T", r["title"]),
        (enw_field, r["journal"]),
        ("V", r.get("volume")),
        ("N", r.get("issue")),
        ("P", pages),
        ("]", number),
        *(("@", code) for code in serials),
        ("R", doi),
        ("U", url),
        ("K", marker),
        *(("K", v) for v in keywords),
        ("Z", note),
    ]
    return (
        "".join(f"{tag}  - {_line(v)}\r\n" for tag, v in ris if _line(v)) + "ER  - \r\n\r\n",
        "".join(f"%{tag} {_line(v)}\r\n" for tag, v in enw if _line(v)) + "\r\n",
    )


def bibliography_exportable(r):
    return bool(
        not r.get("metadata_incomplete")
        and isinstance(r.get("authors"), list)
        and r["authors"]
        and all(isinstance(a, str) and _line(a) for a in r["authors"])
        and _line(r.get("title"))
        and _line(r.get("journal"))
        and re.fullmatch(r"[12][0-9]{3}", _line(r.get("year")))
    )


def candidate_exportable(ref):
    return bool(
        not ordinary_only(ref)
        and ref.get("verified") is False
        and not any(ref.get("eligible", {}).values())
        and not ref.get("metadata_incomplete")
        and bibliography_exportable(ref)
    )


def export_candidates(references: list[dict], out_dir: Path) -> dict:
    """A separate, explicitly marked temporary library. Never mix in approved records."""
    return _export(references, out_dir, candidate=True)


def export_endnote(references: list[dict], out_dir: Path) -> dict:
    return _export(references, out_dir, candidate=False)


def export_bibliography(references: list[dict], out_dir: Path) -> dict:
    """Explicitly selected general references, including citations without a DOI."""
    return _export(references, out_dir, candidate=False, general=True)


def _selection(references, *, candidate, general=False):
    """One eligibility check and first-occurrence ordering for all three formats."""
    if not isinstance(references, list) or not all(isinstance(r, dict) for r in references):
        raise ValueError("请提供已确认的文献列表")
    rows, warnings = {}, []
    for r in references:
        if ordinary_only(r) and not general:
            warnings.append("校补、新建或复用的副本仅可导出为普通书目。")
            continue
        if general:
            if not bibliography_exportable(r):
                warnings.append("题录缺少可导入的作者、题名、载体或年份，已跳过。")
                continue
        elif candidate:
            if not candidate_exportable(r):
                warnings.append("跳过已合格或题录不完整的条目。")
                continue
        elif (
            r.get("verified") is not True
            or any(
                r.get(key) is False
                for key in ("in_window", "metadata_verified", "method_verified", "scie")
            )
            or r.get("metadata_incomplete")
            or ("eligible" in r and not any(r["eligible"].values()))
        ):
            warnings.append("跳过未核准或已过期的文献。")
            continue
        key = reference_key(r)
        doi = doi_key(r.get("doi"))
        if not bibliography_exportable(r) or (not doi and not (general or candidate)):
            raise ValueError("已选题录缺少可导入的作者、标题、刊名、年份或 DOI")
        if key in rows:
            warnings.append("重复题录只导出一次。")
            continue
        rows[key] = (r, doi)
    return rows, warnings


def _export(references, out_dir, *, candidate, general=False):
    rows, warnings = _selection(references, candidate=candidate, general=general)
    if not rows:
        msg = "没有可导出的候选题录。" if candidate else "没有选中已核验的文献，未写入题录。"
        return {"files": [], "warnings": warnings or ["未选择普通书目。" if general else msg]}
    pairs = [_record(r, doi, candidate=candidate, general=general) for r, doi in rows.values()]
    folder = Path(out_dir)
    stem = "bibliography" if general else "candidates" if candidate else "references"
    label = "普通书目" if general else "待核实候选" if candidate else "EndNote"
    files = [
        {"path": stem + ".ris", "label": label + " · Reference Manager (RIS)", "kind": "ris"},
        {"path": stem + ".enw", "label": label + " · EndNote Import", "kind": "enw"},
    ]
    paths = [folder / f["path"] for f in files]
    if folder.is_symlink() or not folder.is_dir() or any(p.exists() or p.is_symlink() for p in paths):
        raise ValueError("请提供独立的真实输出目录，文件不能已存在或为符号链接")
    created = []
    try:
        for i, path in enumerate(paths):
            with path.open("xb") as out:
                created.append(path)
                out.write("".join(pair[i] for pair in pairs).encode("utf-8"))
    except OSError as exc:
        for path in created:
            path.unlink(missing_ok=True)
        raise RuntimeError("文献写入失败，请检查目录权限和剩余空间") from exc
    return {"files": files, "warnings": warnings}
