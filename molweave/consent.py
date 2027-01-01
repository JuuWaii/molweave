"""One-use confirmations. Retain only a short-lived digest of each local preview."""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from collections import OrderedDict

from .storage import Conflict


class Previews:
    TTL = 600
    CAPACITY = 256

    def __init__(self):
        self._tickets = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _digest(kind, project, data):
        # A preview from a different project, selected plan or revision cannot be reused.
        if kind == "literature":
            # A suggestion note can differ after the same keywords have been entered manually.
            data = {
                k: data.get(k)
                for k in (
                    "terms",
                    "sources",
                    "queries",
                    "date_from",
                    "date_to",
                    "include_partial_dates",
                    "limit",
                    "page",
                    "journal_issn",
                    "openalex_journals_only",
                    "wait_seconds",
                    "use_openalex_key",
                    "openalex_sources",
                )
            }
        if kind == "compare":
            # Keep the original off the request preview but bind the exact candidate.
            ref = next((r for r in project["literature"] if r["id"] == data["reference_id"]), None)
            data = (data, ref)
        if kind == "curate":
            # The ordinary copy deliberately omits diagnostic fields. Bind its
            # confirmation to the actual source, even on a same-revision edit.
            original_id = data["record"]["curation"]["reference_id"]
            if original_id:
                original = next(
                    r
                    for r in [*project["literature"], *project.get("curated", [])]
                    if r["id"] == original_id
                )
                data = (data, original)
        binding = (kind, project["id"], project["selected_plan_id"], project["updated_at"], data)
        message = json.dumps(binding, sort_keys=True, ensure_ascii=False, allow_nan=False)
        return hashlib.sha256(message.encode()).digest()

    def issue(self, kind, project, data, *, scope=None):
        key = secrets.token_urlsafe(24)
        digest = self._digest(kind, project, data)
        with self._lock:
            while len(self._tickets) >= self.CAPACITY:
                self._tickets.popitem(last=False)
            self._tickets[key] = (time.monotonic() + self.TTL, digest, scope, False)
        return {**data, "preview_id": key}

    def discard_scope(self, scope):
        """An editor may replace a preview without cancelling unrelated operations."""
        with self._lock:
            for key in [k for k, entry in self._tickets.items() if entry[2] == scope]:
                del self._tickets[key]

    @staticmethod
    def _verified(entry, expected, now):
        if not entry or entry[0] <= now or not secrets.compare_digest(entry[1], expected):
            raise Conflict("预览已失效、已使用或内容发生变化，请重新预览并确认")

    def verify_all(self, bindings):
        """One final read under the same lock as revocation, without extending any grant."""
        checks = [(key, self._digest(kind, project, data)) for kind, project, data, key in bindings]
        with self._lock:
            now = time.monotonic()
            for key, expected in checks:
                self._verified(self._tickets.get(key), expected, now)

    def consume_all(self, bindings):
        """Spend distinct linked permissions together, or start no task."""
        checks = [(key, self._digest(kind, project, data)) for kind, project, data, key in bindings]
        with self._lock:
            now = time.monotonic()
            if not checks or len({key for key, _ in checks}) != len(checks):
                raise Conflict("请重新核对每一步的许可。")
            for key, expected in checks:
                self._verified(self._tickets.get(key), expected, now)
            for key, _ in checks:
                del self._tickets[key]

    def _check(self, kind, project, data, key, *, consume, view=False, used_message=None):
        expected = self._digest(kind, project, data)
        with self._lock:
            entry = self._tickets.pop(key, None) if consume else self._tickets.get(key)
            self._verified(entry, expected, time.monotonic())
            if view:
                deadline, digest, scope, used = entry
                if used:
                    raise Conflict(used_message or "此预览已打开过体数据，请重新核对网格。")
                self._tickets[key] = (deadline, digest, scope, True)

    def use_view(self, kind, project, data, key, *, used_message=None):
        """Gate a one-time read without renewing or consuming the final confirmation."""
        self._check(kind, project, data, key, consume=False, view=True, used_message=used_message)

    def revoke(self, key, *, scope):
        """Retire exactly one active preview in this editor, even after a newer preview."""
        with self._lock:
            entry = self._tickets.get(key)
            if not entry or entry[2] != scope or entry[0] <= time.monotonic():
                raise Conflict("该预览已失效，或不属于此项目的当前操作。")
            del self._tickets[key]

    def discard(self, key, *, scope=None):
        """Revoke a presented ticket if a changed payload cannot be previewed."""
        with self._lock:
            if scope is None or (key in self._tickets and self._tickets[key][2] == scope):
                self._tickets.pop(key, None)

    def verify(self, kind, project, data, key):
        """Check an attachment against its preview without authorizing execution."""
        self._check(kind, project, data, key, consume=False)

    def consume(self, kind, project, data, key):
        self._check(kind, project, data, key, consume=True)
