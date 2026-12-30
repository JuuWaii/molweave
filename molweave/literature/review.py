"""Local, explicit article attestation. Source URLs are evidence only, never fetched."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from datetime import date
from urllib.parse import unquote, urlsplit

from .. import reference_day
from .online import doi_key
from .records import ordinary_only
from .search import apply_rankings, window_start


def _text(value, label, limit=500):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value)
        or "<" in value
        or ">" in value
    ):
        raise ValueError(f"请填写有效的{label}，不得含控制符、换行或 HTML 标记")
    cleaned = value.strip()
    if cleaned.casefold() in {
        "n/a",
        "na",
        "none",
        "unknown",
        "未核实",
        "未知",
        "待核",
        "待确认",
        "不适用",
        "无",
        "同上",
        "是",
        "确认",
        "测试",
        "无关",
        "全文",
        "未填写",
        "略",
        "待补充",
        "todo",
        "yes",
        "no",
        "ok",
        "test",
    } or not any(c.isalnum() for c in cleaned):
        raise ValueError(f"请给出实质性的{label}，无基组时请说明具体表示方法")
    return cleaned


def _source_url(value, doi):
    url = _text(value, "原文链接", 2048)
    msg = "须使用可定位原文的公开 HTTPS 链接，不得包含凭据或本机地址"
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (443, None)
            or host.endswith((".local", ".localhost", ".internal"))
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)
            or not (parsed.path.strip("/") or parsed.query)
            or any(c.isspace() for c in url)
            or "\\" in url
            or re.search(r"[\x00-\x1f\x7f]", unquote(url))
            or re.search(r"(?i)(?:token|api[_-]?key|password|signature|session|auth)=", unquote(url))
        ):
            raise ValueError(msg)
    except ValueError as exc:
        raise ValueError(msg) from exc
    if host in {"doi.org", "dx.doi.org", "www.doi.org"} and doi_key(unquote(parsed.path[1:])) != doi:
        raise ValueError("原文 DOI 链接与题录 DOI 不符")
    return url


def _check_metadata(reference, today):
    raw = reference.get("date", "")
    try:
        day = date.fromisoformat(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("须有精确到日的正式发表日期") from exc
    if day.isoformat() != raw or not window_start(today) <= day <= today:
        raise ValueError("发表日期不在近两年的有效范围内")
    authors = reference.get("authors")
    if (
        reference.get("year") != day.year
        or not isinstance(authors, list)
        or not authors
        or reference.get("metadata_incomplete")
        or not all(
            isinstance(v, str) and v.strip()
            for v in [
                reference.get("title"),
                reference.get("journal"),
                reference.get("volume"),
                reference.get("article_number") or reference.get("pages"),
                *authors,
            ]
        )
    ):
        raise ValueError("题录不完整，请核对作者、标题、期刊、年份、卷和页码或文章号")


def review_reference(reference: dict, plan: dict, review: dict, *, as_of: date | None = None) -> dict:
    """Record a user-checked method step, without changing original bibliographic data."""
    if (
        not all(isinstance(x, dict) for x in (reference, plan, review))
        or review.get("confirmed") is not True
    ):
        raise ValueError("请明确勾选已逐项核对原文、题录和选定方案")
    if ordinary_only(reference):
        raise ValueError("普通书目副本不参与原文核验，请核对独立检索取得的原始题录。")
    if reference.get("user_review") or reference.get("method_verified") or reference.get("verified"):
        raise ValueError("已有核查证据，不能覆盖内置证据或重复核对")
    doi = doi_key(reference.get("doi"))
    if (
        not doi
        or doi != doi_key(review.get("doi"))
        or not isinstance(reference.get("id"), str)
        or not reference["id"]
        or reference["id"] != review.get("reference_id")
        or not isinstance(plan.get("id"), str)
        or not plan["id"]
        or plan["id"] != review.get("plan_id")
        or reference.get("plan_id") != plan["id"]
    ):
        raise ValueError("题录标识、DOI 或所选方案不一致")
    today = as_of or reference_day.current()
    _check_metadata(reference, today)
    source = _source_url(review.get("source_url"), doi)
    locator = _text(review.get("locator"), "章节、页码或图表号")
    method = _text(review.get("method"), "文中实际方法")
    basis = _text(review.get("basis"), "文中基组或表示方式")
    relevance = _text(review.get("relevance"), "与本方案的关联及差异", 2000)
    if len({c.casefold() for c in relevance if c.isalnum()}) < 4 or len(method) < 2 or len(basis) < 2:
        raise ValueError("请具体说明文中方法、基组及其与所选方案的关联和差异")
    if plan["id"].startswith("clarify-"):
        raise ValueError("请先明确研究目标并选择分析方案")
    if plan["id"] == "li-cp-pbe0-svp":
        if "builtin" in reference.get("sources", []):
            raise ValueError("内置方法参照未覆盖所需分片和反平衡步骤，不能升级为严格证据")
        if (
            review.get("li_counterpoise") is not True
            or method.upper() != "RKS PBE0"
            or basis.lower() != "def2-svp"
        ):
            raise ValueError(
                "须核实 Li⁺ 与中性配体整体的气相固定几何反平衡校正，方法填 RKS PBE0，基组填 def2-SVP"
            )
    elif review.get("li_counterpoise"):
        raise ValueError("单锂反平衡声明与当前方案不符")
    if plan["id"] == "li-pbe0-svp":
        if "builtin" in reference.get("sources", []):
            raise ValueError("内置对照方法不支持单锂簇步骤，不能改列为严格证据")
        if (
            review.get("li_gas_single_point") is not True
            or method.upper() != "RKS PBE0"
            or basis.lower() != "def2-svp"
        ):
            raise ValueError(
                "须另行核实单锂含氧簇的气相整簇固定几何单点，方法填写 RKS PBE0，基组填写 def2-SVP"
            )
    elif review.get("li_gas_single_point"):
        raise ValueError("单锂簇核对声明与当前方案不符")
    if plan["id"] == "xtb-alpb":
        # A manual confirmation of gas-phase GFN2-xTB alone cannot confirm
        # this plan. The user still has to check the actual comparison in situ.
        level = unicodedata.normalize("NFKC", f"{method} {basis}").casefold()
        if not (
            re.search(r"(?<![a-z0-9])gfn2[-‐‑–− ]?xtb(?![a-z0-9])", level)
            and re.search(r"(?<![a-z0-9])alpb(?![a-z0-9])", level)
        ):
            raise ValueError(
                "请在原文方法或表示方式中明确填写 GFN2-xTB 和 ALPB，"
                "并核实同一几何下的气相与介质能量对照。"
            )
    updated = deepcopy(reference)
    updated.setdefault("match_score", 0)
    updated.setdefault("issn", "")
    updated.setdefault("issns", [updated["issn"]] if updated["issn"] else [])
    updated["original_match"] = {
        k: deepcopy(reference.get(k))
        for k in ("article_evidence", "relevance", "coverage", "cited_method", "cited_basis")
    }
    updated["user_review"] = {
        "source_url": source,
        "method": method,
        "basis": basis,
        "locator": locator,
        "relevance": relevance,
        "confirmed": True,
        "doi": doi,
        "reference_id": reference["id"],
        "plan_id": plan["id"],
        "date": today.isoformat(),
    }
    if plan["id"] == "li-pbe0-svp":
        updated["user_review"]["li_gas_single_point"] = True
        relevance = "用户确认单锂含氧簇气相整簇固定几何单点。" + relevance
    if plan["id"] == "li-cp-pbe0-svp":
        updated["user_review"]["li_counterpoise"] = True
        relevance = (
            "用户确认气相 Li⁺ 与中性配体整体的单重态固定几何反平衡步骤。差分密度须另核。" + relevance
        )
    updated.update(
        coverage="user_review",
        method_verified=True,
        metadata_verified=True,
        cited_method=method,
        cited_basis=basis,
        full_text_url=source,
        relevance=f"用户核对原文 · {method} / {basis}。{relevance}",
        article_evidence=f"用户核对原文和题录（{today}）· {locator} · {source} · 题录 {reference.get('metadata_url', reference.get('url', ''))}",
    )
    # Retain only already matched user table rows. Public rows are re-derived.
    rankings = {
        k: [r for r in rows if r.get("origin") == "user"]
        for k, rows in reference.get("rankings", {}).items()
    }
    return apply_rankings([updated], rankings, as_of=today)[0]
