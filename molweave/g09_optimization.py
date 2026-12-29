"""Standalone, short-lived Gaussian 09 Opt review. No project or engine access."""

import base64
import hashlib
import re
import threading

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import __version__
from .assistant._protocol import decode
from .compute import _g09_optimization as parser
from .g09_opt_export import download
from .storage import Conflict

KIND = "gaussian09-optimization"
ACTIONS = tuple("/api/gaussian/optimization/" + op for op in ("view", "download"))
VIEW, DOWNLOAD = ACTIONS
MAX_BYTES = 5_600_000
INVALID = "请选择一份完整的 Gaussian 09 Opt 文本（.log 或 .out，最大 4 MiB），或使用合成示例。"
STALE = "优化日志或预览已变化。请重新选择同一份日志并确认。"
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_PROOF = {"preview_id", "source_sha256", "step_index", "confirm_coordinates"}


def _example(status):
    """Invented water-shaped data, not output from an engine."""
    done = status == "converged"
    limit = 20 if done else 3
    header = f"""Entering Gaussian System, Link 0=g09
 Gaussian 09: G09RevD.01
 ------------------------------------
 #p HF/STO-3G Opt(MaxCycles={limit})
 ------------------------------------
 MOLWEAVE SYNTHETIC EXAMPLE - invented numbers, not a calculation
 Charge = 0 Multiplicity = 1
"""
    parts = [header]
    values = [
        (0.820, 0.613, "-74.921000000", (12800, 7900, 112000, 53200)),
        (0.762, 0.595, "-74.959000000", (320, 250, 5100, 1400)),
        (0.760, 0.593, "-74.959280000", (75, 43, 910, 420))
        if done
        else (0.761, 0.594, "-74.959110000", (310, 218, 3000, 1210)),
    ]
    labels = ("Maximum Force", "RMS Force", "Maximum Displacement", "RMS Displacement")
    for n, (x, z, energy, criteria) in enumerate(values, 1):
        geometry = f""" Standard orientation:
 -----------------------------------------------------------
 Center Atomic Atomic Coordinates (Angstroms)
 Number Number Type X Y Z
 -----------------------------------------------------------
 1 8 0  0.000000 0.000000 0.000000
 2 1 0  {x:.6f} 0.000000 {z:.6f}
 3 1 0 -{x:.6f} 0.000000 {z:.6f}
 -----------------------------------------------------------
"""
        parts.extend(
            [
                geometry,
                f""" Standard basis: STO-3G (5D, 7F)
 5 alpha electrons  5 beta electrons
 SCF Done: E(RHF) = {energy} A.U. after 6 cycles
 Step number {n} out of a maximum of {limit}
 Item               Value     Threshold  Converged?
""",
            ]
        )
        for key, value, threshold in zip(labels, criteria, (450, 300, 1800, 1200), strict=True):
            flag = "YES" if value < threshold else "NO"
            parts.append(f" {key:<24} {value / 1e6:.6f}     {threshold / 1e6:.6f}     {flag}\n")
    parts.extend(
        [
            " Optimization completed.\n -- Stationary point found.\n"
            if done
            else " Optimization stopped.\n -- Number of steps exceeded,  NStep=   3\n",
            geometry,
            " Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.\n"
            if done
            else """ Error termination request processed by link 9999.
 Error termination via Lnk1e in l9999.exe at Wed Jan  1 00:00:00 2025.
 Job cpu time: 0 days 0 hours 0 minutes 0.0 seconds.
 File lengths (MBytes): RWF= 0 Int= 0 D2E= 0 Chk= 0 Scr= 0
""",
        ]
    )
    return "".join(parts).encode("ascii")


_EXAMPLES = {key: _example(key) for key in ("converged", "exhausted")}


def _payload(body, extra):
    try:
        q = decode(body.decode("utf-8"))
        if type(q) is not dict:
            raise ValueError
        if q.keys() == extra | {"example"}:
            return q, _EXAMPLES[q["example"]], True
        if q.keys() != extra | {"content_base64"} or type(q["content_base64"]) is not str:
            raise ValueError
        encoded = q.pop("content_base64")
        data = base64.b64decode(encoded, validate=True)
        if base64.b64encode(data).decode("ascii") != encoded:
            raise ValueError
        return q, data, False
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(INVALID) from None


def _handle(previews, body, path):
    exporting = path == DOWNLOAD
    q, data, example = _payload(body, _PROOF if exporting else set())
    if len(data) > parser.MAX_FILE:
        return JSONResponse({"error": INVALID}, status_code=413)
    digest = hashlib.sha256(data).hexdigest()
    proof = {"sha256": digest, "example": example}
    if exporting:
        key = q["preview_id"]
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{32}", key)
            or q["source_sha256"] != digest
        ):
            raise Conflict(STALE)
        if q["confirm_coordinates"] is not True:
            raise ValueError("请先确认交付所选步和全部优化步的坐标。")
        previews.verify(KIND, _STANDALONE, proof, key)
    view = parser.parse(data)
    # Preserve the teaching label even when the sample is re-supplied as a file.
    view.update(version=__version__, example=example)
    if view["synthetic"]:
        label = "水分子合成示例" if example else "文件标注为虚构教学示例"
        view["warnings"].insert(0, f"{label}，仅用于练习。请勿将自造数值当作真实计算结果。")
    if exporting:
        index = q["step_index"]
        if type(index) is not int or not 1 <= index <= view["step_count"]:
            raise ValueError("请选择当前日志中从 1 开始的有效整数步号。")
        response = download(view, index)
        previews.verify(KIND, _STANDALONE, proof, key)
        return response
    key = previews.issue(KIND, _STANDALONE, proof, scope=(KIND,))["preview_id"]
    return dict(view, preview_id=key, expires_in=previews.TTL)


def register(app, previews):
    # Serialize inspection and archive creation. Keep only the latest proof in
    # this standalone reader, without evicting unrelated tools or project tickets.
    slot = threading.BoundedSemaphore(1)

    async def respond(req: Request):
        if not slot.acquire(blocking=False):
            raise Conflict("已有优化日志正在核对，请稍后重试。")
        try:
            if req.url.path == VIEW:
                previews.discard_scope((KIND,))
            body = bytearray()
            async for chunk in req.stream():
                if len(body) + len(chunk) > MAX_BYTES:
                    raise ValueError(INVALID)
                body.extend(chunk)
            if len(body) != int(req.headers["content-length"]):
                raise ValueError(INVALID)
            return await run_in_threadpool(_handle, previews, body, req.url.path)
        finally:
            slot.release()

    for path in ACTIONS:
        app.post(path)(respond)
