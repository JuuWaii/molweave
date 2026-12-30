"""Public vocabulary only. No project, credentials, previews or network clients."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from . import literature
from .models import Payload, SearchTerm, SearchTerms

MAX_BYTES = 16 * 1024
INVALID = "请只提交 1–12 个公开检索词，每项 1–96 字。请勿输入结构、链接、文件、凭据或私人内容。"
_UNAVAILABLE = "本机中英词表或建议不完整，请检查安装包。原有检索词仍可手动编辑。"
_TERMS = TypeAdapter(SearchTerms)
_Id = Annotated[str, Field(pattern="^[a-z][a-z0-9_-]{0,63}$")]
_Note = Annotated[str, Field(min_length=1, max_length=320)]


class _Entry(Payload):
    id: _Id
    zh: SearchTerm
    en: SearchTerm
    group: SearchTerm
    aliases: list[SearchTerm]


class _Catalog(Payload):
    version: Literal["1"]
    entries: list[_Entry] = Field(min_length=1)
    warnings: list[_Note]


class _Option(Payload):
    text: SearchTerm
    kind: Literal["equivalent", "related"]
    ids: list[_Id] = Field(min_length=1, max_length=12)


class _Row(Payload):
    index: int
    reason: str = Field(max_length=320)
    suggestions: list[_Option] = Field(max_length=6)


class _Result(Payload):
    version: Literal["1"]
    rows: list[_Row]
    warnings: list[_Note]


def _catalog():
    try:
        data = _Catalog.model_validate(literature.term_catalog())
        if len({e.id for e in data.entries}) != len(data.entries):
            raise ValueError
        return data
    except (ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise RuntimeError(_UNAVAILABLE) from exc


def catalog():
    return _catalog().model_dump()


def _read_terms(fields):
    # json.loads would otherwise silently accept the last of two "terms" fields.
    if len(fields) != 1 or fields[0][0] != "terms":
        raise ValueError
    return {"terms": _TERMS.validate_python(fields[0][1], strict=True)}


def suggest(body: bytes):
    try:
        if len(body) > MAX_BYTES:
            raise ValueError
        terms = json.loads(body.decode("utf-8"), object_pairs_hook=_read_terms)["terms"]
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise ValueError(INVALID) from exc
    return checked_terms(terms)


def checked_terms(terms, *, words_only=False):
    """Verify that every local suggestion is backed by the shipped vocabulary."""
    try:
        result = (
            literature.suggest_terms(terms, words_only=True)
            if words_only
            else literature.suggest_terms(terms)
        )
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        # Do not include field names, request content or validation traces.
        raise ValueError(INVALID) from exc
    except RuntimeError as exc:
        raise RuntimeError(_UNAVAILABLE) from exc

    try:
        data = _Result.model_validate(result)
        entries = {e.id: e for e in _catalog().entries}
        if len(data.rows) != len(terms):
            raise ValueError
        for index, row in enumerate(data.rows):
            if row.index != index or not (row.suggestions or row.reason.strip()):
                raise ValueError
            # An option must be reproducible from the cited public entries.
            for choice in row.suggestions:
                words = [entries[key] for key in choice.ids]
                if choice.text not in (" ".join(w.zh for w in words), " ".join(w.en for w in words)):
                    raise ValueError
        return data.model_dump()
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(_UNAVAILABLE) from exc
