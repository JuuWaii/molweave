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
        binding = (kind, project["id"], project["selected_plan_id"], project["updated_at"], data)
        message = json.dumps(binding, sort_keys=True, ensure_ascii=False, allow_nan=False)
        return hashlib.sha256(message.encode()).digest()

    def issue(self, kind, project, data, *, scope=None):
        key = secrets.token_urlsafe(24)
        digest = self._digest(kind, project, data)
        with self._lock:
            while len(self._tickets) >= self.CAPACITY:
                self._tickets.popitem(last=False)
            self._tickets[key] = (time.monotonic() + self.TTL, digest, scope)
        return {**data, "preview_id": key}

    def discard_scope(self, scope):
        """An editor may replace a preview without cancelling unrelated operations."""
        with self._lock:
            for key in [k for k, entry in self._tickets.items() if entry[2] == scope]:
                del self._tickets[key]

    def _check(self, kind, project, data, key, *, consume):
        with self._lock:
            entry = self._tickets.pop(key, None) if consume else self._tickets.get(key)
        if (
            not entry
            or entry[0] <= time.monotonic()
            or not secrets.compare_digest(entry[1], self._digest(kind, project, data))
        ):
            raise Conflict("预览已失效、已使用或内容发生变化，请重新预览并确认")

    def revoke(self, key, *, scope):
        """Retire exactly one active preview in this editor, even after a newer preview."""
        with self._lock:
            entry = self._tickets.get(key)
            if not entry or entry[2] != scope or entry[0] <= time.monotonic():
                raise Conflict("该预览已失效，或不属于此项目的当前操作。")
            del self._tickets[key]

    def discard(self, key):
        """Revoke a presented ticket if a changed payload cannot be previewed."""
        with self._lock:
            self._tickets.pop(key, None)

    def verify(self, kind, project, data, key):
        """Check an attachment against its preview without authorizing execution."""
        self._check(kind, project, data, key, consume=False)

    def consume(self, kind, project, data, key):
        self._check(kind, project, data, key, consume=True)
