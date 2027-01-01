"""Stateless, read-only comparison of a saved export and a returned bibliography."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import Field

from . import __version__, records, reference_day, workflow
from .assistant._protocol import decode
from .bibliography import _MAX_CHARS, _MAX_RECORDS, delivery
from .literature import export
from .literature.csl import export_csl
from .models import BIBLIOGRAPHY_LIMIT, Payload, PlanChoice
from .storage import Conflict, Forbidden, Missing

CHECK = "/bibliography/return"
SUMMARY = CHECK + "/summary"
ACTIONS = (CHECK, SUMMARY)
MAX_BYTES = 10 * 1024**2
INVALID = (
    "请核对书目组、勾选、格式和文本长度（最多 200 万字符）。仅接受本机 JSON 正文，请勿提交路径或密钥。"
)
_STALE = "项目、方案、分区条件或已保存的勾选有变，请重新打开项目并核对本组。"
_STATUSES = ("matched", "changed", "missing", "extra", "duplicate", "unresolved", "skipped")
_LIMITS = "只核对本格式可表示的核心字段，不核验原刊、软件兼容性、方法采用、SCIE 或期刊分区。"


class _Filter(Payload):
    scheme: Literal["jcr", "cas"]
    ranks: list[Annotated[str, Field(max_length=4)]] = Field(min_length=1, max_length=2)


class Check(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)
    as_of: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    kind: Literal["bibliography", "references"]
    selected_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        max_length=BIBLIOGRAPHY_LIMIT
    )
    reference_filter: _Filter | None
    format: Literal["auto", "ris", "endnote", "csl-json"]
    text: str = Field(min_length=1, max_length=_MAX_CHARS)
    confirmed: bool = False


class Summary(Check):
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")


def parse(body, *, summary=False):
    try:
        return (Summary if summary else Check).model_validate(decode(body.decode("utf-8")))
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _selection(project, query):
    ordinary = query.kind == "bibliography"
    ids = project.get("selected_bibliography_ids" if ordinary else "selected_literature_ids", [])
    expected = None if ordinary else project.get("reference_filter")
    actual = query.reference_filter.model_dump() if query.reference_filter else None
    if (
        not project.get("selected_plan_id")
        or project["selected_plan_id"] != query.plan_id
        or project["updated_at"] != query.updated_at
        or ids != query.selected_ids
        or actual != expected
    ):
        raise Conflict(_STALE)
    if not ids:
        raise Conflict("本组尚未勾选题录，请先勾选并保存。")
    if len(ids) > _MAX_RECORDS:
        raise ValueError("本组已保存超过 500 条，请缩小基准范围再核对。未截取部分记录。")
    try:
        current = workflow.reference_state(project)
        return (
            records.selected_bibliography(current)
            if ordinary
            else workflow.matching_references(current)
        )
    except (Conflict, Missing, ValueError, KeyError, TypeError):
        raise Conflict("本组的勾选已失效，请重新核对题录、有效日期和分区条件并保存。") from None


def _baseline(selected, kind, fmt):
    """Use precisely the current writer's fields, including its serial and precision policy."""
    general = kind == "bibliography"
    try:
        rows, warnings = export._selection(selected, candidate=False, general=general)
        if warnings or len(rows) != len(selected):
            raise ValueError
        if fmt == "csl-json":
            text = export_csl(selected, kind=kind).decode("utf-8")
        else:
            pos = 0 if fmt == "ris" else 1
            text = "".join(export._record(r, doi, general=general)[pos] for r, doi in rows.values())
        if len(text) > _MAX_CHARS:
            raise Conflict("本组导出文本超过 200 万字符，请缩小基准后重试。")
        _, items = delivery.read(text, fmt)
        for item, (ref, doi) in zip(items, rows.values(), strict=True):
            if (
                item.fields is None
                or item.doi != doi
                or len(item.fields["authors"]) != len(ref["authors"])
            ):
                raise ValueError
    except (ValueError, TypeError, KeyError):
        raise Conflict("本组无法完整复核。请检查失效题录、重复项与字段格式，重新保存。") from None
    return items


def _diff(first, others):
    changes = set()
    # Compare display text for every entry. Also compare CSL name components
    # within a duplicate group even when the first file is a tagged format.
    structured = first.structured
    for other in others:
        changes.update(k for k in delivery.FIELDS if first.fields[k] != other.fields[k])
        if other.structured is not None:
            if structured is not None and structured != other.structured:
                changes.add("authors")
            structured = other.structured
    return [k for k in delivery.FIELDS if k in changes]


def _location_note(value, other, message):
    """Flag a possible move for human review. The fields stay distinct."""
    if not value or not other:
        return
    if value == other:
        yield message
    elif value.isdecimal() and other.isdecimal() and value.lstrip("0") == other.lstrip("0"):
        yield "疑似页码与文章号错栏，前导零也有变化，请按原刊逐栏核实。"


def _differences(left, right, changes):
    old, new = left.fields, right.fields
    if "authors" in changes:
        a, b = old["authors"], new["authors"]
        if a == b:
            yield "署名显示相同，CSL 整名与拆分姓名的表示有变化。"
        elif len(a) != len(b):
            yield f"作者人数由 {len(a)} 变为 {len(b)}，请逐位核对有无缺漏、合并或截断。"
        elif Counter(a) == Counter(b):
            yield "作者名单相同，署名次序有变化。"
        else:
            yield "作者人数未变，署名文字或拆分方式有差异。"
    if "date" in changes and len(old["date"]) != len(new["date"]):
        yield "出版日期精度有变化，未按缺失的月或日补值。"
    if "pages" in changes or "article_number" in changes:
        yield from _location_note(
            old["article_number"], new["pages"], "原文章号出现在副本的页码栏，请分别核对文章号与页码。"
        )
        yield from _location_note(
            old["pages"], new["article_number"], "原页码出现在副本的文章号栏，不能当作同一字段。"
        )
    for key in ("pages", "article_number"):
        a, b = old[key], new[key]
        if key in changes and a.isdecimal() and b.isdecimal() and a.lstrip("0") == b.lstrip("0"):
            yield "前导零有变化，请保留原刊编号。"
    if "pages" in changes and "-" in old["pages"] and new["pages"]:
        yield "请核对完整起止页，仅首页或缩写页码未按完整范围处理。"


def _group(left, right, *, files):
    entries = left + right
    first = entries[0]
    changes = []
    if files:
        notes = [
            f"{label} #{entry.index} · {note}"
            for label, side in (("基准", left), ("副本", right))
            for entry in side
            for note in entry.issues
        ]
    else:
        notes = list(dict.fromkeys(note for entry in entries for note in entry.issues))
    if first.fields is None:
        status = "skipped"
    elif not first.doi:
        status = "unresolved"
        notes.append("缺少可核对的独立 DOI，保留此位置，不按题名或链接推断对应关系。")
    elif len(right) > 1 or len(left) > 1:
        status = "duplicate"
        changes = _diff(first, entries[1:])
        notes.append("同一 DOI 多次出现，未合并或自动选取。")
        if files:
            if not left:
                notes.append("基准中没有此 DOI，副本有多条，请逐条核对。")
            elif not right:
                notes.append("副本中没有此 DOI，基准有多条，请逐条核对。")
            if left and _diff(left[0], left[1:]):
                notes.append("基准内重复项之间有字段冲突，请先对照各条原文。")
        if right and _diff(right[0], right[1:]):
            notes.append("副本内重复项之间有字段冲突，请先对照各条原文。")
    elif not right:
        status = "missing"
        notes.append("未在副本的有效 DOI 中找到，请同时检查跳过项和无 DOI 的位置。")
    elif not left:
        status = "extra"
        notes.append(("基准" if files else "本组") + "未找到此 DOI，请核对有无误选或标识变更。")
    else:
        changes = _diff(first, right)
        if first.doc != right[0].doc:
            notes.append("文献类型有差异，请回原文件核对。")
        status = "changed" if changes else ("unresolved" if notes else "matched")
        notes.extend(_differences(first, right[0], changes))
        missing = [
            label
            for key, label in (("volume", "卷"), ("issue", "期"), ("issn", "ISSN"))
            if not first.fields[key] and not right[0].fields[key]
        ]
        if not any(item.fields["pages"] or item.fields["article_number"] for item in entries):
            missing.append("页码或文章号")
        if missing:
            notes.append("两边均未列出" + "、".join(missing) + "，这些字段未核对。")
        if len(first.fields["date"]) < 10 or len(right[0].fields["date"]) < 10:
            notes.append("日期仅比较已列出的精度，不推定完整出版日。")
    return {
        "status": status,
        "doi": first.doi,
        "baseline": [e.public(baseline=not files) for e in left],
        "received": [e.public() for e in right],
        "changes": changes,
        "notes": notes,
    }


def compare(baseline, received, *, files=False):
    # The side and ordinal make every unusable identifier an independent item.
    groups = defaultdict(lambda: ([], []))
    for side, items in enumerate((baseline, received)):
        for item in items:
            groups[item.doi or (side, item.index)][side].append(item)
    rows = [_group(left, right, files=files) for left, right in groups.values()]
    stats = Counter(r["status"] for r in rows)
    counts = {"baseline": len(baseline), "received": len(received), **{k: stats[k] for k in _STATUSES}}
    return counts, rows


def _digest(data):
    return sha256(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def redacted_rows(rows):
    return [
        {
            "status": row["status"],
            "changes": row["changes"],
            **{side: [item["index"] for item in row[side]] for side in ("baseline", "received")},
        }
        for row in rows
    ]


def _redact(result):
    return {
        "version": __version__,
        "rows": redacted_rows(result["rows"]),
        **{k: result[k] for k in ("kind", "format", "as_of", "counts", "warnings")},
    }


def check(store, pid, query):
    if not query.confirmed:
        raise Forbidden("请先确认有权在本机核对该份书目。")
    if query.as_of != reference_day.current().isoformat():
        raise Conflict(reference_day.STALE)
    project = store.load(pid)
    selected = _selection(project, query)
    fmt, received = delivery.read(query.text, query.format)
    counts, rows = compare(_baseline(selected, query.kind, fmt), received)
    warnings = []
    if counts["skipped"] or counts["unresolved"]:
        warnings.append("请先核对跳过和无法确定的位置，再判断是否确有漏项。")
    warnings.append(_LIMITS)
    result = {
        **query.model_dump(include={"plan_id", "updated_at", "kind", "as_of", "reference_filter"}),
        "format": fmt,
        "counts": counts,
        "rows": rows,
        "warnings": warnings,
    }
    fingerprint = _digest(
        [
            __version__,
            pid,
            query.selected_ids,
            query.format,
            sha256(query.text.encode()).hexdigest(),
            result,
        ]
    )
    if isinstance(query, Summary) and query.fingerprint != fingerprint:
        raise Conflict("副本、基准或核对结果已变化，请重新核对后再下载摘要。")
    if store.load(pid) != project or reference_day.local_day() != reference_day.current():
        raise Conflict(_STALE)
    if isinstance(query, Summary):
        return _redact(result)
    return {**result, "fingerprint": fingerprint}
