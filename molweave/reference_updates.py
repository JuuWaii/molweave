"""Consent-bound, read-only Crossref update check. No raw upstream payload in the cache."""

from __future__ import annotations

from collections import OrderedDict
from datetime import UTC, datetime
from hashlib import sha256
from html import escape
from http.client import HTTPException
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Annotated

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import records, workflow
from .assistant._protocol import decode
from .literature import _openalex, doi, online, updates
from .models import Payload, PlanChoice
from .review_archive import review_zip
from .storage import Conflict, Forbidden, encode

KIND = "reference-updates"
ACTIONS = tuple(
    f"/{KIND}/{action}" for action in ("selected", "preview", "check", "download", "revoke")
)
MAX_BYTES = 8192
INVALID = "请只提交当前方案、修订时间及本次 1 至 8 个公开 DOI 或对应许可。"
_EXPIRED = "原项目、预览或许可已变化或过期，请重新预览。"
_TOKEN = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{32}$")]
_LIMITS = [
    "Crossref 只提供索引线索，未见更新不代表有效。请到原刊核对版本、通知和影响范围。",
    "updated-by 表示本条被更新，update-to 表示本条指向被更新文献。同一关联的不同来源分别列出。",
    "未查全文、分区、SCIE 或方法。未修改任何已选题录。日期为更新日期，可能只有年或月。",
]


class Target(PlanChoice):
    updated_at: str = Field(min_length=1, max_length=64)


class Preview(Target):
    dois: list[Annotated[str, Field(min_length=1, max_length=320)]] = Field(min_length=1, max_length=8)


class Check(Preview):
    preview_id: _TOKEN
    consent: bool


class Download(Target):
    result_id: _TOKEN
    confirmed: bool


class Revoke(Payload):
    preview_id: _TOKEN


def _selected(project):
    rows = records.selected_bibliography(project)
    identifiers = {}
    missing = []
    for pos, ref in enumerate(rows, 1):
        value = doi._normalize(ref.get("doi"))
        if value:
            identifiers[value] = None
        else:
            missing.append(pos)
    return {
        "dois": list(identifiers),
        "total": len(rows),
        "missing": missing,
        "duplicates": len(rows) - len(missing) - len(identifiers),
    }


def preview(values):
    public = doi.preview_dois(values)
    return {
        "dois": public["dois"],
        "queries": public["queries"],
        "warnings": [
            "仅向 api.crossref.org 逐项发送所列公开 DOI，不发送题名、项目或密钥。DOI 也可能透露研究方向。",
            "每个 DOI 至多查一次，不自动追查关联 DOI、重试或换源。限流会停止剩余请求。",
            _LIMITS[0],
        ],
    }


def _one(identifier, deadline):
    try:
        raw = doi._request_doi(identifier, deadline)
        if raw.get("status") != "ok" or raw.get("message-type", "work") != "work":
            raise ValueError
        item = raw["message"]
        if doi._normalize(item.get("DOI")) != identifier:
            return updates.summary("mismatch")
        return updates.inspect(item)
    except online._NotFound:
        return updates.summary("missing")
    except (online._RateLimited, online._NotDispatched):
        raise
    except (TimeoutError, online.UpstreamTimeout):
        return updates.summary("unavailable", notes=["等待超时，未取得可核对的响应。"])
    except (
        OSError,
        HTTPException,
        TypeError,
        ValueError,
        KeyError,
        AttributeError,
        IndexError,
        RuntimeError,
        ArithmeticError,
    ):
        return updates.summary("unavailable", notes=["服务未返回有效题录，未重试或切换来源。"])


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _cross_check(rows):
    """Only compare links already returned for identifiers in this approved batch."""
    for i, row in enumerate(rows, 1):
        for j, other in enumerate(rows, 1):
            if i == j:
                continue
            links = [e for e in other["events"] if e["doi"] == row["doi"]]
            if not links:
                continue
            own = [e for e in row["events"] if e["doi"] == other["doi"]]
            if not own:
                row["notes"].append(f"同批第 {j} 项指向本条，本条未提供反向关联。请到原刊交叉核对。")
                if row["status"] == "none":
                    row.update(updates.summary("unknown", notes=row["notes"]))
            elif any(
                a["kind"] != b["kind"] or a["direction"] == b["direction"] for a in own for b in links
            ):
                row["notes"].append(f"与第 {j} 项的更新方向或类型不一致。")
                row.update(updates.summary("conflict", row["events"], row["notes"]))


def check(values, verify):
    deadline = monotonic() + doi._MAX_SECONDS
    rows = []
    stopped = ""
    token = doi.dispatch_guard.set(verify)
    try:
        for value in values:
            verify()
            if stopped or monotonic() >= deadline:
                note = stopped or "本批时间预算已用完，未发送。"
                row = updates.summary("unavailable", notes=[note])
                at = ""
            else:
                try:
                    row = _one(value, deadline)
                    at = _now()
                except online._NotDispatched:
                    at = ""
                    stopped = "等候本机查询队列超时，未发送。"
                    row = updates.summary("unavailable", notes=[stopped])
                except online._RateLimited as exc:
                    _, message = _openalex.retry_info(exc.seconds)
                    stopped = "上游限流，未发送。"
                    row = updates.summary("unavailable", notes=[message])
                    at = _now()
            rows.append(dict(doi=value, checked_at=at, **row))
    finally:
        doi.dispatch_guard.reset(token)
    _cross_check(rows)
    return {"checked_at": _now(), "rows": rows, "warnings": _LIMITS}


def archive(result):
    parts = []
    for i, row in enumerate(result["rows"], 1):
        parts.append(
            f"<section><h2>{i}. {escape(row['doi'])}</h2><p><b>{row['label']}</b> · {escape(row['checked_at'] or '未发送')}</p><p>{row['advice']}</p>"
        )
        for event in row["events"]:
            direction = "本条被更新，关联通知" if event["direction"] == "updated-by" else "本条指向原文"
            parts.append(
                f"<h3>{direction} · {event['label']}</h3><p>{escape(event['doi'] or '关联 DOI 缺失')}</p><ul>"
            )
            for evidence in event["evidence"]:
                parts.append(f"<li>{evidence['source']} · {evidence['date'] or '日期未明'}</li>")
            parts.append("</ul>")
        parts.extend(f"<p>{escape(t)}</p>" for t in row["notes"])
        parts.append("</section>")
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>复查文献更新 · 机理谱</title><style>body{{margin:auto;padding:4%;max-width:48rem;overflow-wrap:anywhere;font:1rem/1.6 system-ui,sans-serif;color:#16364b}}
section{{border-top:1px solid #678;margin-top:2em;break-inside:avoid}}h2{{font-size:1.2rem}}h3{{font-size:1rem}}b{{color:#884216}}</style>
<h1>复查文献更新</h1><p>Crossref · /works/ · 完成于 {result["checked_at"]}（UTC）</p>
<p>{" ".join(result["warnings"])}</p>{"".join(parts)}</html>"""
    data = dict(schema="molweave.reference-updates/1", provider="Crossref", **result)
    return review_zip({"updates.json": encode(data), "report.html": page.encode()}, KIND)


def register(app, route, store, previews):
    # Only keep bounded, sanitized download data. Allow unrelated tabs to revoke
    # exactly their own in-flight check, including when its response is still in transit.
    lock = Lock()
    slots = BoundedSemaphore(2)
    saved = OrderedDict()

    def purge():
        while saved and (next(iter(saved.values()))[0] <= monotonic() or len(saved) > 16):
            _, (_, _, key, scope, _) = saved.popitem(last=False)
            previews.discard(key, scope=scope)

    def revoke(key, scope):
        with lock:
            purge()
            for rid, (_, original, ticket, owner, _) in saved.items():
                if key in (original, ticket) and scope == owner:
                    saved.pop(rid)
                    key = ticket
                    break
            previews.revoke(key, scope=scope)
        return {"revoked": True}

    def target(pid, request):
        p = store.load(pid)
        workflow.same_plan(p, request)
        if p["updated_at"] != request.updated_at:
            raise Conflict(_EXPIRED)
        return p

    def deliver(scope, p, request):
        with lock:
            purge()
            entry = saved.get(request.result_id)
            if not entry or entry[3] != scope:
                raise Conflict(_EXPIRED)
            _, _, rid, _, result = saved.pop(request.result_id)
        previews.consume("reference-update-download", p, result, rid)
        if not request.confirmed:
            raise Forbidden("请先确认下载含 DOI 和通告信息的离线清单。")
        blob = archive(result)
        return Response(
            blob,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="MW-reference-updates.zip"',
                "X-MolWeave-Zip-SHA256": sha256(blob).hexdigest(),
            },
        )

    def respond(pid, request, scope):
        if isinstance(request, Revoke):
            return revoke(request.preview_id, scope)
        p = target(pid, request)
        if isinstance(request, Download):
            return deliver(scope, p, request)
        if not isinstance(request, Preview):
            return _selected(p)
        view = preview(request.dois)
        if not isinstance(request, Check):
            return previews.issue(KIND, p, view, scope=scope) | {"expires_in": previews.TTL}
        if not request.consent:
            raise Forbidden("请先确认只将所列 DOI 发往 Crossref。")
        grant = (KIND, p, view, request.preview_id)

        def verify():
            previews.verify(*grant)
            if target(pid, request) != p:
                raise Conflict(_EXPIRED)

        if not slots.acquire(blocking=False):
            raise Conflict("正在复查其它文献，请稍后重新预览。")
        try:
            previews.use_view(*grant, used_message=_EXPIRED)
            result = check(view["dois"], verify)
            verify()
            with lock:
                previews.consume(*grant)
                key = previews.issue("reference-update-download", p, result, scope=scope)["preview_id"]
                saved[key] = (monotonic() + previews.TTL, request.preview_id, key, scope, result)
                purge()
            return {"result": result, "result_id": key, "expires_in": previews.TTL}
        finally:
            slots.release()

    def endpoint(model):
        async def post(pid: str, request: Request):
            scope = (KIND, pid)
            raw = None
            field = "result_id" if model == Download else "preview_id"
            try:
                try:
                    raw = decode((await request.body()).decode("utf-8"))
                    q = model.model_validate(raw)
                except (ValueError, TypeError, RecursionError, OverflowError):
                    raise ValueError(INVALID) from None
                return await run_in_threadpool(respond, pid, q, scope)
            finally:
                if (
                    model in (Check, Download)
                    and isinstance(raw, dict)
                    and isinstance(key := raw.get(field), str)
                ):
                    previews.discard(key, scope=scope)

        return post

    for suffix, model in zip(ACTIONS, (Target, Preview, Check, Download, Revoke), strict=True):
        app.post(route + suffix)(endpoint(model))
