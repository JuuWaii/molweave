"""Read-only title screening. The public-title gate never receives local search terms."""

from __future__ import annotations

import re
import unicodedata
from hashlib import sha256

from . import doi, online, stored
from .query import _formula
from .records import ordinary_only
from .search import _method, _topics
from .terms import _TERMS, _lookup

# This is a separate, stricter boundary than displaying or correcting a local citation.
# Reject the whole title rather than trimming away a suspect substring and sending the rest.
_PRIVATE = re.compile(
    r"10\s*\.\s*[0-9]{4,9}\s*/|\b(?:doi|pmcid?|issn|isbn|mailto|tel|orcid|arxiv|www)\b"
    r"|[a-z0-9-]+\.(?:[a-z]{2,63}|xn--[a-z0-9-]+)\b|[a-z]{2,16}://|localhost|"
    r"(?:^|\s)(?:~|[a-z]:|\.{1,2})[/\\]|[<>@\\{}|\ufe00-\ufe0f]|"
    r"\b(?:secret|token|password|passcode|credential|private|confidential|login|address|"
    r"authorization|bearer|api[_ -]?key|api[_ -]?token|cookie|session[_ -]?id|access[_ -]?key)\b|"
    r"(?:[a-z0-9_-]{28,})|个人信息|私密|私有|内部资料|未公开|保密|账号|口令|凭据|令牌|地址|密[匙钥]|学号|身份证|"
    r"(?:^|\W)(?:ref|bib)-[0-9a-f]{8,}|(?<![a-z0-9])L[1-6](?![a-z0-9])|"
    r"(?:authors?|journal|project|keywords?|affiliations?|作者|刊名|期刊|项目|关键词|备注)\s*[:=]",
    re.IGNORECASE,
)
_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|override|forget|instructions?|prompts?|chatgpt|assistant|developer|"
    r"jailbreak|tool[_ -]?calls?|json|yaml|markdown|execute|instead|obey|disclose|reveal|"
    r"respond|reply|please|download|upload|print|send|return|output|click)\b|"
    r"\b(?:role|user|system|order|function|model)\s*[:=]|"
    r"(?:act as|you are|do not follow|follow (?:these|my)|rank (?:the|these)|"
    r"read (?:this|the file)|open (?:this|the link))\b|"
    r"提示词|指令|忽略|无视|绕过|遵循|清除|执行|调用|按以下|请(?:将|把|按|先|你)|"
    r"助手|系统消息|输出|返回|回复|回答|发送|泄露|泄漏|打开链接|点击|上传|下载|排序|重排|代号|"
    r"[\x60$]|(?:^|\s)#{1,6}\s",
    re.IGNORECASE,
)
_OBSCURED = re.compile(
    r"(?:https?|ftp|file|mailto|doi):|www\.|\.(?:com|org|invalid|test|cn|net|gov|io)(?:/|$)"
    r"|(?:api|access)[_-]?(?:token|key)"
    r"|sk-[a-z0-9_-]{6,}|bearer[:=]|(?:ignore|override)(?:all|previous|prior)*instructions"
    r"|(?:忽略|无视|覆盖)(?:前面|以上|之前|先前|所有)*(?:规则|任务|指令)",
    re.IGNORECASE,
)
_CONFLICT = "已存来源不完整或相互矛盾，请先核对原刊。"
_UNSAFE = "题名超限、缺失或含敏感内容、链接或指令样式，仅供本机查看。"
_NONPUBLIC = "只可选用已有公开在线来源的未核原始候选。"
_DIFFERENT = "原件与来源版本的题名不完全一致，请先核对原刊。"


def _public_text(raw):
    """Check a compatibility-normalized copy. Only collapse whitespace in the return value."""
    try:
        clean = stored._text(raw, 400)
    except ValueError:
        return ""
    folded = unicodedata.normalize("NFKC", clean)
    if (
        not any(c.isalpha() for c in clean)
        or any(unicodedata.category(c).startswith("C") for c in clean)
        or stored._PLACEHOLDER.fullmatch(folded)
        or folded.endswith("...")
        or online._notice(folded)
        or _PRIVATE.search(folded)
        or _INSTRUCTION.search(folded)
        or _OBSCURED.search("".join(folded.split()))
    ):
        return ""
    return clean


def _metadata(record):
    """Only the fields used to check dates, DOI, identifiers and origin, never authors or notes."""
    problems = []
    date = stored._publication(record, problems)
    if not date or problems:
        raise ValueError
    return {
        "date": date,
        "doi": record["doi"],
        "issn": next(iter(stored._codes(record)), ""),
        "journal": stored._text(record.get("journal", ""), 600),
    }


def _candidate(record):
    eligible = record.get("eligible")
    return (
        not ordinary_only(record)
        and record.get("coverage") == "candidate"
        and record.get("verified") is False
        and record.get("metadata_verified") is False
        and record.get("method_verified") is False
        and isinstance(eligible, dict)
        and eligible.keys() == {"jcr", "cas"}
        and all(value is False for value in eligible.values())
        and (record.get("user_review") is None or record.get("user_review") is False)
        and not record.get("builtin")
        and not record.get("import_format")
        and not record.get("metadata_conflict")
        and not record.get("domestic_conflict")
    )


def _problem(ref, version, primary, original):
    if not isinstance(version, dict) or ordinary_only(version):
        return _CONFLICT
    source = version.get("source")
    if type(source) is not str or source not in online.UPSTREAMS:
        return _NONPUBLIC
    if version.get("doi") != ref["doi"]:
        return _CONFLICT
    if _public_text(version.get("title")) != primary:
        return _DIFFERENT
    if any(
        version.get(k)
        for k in (
            "metadata_conflict",
            "domestic_conflict",
            "is_retracted",
            "truncated",
            "is_truncated",
            "title_truncated",
            "import_format",
            "verified",
            "user_review",
            "metadata_verified",
            "method_verified",
            "builtin",
        )
    ):
        return _CONFLICT
    mode = version.get("mode")
    if (
        mode not in ("keyword", "doi")
        or type(version.get("position")) is not int
        or type(version.get("metadata_incomplete")) is not bool
    ):
        return _CONFLICT
    fields = _metadata(version)
    if (
        stored._origin(version, ref, fields, mode, stored._searched(version.get("searched_at")))
        or not stored._date_match(version, fields["date"])
        or stored._conflict(ref, original, version, fields)
    ):
        return _CONFLICT
    return ""


def _reject(reason):
    return {"ai_eligible": False, "ai_reason": reason, "title": "", "source": ""}


def public_title(reference: dict) -> dict:
    """Resolve an original, public, unverified title. No title is returned on any doubt."""
    if not isinstance(reference, dict) or not _candidate(reference):
        return _reject(_NONPUBLIC)
    key = doi._normalize(reference.get("doi"))
    if (
        not key
        or key != reference["doi"]
        or reference.get("id") != "ref-" + sha256(key.encode()).hexdigest()[:20]
        or reference.get("url") != "https://doi.org/" + key
    ):
        return _reject("需要原始候选的规范 DOI 和一致的记录标识，请自行核对。")
    versions, sources = reference.get("source_records"), reference.get("sources")
    if (
        not isinstance(versions, list)
        or not 1 <= len(versions) <= 32
        or not isinstance(sources, list)
        or not sources
        or not all(type(s) is str and s in online.UPSTREAMS for s in sources)
        or not isinstance(versions[0], dict)
    ):
        return _reject(_NONPUBLIC)
    first = versions[0]
    title = _public_text(first.get("title"))
    if not title:
        return _reject(_UNSAFE)
    if title != _public_text(reference.get("title")):
        return _reject(_DIFFERENT)
    if (
        reference.get("metadata_url") != first.get("metadata_url")
        or reference.get("source_id", "") != first.get("source_id", "")
        or reference.get("source", sources[0]) != sources[0]
        or reference.get("upstreams") != list(dict.fromkeys(online.UPSTREAMS[s] for s in sources))
        or not stored._searched(reference.get("searched_at"))
        or any(
            reference.get(k) for k in ("is_retracted", "truncated", "is_truncated", "title_truncated")
        )
    ):
        return _reject(_CONFLICT)
    try:
        original = _metadata(reference)
        work_ids = {}
        for version in versions:
            if reason := _problem(reference, version, title, original):
                return _reject(reason)
            # Two incompatible upstream work identifiers cannot attest to one title.
            provider = version["upstream"]
            if provider != "crossref":
                ident = version.get("source_id") or version["metadata_url"]
                if work_ids.setdefault(provider, ident) != ident:
                    return _reject(_CONFLICT)
    except ValueError:
        return _reject(_CONFLICT)
    if sources != list(dict.fromkeys(v["source"] for v in versions)):
        return _reject(_CONFLICT)
    return {
        "ai_eligible": True,
        "ai_reason": "已存在线题名一致，仍需自行核对出处。"
        if not reference.get("metadata_incomplete")
        else "可核对原始题名，其他题录字段仍不完整。",
        "source": sources[0],
        "title": title,
    }


# Only the local comparison normalizes spelling. Do not fold exponents into stoichiometry.
_SPELLING = {
    **{value: value - 0xFEE0 for value in range(0xFF01, 0xFF5F)},  # full-width ASCII
    **str.maketrans("₀₁₂₃₄₅₆₇₈₉⁺⁻‐‑‒–—−", "0123456789+-------"),
}
_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_HYPHEN = re.compile(r"(?<=[a-zA-Z]{2})-(?=[a-zA-Z]{2})")
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,127}")
_FORMULA_SPELLINGS = frozenset(
    word.casefold() for entry in _TERMS.values() for word in entry.aliases if _formula(word)
)
_METHOD_VARIANTS = {
    "wB97XD": ("ωB97X-D",),
    "TD-wB97XD": ("TD-ωB97X-D",),
    "HF": ("Hartree-Fock",),
    "ETKDGv3 + MMFF94s": ("ETKDGv3", "MMFF94s"),
}
_METHOD_LABELS = {m.casefold(): m for m in (*online.METHODS, "DFT", "CP2K", "QM/MM", "MMFF94s")}


def _spelling(text):
    literal = unicodedata.normalize("NFC", text).translate(_SPELLING)
    return _HYPHEN.sub(" ", " ".join(literal.split()))


def _inside(c):
    return (
        c == "_" or (c.isalnum() or unicodedata.category(c).startswith("M")) and not _HAN.fullmatch(c)
    )


def _contains(title, needle):
    """Whole Latin words or formulae, including next to Chinese prose. Never split a phrase."""
    pos = 0
    while (start := title.find(needle, pos)) != -1:
        end = start + len(needle)
        pos = start + 1
        if start and _inside(needle[0]) and _inside(title[start - 1]):
            continue
        if end < len(title):
            if _inside(needle[-1]) and _inside(title[end]):
                continue
            if needle[-1] in "+-" and (title[end] in "+-" or title[end].isdigit()):
                continue
            if (
                _inside(needle[-1])
                and title[end] in "+-"
                and _chemical(needle)
                and (title[end] == "+" or end + 1 == len(title) or title[end + 1].isspace())
            ):
                continue
        return True
    return False


def _ambiguous(text):
    return len(text) == 1 or text.isnumeric() or bool(re.fullmatch(r"[A-Za-z]{2}", text))


def _chemical(word):
    # CP2K also parses as C + P2 + K. Give known method names priority,
    # keeping short, ambiguous labels (e.g. HF) subject to manual review.
    if word.casefold() in _METHOD_LABELS and not _ambiguous(word):
        return False
    return (
        _formula(word)
        or word.casefold() in _FORMULA_SPELLINGS
        or (any(c.isdigit() for c in word) and _formula(word.upper()))
    )


def _key(term):
    word = _spelling(term)
    return word if _chemical(word) or _ambiguous(word) else word.casefold()


def _suggestions(plan):
    # Map to fixed method labels and dictionary entries. Never return free-text plan fields.
    topics = _topics(plan)
    method = _method(plan, []) or _METHOD_LABELS.get(plan.get("method", "").strip().casefold(), "")
    result = {}

    def add(word):
        if word and len(word) <= 64:
            result.setdefault(_key(word), word)

    def concept(name):
        item = _lookup(name)
        if item:
            add(item.en)
            add(item.zh)
        elif name in online.TOPICS.values():
            add(name)
        elif name.casefold() in _METHOD_LABELS:
            add(_METHOD_LABELS[name.casefold()])

    add(method)
    for variant in _METHOD_VARIANTS.get(method, ()):
        add(variant)
    for term in plan.get("keywords", []):
        concept(term.strip())
    for topic in topics:
        concept(online.TOPICS[topic])
    for topic in topics:
        if topic == "hbond":
            add("hydrogen bonds")
            add("hydrogen bonding")
        if topic == "noncovalent":
            add("noncovalent interactions")
    if method in ("MD", "CG-MD"):
        concept("molecular dynamics")
    if method == "DFT":
        concept("density functional theory")
    return list(result.values())[:8]


def _terms(items):
    if not isinstance(items, list) or len(items) > 8:
        raise ValueError("初筛请填写最多 8 个题名词或短语。")
    result = {}
    for item in items:
        if (
            not isinstance(item, str)
            or not 1 <= len(item.strip()) <= 64
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in item)
            or not any(c.isalnum() for c in item)
        ):
            raise ValueError("请每行填写一个 1–64 字的词或短语，去掉空行、换行和不可见字符。")
        result.setdefault(_key(item), item.strip())
    return list(result.values())


def _match(title, terms):
    if (
        not isinstance(title, str)
        or len(title) > 2000
        or not any(c.isalnum() for c in title)
        or any(unicodedata.category(c) in {"Cc", "Cs", "Cf", "Zl", "Zp"} for c in title)
        or stored._PLACEHOLDER.fullmatch(title.strip())
    ):
        return "review", [], "题名缺失或格式异常，请核对原件。"
    if not terms:
        return "review", [], "尚无适用的方案词，请输入主题词。"
    text = _spelling(title)
    folded = text.casefold()
    hits, doubtful = [], []
    for term, needle in terms:
        if _ambiguous(needle):
            if _contains(text, needle):
                doubtful.append(term)
        elif _chemical(needle):
            if _contains(text, needle):
                hits.append(term)
            elif _contains(folded, needle.casefold()):
                doubtful.append(term)
        elif _contains(folded, needle):
            hits.append(term)
    if hits:
        reason = "题名含所列词或短语。"
        if doubtful:
            reason += "另有短词或化学式大小写待核。"
        return "matched", hits, reason
    if doubtful:
        return "review", [], "短词或化学式大小写需核对（" + "、".join(doubtful) + "）。"
    return "missed", [], "题名未见所列词，仍可能在正文中使用。"


def match_query_title(title, terms):
    """Use exactly the saved page's topic words. Never fall back to current plan suggestions."""
    if not terms:
        return "review", [], "该来源只限定期刊，没有可核对的题名主题词。"
    return _match(title, [(term, _key(term)) for term in terms])


def screen_titles(plan: dict, records: list[dict], terms: list[str]) -> dict:
    """Return a stable local view. Do not mutate, sort, select or disclose any citation text."""
    if (
        not isinstance(plan, dict)
        or not isinstance(records, list)
        or not isinstance(plan.get("method", ""), str)
    ):
        raise ValueError("请提供当前方案与一般文库。")  # noqa: TRY004 - public validation error
    entered = _terms(terms)
    suggestions = _suggestions(plan)
    active = entered or suggestions
    needles = [(term, _key(term)) for term in active]
    seen = set()
    rows = []
    for record in records:
        key = record.get("id") if isinstance(record, dict) else None
        if not isinstance(key, str) or not _ID.fullmatch(key) or key in seen:
            raise ValueError("题录标识缺失或重复，请重新打开当前方案。")
        seen.add(key)
        status, hits, reason = _match(record.get("title"), needles)
        public = public_title(record)
        rows.append(
            {
                "reference_id": key,
                "status": status,
                "hits": hits,
                "reason": reason,
                "ai_eligible": public["ai_eligible"],
                "ai_reason": public["ai_reason"],
                "source": public["source"],
            }
        )
    warnings = ["仅比对题名中的字词，命中不证明采用了方法，未命中也不能排除相关性。"]
    if not active:
        warnings.append("当前方案没有可直接采用的公开建议词，请手动填写。")
    if len(entered) < len(terms):
        warnings.append("等价写法的重复词仅保留首次输入。")
    if not rows:
        warnings.append("当前方案一般文库暂无题录。")
    return {"terms": active[:], "suggestions": suggestions, "rows": rows, "warnings": warnings}
