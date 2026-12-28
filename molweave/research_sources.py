"""A numbered, ordered projection of the two explicitly saved citation selections."""

from __future__ import annotations

from . import checklist, records, workflow
from .literature import checklist_export, export, merged, reference_checklist
from .literature.search import window_start
from .models import RANKS, References
from .research_ooxml import Section
from .storage import Conflict

MAX_CITATIONS = 200
RANK_NAMES = {"jcr": "JCR JIF", "cas": "中科院大类"}


def _evidence(p, plan, selected, today):
    # The portable checklist already protects user attestations, exact locators,
    # local ranking-table labels and queries. Only process the strict selection.
    grades = {
        r["id"]: {
            **{
                s: checklist._matches(p, r, {"scheme": s, "ranks": ranks}) for s, ranks in RANKS.items()
            },
            "saved": True,
        }
        for r in selected
    }
    view = reference_checklist(
        plan,
        selected,
        as_of=today.isoformat(),
        saved_filter=p["reference_filter"],
        selected_ids=p["selected_literature_ids"],
        eligible=grades,
        software={},
    )
    shared = checklist_export._shared_view(view)
    return [
        {
            key: item[key]
            for key in (
                "evidence_type",
                "cited_method",
                "cited_basis",
                "coverage",
                "locator",
                "relevance",
                "scie",
                "scie_source",
                "rankings",
                "eligible",
                "date_precision",
                "in_window",
            )
        }
        for item in shared["rows"]
    ]


def _rank_text(scheme, items):
    labels = []
    for rank in items:
        grade = rank["rank"] + (" 区" if scheme == "cas" else "")
        origin = "用户受信表" if rank["origin"] == "user" else "公开核验"
        label = f"{origin} · {rank['year']} 年 {rank['category']} {grade}"
        if rank.get("position"):
            label += f"（{rank['position']}）"
        if rank.get("jif"):
            label += f"，JIF {rank['jif']}"
        labels.append(label)
    return " / ".join(labels) or "缺少可核实记录"


def _support(row):
    item = row["evidence"]
    step = item["relevance"]
    if item["evidence_type"] == "builtin" and item["cited_method"]:
        method = " / ".join(filter(None, [item["cited_method"], item["cited_basis"]]))
        where = f"（{item['locator']}）" if item["locator"] else ""
        step = f"内置原文对照{where}　{method}。{step}"
    return f"{row['marker']} {step}"


def _citation(rec):
    row = rec["record"]
    parts = [row["journal"], row["date"]]
    for field, label in (
        ("volume", "卷"),
        ("issue", "期"),
        ("pages", "页"),
        ("article_number", "文章号"),
    ):
        if row[field]:
            parts.append(f"{label} {row[field]}")
    parts.append("DOI " + row["doi"] if row["doi"] else "未提供 DOI")
    return f"{rec['marker']} {'、'.join(row['authors'])}。{row['title']}。" + "，".join(parts) + "。"


def _group(files, group, rows, evidence=()):
    if not rows:
        return []
    general = group == "bibliography"
    code = "B" if general else "R"
    chosen, warnings = export._selection(rows, candidate=False, general=general)
    if warnings or len(chosen) != len(rows):
        raise ValueError
    ris, enw, index = [], [], []
    for pos, (ref, doi) in enumerate(chosen.values(), 1):
        # Reuse the cross-library validator. Pass only bibliographic fields to
        # the tag writer, never its optional history, retrieval or note fields.
        record, _ = merged._public(ref)
        del record["author_details"]
        if record["doi"] != doi:
            raise ValueError
        origin = merged._origin(ref, 1, pos)
        kind = origin["kind"] if general else "严格文献"
        sources = origin["sources"] or [kind]
        marker = f"[{code}{pos}]"
        item = {
            "marker": marker,
            "group": group,
            "position": pos,
            "record": record,
            "sources": sources,
            "kind": kind,
        }
        if not general:
            item["evidence"] = evidence[pos - 1]
        index.append(item)
        pair = export._record(
            {**record, "sources": sources},
            doi,
            general=general,
            citation_label=f"{marker} " + ("普通书目" if general else "严格文献"),
        )
        ris.append(pair[0])
        enw.append(pair[1])
    files[group + ".ris"] = "".join(ris).encode()
    files[group + ".enw"] = "".join(enw).encode()
    return index


def _selection(project, plan, q, today, files):
    refs = project["selected_literature_ids"] if q.include_references else []
    books = project.get("selected_bibliography_ids", []) if q.include_bibliography else []
    if len(refs) + len(books) > MAX_CITATIONS:
        raise Conflict("严格文献与普通书目合计最多 200 条。请精简勾选或取消一组，再重新预览。")
    if not refs and not books:
        return [], []
    current = workflow.reference_state(project, as_of=today)
    for ids, source in [
        (refs, current["literature"]),
        (books, [*current["literature"], *current.get("curated", [])]),
    ]:
        wanted = set(ids)
        if len(wanted) != len(ids) or sum(r["id"] in wanted for r in source) != len(ids):
            raise ValueError
    selected = workflow.matching_references(current) if refs else []
    approved = _evidence(current, plan, selected, today) if refs else []
    reading = records.selected_bibliography(current) if books else []
    return _group(files, "references", selected, approved), _group(files, "bibliography", reading)


def sections(project, plan, q, today, files):
    try:
        refs, books = _selection(project, plan, q, today, files)
        saved = References(ids=[], **project["reference_filter"])
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError) as exc:
        raise Conflict(
            "请检查严格文献的有效期、出处及分区，或普通书目的完整性与重复项。重新保存勾选或取消相应组后再预览。"
        ) from exc
    notes = []
    scope = {
        "as_of": today.isoformat(),
        "included": {"references": q.include_references, "bibliography": q.include_bibliography},
    }
    if q.include_references:
        scope.update(
            window_start=window_start(today).isoformat(), scheme=saved.scheme, ranks=saved.ranks
        )
        grades = "、".join(r + (" 区" if saved.scheme == "cas" else "") for r in saved.ranks)
        notes.append(
            f"严格文献限 {scope['window_start']} 至 {scope['as_of']} 发表的已选记录，含首尾两天。"
            f"须有可核对的题录、DOI、原文方法步骤及 SCIE 收录依据，按 {RANK_NAMES[saved.scheme]} 的 {grades} 筛选。"
        )
        if refs:
            notes.extend(
                [
                    "以下对应关系只涉及论文中已核对的步骤。请逐项复核体系、参照态和数值设置，另为没有覆盖的步骤补充原文。",
                    "JCR JIF 与中科院大类按各自数据年和学科分列。缺项表示暂无可核对的依据。核查出处见编号索引，用户受信表及个人核对细节留在本机。",
                ]
            )
            notes.extend(_support(row) for row in refs)
        else:
            notes.append(
                "本次没有已选的严格文献。请先查找同类体系的原文，定位方法与基组所在段落，再独立核对收录和分区年份。"
            )
    else:
        notes.append("本稿未附严格文献。定稿前须逐步补核原文方法、体系条件和独立分区出处。")
    if books:
        notes.append(
            f"普通书目共 {len(books)} 条，仅供补读。题录入选不能证明方法适用、全文内容或期刊分区。"
        )
    if refs or books:
        notes.append("方括号内为静态编号。按组在编号索引与文献库中查找，修订后请人工复核序号。")
    parts = [Section("文献依据与待核事项", notes)]
    if refs:
        rows = [("编号", "JCR JIF", "中科院大类")]
        for item in refs:
            ranks = item["evidence"]["rankings"]
            rows.append((item["marker"], *(_rank_text(s, ranks[s]) for s in RANK_NAMES)))
        parts[0].rows = rows
        parts[0].widths = (1080, 4950, 3330)
        parts.append(Section("严格文献", [_citation(row) for row in refs]))
    if books:
        parts.append(Section("普通书目", [_citation(row) for row in books]))
    return parts, {"scope": scope, "references": refs, "bibliography": books}
