"""Pure validation and projection of the public citation fields."""

import re
import unicodedata
from datetime import date

from molweave.literature import preview_dois
from molweave.literature.records import TYPES

FIELDS = (
    "title",
    "authors",
    "journal",
    "date",
    "doi",
    "volume",
    "issue",
    "pages",
    "article_number",
    "issn",
    "document_type",
    "language",
    "keywords",
    "classifications",
)
_LIMITS = {"title": 2000, "volume": 96, "issue": 96, "pages": 128, "article_number": 128}
# Inspect a compatibility-normalized copy while retaining the supplied author order and spelling.
_FORBIDDEN = re.compile(
    r"(?:^|\s)(?:TY|ER|TI|T[12]|AU|A[12]|PY|JF|JO|VL|IS|SN|SP|EP|N[12]|KW|DO|UR)\s+-(?:\s|$)"
    r"|(?:^|\s)%[0-9A-Z@\]](?:\s|$)|%0[ad]"
    r"|</?[a-z][^>]*>|(?:https?|ftp|file|mailto|javascript):|data:(?:text|image|application)/|www\."
    r"|\S+@[\w.-]+\.[a-z]{2,}|\\|(?:^|[\s(:])(?:/\w|[a-z]:/|\.\.?/|~/)|\.\./"
    r"|/(?:users|home|private|volumes|tmp|appdata|desktop|documents|downloads)/"
    r"|\b(?:orcid\s*:?\s*)?[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9x]\b"
    r"|(?:api[-_ ]?key|access[-_ ]?token|password|authorization|bearer\s|sk-[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9]{10,})",
    re.IGNORECASE,
)


def plain(value, *, required=False, limit=600):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"请使用不超过 {limit} 字的单行文本。")
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zp", "Zl"} for c in value):
        raise ValueError("题录和依据不能包含换行、制表符、方向符或不可见控制字符。")
    text = " ".join(value.split())
    if required and not any(c.isalnum() for c in text):
        raise ValueError("请填写完整的题录和校补依据。")
    if _FORBIDDEN.search(unicodedata.normalize("NFKC", text)):
        raise ValueError("请移除题录标签、链接、路径、联系方式或凭据信息。可用 DOI 编号注明出处。")
    return text


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,127}", value):
        raise ValueError("方案或题录标识无效。")
    return value


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[12][0-9]{3}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value
    ):
        raise ValueError("出版时间请按 YYYY、YYYY-MM 或 YYYY-MM-DD 填写。")
    try:
        date.fromisoformat(value + "-01-01"[len(value) - 4 :])
    except ValueError as exc:
        raise ValueError("出版时间不是有效日期。") from exc
    return value


def _issn(value):
    value = plain(value, limit=16).upper()
    if not value:
        return ""
    if not re.fullmatch("[0-9]{4}-?[0-9]{3}[0-9X]", value):
        raise ValueError("ISSN 请按 0000-0000 的格式填写。")
    value = value.replace("-", "")
    if (
        value == "00000000"
        or sum((8 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(value)) % 11
    ):
        raise ValueError("请核对 ISSN 格式及校验位，无法确认时请留空。")
    return value[:4] + "-" + value[4:]


def _language(value):
    key = plain(value, limit=32).casefold()
    if key in {"zh", "zh-cn", "zh-tw", "chi", "zho", "chinese", "中文"}:
        return "zh"
    if key in {"en", "eng", "english", "英文"}:
        return "en"
    if key in {"", "unknown", "und", "未知"}:
        return "unknown"
    return "other"


def _one(key, value):
    if key in ("authors", "keywords", "classifications"):
        if not isinstance(value, list) or len(value) > (200 if key == "authors" else 100):
            raise ValueError("作者、关键词或分类须为列表，作者最多 200 项，其他列表最多 100 项。")
        return [plain(t, required=True, limit=260 if key == "authors" else 240) for t in value]
    if key == "date":
        return _date(value) if value != "" else ""
    if key == "doi":
        # Reuse Lit's local DOI grammar. This constructs a preview only and performs no lookup.
        return preview_dois([value])["dois"][0] if value != "" else ""
    if key == "issn":
        return _issn(value)
    if key == "document_type":
        if not isinstance(value, str) or value not in TYPES:
            raise ValueError("请选择已支持的文献类型。")
        return value
    if key == "language":
        return _language(value)
    return plain(value, limit=_LIMITS.get(key, 600))


def project_fields(record, *, partial=False):
    """Extract only public fields. Partial snapshots expose missing values without inventing them."""
    if not isinstance(record, dict):
        raise ValueError("请提供单条题录。")  # noqa: TRY004 - public validation error
    raw = {k: record[k] for k in FIELDS if k in record}
    if not raw.get("date") and type(record.get("year")) in (str, int):
        raw["date"] = str(record["year"])
    if not raw.get("pages") and record.get("page"):
        raw["pages"] = record["page"]
    if not raw.get("issn") and isinstance(record.get("issns"), list) and record["issns"]:
        raw["issn"] = record["issns"][0]
    for key in ("volume", "issue", "pages", "article_number"):
        if type(raw.get(key)) is int:
            raw[key] = str(raw[key])
    return validate({k: v for k, v in raw.items() if v is not None}, partial=partial)


def validate(fields, *, partial=False):
    if not isinstance(fields, dict) or fields.keys() - set(FIELDS):
        raise ValueError("仅可填写普通题录字段，不能设置来源、核验或分区。")
    defaults = {
        "authors": [],
        "keywords": [],
        "classifications": [],
        "document_type": "journal-article",
    }
    result = {}
    for key in FIELDS:
        fallback = defaults.get(key, "")
        try:
            result[key] = _one(key, fields.get(key, fallback))
        except ValueError:
            if not partial or key == "doi":
                raise
            # Unsafe or malformed source content cannot enter the local comparison or export.
            result[key] = _one(key, fallback)
    if not partial:
        if not result["authors"] or not result["date"]:
            raise ValueError("请补全作者和出版时间。")
        if any(
            re.search(r"(?i)(?:^|[,，、\s])(?:et al\.?|等|其余略|unknown|未知|佚名待核)$", author)
            for author in result["authors"]
        ):
            raise ValueError("请补全作者名单，不能用省略标记代替署名。")
        for key in ("title", "journal"):
            plain(result[key], required=True, limit=_LIMITS.get(key, 600))
    return result
