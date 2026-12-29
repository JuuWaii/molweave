"""Standalone Gaussian 09 thermochemistry. In-memory, no path/project/engine arguments."""

import re
from hashlib import sha256

from fastapi.responses import JSONResponse

from . import __version__, g09_review, g09_vibrations
from .compute import _g09_thermo as parser
from .compute._g09_vibrations import MAX_FILE
from .g09_thermo_export import download
from .storage import Conflict, encode

KIND = "gaussian09-thermochemistry"
ACTIONS = tuple("/api/gaussian/thermo/" + op for op in ("view", "download"))
VIEW, DOWNLOAD = ACTIONS
MAX_BYTES = g09_review.MAX_BYTES
INVALID = "请选择一份原始 Gaussian 09 频率日志（≤4 MiB）或教学示例，无需文件名、路径或密钥。"
STALE = "热化学预览已失效或原件已变，请重新读取该文件并确认。"
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_PROOF = {"preview_id", "source_sha256", "confirm_export"}

# Reuse the invented three-site displacement table. A deliberately soft
# 80 cm^-1 mode makes its entropy visible. No measured or Gaussian data.
_EXERCISE = (
    g09_vibrations._EXAMPLE.partition(b" - Thermochemistry -")[0]
    .replace(b"1600.0000", b"80.0000")
    .replace(b"1.6214", b"0.0041")
    .replace(b"-74.00000 ", b"-74.003236549 ")
)
_LESSON = (
    _EXERCISE
    + b""" - Thermochemistry -
 -------------------
 Temperature   298.150 Kelvin.  Pressure  1.00000 Atm.
 Atom 1 has atomic number 8 and mass 15.99491
 Atom 2 has atomic number 1 and mass 1.00783
 Atom 3 has atomic number 1 and mass 1.00783
 Molecular mass: 18.01057 amu.
 Rotational symmetry number   2.
 Rotational temperatures (Kelvin)  38.92372   20.83270   13.56986
 Zero-point vibrational energy 44160.1 (Joules/Mol)
   10.55453 (Kcal/Mol)
 Vibrational temperatures:  115.10  5251.54  5255.85
 (Kelvin)

 Zero-point correction=                             0.016820 (Hartree/Particle)
 Thermal correction to Energy=                      0.020426
 Thermal correction to Enthalpy=                    0.021370
 Thermal correction to Gibbs Free Energy=          -0.001900
 Sum of electronic and zero-point Energies=       -73.986417
 Sum of electronic and thermal Energies=          -73.982811
 Sum of electronic and thermal Enthalpies=        -73.981866
 Sum of electronic and thermal Free Energies=     -74.005137

                      E (Thermal)        CV            S
                        KCal/Mol    Cal/Mol-Kelvin Cal/Mol-Kelvin
 Total                      12.817       7.924      48.977
 Electronic                  0.000       0.000       0.000
 Translational               0.889       2.981      34.608
 Rotational                  0.889       2.981      10.478
 Vibrational                11.040       1.963       3.891
 Normal termination of Gaussian 09 at Wed Jan  1 00:00:00 2025.
"""
)
_EXAMPLES = {
    "lesson": _LESSON,
    "conflict": _LESSON.replace(b"-73.982811", b"-73.965991"),
}


def _handle(previews, body, path):
    q, data = g09_review.payload(body, _PROOF if path == DOWNLOAD else set(), _EXAMPLES, INVALID)
    if len(data) > MAX_FILE:
        return JSONResponse({"error": INVALID}, status_code=413)
    digest = sha256(data).hexdigest()
    key = q.get("preview_id")
    if path == DOWNLOAD:
        if (
            type(key) is not str
            or not re.fullmatch("[A-Za-z0-9_-]{32}", key)
            or q["source_sha256"] != digest
        ):
            raise Conflict(STALE)
        if q["confirm_export"] is not True:
            raise ValueError("请明确确认分享本次热化学数值、方法、行号和来源摘要。")
    v = parser.parse(data)
    v.update(example=q.get("example"), version=__version__)
    if v["source_sha256"] != digest:
        raise Conflict(STALE)
    # Bind both the exact input and the complete, freshly recomputed report.
    # Only a digest is retained; no log, thermal fields or source metadata.
    proof = {"source": digest, "report": sha256(encode(v)).hexdigest()}
    if path == VIEW:
        key = previews.issue(KIND, _STANDALONE, proof, scope=(KIND,))["preview_id"]
        return dict(v, preview_id=key, expires_in=previews.TTL)
    previews.verify(KIND, _STANDALONE, proof, key)
    response = download(v)
    previews.verify(KIND, _STANDALONE, proof, key)
    return response


def register(app, previews):
    g09_review.register(
        app,
        previews,
        kind=KIND,
        actions=ACTIONS,
        invalid=INVALID,
        busy="本机正在读取热化学结果，请稍后再试。",
        handle=_handle,
    )
