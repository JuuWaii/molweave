"""One explicit, read-only CUBE → PyMOL exchange. No engine or project mutation."""

from __future__ import annotations

import base64
import re
from contextlib import nullcontext
from functools import partial
from hashlib import sha256

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from . import __version__, difference, g09_review, lithium
from .assistant._protocol import decode
from .review_archive import build_commit, review_zip
from .storage import ID, Conflict, Missing, encode
from .visual import mrc
from .visual.pymol_render import _get_grid

KIND = "pymol-mrc"
PREVIEW, DOWNLOAD, VIEW, REVOKE = ACTIONS = (
    "/api/mrc/preview",
    "/api/mrc/download",
    "/api/mrc/view",
    "/api/mrc/revoke",
)
MAX_BYTES = 4 * ((mrc.MAX_FILE + 2) // 3) + 4096
INVALID = "请选择一个 CUBE 来源并确认仅在本机处理。外部文件须为 bohr 单场，明确物理量，不传路径或命令。"
STALE = "预览、文件或当前方案已变化。请重新选择来源并预览。"
DAMAGED = "无法核对项目内 CUBE、所属记录或原始文件，请重开原项目并检查计算或导入记录。"
_BUSY = "本机正在核对另一个 CUBE，请稍后重新预览。"
_LOCAL = {"id": KIND, "selected_plan_id": None, "updated_at": __version__}
_TICKET = re.compile("[A-Za-z0-9_-]{32}")
_CONSENT = {DOWNLOAD: "confirm_coordinates", VIEW: "confirm_view"}
_PROJECT = {"project_id", "plan_id", "updated_at", "file_id", "file_sha256"}
_FILES = ["field.mrc", "structure.xyz", "field.cube", "grid.json", "README.txt", "pymol.txt"]
_SHA = re.compile("[0-9a-f]{64}")


def example():
    """Signed affine teaching field. Neither atomic charges nor SCF data."""
    rows = [
        "MolWeave synthetic field for testing sampling coordinates",
        "X outer, Z inner; bohr",
        "2 -2.25 -1.5 -1.25",
        "9 0.5 0 0",
        "7 0 0.625 0",
        "5 0 0 0.75",
        "3 3.0 -1.75 0.375 0.25",
        "8 8.0 1.25 0.375 0.25",
    ]
    for i in range(9):
        for j in range(7):
            rows.append(" ".join(f"{(10 * i + 2 * j + k - 48) / 10000:.4f}" for k in range(5)))
    return ("\n".join(rows) + "\n").encode("ascii")


def _digest(blob):
    return sha256(blob).hexdigest()


def _require(condition):
    if not condition:
        raise Conflict(DAMAGED)


def _computed(store, p, f, event, path):
    rid, sid, quantity = f["run_id"], f["system_id"], f["quantity"]
    rows = [r for r in p["results"] if r["run_id"] == rid]
    (row,) = [r for r in rows if r["system_id"] == sid]
    stem = f"{sid}-pyscf"
    prefix = f"results/{rid}/output/{stem}"
    _require(
        event["action"] == row["source"] == row["engine"] == "pyscf"
        and event["statuses"] == [r["status"] for r in rows]
        and row["plan_id"] == p["selected_plan_id"]
        and row["status"] == "success"
        and not row.get("comparison")
        and row["job_label"] == stem
    )
    if p["selected_plan_id"] in lithium.PLANS:
        lithium.verify_project(store, p)
    if quantity == "difference" or "density_difference" in row or "difference_sha256" in event:
        _require("density_difference" in row and "difference_sha256" in event)
        difference.verify(store, p, run_id=rid, full=True)
    if quantity == "difference":
        _require(
            f["path"] == prefix + "-difference.cube"
            and row["density_difference"]["cube_sha256"] == f["sha256"]
        )
        return
    # Existing PySCF preview volumes: check the data, atoms and run, not just the filename.
    key = {"orbital": "homo", "density": "density"}[quantity]
    info = row["cube_fields"][key]
    _require(
        f["path"] == f"{prefix}-{key}.cube"
        and info["shape"] == [49] * 3
        and info["unit"] == ("e/bohr³" if key == "density" else "bohr^(-3/2)")
        and info.get("sha256", f["sha256"]) == f["sha256"]
    )
    (structure,) = [s for s in p["structures"] if s["id"] == sid]
    _require(_get_grid(path, quantity, structure)[3] == f["sha256"])
    record = (
        encode(
            {k: v for k, v in row.items() if k not in ("run_id", "recorded_at", "source", "plan_id")}
        )
        + b"\n"
    )
    for suffix, expected in (
        ("-job.json", row["input_sha256"]),
        (".out", row["output_sha256"]),
        ("-result.json", _digest(record)),
    ):
        (item,) = [x for x in p["files"] if x["path"] == prefix + suffix]
        _require(
            item["scope"] == "result"
            and item["run_id"] == rid
            and item["system_id"] == sid
            and item["bundle"] == f["bundle"]
            and item["sha256"] == expected
        )
        store.file(p, item)


def _stored(store, p, q):
    if p["selected_plan_id"] != q["plan_id"] or p["updated_at"] != q["updated_at"]:
        raise Conflict(STALE)
    try:
        (f,) = [f for f in p["files"] if f["id"] == q["file_id"]]
        sid, rid = f["system_id"], f["run_id"]
        _require(
            f["scope"] == "result"
            and f["kind"] == "cube"
            and f["sha256"] == q["file_sha256"]
            and type(f["size"]) is int
            and 0 < f["size"] <= mrc.MAX_FILE
            and re.fullmatch("[a-f0-9]{12}", rid)
            and re.fullmatch("s[1-8]", sid)
            and sum(s["id"] == sid for s in p["systems"]) == 1
        )
        start = max(i for i, e in enumerate(p["events"]) if e["action"] == "select")
        (event,) = [e for e in p["events"][start:] if e.get("run_id") == rid]
        _require(p["events"][start]["plan_id"] == event["plan_id"] == q["plan_id"])
        path = store.file(p, f)
        if event["action"] == "import_cube":
            source = "imported"
            quantity = event["quantity"]
            _require(
                quantity in ("density", "orbital")
                and event["system_id"] == sid
                and f["path"] == f"results/{rid}/cube/{sid}.cube"
                and f.get("quantity", quantity) == quantity
                and not any(r["run_id"] == rid for r in p["results"])
            )
        else:
            source = "pyscf"
            quantity = f["quantity"]
            _computed(store, p, f, event, path)
        with path.open("rb") as stream:
            data = stream.read(mrc.MAX_FILE + 1)
        _require(len(data) == f["size"] and _digest(data) == f["sha256"])
        return source, data, quantity
    except (
        Conflict,
        Missing,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
    ):
        raise Conflict(DAMAGED) from None


def _read_query(body):
    try:
        # Requests are flat and standard base64 cannot contain JSON delimiters.
        if body.count(b"{") != 1 or b"[" in body or body.count(b",") > 12:
            raise ValueError
        q = decode(body.decode("utf-8"))
        if type(q) is dict:
            return q
    except (ValueError, OverflowError, RecursionError):
        pass
    raise ValueError(INVALID)


def _request(q, path):
    try:
        if q.pop("confirm_local") is not True:
            raise ValueError
        proof = {}
        if path in _CONSENT:
            if q.pop(_CONSENT[path]) is not True:
                raise ValueError
            proof = {k: q.pop(k) for k in ("preview_id", "source_sha256")}
            if not _TICKET.fullmatch(proof["preview_id"]) or not _SHA.fullmatch(proof["source_sha256"]):
                raise Conflict(STALE)
        if q == {"example": "signed"}:
            return q, proof, ("example", example(), "difference")
        if q.keys() == {"content_base64", "quantity"} and q["quantity"] in (
            "density",
            "orbital",
            "difference",
        ):
            text = q.pop("content_base64")
            data = base64.b64decode(text, validate=True)
            if data and base64.b64encode(data).decode("ascii") == text:
                return q, proof, ("file", data, q["quantity"])
        if (
            q.keys() == _PROJECT
            and ID.fullmatch(q["project_id"])
            and ID.fullmatch(q["file_id"])
            and _SHA.fullmatch(q["file_sha256"])
            and re.fullmatch("[a-z0-9-]{1,80}", q["plan_id"])
            and type(q["updated_at"]) is str
            and 0 < len(q["updated_at"]) <= 64
        ):
            return q, proof, None
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        pass
    raise ValueError(INVALID)


def _origin(source, quantity, project):
    if source == "example":
        return "手工教学差分场，仅演示坐标、符号和量程，没有计算分子电子结构。"
    if source != "pyscf":
        return (
            "本机选择的外部文件" if source == "file" else "项目中由用户关联的外部 CUBE"
        ) + "。单位、轴序、场的物理量及结构来源由用户核实，不能当作项目计算证据。"
    if quantity == "difference":
        if project["selected_plan_id"] == lithium.CP:
            return "本机 PySCF 反平衡。全体系密度减 Li⁺ 与其余中性配体整体的密度，两片段均用固定构型和完整体系基组。"
        return "本机 PySCF 反平衡。固定构型，用全体系基组计算的整体密度减各片段密度之和。"
    return "本机 PySCF 的整体系" + (" HOMO 轨道振幅。" if quantity == "orbital" else "总电子密度。")


def _grid(field, view):
    """The view and ZIP use the same bytes, metadata and fixed numerical digests."""
    files = {
        "field.mrc": field.data,
        "structure.xyz": field.xyz,
        "field.cube": field.cube,
        "pymol.txt": (view["commands"] + "\n").encode("ascii"),
    }
    info = {
        **view,
        **field.geometry,
        "bohr_in_angstrom": mrc.BOHR,
        "numeric_sha256": {k: _digest(v) for k, v in files.items()},
        "mrc": {
            "format": "MRC2014",
            "version": 20141,
            "mode": 2,
            "ispg": 1,
            "mapcrs": [1, 2, 3],
            "byte_order": "little",
            "starts": [0, 0, 0],
            "fast_axis": "X",
            "sampling": view["shape"],
        },
        "cube_fast_axis": "Z",
        "index_base": 1,
        "position_limit_angstrom": mrc.POSITION_LIMIT,
        "step_fraction_limit": mrc.STEP_FRACTION,
    }
    _require(info["numeric_sha256"]["field.mrc"] == view["mrc_sha256"])
    return files, info


def _show(field, view, ticket):
    _, grid = _grid(field, view)
    return JSONResponse(
        {
            "preview_id": ticket,
            "source_sha256": view["source_sha256"],
            "grid": grid,
            "mrc_base64": base64.b64encode(field.data).decode("ascii"),
            "xyz": field.xyz.decode("ascii"),
        }
    )


def _handoff(field, view):
    files, info = _grid(field, view)
    files["grid.json"] = encode(info)
    notes = "\n".join(view["notes"])
    commands = view["commands"]
    files["README.txt"] = f"""机理谱 {__version__} · PyMOL 体数据交接
{view["label"]}（{view["unit"]}），原场样点范围 {view["minimum"]["value"]} 到 {view["maximum"]["value"]}。
{notes}

使用方法
先解压。在 PyMOL 的新空会话中把工作目录切到本目录，确认没有同名对象。
请核对后逐行输入以下固定命令（同 pymol.txt）。首行必须在加载 field.mrc 前执行。
设置影响本会话随后加载的图。若已按默认值加载过，请在新会话中按以下顺序重读。
{commands}

未启动查看器。结构仅用球表示，连接关系请另外核对。等值面阈值仅作显示，图形不作定量取样。
定量复查
structure.xyz 保留 CUBE 中的元素和顺序，原子坐标从 bohr 乘 {mrc.BOHR} 转为 Å。XYZ 不携带键、电荷或自旋。
field.cube 保留原始数值段。前两行换为固定说明，去掉 BOM，换行统一为 LF。原件摘要另列，请留存原件。
grid.json 记录 X/Y/Z 各轴首末位置、步长、原始与写入值、示意阈值和极值。极值若并列，取 CUBE 遍历中的第一项。
首点编号 (1,1,1)。第 i 个样点在 ORIGIN + (i−1) × CELLA/M。三轴正向，起始索引字段均为 0。
MRC2014 为单体小端 MODE 2，列/行/层对应 X/Y/Z，X 最快。CUBE 的 Z 最快。仅重排，不插值或归一化。
头部统计按实际 float32 样点计算。场值最大绝对舍入差 {view["max_value_error"]} {view["unit"]}。
用读回头字段重建样点的单轴最大绝对差 {view["max_position_error_angstrom"]} Å，不含原件打印误差和显示器插值。
原件 SHA-256  {view["source_sha256"]}
请用 SHA256SUMS 复查包内字节。共享前注意原子坐标和体数据仍可能识别体系。软件署名及许可见 software/、NOTICE、LICENSE。
格式说明 https://www.ccpem.ac.uk/mrc-format/mrc2014/
""".encode()
    data = review_zip(
        files,
        KIND,
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        mrc_sha256=view["mrc_sha256"],
        quantity=view["quantity"],
        source=view["source"],
    )
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-PyMOL-MRC.zip"'},
    )


def _handle(store, jobs, previews, body, path):
    query = _read_query(body)
    key = query.get("preview_id")
    ticket = key if path in _CONSENT and isinstance(key, str) and _TICKET.fullmatch(key) else None
    try:
        q, proof, local = _request(query, path)
        with nullcontext(_LOCAL) if local else jobs.writing(q["project_id"]) as p:
            source, data, quantity = local or _stored(store, p, q)
            if len(data) > mrc.MAX_FILE:
                return JSONResponse({"error": "CUBE 原件上限为 16 MiB。"}, status_code=413)
            digest = _digest(data)
            if proof and proof["source_sha256"] != digest:
                raise Conflict(STALE)
            field = mrc.convert(data, quantity)
            v = dict(
                field.view,
                source=source,
                source_sha256=digest,
                source_bytes=len(data),
                files=_FILES,
                version=__version__,
            )
            v["notes"].insert(0, _origin(source, quantity, p))
            binding = {
                "report": _digest(encode(v)),
                "file_id": q.get("file_id"),
                "xyz": _digest(field.xyz),
            }
            if not local:
                binding["snapshot"] = _digest(encode(p))
            if not proof:
                key = previews.issue(KIND, p, binding, scope=(KIND,))["preview_id"]
                return dict(v, preview_id=key, expires_in=previews.TTL, xyz_sha256=binding["xyz"])
            previews.verify(KIND, p, binding, ticket)
            if path == VIEW:
                response = _show(field, v, ticket)
                # Check again after serializing, including any concurrent cancellation.
                previews.use_view(KIND, p, binding, ticket)
                ticket = None
                return response
            response = _handoff(field, v)
            previews.consume(KIND, p, binding, ticket)
            return response
    finally:
        if ticket:
            previews.discard(ticket, scope=(KIND,))


def register(app, store, jobs, previews):
    g09_review.register(
        app,
        previews,
        kind=KIND,
        actions=(PREVIEW, DOWNLOAD, VIEW),
        invalid=INVALID,
        busy=_BUSY,
        handle=partial(_handle, store, jobs),
        max_bytes=MAX_BYTES,
    )

    # Independent of the conversion slot: a user may cancel an in-flight response.
    @app.post(REVOKE)
    async def revoke(req: Request):
        length = int(req.headers["content-length"])
        if length > 128:
            return JSONResponse({"error": INVALID}, status_code=413)
        body = bytearray()
        async for block in req.stream():
            if len(body) + len(block) > length:
                raise ValueError(INVALID)
            body.extend(block)
        try:
            q = decode(body.decode("utf-8"))
            if (
                len(body) != length
                or type(q) is not dict
                or q.keys() != {"preview_id"}
                or not _TICKET.fullmatch(q["preview_id"])
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(INVALID) from None
        previews.revoke(q["preview_id"], scope=(KIND,))
        return {"revoked": True}
