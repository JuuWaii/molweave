"""Transient G09 geometry review. Only return sanitized data to the local editor."""

import re
from hashlib import sha256

from fastapi.responses import JSONResponse, Response

from . import __version__, g09_review
from .compute import _g09_input as parser
from .review_archive import build_commit, review_zip
from .storage import Conflict, encode

KIND = "gaussian09-input"
ACTIONS = tuple("/api/gaussian/input/" + op for op in ("view", "select", "download"))
VIEW, SELECT, DOWNLOAD = ACTIONS
MAX_BYTES = 354_000
INVALID = "请选择一份完整的 Gaussian 输入文本（.gjf 或 .com，≤ 256 KiB）或虚构示例。"
STALE = "原始输入、坐标或预览已变化。请重新选择原文件并核对结构与电子态。"
_STANDALONE = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_PROOF = {"preview_id", "source_sha256", "xyz_sha256"}
_EXAMPLES = {
    "water": b"""%mem=512MB
#P HF/STO-3G SP
   Units=Angstrom

MOLWEAVE SYNTHETIC EXAMPLE water

0 1
O 0 0 0
H 0.76 0 0.59
H -0.76 0 0.59

""",
    "checkpoint": b"""%chk=example.chk
#P HF/STO-3G Freq Geom=AllCheck Guess=Read

""",
}


def _download(view):
    decimal = parser.decimal_xyz(view)
    decimal_digest = sha256(decimal).hexdigest()
    receipt = {k: v for k, v in view.items() if k != "xyz"}
    notes = f"""机理谱 {__version__} · Gaussian 输入结构摘录
{"虚构教学示例" if view["synthetic"] else "用户选择的本机文本"}。没有执行 Gaussian。请保留有权使用的原输入，备查原行。
原件 SHA-256  {view["source_sha256"]}
structure.xyz SHA-256  {view["xyz_sha256"]}
decimal.xyz SHA-256    {decimal_digest}
第 {view["charge_line"]} 行给出总电荷 {view["charge"]}，自旋多重度 {view["multiplicity"]}。
第 {view["first_atom_line"]}–{view["last_atom_line"]} 行共 {view["atom_count"]} 个原子，{view["formula"]}。
坐标单位 Å（{"路由显式指定" if view["units_explicit"] else "Gaussian 缺省"}）。行号、原子编号从 1 开始。

structure.xyz 保留单帧原顺序和坐标数字，统一元素符号，D/d 指数写成 E，换行统一 LF。
decimal.xyz 是同一帧，供 RDKit 等不接受科学计数法的读取器使用。只需任选一份 XYZ。
非零科学计数法用原十进制数字精确展开，不经过浮点数舍入。带指数的零统一写 0 或 -0，不展开指数。
展开后极小数可能超过部分软件的字段宽度。机理谱回读请用 structure.xyz，原数字的精度以回执为准。
source.json 供逐行核对。源摘要覆盖原件全部字节，含可能的 BOM 和原换行。重新编辑后请另作记录。
XYZ 的第二行是来源标记，不会设置电子态。用其他程序打开时请另设并核对电荷与多重度。
{"".join(view["warnings"])}
本包包含坐标、电子态及摘要，请确认有权分享。核对文件可用 SHA256SUMS，软件引用见 software/。
"""
    content = review_zip(
        {
            "structure.xyz": view["xyz"].encode("ascii"),
            "decimal.xyz": decimal,
            "source.json": encode(receipt),
            "README.txt": notes.encode(),
        },
        KIND,
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        xyz_sha256=view["xyz_sha256"],
        decimal_xyz_sha256=decimal_digest,
        example=view["example"],
        synthetic=view["synthetic"],
    )
    return Response(
        content,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-input.zip"'},
    )


def _handle(previews, body, path):
    confirm = {SELECT: "confirm_state", DOWNLOAD: "confirm_coordinates"}.get(path)
    q, data = g09_review.payload(body, _PROOF | {confirm} if confirm else set(), _EXAMPLES, INVALID)
    if len(data) > parser.MAX_FILE:
        return JSONResponse({"error": INVALID}, status_code=413)
    key = q.get("preview_id")
    if confirm:
        if (
            type(key) is not str
            or not re.fullmatch("[A-Za-z0-9_-]{32}", key)
            or q["source_sha256"] != sha256(data).hexdigest()
        ):
            raise Conflict(STALE)
        if q[confirm] is not True:
            raise ValueError(
                "请确认已核对电荷与多重度。" if path == SELECT else "请确认导出坐标、电子态与来源摘要。"
            )
    v = parser.parse(data)
    v.update(example="example" in q, version=__version__)
    proof = {"report": sha256(encode(v)).hexdigest()}
    if not confirm:
        key = previews.issue(KIND, _STANDALONE, proof, scope=(KIND,))["preview_id"]
        return {**v, "preview_id": key, "expires_in": previews.TTL}
    if q["source_sha256"] != v["source_sha256"] or q["xyz_sha256"] != v["xyz_sha256"]:
        raise Conflict(STALE)
    previews.verify(KIND, _STANDALONE, proof, key)
    if path == SELECT:
        return {k: v[k] for k in ("xyz", "xyz_sha256", "source_sha256", "charge", "multiplicity")}
    response = _download(v)
    previews.verify(KIND, _STANDALONE, proof, key)
    return response


def register(app, previews):
    g09_review.register(
        app,
        previews,
        kind=KIND,
        actions=ACTIONS,
        invalid=INVALID,
        max_bytes=MAX_BYTES,
        busy="本机正在核对 Gaussian 输入，请稍后重试。",
        handle=_handle,
    )
