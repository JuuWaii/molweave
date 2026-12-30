"""One-use, local consent to replay periodic points from one or two original full reports."""

from __future__ import annotations

import io
import re
import secrets
import threading
import time
from collections import OrderedDict
from functools import partial
from typing import Annotated, Literal

from fastapi import Request
from pydantic import Field

from . import report_check, site_methods, site_report
from ._report_zip import MAX_UPLOAD, Archive, Invalid, Limit, digest
from .assistant._protocol import decode
from .consent import Previews
from .models import Payload

PREPARE = "/api/report/site/prepare"
CHECK = "/api/report/site/check"
REVOKE = "/api/report/site/revoke"
ROUTES = (PREPARE, CHECK, REVOKE)
_JSON_LIMIT = 4096
_METHOD_LIMIT = "比较时两份完整报告压缩后合计不能超过 256 MiB。"
_BAD = "位点复核未完成。请核对完整报告和可选位点附件。比较两种方法需要一份 PBE 和一份 PBE-D3 完整报告。"
_CONSENT = "请单独确认本次本机只读核对。每次只用一种核对方式，勿附路径、原文或额外凭据。"
_STALE = "本次核对已过期、撤销或用过。请检查所选文件并重新确认。"
_KEY = re.compile("[A-Za-z0-9_-]{32}")
_Hash = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Package(Payload):
    bytes: int = Field(gt=0)
    sha256: _Hash
    expected: _Hash | None

    def verify_expected(self, label):
        if self.expected is not None and self.expected != self.sha256:
            raise report_check.Mismatch(f"{label}的独立 SHA-256 与文件不符，请重新核对来源。")

    def overview(self, version):
        return {
            "sha256": self.sha256,
            "bytes": self.bytes,
            "compared": self.expected is not None,
            "version": version,
        }


class Selection(Payload):
    run_id: str = Field(pattern="^[0-9a-f]{12}$")
    systems: list[Annotated[str, Field(pattern="^s[1-8]$")]] = Field(min_length=2, max_length=5)

    def verify_roles(self):
        if len(self.systems) not in (2, 3, 5) or len(set(self.systems)) != len(self.systems):
            raise Invalid("请依次选 2、3 或 5 份不同体系。")


class MethodReport(Package, Selection):
    plan_id: Literal["cp2k-pbe", "cp2k-pbe-d3"]


class Methods(Payload):
    consent: bool
    reports: list[MethodReport] = Field(min_length=2, max_length=2)

    def validate_scope(self):
        if not self.consent:
            raise Invalid(_CONSENT)
        if self.length > MAX_UPLOAD:
            raise Limit(_METHOD_LIMIT)
        a, b = self.reports
        if a.plan_id == b.plan_id or a.sha256 == b.sha256:
            raise Invalid("请分别选择 PBE 和 PBE-D3 两种方法的完整报告，不能用同一方法或同一份文件。")
        for i, item in enumerate(self.reports, 1):
            item.verify_expected(f"第 {i} 份完整报告")
            item.verify_roles()
        if len(a.systems) != len(b.systems):
            raise Invalid("两份完整报告请选择相同数量的角色，并逐个确认对应关系。")

    @property
    def length(self):
        return sum(r.bytes for r in self.reports)


class Consent(Payload):
    consent: bool
    report: Package
    site: Package | None
    selection: Selection | None

    def validate_scope(self):
        if not self.consent or (self.site is None) == (self.selection is None):
            raise Invalid(_CONSENT)
        if self.selection:
            self.selection.verify_roles()
        if self.report.bytes > MAX_UPLOAD or self.site and self.site.bytes > site_report.MAX_SITE:
            raise Limit("完整报告上限 256 MiB，位点包上限 2 MiB。")
        for label, item in (("完整报告", self.report), ("位点包", self.site)):
            if item:
                item.verify_expected(label)

    @property
    def length(self):
        return self.report.bytes + (self.site.bytes if self.site else 0)


class _Grants:
    """Only fixed-size hashes, byte counts and the optional manual selection. Never archive bytes."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = OrderedDict()

    def prepare(self, q):
        now = time.monotonic()
        key = secrets.token_urlsafe(24)
        with self.lock:
            while self.items and (
                len(self.items) >= Previews.CAPACITY or next(iter(self.items.values()))[0] <= now
            ):
                self.items.popitem(last=False)
            self.items[key] = (now + Previews.TTL, q)
        return {"preview_id": key, "expires_in": Previews.TTL}

    def discard(self, key):
        with self.lock:
            return self.items.pop(key, None)

    def claim(self, req):
        entry = self.discard(req.headers["x-molweave-preview"])
        if not entry or time.monotonic() >= entry[0]:
            raise report_check.Mismatch(_STALE)
        deadline, q = entry
        methods = isinstance(q, Methods)
        if methods != (req.headers["x-molweave-check"] == "methods"):
            raise report_check.Mismatch(_STALE)
        length = int(req.headers["content-length"])
        if methods and length > MAX_UPLOAD:
            raise Limit(_METHOD_LIMIT)
        if length != q.length:
            raise report_check.Mismatch("包长度与本次确认不一致。请重新选择原件。")
        return partial(_receive, deadline, q)


def _verify_bytes(raw, package, label):
    if len(raw) != package.bytes or digest(raw) != package.sha256:
        raise report_check.Mismatch(f"{label}原件已变化，请重新选择文件并确认。")


def _receive(deadline, q, source, headers):
    if time.monotonic() >= deadline:
        raise report_check.Mismatch(_STALE)
    result = _methods(q, source) if isinstance(q, Methods) else _single(q, source)
    if time.monotonic() >= deadline:
        raise report_check.Mismatch(_STALE)
    return {**result, "expires_in": Previews.TTL}


def _methods(q, source):
    with source.getbuffer() as both:
        split = q.reports[0].bytes
        with both[:split] as first, both[split:] as second:
            for i, (raw, item) in enumerate(zip((first, second), q.reports, strict=True), 1):
                _verify_bytes(raw, item, f"第 {i} 份完整报告")
            return site_methods.compare(q.reports, (first, second))


def _single(q, source):
    # Detach only the small second ZIP. Never make a second copy of the full report.
    source.seek(q.report.bytes)
    with io.BytesIO(source.read()) as other:
        source.truncate(q.report.bytes)
        with source.getbuffer() as raw, other.getbuffer() as extra:
            _verify_bytes(raw, q.report, "完整报告")
            if q.site:
                _verify_bytes(extra, q.site, "位点包")
            try:
                z = Archive(source, raw)
                view, p = report_check.verified(z)
            except Limit:
                raise
            except Invalid as exc:
                raise Invalid("完整报告未通过核对。" + str(exc)) from None
            try:
                packet = site_report.Packet(other, extra) if q.site else None
            except Limit:
                raise
            except Invalid as exc:
                raise Invalid("位点包未通过核对。" + str(exc)) from None
            data, locations, meta, _ = site_report.replay(z, view, p, packet, q.selection)
    paired = {**q.site.overview(meta["version"]), "commit": meta["commit"]} if q.site else None
    return site_report.review(q.report.overview(view["report_version"]), paired, data, locations)


def headers(req, error):
    h = req.headers
    binary = req.url.path == CHECK
    allowed = {"x-molweave-token"}
    if binary:
        allowed.update({"x-molweave-check", "x-molweave-preview"})
    if (
        req.scope["query_string"]
        or any(k in h for k in ("authorization", "x-api-key", "content-disposition"))
        or any(k.startswith("x-molweave-") and k not in allowed for k in h)
        or any(len(h.getlist(k)) != 1 for k in allowed)
        or binary
        and (
            h["x-molweave-check"] not in ("site", "methods")
            or not _KEY.fullmatch(h["x-molweave-preview"])
        )
    ):
        return error(422, _CONSENT)
    if h.getlist("content-type") != ["application/octet-stream" if binary else "application/json"]:
        return error(415, "请使用工作台的位点复核入口提交原件。")
    return None


def check_size(path, length, error):
    if length > (_JSON_LIMIT if path != CHECK else MAX_UPLOAD + site_report.MAX_SITE):
        return error(413, "本次核对超限。完整报告最多 256 MiB，位点包最多 2 MiB，确认请求最多 4 KiB。")
    return None


def register(app, error):
    grants = _Grants()

    @app.post(PREPARE)
    async def prepare(req: Request):
        try:
            raw = decode((await req.body()).decode())
            model = Methods if isinstance(raw, dict) and "reports" in raw else Consent
            q = model.model_validate(raw)
            q.validate_scope()
            return grants.prepare(q)
        except report_check.Mismatch as exc:
            return error(409, str(exc))
        except Limit as exc:
            return error(413, str(exc))
        except Invalid as exc:
            return error(422, str(exc))
        except (ValueError, TypeError, RecursionError, OverflowError):
            return error(422, _CONSENT)

    @app.post(REVOKE)
    async def revoke(req: Request):
        try:
            raw = decode((await req.body()).decode())
            if not (
                isinstance(raw, dict)
                and raw.keys() == {"preview_id"}
                and _KEY.fullmatch(raw["preview_id"])
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError, OverflowError):
            return error(422, _CONSENT)
        grants.discard(raw["preview_id"])
        return {"revoked": True}

    report_check.register_reader(app, error, CHECK, None, _BAD, authorize=grants.claim)

    def retire(req):
        # Also retire grants presented on malformed, over-limit or busy uploads.
        for key in req.headers.getlist("x-molweave-preview"):
            grants.discard(key)

    return retire
