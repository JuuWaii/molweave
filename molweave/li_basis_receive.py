"""Recheck an independent two-basis Li⁺ result entirely in memory. Never run its contents."""

import io
import math
import re

from fastapi import Request

from . import (
    __version__,
    attribution,
    frontier_records,
    li_basis_export,
    li_basis_pair,
    li_basis_review,
    li_pair_review,
    report_check,
    storage,
)
from ._report_zip import MIB, Archive, Invalid, Limit, digest, require
from .assistant._protocol import decode
from .consent import Previews

CHECK = "/api/li-basis/check"
DOWNLOAD = "/api/li-basis/download"
DISCARD = "/api/li-basis/discard"
PAIR = "/api/li-basis/pair"
PAIR_DOWNLOAD = "/api/li-basis/pair-download"
EXPORTS = (DOWNLOAD, PAIR_DOWNLOAD)
ROUTES = (CHECK, DOWNLOAD, DISCARD, PAIR, PAIR_DOWNLOAD)
MAX_UPLOAD = 2 * MIB
_VERSIONS = (
    "0.84.0",
    "0.85.0",
    "0.86.0",
    "0.87.0",
    "0.88.0",
    "0.89.0",
    "0.90.0",
    "0.91.0",
    "0.92.0",
    "0.93.0",
    "0.94.0",
    "0.95.0",
    "0.96.0",
    "0.97.0",
    "0.98.0",
    "0.99.0",
    "0.100.0",
    "0.101.0",
    "0.102.0",
    "0.103.0",
    "0.104.0",
    "0.105.0",
    "0.106.0",
    "0.107.0",
    "0.108.0",
    "0.109.0",
    "0.110.0",
    "0.111.0",
    "0.112.0",
    "0.113.0",
    "0.114.0",
    "0.115.0",
    "0.116.0",
    "0.117.0",
    "0.118.0",
    "0.119.0",
    "0.120.0",
    "0.121.0",
    "0.122.0",
    "0.123.0",
    "0.124.0",
    "0.125.0",
    "0.126.0",
    "0.127.0",
    "0.128.0",
    "0.129.0",
    "0.130.0",
)
_FIELD = frontier_records.LI_BASIS
_ORIGINALS = _FIELD.calc.limits(None)
_LIMITS = {
    **_ORIGINALS,
    "receipt.json": 16384,
    "summary.json": 65536,
    "points.csv": 8192,
    "comparison.csv": 4096,
    "manifest.json": 4096,
    "SHA256SUMS": 4096,
    "README.txt": 16384,
    "LICENSE": 65536,
    "NOTICE": 65536,
    "software/ATTRIBUTION.txt": 65536,
    "software/CITATION.cff": 65536,
    "software/MolWeave.bib": 65536,
    "software/MolWeave.enw": 65536,
    "software/MolWeave.ris": 65536,
}
_KIND = "li-basis-review"
_LOCAL = {"id": _KIND, "selected_plan_id": None, "updated_at": __version__}
_KEY = re.compile(r"[A-Za-z0-9_-]{32}")
_BAD = "无法复核这份单锂换基组结果。请重新取得工作台导出的独立结果 ZIP。"
_LAYOUT = "只接受原始 MolWeave-li_basis.zip。请在换基组复算的成功记录中下载两档结果。"
_VERSION = "仅支持 0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0 的换基组结果，计算版本不能晚于打包版本。"
_FAILED = "输入、固定几何、分片、十个 SCF 的设置、能量、收敛记录或原始回执不一致。请核对原包。"
_STALE = "原包、独立摘要或预览已变化或失效。请重新选择并核对。"
_WARNINGS = [
    "核对包内一致性，未重新运行 PySCF。不能据此证明作者、实际执行或科学正确性。请另行向可信来源核对整包摘要。",
    "按计算时的 XYZ 原序测量三维直线距离。投影可重叠，距离不能判定成键、配位数或最稳定构型。",
    "距离按原值排序，列表中相同的显示值可能来自不同原值。请核对两点坐标或距离表，勿按末位差判定配位强弱。",
    "相互作用能对应 Li⁺ 与整个冻结配体，不能分摊给选中的氧。两档差值也不能证明基组已收敛。",
]


class _Packet(Archive):
    def check_layout(self):
        # Invoked before the first DEFLATE stream is opened.
        names = self.entries.keys()
        require(
            "metadata/project.json" not in names and "report.html" not in names,
            "完整报告请到「核对报告 ZIP」。只复核两档数值请另取独立结果 ZIP。",
        )
        require(
            names
            != _LIMITS.keys()
            - {
                "receipt.json",
                "output.log",
                "run.txt",
                "done.json",
                "summary.json",
                "points.csv",
                "comparison.csv",
            },
            "这是换基组输入包，没有十个单点的结果。请从换基组复算的成功记录下载两档结果。",
        )
        require(names == _LIMITS.keys(), _LAYOUT)
        if self.total > MIB or any(self.size(k) > n for k, n in _LIMITS.items()):
            raise Limit("结果成员超出原格式限制或展开超过 1 MiB，请使用未经编辑的原包。")
        require(all(self.size(k) for k in names), _LAYOUT)


def geometry(atoms):
    """Input order, 1-based identifiers, no bond inference and no display rounding."""
    sites = [
        {"index": i, "element": e, "x": x, "y": y, "z": z} for i, (e, (x, y, z)) in enumerate(atoms, 1)
    ]
    (li,) = (a["index"] for a in sites if a["element"] == "Li")
    distances = [
        {"oxygen": i, "distance_angstrom": math.dist(atoms[li - 1][1], xyz)}
        for i, (e, xyz) in enumerate(atoms, 1)
        if e == "O"
    ]
    distances.sort(key=lambda pair: (pair["distance_angstrom"], pair["oxygen"]))
    return {"atoms": sites, "lithium": li, "distances": distances}


def _inspect(z):
    m = z.json("manifest.json")
    version, commit = m["version"], m["commit"]
    require(version in _VERSIONS, _VERSION)
    require(commit is None or re.fullmatch("[0-9a-f]{40}", commit), _BAD)
    report_check.check_software(z, version)
    job = z.json("job.json")
    receipt = z.json("receipt.json")
    z.json("done.json")  # also enforce depth, finite numbers and unique keys before replay
    header = receipt["header"]
    require(receipt["version"] in _VERSIONS[: _VERSIONS.index(version) + 1], _VERSION)
    require(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}\+00:00",
            header["created_at"],
        ),
        _FAILED,
    )
    raw = {k: z.read(k, n) for k, n in _ORIGINALS.items()}
    require(all(len(line) <= 2048 for line in raw["output.log"].splitlines()), _FAILED)
    try:
        result, originals = frontier_records.replay_record(
            job, header, raw, z.read("receipt.json"), _FIELD
        )
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError) as exc:
        raise Invalid(_FAILED) from exc
    require(all(s.isascii() for s in result["versions"].values()), _FAILED)
    # The pinned 2.15.0 worker prints each final SCF energy at 15 significant digits.
    # Compare at that exact precision in addition to the shared trajectory checks.
    printed = re.findall(rb"^converged SCF energy = (\S+)$", raw["output.log"], re.MULTILINE)
    require(
        printed
        == [
            format(p["energy_eh"], ".15g").encode("ascii")
            for level in result["levels"]
            for p in level["points"]
        ],
        _FAILED,
    )
    manifest = {
        "kind": "li_basis",
        "version": version,
        "software": attribution.ATTRIBUTION,
        "commit": commit,
        "plan_id": result["plan_id"],
        "run_id": result["run_id"],
        "geometry_sha256": result["geometry_sha256"],
        "input_sha256": result["input_sha256"],
        "files": sorted(_LIMITS),
    }
    require(
        z.hashes["manifest.json"] == digest(storage.encode(manifest)),
        "清单与原始记录、软件、几何或作业摘要不符。",
    )
    # Treat the sender's summaries as evidence to check, never as numerical input.
    regenerated = li_basis_export.files(result, originals)
    for name, content in regenerated.items():
        require(
            z.hashes[name] == digest(content),
            f"{name} 与十个单点的重算结果或原格式不一致，请核对原包。",
        )
    hashes = {k: v for k, v in z.hashes.items() if k != "SHA256SUMS"}
    value = dict(
        version=__version__,
        package_version=version,
        kind="li_basis",
        commit=commit,
        file_count=len(z.entries),
        checked_count=len(hashes),
        hashes=hashes,
        result=result,
        warnings=_WARNINGS,
        **geometry(job["atoms"]),
    )
    return value, regenerated


def _proof(raw, expected):
    if len(raw) > MAX_UPLOAD:
        raise Limit(_SIZE)
    sha = digest(raw)
    if expected is not None and sha != expected.lower():
        raise report_check.Mismatch("整包 SHA-256 与另行提供的值不符。请重新核对原件和摘要来源。")
    return {"sha256": sha, "compared": expected is not None, "bytes": len(raw)}


_SIZE = "单锂独立结果 ZIP 限 2 MiB。完整报告请用「核对报告 ZIP」。"
_CONFIRM = "请在本机单独确认复核原包。导出须再次确认包含坐标、所选氧和视角。"
_PAIR_KIND = "li-basis-pair"
_PAIR_SIZE = "A、B 须分别提供原始结果 ZIP，每份不超过 2 MiB。"
_PAIR_CONFIRM = "请分别核对 A、B，再确认配体相同、原编号逐一对应。"
_PAIR_STALE = "A、B 原包、顺序、摘要或核对已变化或过期。请重新核对再对照。"
_PAIR_HEADERS = {
    "x-molweave-token",
    "x-molweave-check",
    "x-molweave-mapping",
    "x-molweave-a-bytes",
    "x-molweave-a-preview",
    "x-molweave-b-preview",
    "x-molweave-a-sha256",
    "x-molweave-b-sha256",
}
_BASE = {"x-molweave-token", "x-molweave-check", "x-molweave-sha256"}
_EXPORT = {"x-molweave-preview", "x-molweave-view", "x-molweave-oxygen", "x-molweave-export"}


def headers(req, error):
    h = req.headers
    discard = req.url.path == DISCARD
    pair = req.url.path in (PAIR, PAIR_DOWNLOAD)
    export = req.url.path in EXPORTS
    allowed = _PAIR_HEADERS if pair else _BASE
    if discard:
        allowed = {"x-molweave-token"}
    elif export:
        allowed = allowed | _EXPORT
    if (
        req.scope["query_string"]
        or any(k in h for k in ("authorization", "x-api-key", "content-disposition"))
        or any(k.startswith("x-molweave-") and k not in allowed for k in h)
        or any(len(h.getlist(k)) > 1 for k in allowed)
    ):
        return error(422, _CONFIRM)
    if discard:
        if (
            len(h.getlist("content-type")) != 1
            or h.get("content-type", "").split(";")[0].strip().lower() != "application/json"
        ):
            return error(415, "清除预览只接受 JSON。")
        return None
    if pair:
        if h.getlist("content-type") != ["application/octet-stream"]:
            return error(415, _PAIR_SIZE)
        if (
            h.get("x-molweave-mapping") != "confirm"
            or not _KEY.fullmatch(h.get("x-molweave-a-preview", ""))
            or not _KEY.fullmatch(h.get("x-molweave-b-preview", ""))
            or h["x-molweave-a-preview"] == h["x-molweave-b-preview"]
        ):
            return error(422, _PAIR_CONFIRM)
        if not re.fullmatch("[1-9][0-9]{0,6}", h.get("x-molweave-a-bytes", "")):
            return error(422, _PAIR_SIZE)
    elif h.getlist("content-type") != ["application/zip"]:
        return error(415, _LAYOUT)
    if h.get("x-molweave-check") != "confirm":
        return error(422, _CONFIRM)
    for name in allowed:
        if name.endswith("-sha256") and name in h and not re.fullmatch("[0-9a-fA-F]{64}", h[name]):
            return error(422, "独立 SHA-256 应为 64 位十六进制。")
    if export and (
        h.get("x-molweave-export") != "confirm"
        or not _KEY.fullmatch(h.get("x-molweave-preview", ""))
        or h.get("x-molweave-view") not in li_basis_review.PLANES
        or not re.fullmatch(r"[1-9]|1[0-9]|2[0-4]", h.get("x-molweave-oxygen", ""))
    ):
        return error(422, _CONFIRM)
    return None


def check_size(path, length, error, headers):
    if path in (PAIR, PAIR_DOWNLOAD):
        n = int(headers["x-molweave-a-bytes"])
        if n > MAX_UPLOAD or length - n > MAX_UPLOAD:
            return error(413, _PAIR_SIZE)
        return error(422, _PAIR_SIZE) if length <= n else None
    if path == DISCARD:
        return error(413, "清除请求过长。") if length > 128 else None
    return error(413, _SIZE) if length > MAX_UPLOAD else None


def _paired(previews, source, headers, export):
    """Parse the exact two ZIP streams again. Bind even two identical copies by slot."""
    n = int(headers["x-molweave-a-bytes"])
    key = headers.get("x-molweave-preview")
    checks = []
    with source.getbuffer() as body, body[:n] as left, body[n:] as right:
        parts = (left, right)
        for label, part in zip(("a", "b"), parts, strict=True):
            proof = _proof(part, headers.get(f"x-molweave-{label}-sha256"))
            checks.append((_KIND, _LOCAL, proof, headers[f"x-molweave-{label}-preview"]))
        binding = {"sources": [(p, ticket) for _, _, p, ticket in checks], "mapping_confirmed": True}
        if export:
            checks.append((_PAIR_KIND, _LOCAL, binding, key))
        previews.verify_all(checks)
        verified = []
        for part, (_, _, proof, _) in zip(parts, checks[:2], strict=True):
            with io.BytesIO(part) as original:
                value, files = _inspect(_Packet(original, part))
            verified.append((dict(value, **proof), files))
    (a, fa), (b, fb) = verified
    pair = li_basis_pair.compare(a, b)
    if export:
        response = li_pair_review.archive(
            pair, a, b, fa, fb, int(headers["x-molweave-oxygen"]), headers["x-molweave-view"]
        )
    else:
        key = previews.issue(_PAIR_KIND, _LOCAL, binding, scope=_PAIR_KIND)["preview_id"]
        checks.append((_PAIR_KIND, _LOCAL, binding, key))
        response = dict(pair, preview_id=key, expires_in=previews.TTL)
    try:
        previews.verify_all(checks)
    except storage.Conflict:
        previews.discard(key, scope=_PAIR_KIND)
        raise
    return response


def register(app, error):
    # Independent of project previews. Only a digest and deadline survive the reply.
    previews = Previews()

    def inspect(source, h):
        with source.getbuffer() as raw:
            proof = _proof(raw, h.get("x-molweave-sha256"))
            value, _ = _inspect(_Packet(source, raw))
        ticket = previews.issue(_KIND, _LOCAL, proof, scope=_KIND)
        return dict(value, **ticket, expires_in=previews.TTL)

    def download(source, h):
        key = h["x-molweave-preview"]
        try:
            with source.getbuffer() as raw:
                proof = _proof(raw, h.get("x-molweave-sha256"))
                previews.verify(_KIND, _LOCAL, proof, key)
                value, files = _inspect(_Packet(source, raw))
            response = li_basis_review.archive(
                dict(value, **proof), files, int(h["x-molweave-oxygen"]), h["x-molweave-view"]
            )
            previews.verify(_KIND, _LOCAL, proof, key)
            return response
        except (storage.Conflict, report_check.Mismatch) as exc:
            previews.discard(key, scope=_KIND)
            raise report_check.Mismatch(_STALE) from exc

    def pair_reader(export):
        def receive(source, h):
            try:
                return _paired(previews, source, h, export)
            except (storage.Conflict, report_check.Mismatch) as exc:
                if export:
                    previews.discard(h["x-molweave-preview"], scope=_PAIR_KIND)
                raise report_check.Mismatch(_PAIR_STALE) from exc

        return receive

    report_check.register_reader(app, error, PAIR, pair_reader(False), _BAD)
    report_check.register_reader(app, error, PAIR_DOWNLOAD, pair_reader(True), _BAD)
    report_check.register_reader(app, error, CHECK, inspect, _BAD)
    report_check.register_reader(app, error, DOWNLOAD, download, _BAD)

    @app.post(DISCARD)
    async def discard(req: Request):
        try:
            data = decode((await req.body()).decode("utf-8"))
            require(
                isinstance(data, dict)
                and data.keys() == {"preview_id"}
                and _KEY.fullmatch(data["preview_id"])
            )
        except (TypeError, ValueError, RecursionError):
            return error(422, "请提供要清除的本次预览编号。")
        previews.discard(data["preview_id"])
        return {"discarded": True}

    def failed_export(req, status):
        # Include rejections by the pre-body guard. A competing 409 from the reader
        # must not invalidate a successful request still using the same preview.
        if status in (400, 411, 413, 415, 422, 500):
            key = req.headers.get("x-molweave-preview", "")
            if _KEY.fullmatch(key):
                scope = _PAIR_KIND if req.url.path == PAIR_DOWNLOAD else _KIND
                previews.discard(key, scope=scope)

    return failed_export
