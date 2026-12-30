"""Independent journal-level SCIE, JCR JIF and CAS evidence. No network access."""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import defaultdict
from datetime import date

from .. import reference_day

_KMMU = "https://ir.kmmu.edu.cn/Document/Detail/{}.html"
_MDPI = "https://www.mdpi.com/journal/"
_NATURE = _KMMU.format("CE1BC081347834F515B8D2D1DC48F9C0")
_DATA = _KMMU.format("BC3869E60BB97A738C030048C0406CC1")
_REPORTS = _KMMU.format("716410708375A146D906EE7DC0B1D619")
_IJMS = _KMMU.format("D6748FC2FFA9C4DE26EA0A9DA0165764")
_MOLECULES = _KMMU.format("20CD51E395C421C1B22352AC00D7E1F9")

# Scope of the 2026-12-29 recheck of the June 2026 institutional records.
# Other subjects, CAS tables and full-text method evidence are independent.
POSITION_SNAPSHOT = "2026-12-29"
POSITION_ISSNS = frozenset({"2041-1723", "2052-4463", "2045-2322"})

# JIF data year 2025 (2026 release). Institutional records show separate
# SCIE, JIF rank and CAS major category rows, even for the same journal.
JOURNALS = {
    "2079-4991": {
        "journal": "Nanomaterials",
        "scie_source": _MDPI + "nanomaterials/imprint",
        "jif": "4.8",
        "jif_source": "https://www.mdpi.com/news/17124",
        "jcr": [
            (category, "Q2", "https://www.mdpi.com/news/17124", "")
            for category in (
                "Chemistry, Multidisciplinary",
                "Materials Science, Multidisciplinary",
                "Nanoscience & Nanotechnology",
                "Physics, Applied",
            )
        ],
    },
    "2052-4463": {
        "journal": "Scientific Data",
        "scie_source": _DATA,
        "jif": "7.2",
        "jif_source": "https://www.nature.com/sdata/journal-impact",
        "jcr": [("Multidisciplinary Sciences", "Q1", _DATA, "17/141")],
        "cas": ("综合性期刊", "2", _DATA),
    },
    "2045-2322": {
        "journal": "Scientific Reports",
        "scie_source": _REPORTS,
        "jif": "4.9",
        "jif_source": "https://www.nature.com/srep/",
        "jcr": [("Multidisciplinary Sciences", "Q1", _REPORTS, "21/141")],
        "cas": ("综合性期刊", "3", _REPORTS),
    },
    "2041-1723": {
        "journal": "Nature Communications",
        "scie_source": _NATURE,
        "jif": "18.1",
        "jif_source": "https://www.nature.com/ncomms/journal-impact",
        "jcr": [("Multidisciplinary Sciences", "Q1", _NATURE, "9/141")],
        "cas": ("综合性期刊", "1", _NATURE),
    },
    "1420-3049": {
        "journal": "Molecules",
        "scie_source": _MDPI + "molecules/",
        "jif": "5.1",
        "jif_source": _MDPI + "molecules/imprint",
        "jcr": [
            ("Chemistry, Multidisciplinary", "Q2", _MDPI + "molecules/stats", ""),
            ("Biochemistry & Molecular Biology", "Q2", _MDPI + "molecules/stats", ""),
        ],
        "cas": ("化学", "3", _MOLECULES),
    },
    "1422-0067": {
        "journal": "International Journal of Molecular Sciences",
        "scie_source": _MDPI + "ijms/history",
        "jif": "5.6",
        "jif_source": _MDPI + "ijms/history",
        "jcr": [
            ("Biochemistry & Molecular Biology", "Q1", _MDPI + "ijms/history", "72/328"),
            ("Chemistry, Multidisciplinary", "Q2", _IJMS, "77/251"),
        ],
        "cas": ("生物学", "3", _IJMS),
    },
}

_HEADER = ["journal", "issn", "year", "category", "rank", "source"]
_EXTRA = ["index", "index_source", "jif"]
_RELEASE_2025 = {"cas": date(2025, 3, 20), "jcr": date(2026, 6, 17)}


def _name(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def _issn(s: str) -> str:
    if not s:
        return ""
    if not re.fullmatch(r"[0-9]{4}-?[0-9]{3}[0-9Xx]", s):
        raise ValueError("ISSN 格式应为 1050-124X 或 1050124X")
    digits = s.upper().replace("-", "")
    total = sum((8 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(digits))
    if total % 11:
        raise ValueError("ISSN 校验位错误")
    return digits[:4] + "-" + digits[4:]


def _validate(row: dict, scheme: str, year_limit: int) -> dict:
    if any(
        not isinstance(v, str) or len(v) > 1000 or re.search(r"[\x00-\x1f\x7f]", v)
        for v in row.values()
    ):
        raise ValueError("字段过长或含控制字符")
    row = {k: v.strip() for k, v in row.items()}
    journal, issn = row["journal"], _issn(row["issn"])
    if not journal and not issn:
        raise ValueError("须提供期刊全称或 ISSN")
    if journal and issn:
        canonical = "1422-0067" if issn == "1661-6596" else issn
        for key, record in JOURNALS.items():
            if (key == canonical) != (_name(journal) == _name(record["journal"])):
                raise ValueError("期刊全称与已知 ISSN 不一致")
    if (
        not row["category"]
        or not row["source"]
        or row["source"].casefold() in {"unknown", "n/a", "未核实", "未知", "-", "待核实"}
    ):
        raise ValueError("请填写学科或大类，以及可追溯的分区出处")
    if re.search(
        r"SJR|CiteScore|SCImago|JCI|ESCI|新锐", row["source"] + row["category"], re.IGNORECASE
    ):
        raise ValueError("该来源不能证明 SCIE 的 JCR JIF 或中科院大类分区")
    if not re.fullmatch(r"[0-9]{4}", row["year"]):
        raise ValueError("年份须为四位数字")
    year = int(row["year"])
    if scheme == "cas":
        if year not in {*range(2019, 2024), 2025}:
            raise ValueError("请使用中科院升级版大类 2019–2023 或 2025 年表，2026 年起已停更")
        if re.search(r"小类|JCR|JIF", row["category"] + row["source"], re.IGNORECASE):
            raise ValueError("须使用中科院大类分区")
        ranks = {"1", "2", "3", "4"}
    else:
        if not 1997 <= year < year_limit:
            raise ValueError("请填写已发布的 JIF 数据年度，非发布年份")
        if re.search(r"中科院|中国科学院分区", row["source"]):
            raise ValueError("须使用 JCR 的 JIF 学科分区")
        ranks = {"Q1", "Q2", "Q3", "Q4"}
    if row["rank"] not in ranks:
        raise ValueError("分区应为 " + "/".join(sorted(ranks)))
    if "index" in row:
        if (
            row["index"] not in ("SCIE", "ESCI", "SSCI", "AHCI")
            or row["index_source"].casefold() in {"", "-", "unknown", "未核实", "未知", "n/a", "待核实"}
            or (
                row["index"] == "SCIE"
                and re.search(
                    r"\b(?:ESCI|SSCI|AHCI|SJR|CiteScore|SCImago)\b", row["index_source"], re.IGNORECASE
                )
            )
        ):
            raise ValueError("索引须为 SCIE、ESCI、SSCI 或 AHCI 并单独填写索引证据")
        if row["jif"] and (
            scheme != "jcr" or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,3})?", row["jif"])
        ):
            raise ValueError("仅 JCR 表可填数值 JIF")
    return dict(row, scheme=scheme, issn=issn, year=year, origin="user")


def row_key(row):
    return (
        journal_key(row),
        row["year"],
        _name(row["category"]) if row["scheme"] == "jcr" else "",
    )


def journal_key(row):
    return row["issn"] or _name(row["journal"])


def import_rankings(text: str, *, scheme: str) -> list[dict]:
    """Parse a user-attested UTF-8 CSV. Empty text clears just this scheme."""
    if scheme not in ("jcr", "cas") or not isinstance(text, str):
        raise ValueError("需提供 CSV 文本和 jcr 或 cas 分区体系")
    if len(text) > 8_000_000:
        raise ValueError("分区表请控制在 800 万字符内")
    if not text.strip():
        return []
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    year_limit = reference_day.current().year
    records, seen = [], set()
    try:
        header = next(reader, [])
        if header not in (_HEADER, _HEADER + _EXTRA):
            raise ValueError("CSV 表头须为 " + ",".join(_HEADER) + "，可追加 index,index_source,jif")
        for values in reader:
            if not values:
                continue
            if len(values) != len(header):
                raise ValueError("列数不符，含逗号的单元格请用双引号包围")
            record = _validate(dict(zip(header, values)), scheme, year_limit)
            key = row_key(record)
            if key in seen:
                raise ValueError("同一期刊、年度及分类出现重复记录")
            seen.add(key)
            records.append(record)
            if len(records) > 50000:
                raise ValueError("分区表超过 50000 行")
        if not records:
            raise ValueError("表中没有分区数据")
    except (ValueError, csv.Error) as exc:
        raise ValueError(f"分区表第 {reader.line_num} 行无效，{exc}") from exc
    return records


def _builtin(issn: str, scheme: str, today: date) -> list[dict]:
    journal = JOURNALS.get(issn)
    if not journal or today < _RELEASE_2025[scheme]:
        return []
    common = {
        "scheme": scheme,
        "issn": issn,
        "year": 2025,
        "origin": "public",
        "journal": journal["journal"],
    }
    if scheme == "cas":
        if "cas" not in journal:
            return []
        category, rank, url = journal["cas"]
        return [
            dict(
                common,
                category=category,
                rank=rank,
                source="昆明医科大学机构库 · 中科院大类历史版 " + url,
            )
        ]
    check = f"昆明医科大学机构库 · {POSITION_SNAPSHOT} 复核" if issn in POSITION_ISSNS else ""
    return [
        dict(
            common,
            category=category,
            rank=rank,
            jif=journal["jif"],
            release_year=2026,
            position=position,
            jif_source=journal["jif_source"],
            source=" ".join(
                filter(None, [f"JCR 2026 发布 · JIF {journal['jif']}", position, check, url])
            ),
        )
        for category, rank, url, position in journal["jcr"]
    ]


class TableIndex:
    """Narrow the rows considered for each paper without changing the original table order."""

    def __init__(self, rows):
        self.by_code = defaultdict(list)
        self.by_name = defaultdict(list)
        for i, row in enumerate(rows):
            if row["issn"]:
                self.by_code[row["issn"]].append((i, row))
            else:
                self.by_name[_name(row["journal"])].append((i, row))

    def candidates(self, ref):
        candidates = list(self.by_name.get(_name(ref["journal"]), ()))
        for issn in dict.fromkeys(ref["issns"]):
            candidates.extend(self.by_code.get(issn, ()))
        return (row for _, row in sorted(candidates))


def matches_journal(row, ref):
    if row["issn"]:
        if row["issn"] not in ref["issns"]:
            return False
        if not row["journal"]:
            return True
    return _name(row["journal"]) == _name(ref["journal"])


def _matched(rows, ref, scheme, today):
    # Use one edition per scheme. Never rescue a lower rank with an older edition.
    hits = []
    for row in rows.candidates(ref) if isinstance(rows, TableIndex) else rows:
        if not matches_journal(row, ref):
            continue
        if row["scheme"] != scheme:
            raise ValueError("本地分区数据与所选体系不符")
        if row["year"] == 2025 and today < _RELEASE_2025[scheme]:
            continue
        if row["year"] > today.year or (scheme == "jcr" and row["year"] == today.year):
            continue
        hits.append(row)
    if not hits:
        return _builtin(ref["issn"], scheme, today)
    latest = max(row["year"] for row in hits)
    result = []
    for row in hits:
        if row["year"] != latest:
            continue
        # Revalidate matched imported fields when reloading a persisted project.
        fields = _HEADER + (_EXTRA if "index" in row else [])
        result.append(_validate({k: str(row[k]) for k in fields}, scheme, today.year))
    if len({_name(r["category"]) if scheme == "jcr" else "" for r in result}) != len(result):
        raise ValueError("同一期刊命中多条重复分区，请核对刊名和 ISSN")
    return result


def confirms_li_cp(ref):
    """A verified whole-cluster single point says nothing about the two-fragment CP step."""
    review = ref.get("user_review")
    return (
        isinstance(review, dict)
        and review.get("li_counterpoise") is True
        and review.get("confirmed") is True
        and not review.get("li_gas_single_point")
        and review.get("plan_id") == ref.get("plan_id") == "li-cp-pbe0-svp"
        and review.get("reference_id") == ref.get("id")
        and review.get("doi") == ref.get("doi")
        and ref.get("coverage") == "user_review"
        and "builtin" not in ref.get("sources", [])
        and ref.get("cited_method") == review.get("method")
        and str(ref.get("cited_method")).upper() == "RKS PBE0"
        and ref.get("cited_basis") == review.get("basis")
        and str(ref.get("cited_basis")).lower() == "def2-svp"
    )


def classify(ref, rankings, today):
    """Set rank fields from independent sources on a fresh reference."""
    public = JOURNALS.get(ref["issn"], {})
    scie = public.get("scie_source", "")
    origin = "公开核验" if scie else "待核实"
    rows = {scheme: _matched(rankings.get(scheme, []), ref, scheme, today) for scheme in ("jcr", "cas")}
    indexed = [r for group in rows.values() for r in group if r.get("index")]
    if indexed:
        indexes = {r["index"] for r in indexed}
        scie = indexed[0]["index_source"] if indexes == {"SCIE"} else ""
        origin = "用户受信表" if scie else "索引非 SCIE 或相互冲突"
    if any(
        _name(JOURNALS[issn]["journal"]) != _name(ref["journal"])
        for issn in ref["issns"]
        if issn in JOURNALS
    ):
        rows = {"jcr": [], "cas": []}
        scie, origin = "", "刊名与已知 ISSN 不一致，待核实"
    if ref["document_type"] not in {"journal-article", "review"}:
        rows = {"jcr": [], "cas": []}
        scie, origin = "", "未确认为期刊论文，不作期刊分区核验"
    ref.update(scie=bool(scie), scie_source=scie, rankings=rows)
    if ref.get("plan_id") == "li-cp-pbe0-svp" and not confirms_li_cp(ref):
        ref["method_verified"] = False
    ok = bool(
        scie
        and ref["method_verified"]
        and ref["metadata_verified"]
        and ref["in_window"]
        and ref.get("doi")
        and not ref.get("metadata_incomplete")
        and ref.get("document_type") in {"journal-article", "review"}
    )
    ref["eligible"] = {
        key: ok and any(r["rank"] in (("Q1", "Q2") if key == "jcr" else ("1", "2")) for r in group)
        for key, group in rows.items()
    }
    ref["verified"] = any(ref["eligible"].values())
    ref["quartile"] = min((r["rank"] for r in rows["jcr"]), default="unknown")
    details = []
    for scheme, group in rows.items():
        label = "JCR JIF" if scheme == "jcr" else "中科院大类"
        if not group:
            details.append(label + " 待核实")
        for r in group:
            source = "公开核验" if r["origin"] == "public" else "用户受信表"
            rank = r["rank"] if scheme == "jcr" else r["rank"] + "区"
            detail = f"{label} {r['year']} {r['category']} {rank}（{source}）{r['source']}"
            if r.get("jif_source"):
                detail += " · JIF 依据 " + r["jif_source"]
            elif r.get("jif"):
                detail += " · JIF " + r["jif"]
            details.append(detail)
    ref["quartile_source"] = "；".join(details)
    ref["evidence"] = (
        f"{ref['article_evidence']} · {ref['date_status']} · SCIE（{origin}）{scie} · "
        + ref["quartile_source"]
    )
    ref["scie_evidence"] = f"{origin} {scie}".strip()
