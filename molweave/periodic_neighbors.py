"""Read-only, structure-bound previews for a three-dimensional input cell."""

from __future__ import annotations

import csv
import io
import re
from hashlib import sha256
from typing import Annotated

from fastapi import Request, Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import periodic_export, periodic_images
from .assistant._protocol import decode
from .models import Payload
from .storage import Conflict, Missing, encode
from .visual import formats

ACTIONS = ("/periodic-neighbors/preview", "/periodic-neighbors/download")
MAX_BYTES = 4096
INVALID = "请选择已保存的三维周期体系、中心和元素，并提供 1–3 个严格递增的正半径（≤ 50 Å）。"
_SOURCE = "输入结构、原始晶胞或文件无法核对。请重新打开项目并检查原件。"
_STALE = "项目、测量条件或原始结构已改变，或预览已过期。请重新核对周期近邻。"
_SCOPE = "periodic-neighbors"
_READERS = {"xyz": formats.read_xyz, "poscar": formats.read_poscar, "cif": formats.read_cif}
_BAD = (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, OSError, Missing)


class Query(Payload):
    system_id: str = Field(pattern="^s[1-8]$")
    plan_id: str | None = Field(min_length=1, max_length=128)
    updated_at: str = Field(min_length=1, max_length=64)
    center: int = Field(ge=1, le=periodic_images.MAX_ATOMS)
    element: str | None = Field(pattern="^[A-Z][a-z]?$")
    cutoffs: list[Annotated[float, Field(gt=0, le=periodic_images.MAX_RADIUS, allow_inf_nan=False)]] = (
        Field(min_length=1, max_length=3)
    )


class Download(Query):
    preview_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$")


def _require(ok):
    if not ok:
        raise Conflict(_SOURCE)


def _verify_files(store, project, st, original, xyz):
    """No archive, attachment or file name is supplied by the caller."""
    sid = st["id"]
    base = f"structures/{sid}/{sid}"
    table = io.StringIO(newline="")
    writer = csv.writer(table)
    writer.writerow(["index", "element", "x_A", "y_A", "z_A", "pdb_serial"])
    for i, atom in enumerate(st["atoms"], 1):
        writer.writerow([i, atom["element"], atom["x"], atom["y"], atom["z"], ""])
    files = []
    for suffix, expected in (
        ("-original." + st["format"], original),
        (".xyz", xyz),
        ("-atoms.csv", table.getvalue().encode()),
    ):
        (f,) = (entry for entry in project["files"] if entry["path"] == base + suffix)
        _require(
            f["scope"] == "structure"
            and f["system_id"] == sid
            and f["kind"] == suffix.rsplit(".", 1)[1]
            and re.fullmatch("[0-9a-f]{32}", f["id"])
            and f.get("run_id") is None
            and f["size"] == len(expected)
            and f["sha256"] == sha256(expected).hexdigest()
        )
        # Store.file checks regular files, containment, byte count and SHA-256.
        store.file(project, f)
        files.append((f["bundle"], f["id"], f["sha256"]))
    _require(len({row[0] for row in files}) == 1 and len({row[1] for row in files}) == len(files))
    return files


def _inspect(store, project, q):
    sid = q.system_id
    if (q.updated_at, q.plan_id) != (project["updated_at"], project["selected_plan_id"]):
        raise Conflict(_STALE)
    _require(
        project["schema_version"] == 1
        and re.fullmatch(r"0\.[0-9]{1,3}\.[0-9]{1,3}", project["version"])
    )
    (system,) = (s for s in project["systems"] if s["id"] == sid)
    fmt = system["format"]
    if fmt not in _READERS:
        raise periodic_images.Unsupported("请选择带完整三维晶胞的 POSCAR、已展开的 P1 CIF 或扩展 XYZ。")
    (st,) = (s for s in project["structures"] if s["id"] == sid)
    _require(st["format"] == st["source"] == fmt and st["role"] == system["role"])
    if (
        st["periodic"] is not True
        or st.get("asymmetric_unit")
        or st["role"] == "macromolecule"
        or st["pbc"] != [True, True, True]
    ):
        raise periodic_images.Unsupported(
            "仅支持完整三维周期 POSCAR、已展开的 P1 CIF 或全周期扩展 XYZ。部分周期和普通分子不适用。"
        )
    if len(st["atoms"]) > periodic_images.MAX_ATOMS:
        raise periodic_images.Unsupported("周期近邻每次最多核对 2000 个输入原子。")
    original = system["text"]
    _require(0 < len(original) <= 4_000_000 and st["original"] == original)
    parsed = _READERS[fmt](original.strip("\r\n"))
    # Compare both representations and the full precision atom table. Do not
    # substitute a CP2K deck, rendered cell, wrapped points or result geometry.
    xyz = formats.xyz_text(st)
    _require(
        all(parsed.pbc)
        and parsed.cell == st["cell"]
        and parsed.atoms == st["atoms"]
        and st["xyz"] == xyz
        and all(flag is True for flag in st["pbc"])
    )
    files = _verify_files(store, project, st, original.encode(), xyz.encode("ascii"))
    source = {
        "system_id": sid,
        "format": fmt,
        "atom_count": len(st["atoms"]),
        "source_sha256": files[0][2],
        "structure_sha256": files[1][2],
    }
    data = periodic_images.enumerate_images(
        st["cell"],
        [(a["x"], a["y"], a["z"]) for a in st["atoms"]],
        [a["element"] for a in st["atoms"]],
        q.center,
        q.element,
        q.cutoffs,
    )
    if fmt == "cif":
        data["warnings"].append("P1 CIF 采用所给晶胞与分数坐标中心值，未传播标准不确定度。")
    data["source"] = source
    binding = sha256(encode([files, project["version"], st["role"], data])).hexdigest()
    return data, binding, st


def register(app, route, store, jobs, previews):
    def respond(pid, q):
        try:
            with jobs.writing(pid) as project:
                data, binding, st = _inspect(store, project, q)
                receipt = {"binding": binding}
                if not isinstance(q, Download):
                    key = previews.issue(_SCOPE, project, receipt)["preview_id"]
                    return dict(data, preview_id=key, expires_in=previews.TTL)
                try:
                    previews.verify(_SCOPE, project, receipt, q.preview_id)
                except Conflict:
                    raise Conflict(_STALE) from None
                raw = periodic_export.archive(data, st, project["version"])
                return Response(
                    raw,
                    media_type="application/zip",
                    headers={
                        "Content-Disposition": 'attachment; filename="MolWeave-periodic-neighbors.zip"'
                    },
                )
        except periodic_images.Unsupported:
            raise
        except _BAD:
            raise Conflict(_SOURCE) from None

    async def read(pid, req, model):
        try:
            raw = await req.body()
            if len(raw) > MAX_BYTES:
                raise ValueError
            q = model.model_validate(decode(raw.decode("utf-8")))
        except (ValueError, TypeError, RecursionError, OverflowError):
            raise ValueError(INVALID) from None
        return await run_in_threadpool(respond, pid, q)

    @app.post(route + ACTIONS[0])
    async def preview(pid: str, request: Request):
        return await read(pid, request, Query)

    @app.post(route + ACTIONS[1])
    async def download(pid: str, request: Request):
        return await read(pid, request, Download)
