"""Transient, standalone G09 mode inspection. No Store, engine or file-path argument."""

import base64
import hashlib
import re
import threading

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import __version__
from .assistant._protocol import decode
from .compute import _g09_vibrations as parser
from .compute._g09_vibration_table import _HEADER
from .g09_vibration_export import download
from .storage import Conflict

KIND = "gaussian09-vibrations"
ACTIONS = tuple("/api/gaussian/vibrations/" + op for op in ("view", "download", "verify"))
VIEW, DOWNLOAD, VERIFY = ACTIONS
MAX_BYTES = 5_600_000
INVALID = "请只选择一份完整的 .log 或 .out（≤ 4 MiB），或打开合成示例。无需文件名、路径或密钥。"
STALE = "文件或预览已变化，请重新选择日志并核对振型。"
# Use the existing short-lived in-memory verifier without linking to any project.
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_PROOF = {"source_sha256", "preview_id"}
_EXTRA = {VIEW: set(), DOWNLOAD: _PROOF | {"mode_index"}, VERIFY: _PROOF}

# Self-authored water-like geometry, illustrative numbers and rounded displacements.
# No literature or third-party output. The marker is intentionally retained on export.
_EXAMPLE = (
    b"""Entering Gaussian System, Link 0=g09
 Gaussian 09: G09RevD.01
 --------------------
 #p HF/STO-3G Freq=Raman
 --------------------
 MOLWEAVE SYNTHETIC EXAMPLE - not an actual calculation
 Charge = 0 Multiplicity = 1
 Standard orientation:
 --------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 --------------------
 1 8 0  0.000000 0.000000 0.000000
 2 1 0  0.760000 0.000000 0.590000
 3 1 0 -0.760000 0.000000 0.590000
 --------------------
 Standard basis: STO-3G (5D, 7F)
 SCF Done: E(RHF) = -74.00000 A.U. after 5 cycles
"""
    + "\n".join(_HEADER).encode("ascii")
    + b"""
                         1        2        3
                        A1       A1       B1
 Frequencies --  1600.0000  3650.0000  3653.0000
 Red. masses --     1.0750     1.0524     1.0817
 Frc consts  --     1.6214     8.2610     8.5047
 IR Inten    --    42.0000    16.0000     0.0000
 Raman Activ --     0.5000     7.0000     2.7000
 Depolar (P) --     0.2500     0.0000     0.7500
 Depolar (U) --     0.4000     0.0000     0.8571
 Atom AN   X Y Z   X Y Z   X Y Z
 1 8  0.00 0.00  0.07   0.00 0.00 -0.05  -0.07 0.00  0.00
 2 1  0.46 0.00 -0.53   0.56 0.00  0.43   0.56 0.00  0.43
 3 1 -0.46 0.00 -0.53  -0.56 0.00  0.43   0.56 0.00 -0.43
 - Thermochemistry -
 Atom 1 has atomic number 8 and mass 15.99491
 Atom 2 has atomic number 1 and mass 1.00783
 Atom 3 has atomic number 1 and mass 1.00783
 Molecular mass: 18.01057 amu.
 Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
"""
)


def _payload(body, extra):
    try:
        q = decode(body.decode("utf-8"))
        if type(q) is not dict:
            raise ValueError
        if q.keys() == extra | {"example"} and q["example"] is True:
            return q, _EXAMPLE, True
        if q.keys() != extra | {"content_base64"} or type(q["content_base64"]) is not str:
            raise ValueError
        encoded = q.pop("content_base64")
        data = base64.b64decode(encoded, validate=True)
        if base64.b64encode(data).decode("ascii") != encoded:
            raise ValueError
        return q, data, False
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _handle(previews, body, path):
    extra = _EXTRA[path]
    q, data, example = _payload(body, extra)
    if len(data) > parser.MAX_FILE:
        return JSONResponse({"error": INVALID}, status_code=413)
    digest = hashlib.sha256(data).hexdigest()
    proof = {"hash": digest, "example": example}
    if extra:
        key = q["preview_id"]
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{32}", key)
            or q["source_sha256"] != digest
        ):
            raise Conflict(STALE)
        previews.verify(KIND, _STANDALONE, proof, key)
    view = parser.parse(data)
    if path == VERIFY:
        return {"ok": True, "source_sha256": digest, "preview_id": q["preview_id"]}
    view.update(version=__version__, example=example)
    if example:
        view["warnings"].insert(0, "水分子合成格式示例，仅用于练习，全部数值均为自造。")
    if path == DOWNLOAD:
        index = q["mode_index"]
        if type(index) is not int or not 1 <= index <= view["mode_count"]:
            raise ValueError("请选择这份日志中存在的整数振型编号。")
        return download(view, index)
    key = previews.issue(KIND, _STANDALONE, proof, scope=(KIND,))["preview_id"]
    return dict(view, preview_id=key, expires_in=previews.TTL)


def register(app, previews):
    # Bound both in-memory request bodies and simultaneous matrix checks.
    slots = threading.BoundedSemaphore(2)

    async def respond(req: Request):
        if not slots.acquire(blocking=False):
            raise Conflict("已有振动核对正在处理，请稍后再试。")
        try:
            body = bytearray()
            async for chunk in req.stream():
                if len(body) + len(chunk) > MAX_BYTES:
                    raise ValueError(INVALID)
                body.extend(chunk)
            if len(body) != int(req.headers["content-length"]):
                raise ValueError(INVALID)
            return await run_in_threadpool(_handle, previews, body, req.url.path)
        finally:
            slots.release()

    for path in ACTIONS:
        app.post(path)(respond)
