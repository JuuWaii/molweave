"""One bounded GET on a pinned PUG REST path. No proxies, credentials or redirects."""

from __future__ import annotations

import re
import socket
import threading
from http.client import HTTPSConnection
from time import monotonic
from urllib.parse import quote, unquote

from . import __version__
from .literature import _openalex as access
from .literature.online import read_timeout
from .storage import Conflict

HOST = "pubchem.ncbi.nlm.nih.gov"
PREFIX = "/rest/pug/compound/"
BASE = "https://" + HOST + PREFIX
FIELDS = "MolecularFormula,Charge,InChIKey,IUPACName,SMILES,ConnectivitySMILES"
MAX_JSON = 64 * 1024
MAX_SDF = 256 * 1024
TIMEOUT = 12
STALE = "本次 PubChem 核对已取消、已使用、条件变化或超过 10 分钟。请重新预览。"
_CID = r"[1-9][0-9]{0,8}"
_TARGET = re.compile(
    r"name/(?:[A-Za-z0-9_.~-]|%[0-9A-F]{2}){1,720}/cids/JSON"
    + rf"|cid/{_CID}(?:,{_CID}){{0,7}}/property/{re.escape(FIELDS)}/JSON"
    + rf"|cid/{_CID}/SDF\?record_type=3d"
)


def properties(cids):
    return BASE + "cid/" + ",".join(map(str, cids)) + "/property/" + FIELDS + "/JSON"


def identity_requests(mode, query):
    if mode == "cid":
        return [properties([query])]
    return [BASE + "name/" + quote(query, safe="") + "/cids/JSON", properties(["{CIDS}"])]


def structure_url(cid):
    return BASE + f"cid/{cid}/SDF?record_type=3d"


class NotFound(Exception):
    """HTTP 404. Never inspect the body or change providers."""


class BadReply(Exception):
    """No original remote text is safe as a UI error."""


class Busy(Exception):
    """Stop before a fresh request when the upstream has asked us to wait."""


class Cancellation(threading.Event):
    sock = None

    def set(self):
        super().set()
        self.interrupt()

    def interrupt(self):
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def check(self):
        if self.is_set():
            raise Conflict(STALE)


def _check_headers(response, sdf, limit):
    if response.status == 404:
        raise NotFound
    if response.status in (429, 503):
        raise access.RateLimited(response.headers.get("Retry-After"))
    if response.status != 200:
        raise BadReply
    types = (
        {"chemical/x-mdl-sdfile", "chemical/x-mdl-sdf", "application/octet-stream", "text/plain"}
        if sdf
        else {"application/json"}
    )
    h = response.headers
    if any(
        len(h.get_all(name, [])) > 1
        for name in ("Content-Type", "Content-Length", "Content-Encoding", "Transfer-Encoding")
    ):
        raise BadReply
    if h.get("Content-Type", "").split(";")[0].strip().lower() not in types:
        raise BadReply
    if h.get("Content-Encoding", "identity").lower() != "identity":
        raise BadReply
    if "Transfer-Encoding" in h and (
        "Content-Length" in h or h["Transfer-Encoding"].lower() != "chunked"
    ):
        raise BadReply
    if "Content-Length" in h:
        length = h["Content-Length"]
        if not re.fullmatch("[0-9]{1,9}", length) or not 0 < int(length) <= limit:
            raise BadReply
        return int(length)
    return None


def fetch(url, *, cancel):
    path = url.removeprefix(BASE)
    if (
        not url.startswith(BASE)
        or not _TARGET.fullmatch(path)
        or path.startswith(("name/./", "name/../"))
    ):
        raise BadReply
    if path.startswith("name/"):
        segment = path.split("/")[1]
        name = unquote(segment)
        if (
            not 1 <= len(name) <= 80
            or not name.isprintable()
            or any(c in name for c in "/\\?#%&=:")
            or quote(name, safe="") != segment
            or "\ufffd" in name
        ):
            raise BadReply
    sdf = path.endswith("record_type=3d")
    limit = MAX_SDF if sdf else MAX_JSON
    deadline = monotonic() + TIMEOUT

    def remaining():
        cancel.check()
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError
        return min(seconds, 8.0)

    headers = {
        "User-Agent": f"MolWeave/{__version__}",
        "Accept": "chemical/x-mdl-sdfile" if sdf else "application/json",
        "Accept-Encoding": "identity",
    }
    with access.connection(HTTPSConnection(HOST, timeout=remaining()), None) as conn:
        conn.set_debuglevel(0)
        conn.connect()
        cancel.sock = conn.sock
        remaining()
        timer = threading.Timer(max(0.0, deadline - monotonic()), cancel.interrupt)
        # remaining() limits individual reads. Also bound a slow, fragmented header.
        timer.daemon = True
        timer.start()
        try:
            read_timeout(cancel.sock, remaining())
            conn.request("GET", PREFIX + path, headers=headers)
            read_timeout(cancel.sock, remaining())
            response = conn.getresponse()
            remaining()
            expected = _check_headers(response, sdf, limit)
            body = bytearray()
            while len(body) <= limit:
                read_timeout(cancel.sock, remaining())
                part = response.read1(min(65536, limit + 1 - len(body)))
                remaining()
                if not part:
                    if not body or (expected is not None and expected != len(body)):
                        raise BadReply
                    return bytes(body)
                body.extend(part)
            raise BadReply
        finally:
            timer.cancel()
            cancel.sock = None
