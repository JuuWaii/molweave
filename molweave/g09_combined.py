"""Transient review of a single complete Opt Freq log, separate from project records."""

import re
from hashlib import sha256

from fastapi.responses import JSONResponse

from . import __version__, g09_optimization, g09_review, g09_thermo
from .compute import _g09_combined as parser
from .compute._g09_vibrations import MAX_FILE
from .g09_combined_export import download
from .storage import Conflict, encode

KIND = "gaussian09-combined"
ACTIONS = tuple("/api/gaussian/combined/" + op for op in ("view", "download"))
VIEW, DOWNLOAD = ACTIONS
MAX_BYTES = g09_review.MAX_BYTES
INVALID = "请选择一份完整的 Gaussian 09 Opt Freq 输出（.log 或 .out，≤ 4 MiB）或虚构示例。"
STALE = "连算原件或预览已变化。请重新选取并核对完整原件。"
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_PROOF = {"preview_id", "source_sha256", "mode_index", "confirm_coordinates"}


def _exercise():
    """Reuse only our invented water-shaped tables. No vendor data, no user input."""
    first = (
        g09_optimization._EXAMPLES["converged"]
        .replace(b"Opt(MaxCycles=20)", b"Opt(MaxCycles=20) Freq=Raman")
        .replace(b"0.593000", b"0.590000")
        .replace(b"-74.921000000", b"-73.976000000")
        .replace(b"-74.959000000", b"-74.003000000")
        .replace(b"-74.959280000", b"-74.003236549")
    )
    second = b""" Link1:  Proceeding to internal job step number  2.
 ---------------------------------------------------------------
 #P Geom=AllCheck Guess=TCheck SCRF=Check GenChk RHF/STO-3G Freq=Raman
 ---------------------------------------------------------------
 Structure from the checkpoint file: teaching
 Charge = 0 Multiplicity = 1
"""
    rows = g09_thermo._LESSON.split(b" Charge = 0 Multiplicity = 1\n")[1]
    tail = b""" Step number 1 out of a maximum of 2
 Item Value Threshold Converged?
 Maximum Force         0.000075 0.000450 YES
 RMS Force             0.000043 0.000300 YES
 Maximum Displacement  0.000910 0.001800 YES
 RMS Displacement      0.000420 0.001200 YES
 Optimization completed.
 -- Stationary point found.
"""
    return first + second + rows.replace(b" Normal termination", tail + b" Normal termination")


_MATCHED = _exercise()
_EXAMPLES = {
    "matched": _MATCHED,
    "conflict": _MATCHED.replace(b"0.760000", b"0.781000", 4),
}


def _handle(previews, body, path):
    exporting = path == DOWNLOAD
    q, data = g09_review.payload(body, _PROOF if exporting else set(), _EXAMPLES, INVALID)
    if len(data) > MAX_FILE:
        return JSONResponse({"error": INVALID}, status_code=413)
    digest = sha256(data).hexdigest()
    key = q.get("preview_id")
    if exporting:
        if (
            type(key) is not str
            or not re.fullmatch("[A-Za-z0-9_-]{32}", key)
            or q["source_sha256"] != digest
        ):
            raise Conflict(STALE)
        if q["confirm_coordinates"] is not True:
            raise ValueError("请确认分享本次全部优化坐标、频率结构、位移与所选模式。")
    v = parser.parse(data)
    for obj in (v, v["opt"], v["freq"]):
        if obj["source_sha256"] != digest:
            raise Conflict(STALE)
        obj.update(example="example" in q, version=__version__)
    proof = {"source": digest, "report": sha256(encode(v)).hexdigest()}
    if exporting:
        previews.verify(KIND, _STANDALONE, proof, key)
        index = q["mode_index"]
        if type(index) is not int or not 1 <= index <= v["freq"]["mode_count"]:
            raise ValueError("请在当前连算的频率段选择有效的整数振型号。")
        response = download(v, index)
        previews.verify(KIND, _STANDALONE, proof, key)
        return response
    key = previews.issue(KIND, _STANDALONE, proof, scope=(KIND,))["preview_id"]
    for obj in (v, v["opt"], v["freq"]):
        obj.update(preview_id=key, expires_in=previews.TTL)
    return v


def register(app, previews):
    g09_review.register(
        app,
        previews,
        kind=KIND,
        actions=ACTIONS,
        invalid=INVALID,
        busy="本机正在核对连算日志，请稍后重试。",
        handle=_handle,
    )
