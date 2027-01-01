"""Deterministic, offline construction of a single public metadata query."""

import re
import unicodedata
from datetime import date
from urllib.parse import quote, unquote, urlencode

from ._catalog import catalog, match_journal

HOST = "api.openalex.org"
CROSSREF_HOST = "api.crossref.org"
DOAJ_HOST = "doaj.org"
DOAJ_PATH = "/api/search/articles/"
PATH = "/works"
_CJK = re.compile(r"[\u3400-\u9fff]")
_FIELDS = (
    "id,doi,title,publication_date,publication_year,language,type,primary_location,"
    "biblio,authorships,is_retracted"
)

# Add Chinese equivalents of common English workbench concepts. Chinese queries stay in Chinese
# so English translations do not displace original-language records from a short result page.
_EQUIVALENTS = {
    "hydrogen bond": "氢键",
    "hydrogen bonding": "氢键",
    "water dimer": "水二聚体",
    "water cluster": "水团簇",
    "diglyme": ("二甘醇二甲醚", "二乙二醇二甲醚"),
    "glyme": "乙二醇二甲醚",
    "lithium ion": "锂离子",
    "lithium ions": "锂离子",
    "lithium-ion": "锂离子",
    "lithium ion battery": "锂离子电池",
    "lithium-ion batteries": "锂离子电池",
    "lithium salt": "锂盐",
    "lithium coordination": "锂离子配位",
    "sodium ion": "钠离子",
    "electrolyte": ("电解液", "电解质"),
    "ion transport": "离子输运",
    "ion solvation": "离子溶剂化",
    "ionic conductivity": "离子电导率",
    "coordination": "配位",
    "polyether": "聚醚",
    "polyether coordination": "聚醚配位",
    "polyethylene glycol": "聚乙二醇",
    "polyethylene oxide": ("聚氧化乙烯", "聚环氧乙烷"),
    "polymer": "聚合物",
    "adsorption": "吸附",
    "solvation": "溶剂化",
    "solvation free energy": "溶剂化自由能",
    "redox potential": "氧化还原电位",
    "solvent effect": "溶剂效应",
    "density functional theory": "密度泛函理论",
    "dft": "密度泛函理论",
    "first principles": "第一性原理",
    "first-principles": "第一性原理",
    "molecular dynamics": "分子动力学",
    "transition state": "过渡态",
    "proton transfer": "质子转移",
    "electron transfer": "电子转移",
    "charge transfer": "电荷转移",
    "catalysis": "催化",
    "electronic structure": "电子结构",
    "graphene": "石墨烯",
    "graphene oxide": "氧化石墨烯",
    "graphite": "石墨",
    "perovskite": "钙钛矿",
    "metal organic framework": ("金属有机框架", "金属有机骨架"),
    "infrared spectroscopy": "红外光谱",
    "raman spectroscopy": "拉曼光谱",
    "silicon": "硅",
    "silica": "二氧化硅",
    "carbon dioxide": "二氧化碳",
    "band structure": "能带结构",
    "defect formation energy": "缺陷形成能",
    "conformation": "构象",
    "diffusion": "扩散",
}
_INVALID = re.compile(
    r'[:@"<>\\`{}|;&?#=]|\.\.|//|(?:^|\s)/|\.(?:xyz|pdb|cif|sdf|mol2?|log|gjf|key|pem|txt|pdf)$'
    r"|(?:api[ _-]?key|authorization|bearer\s|access[ _-]?token|password|sk-[a-z0-9]{12,}"
    r"|gh[pousr]_[a-z0-9]{10,}|\b(?:smiles|inchi)\b)"
    r"|\b[A-Za-z]{1,2}\s+(?:[-+]?\d+(?:\.\d*)?\s+){2}[-+]?\d",
    re.IGNORECASE,
)


def _day(value):
    try:
        if type(value) is str and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise ValueError("期刊检索日期须为有效的 YYYY-MM-DD。")


def _key(value):
    return unicodedata.normalize("NFKC", value).casefold()


def _scope(terms):
    if not isinstance(terms, list) or not 1 <= len(terms) <= 12:
        raise ValueError("请提供 1 至 12 个公开检索词。")
    journals = catalog()
    wanted, topics = [], []
    for term in terms:
        if (
            not isinstance(term, str)
            or not 1 <= len(term) <= 96
            or not any(c.isalnum() for c in term)
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zp", "Zl"} for c in term)
        ):
            raise ValueError("期刊检索词须为 1 至 96 个可见字符。")
        term = " ".join(term.split())
        journal_only = term.startswith("《") and term.endswith("》")
        if entry := match_journal(term):
            wanted.append(entry["issn"])
        elif re.fullmatch(
            r"[0-9]{4}-?[0-9]{3}[0-9x](?:[\s,、;/|]+[0-9]{4}-?[0-9]{3}[0-9x])+", _key(term)
        ):
            raise ValueError("国内目录选多刊时，每个 ISSN 请单独一行。")
        elif re.fullmatch(r"(?:[ep]?issn\s*:?.*|[0-9]{4}[-‐‑–— ]?[0-9]{3}[0-9x])", _key(term)):
            from molweave.literature.journal import journal_code

            # Check errors separately from a valid number outside the directory.
            journal_code(re.sub(r"^[ep]?issn\s*:?\s*", "", _key(term)))
            raise ValueError(
                "该 ISSN 未列入国内期刊目录，请改选通用 Crossref 或 DOAJ，并填写指定 ISSN。"
            )
        elif journal_only:
            raise ValueError("该刊名未列入国内期刊目录，请核对刊名或改用通用来源。")
        elif _INVALID.search(_key(term)):
            raise ValueError("检索词不能包含链接、凭据、结构或文件路径。")
        elif term not in topics:
            topics.append(term)
    return [j for j in journals if not wanted or j["issn"] in wanted], topics


def _variants(term):
    extra = _EQUIVALENTS.get(_key(term))
    if isinstance(extra, tuple):
        return [term, *extra]
    return [term, extra] if extra else [term]


def _validated(terms, date_from, date_to, limit, page):
    journals, topics = _scope(terms)
    if type(page) is not int or not 1 <= page <= 10:
        raise ValueError("国内期刊页码须为 1 至 10 的整数。")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("国内期刊每页条数须为 1 至 50 的整数。")
    if not date(1000, 1, 1) <= _day(date_from) <= _day(date_to):
        raise ValueError("起始日期不能早于 1000 年或晚于结束日期。")
    return [j["issn"] for j in journals], topics


def _preview(source, host, upstream, params, issns, topics, page, limit):
    encoded = urlencode(params)
    if len(encoded) > 7500:
        raise ValueError("期刊检索式编码过长，请减少检索词。")
    target = f"https://{host}{PATH}"
    query = " · ".join(f"{key}={value}" for key, value in params.items())
    return {
        "source": source,
        "upstream": upstream.lower(),
        "page": page,
        "limit": limit,
        "query": f"国内期刊 · {upstream} 主刊 ISSN 专查（与通用 {upstream} 共用数据）"
        f" · 第 {page} 页 · 每页最多 {limit} 条 · GET {target} · {query}",
        "params": params,
        "endpoint": target,
        "url": target + "?" + encoded,
        "issns": issns,
        "topics": topics,
    }


def preview(terms: list[str], date_from: str, date_to: str, limit: int = 15, *, page: int = 1) -> dict:
    """No I/O. The caller binds the complete preview to a single consent before calling search."""
    issns, topics = _validated(terms, date_from, date_to, limit, page)
    params = {
        "filter": "primary_location.source.issn:"
        + "|".join(issns)
        + ",language:zh|en,type:article|review,is_retracted:false"
        + f",from_publication_date:{date_from},to_publication_date:{date_to}",
        "per_page": limit,
        "select": _FIELDS,
    }
    if page > 1:
        params["page"] = page
    if topics:
        primary = _variants(topics[0])
        others = list(dict.fromkeys(v for t in topics[1:] for v in _variants(t) if v not in primary))
        params["search"] = " OR ".join(f'"{word}"' for word in primary)
        if others:
            secondary = " OR ".join(f'"{word}"' for word in others)
            params["search"] = f"({params['search']}) AND ({secondary})"
    else:
        params["sort"] = "publication_date:desc"
    return _preview("cnjournals", HOST, "OpenAlex", params, issns, topics, page, limit)


def preview_crossref(
    terms: list[str], date_from: str, date_to: str, limit: int = 15, *, page: int = 1
) -> dict:
    """No network. Keep the original Chinese/English topics and expose every ISSN in the filter."""
    issns, topics = _validated(terms, date_from, date_to, limit, page)
    params = {
        "filter": ",".join(
            [
                "type:journal-article",
                f"from-pub-date:{date_from}",
                f"until-pub-date:{date_to}",
                *("issn:" + issn for issn in issns),
            ]
        ),
        "rows": limit,
        "select": "DOI,type,title,author,container-title,volume,issue,page,article-number,"
        "published,published-online,published-print,ISSN,update-to,updated-by",
    }
    if page > 1:
        params["offset"] = (page - 1) * limit
    if topics:
        params["query.title"] = topics[0]
        if len(topics) > 1:
            params["query.bibliographic"] = " ".join(topics)
    else:
        params.update(sort="published", order="desc")
    query = _preview("cn_crossref", CROSSREF_HOST, "Crossref", params, issns, topics, page, limit)
    if topics and _CJK.search(topics[0]):
        query["title_phrase"] = topics[0]
        query["query"] += " · 本地复核题名是否包含首个中文主题词（不自动翻译）"
    return query


def doaj_path(params):
    options = {"pageSize": params["pageSize"]}
    if "page" in params:
        options["page"] = params["page"]
    return DOAJ_PATH + quote(params["expression"], safe="") + "?" + urlencode(options)


def preview_doaj(
    terms: list[str], date_from: str, date_to: str, limit: int = 15, *, page: int = 1
) -> dict:
    """One DOAJ article request scoped by journal ISSNs, with local precision checks."""
    from molweave.literature.doaj import expression

    issns, topics = _validated(terms, date_from, date_to, limit, page)
    codes = [code for j in catalog() if j["issn"] in issns for code in j["issns"]]
    scope = " OR ".join(f'"{code}"' for code in codes)
    query = expression(topics, date_from, date_to)
    params = {"expression": f"bibjson.journal.issns:({scope}) AND {query}", "pageSize": limit}
    if page > 1:
        params["page"] = page
    path = doaj_path(params)
    if len(path) > 7500:
        raise ValueError("期刊检索式编码过长，请减少检索词。")
    return {
        "source": "cn_doaj",
        "upstream": "doaj",
        "page": page,
        "limit": limit,
        "endpoint": "https://" + DOAJ_HOST + DOAJ_PATH,
        "query": "国内期刊 · DOAJ 文章（与通用 DOAJ 共用数据）"
        f" · 第 {page} 页 · 每页最多 {limit} 条 · GET https://{DOAJ_HOST}{unquote(path)}"
        f" · 本地核对 {date_from} 至 {date_to}",
        "url": "https://" + DOAJ_HOST + path,
        "issns": issns,
        "topics": topics,
        "params": params,
    }
