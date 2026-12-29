"""Ephemeral local Gaussian 09 comparison. No project, engine, path or remote access."""

import base64
import re
import threading
from hashlib import sha256

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import __version__, g09_optimization
from .assistant._protocol import decode
from .compute import _g09_pair as pair
from .compute._g09_vibration_table import _HEADER
from .compute._g09_vibrations import MAX_FILE
from .g09_pair_export import download
from .storage import Conflict

KIND = "gaussian09-pair"
ACTIONS = tuple("/api/gaussian/pair/" + op for op in ("view", "prepare", "download"))
VIEW, PREPARE, DOWNLOAD = ACTIONS
MAX_BYTES = 11_200_000
INVALID = "请选择完整 Opt 输出和可选的独立 Freq 输出，每份最多 4 MiB。无需提供文件名或路径。"
STALE = "核对已失效或日志已更换，请重新读取本次所选原件并确认。"
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_PROOF = {"preview_id", "opt_sha256", "confirm_coordinates"}
_EXTRA = {VIEW: set(), PREPARE: _PROOF, DOWNLOAD: _PROOF | {"freq_sha256"}}


def _lesson(rotated):
    # The invented Opt water is reused. Freq axes (z,x,y) give a proper
    # rotation. The other example deliberately uses the second Opt step.
    x, z, e = (0.760, 0.593, "-74.959280000") if rotated else (0.762, 0.595, "-74.959000000")
    header = "\n".join(_HEADER)
    return f"""Entering Gaussian System, Link 0=g09
 Gaussian 09: G09RevD.01
 --------------------
 #p HF/STO-3G Freq
 --------------------
 MOLWEAVE SYNTHETIC EXAMPLE - invented numbers, not a calculation
 Charge = 0 Multiplicity = 1
 Standard orientation:
 --------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 --------------------
 1 8 0  0.000000  0.000000 0.000000
 2 1 0  {z:.6f}  {x:.6f} 0.000000
 3 1 0  {z:.6f} -{x:.6f} 0.000000
 --------------------
 Standard basis: STO-3G (5D, 7F)
 5 alpha electrons  5 beta electrons
 SCF Done: E(RHF) = {e} A.U. after 5 cycles
{header}
                         1        2        3
                        A1       A1       B1
 Frequencies --  -80.0000  3650.0000  3653.0000
 Red. masses --     1.0750     1.0524     1.0817
 Frc consts  --    -0.0041     8.2610     8.5047
 IR Inten    --    42.0000    16.0000     0.0000
 Atom AN   X Y Z   X Y Z   X Y Z
 1 8  0.07  0.00 0.00  -0.05  0.00 0.00   0.00 -0.07 0.00
 2 1 -0.53  0.46 0.00   0.43  0.56 0.00   0.43  0.56 0.00
 3 1 -0.53 -0.46 0.00   0.43 -0.56 0.00  -0.43  0.56 0.00
 - Thermochemistry -
 Atom 1 has atomic number 8 and mass 15.99491
 Atom 2 has atomic number 1 and mass 1.00783
 Atom 3 has atomic number 1 and mass 1.00783
 Molecular mass: 18.01057 amu.
 Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
""".encode("ascii")


_EXAMPLES = {"rotated": _lesson(True), "different": _lesson(False)}


def _file(encoded):
    if type(encoded) is not str or not encoded:
        raise ValueError
    data = base64.b64decode(encoded, validate=True)
    if base64.b64encode(data).decode("ascii") != encoded:
        raise ValueError
    return data


def _payload(body, path):
    try:
        q = decode(body.decode("utf-8"))
        if type(q) is not dict or not _EXTRA[path] <= q.keys():
            raise ValueError
        keys = q.keys() - _EXTRA[path]
        if keys == {"example"} and path != PREPARE:
            return q, g09_optimization._EXAMPLES["converged"], _EXAMPLES[q["example"]]
        if keys == {"opt_base64"} and path != DOWNLOAD:
            return q, _file(q.pop("opt_base64")), None
        if keys == {"opt_base64", "freq_base64"} and path != PREPARE:
            return q, _file(q.pop("opt_base64")), _file(q.pop("freq_base64"))
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        pass
    raise ValueError(INVALID)


def _handle(previews, body, path):
    q, opt, freq = _payload(body, path)
    if len(opt) > MAX_FILE or (freq and len(freq) > MAX_FILE):
        return JSONResponse({"error": INVALID}, status_code=413)
    proof = {"opt_sha256": sha256(opt).hexdigest(), "example": q.get("example")}
    if freq is not None:
        proof["freq_sha256"] = sha256(freq).hexdigest()
    if path != VIEW:
        key = q["preview_id"]
        if (
            type(key) is not str
            or not re.fullmatch("[A-Za-z0-9_-]{32}", key)
            or any(q.get(k) != v for k, v in proof.items())
        ):
            raise Conflict(STALE)
        if q["confirm_coordinates"] is not True:
            raise ValueError("请先核对来源并明确确认本次下载包含的结构坐标。")
        previews.verify(KIND, _STANDALONE, proof, key)
    view = pair.inspect(opt, freq)
    view.update(version=__version__, example=q.get("example"))
    if path == VIEW:
        key = previews.issue(KIND, _STANDALONE, proof, scope=(KIND,))["preview_id"]
        return dict(view, preview_id=key, expires_in=previews.TTL)
    if path == PREPARE:
        if not view["can_prepare"]:
            raise ValueError(view["prepare_reason"])
        response = Response(
            pair.gjf(view),
            media_type="application/octet-stream",
            headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-frequency.gjf"'},
        )
    else:
        if not view["can_download"]:
            raise ValueError("两份输出没有通过联合核对。请先解决不符项。")
        response = download(view)
    previews.verify(KIND, _STANDALONE, proof, key)
    return response


def register(app, previews):
    slot = threading.BoundedSemaphore(1)

    async def respond(req: Request):
        if not slot.acquire(blocking=False):
            raise Conflict("本机正在核对优化与频率，请稍后重试。")
        try:
            if req.url.path == VIEW:
                previews.discard_scope((KIND,))
            body = bytearray()
            async for chunk in req.stream():
                if len(body) + len(chunk) > MAX_BYTES:
                    return JSONResponse({"error": INVALID}, status_code=413)
                body.extend(chunk)
            if len(body) != int(req.headers["content-length"]):
                raise ValueError(INVALID)
            return await run_in_threadpool(_handle, previews, body, req.url.path)
        finally:
            slot.release()

    for path in ACTIONS:
        app.post(path)(respond)
