"""Complete, public citation versions for a read-only, cross-project ordinary library."""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from html import escape

from .. import __version__, attribution
from ..curation._fields import project_fields
from ..review_archive import build_commit, review_zip
from . import csl, export
from .records import LABELS, csl_names, ordinary_only

_KINDS = {"manual": "人工新建", "corrected": "人工校补", "reused": "跨项目复用"}
_TYPES = {
    "journal-article": "期刊论文",
    "review": "综述",
    "conference": "会议论文",
    "book": "图书",
    "thesis": "学位论文",
    "other": "其他",
}
_CHANNELS = {**LABELS, "manual": "人工录入或校补", "reuse": "书目复用"}
_FIELDS = (
    "title",
    "authors",
    "journal",
    "date",
    "year",
    "volume",
    "issue",
    "pages",
    "page",
    "article_number",
    "language",
    "issn",
    "issns",
    "doi",
    "document_type",
)


def _public(row):
    """No audit notes, search terms, classifications, user-supplied sources or addresses."""
    if row.get("bibliography_exportable") is not True or not export.bibliography_exportable(row):
        raise ValueError
    record = project_fields({key: row[key] for key in _FIELDS if key in row})
    del record["keywords"], record["classifications"]
    record["year"] = record["date"][:4]
    if record["year"] != str(row["year"]):
        raise ValueError
    if record["language"] == "unknown":
        record["language"] = ""
    # Only pre-existing CSL parts that still render exactly as this whole byline.
    names = []
    if row.get("import_format") == "csl-json" and not ordinary_only(row):
        names = csl_names(row.get("csl_authors"), record["authors"])
        if not any("family" in name for name in names):
            names = []
    record["author_details"] = ""
    if names:
        labels = {"literal": "整名", "family": "姓", "given": "名"}
        display = [{labels[key]: val for key, val in name.items()} for name in names]
        record["author_details"] = json.dumps(display, ensure_ascii=False, sort_keys=True)
    return record, names


def _origin(row, project, position):
    kind = "一般文库"
    if ordinary_only(row):
        kind = _KINDS[row["curation"]["kind"]]
    sources = row.get("sources", [])
    if not isinstance(sources, list):
        raise TypeError
    labels = dict.fromkeys(_CHANNELS[s] for s in sources if isinstance(s, str) and s in _CHANNELS)
    return {"project": project, "position": position, "kind": kind, "sources": list(labels)}


def _compact(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _hints(groups):
    """Title similarities are navigation hints only. Bound even a dense cluster of 2000 hits."""
    indexes = defaultdict(int)
    keys = defaultdict(set)
    absent = 0
    for group in groups:
        bit = 1 << (group["id"] - 1)
        if not group["doi"]:
            absent |= bit
        for variant in group["variants"]:
            r = variant["record"]
            title = _compact(r["title"])
            if title:
                keys[bit].add(("title", title))
            # Catch a changed subtitle or a typo without requiring a language model.
            if len(title) >= 8:
                author = _compact(r["authors"][0])
                for side, text in (("start", title[:8]), ("end", title[-8:])):
                    keys[bit].add((side, author, r["year"], text))
        for key in keys[bit]:
            indexes[key] |= bit
    for group in groups:
        bit = 1 << (group["id"] - 1)
        peers = 0
        for key in keys[bit]:
            matches = indexes[key]
            if key[0] != "title" and group["doi"]:
                matches &= absent
            peers |= matches
        peers &= ~bit
        group["similar_count"] = peers.bit_count()
        neighbors = []
        while peers and len(neighbors) < 12:
            low = peers & -peers
            neighbors.append(low.bit_length())
            peers -= low
        group["similar"] = neighbors


class Library:
    """Keep original selection order. Do not run the single-library fallback deduplicator again."""

    def __init__(self):
        self.count = 0
        self.groups = {}
        self.versions = {}
        self.author_parts = {}
        self.size = 0

    def add(self, row, project, position):
        record, names = _public(row)
        origin = _origin(row, project, position)
        text = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.size += len(text.encode())
        self.count += 1
        if text in self.versions:
            self.versions[text]["origins"].append(origin)
            return
        key = record["doi"] or text
        if key not in self.groups:
            self.groups[key] = {"id": len(self.groups) + 1, "doi": record["doi"], "variants": []}
        vid = len(self.versions) + 1
        version = {"id": vid, "record": record, "origins": [origin]}
        self.versions[text] = version
        if names:
            self.author_parts[vid] = names
        self.groups[key]["variants"].append(version)

    def preview(self):
        groups = list(self.groups.values())
        for group in groups:
            first, *others = group["variants"]
            group["differences"] = [
                key
                for key, val in first["record"].items()
                if any(v["record"][key] != val for v in others)
            ]
        _hints(groups)
        counts = {
            "input": self.count,
            "groups": len(groups),
            "folded": self.count - len(self.versions),
            "conflicts": sum(len(g["variants"]) > 1 for g in groups),
            "similar": sum(g["similar_count"] > 0 for g in groups),
        }
        return {"counts": counts, "groups": groups}

    def selected(self, ids):
        wanted = set(ids)
        if not wanted or len(wanted) != len(ids):
            raise ValueError("请至少保留一条题录，不能重复选择。")
        chosen = []
        for group in self.groups.values():
            versions = [v for v in group["variants"] if v["id"] in wanted]
            if len(versions) > 1:
                raise ValueError("同一 DOI 只能选一个完整版本，请回到冲突组核对。")
            chosen.extend(versions)
        if len(chosen) != len(wanted):
            raise ValueError("选择中含有本次预览之外的版本，请重新核对。")
        return chosen

    def download(self, ids):
        chosen = self.selected(ids)
        items, mapping, tagged = [], [], []
        for number, variant in enumerate(chosen, start=1):
            # Build all formats in one pass, exclusively from the chosen version.
            row = variant["record"].copy()
            origins = variant["origins"]
            if parts := self.author_parts.get(variant["id"]):
                row.update(csl_authors=parts, import_format="csl-json")
            doi = row["doi"]
            key = doi or json.dumps(row, ensure_ascii=False, sort_keys=True)
            item = csl._item(row, key, doi, "bibliography")
            labels = list(dict.fromkeys(label for o in origins for label in o["sources"]))
            if labels:
                item["source"] = " / ".join(labels)
            items.append(item)
            tagged.append(export._record(dict(row, sources=labels), doi, merged=True))
            mapping.append({"number": number, "csl_id": item["id"], "origins": origins})
        if len({item["id"] for item in items}) != len(items):
            raise ValueError("书目标识冲突，请分批核对导出。")
        files = {
            "bibliography.ris": "".join(row[0] for row in tagged).encode(),
            "bibliography.enw": "".join(row[1] for row in tagged).encode(),
            "bibliography.csl.json": (json.dumps(items, ensure_ascii=False) + "\n").encode(),
            "review.html": _review(chosen),
        }
        return review_zip(
            files,
            "merged-library",
            commit=build_commit(),
            count=len(chosen),
            items=mapping,
            scope="已选普通书目。来源序号按本次项目顺序，位置按原方案已保存普通书目顺序。",
        )


def _rows(chosen):
    for n, variant in enumerate(chosen, 1):
        r = variant["record"]
        details = " · ".join(
            f"{label} {r[key]}"
            for key, label in (
                ("date", "出版"),
                ("volume", "卷"),
                ("issue", "期"),
                ("pages", "页"),
                ("article_number", "文章号"),
                ("issn", "ISSN"),
                ("language", "语种"),
            )
            if r[key]
        )
        attribution = [
            f"来源 {o['project']} · 第 {o['position']} 条 · {o['kind']}"
            + (" · " + " / ".join(o["sources"]) if o["sources"] else "")
            for o in variant["origins"]
        ]
        yield (
            f"<article><h2>{n}. {escape(r['title'])}</h2>"
            f"<p>{escape('；'.join(r['authors']))}</p>"
            f"<p>{escape(r['journal'])} · {_TYPES[r['document_type']]}<br>{escape(details)}</p>"
            f"<p>DOI　{escape(r['doi']) or '未提供'}</p>"
            f'<p class="source">{"<br>".join(escape(s) for s in attribution)}</p></article>'
        )


def _review(chosen):
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>跨项目合并书目 · MolWeave 机理谱</title>
<style>body{{font:1rem/1.6 system-ui;max-width:48rem;margin:2rem auto;padding:0 1rem;color:#152e39}}
article{{border-top:1px solid #b9cbd2;break-inside:avoid;overflow-wrap:anywhere}}
h2{{font-size:1.12rem}}p{{margin:.38rem 0}}.source{{color:#205365;margin-bottom:1rem}}</style>
<h1>跨项目合并书目 · {len(chosen)} 条</h1>
<p>普通书目，需另行核对原文与分区。编号与三份导入文件一致。来源号是本次预览的项目次序，条号是该项目已保存普通书目的位置。请在原机核对，缺号表示其他项未随包导出。</p>
<p>相同 DOI 仅保留所选的一份完整记录。无 DOI 只折叠完全相同的公开字段，近似标题仍可能重复。</p>
<p>EndNote 选 Reference Manager (RIS) 或 EndNote Import（ENW）。同一文库只需导入一种。也可用 CSL-JSON。先对照文章号、页码及姓名顺序。</p>
<p>{attribution.NAME} {__version__} · {attribution.CREDIT} · {attribution.SOURCE}<br>{attribution.TERMS}</p>
{"".join(_rows(chosen))}</html>""".encode()
