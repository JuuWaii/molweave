"""Project-free, in-memory receipt of a native pair of saddle releases."""

import re

from starlette.responses import JSONResponse

from . import (
    __version__,
    attribution,
    path_descent_report,
    path_replay_audit,
    path_replay_figure,
    path_report,
    report_check,
)
from ._report_zip import MIB, Archive, Limit, digest, require
from .storage import encode

ROUTE = "/api/path-replay/check"
VERSIONS = (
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
MAX_UPLOAD = 32 * MIB
MAX_TOTAL = 64 * MIB
_LIMIT = "两侧松弛原包限 32 MiB，展开合计限 64 MiB，单项须符合路径预算。"
_INVALID = "无法重放这份两侧松弛 ZIP，请确认包内原件完整且未改动。"
_LAYOUT = "请选「核对两侧落点」下载的原始两侧松弛 ZIP。单独的 NEB、峰顶或项目报告不能在这里打开。"
_VERSION = "仅支持机理谱 0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0 的原始两侧松弛 ZIP。"
_METADATA = "报告版本、清单、署名或原件摘要不一致。请索取未修改的原包。"
_FILES = {
    **dict.fromkeys(
        (
            "manifest.json",
            "SHA256SUMS",
            "NOTICE",
            "LICENSE",
            "software/ATTRIBUTION.txt",
            "software/CITATION.cff",
            "software/MolWeave.ris",
            "software/MolWeave.enw",
            "software/MolWeave.bib",
            "comparisons.csv",
            "report.html",
            "curvature/probes.jsonl",
        ),
        65536,
    ),
    **{f"{folder}/job.json": 256 * 1024 for folder in ("neb", "curvature", "negative", "positive")},
    **{f"{side}/trajectory.xyz": 2 * MIB for side in ("negative", "positive")},
    **{f"{folder}/events.jsonl": 16 * MIB for folder in ("neb", "negative", "positive")},
    "curvature/probes.json": 256 * 1024,
    "curvature/events.jsonl": 8 * MIB,
    "energies.csv": 256 * 1024,
    "review.json": 8 * MIB,
}
_LIMITS = [
    "仅检查包内一致性并用记录的梯度重放数学步骤。未重算电子结构，不认证来源、实际运行或软件环境。",
    "原始文件名、XYZ 注释和用户授权不在包内。提交号、引擎版本及来源类型为发送端声明。",
    "路径图像与松弛接受步都不表示时间。两个落点的相似性检查不能代替 IRC 或末态频率，不能证明机理或自由能。",
]


class _Package(Archive):
    def check_layout(self):
        require(
            "source/path-descent.zip" not in self.entries,
            "这可能是末态频率 ZIP。请改选「末态频率」后再核对。",
        )
        require(self.entries.keys() == _FILES.keys() and all(self.size(k) for k in _FILES), _LAYOUT)
        if self.total > MAX_TOTAL or any(self.size(k) > limit for k, limit in _FILES.items()):
            raise Limit(_LIMIT)

    def match(self, name, content, problem):
        require(self.hashes[name] == digest(content), problem)


def _metadata(z):
    manifest = z.json("manifest.json")
    version = manifest["version"]
    require(version in VERSIONS and manifest["kind"] == "path-descent", _VERSION)
    commit = manifest["commit"]
    require(commit is None or re.fullmatch("[a-f0-9]{40}", commit), _METADATA)
    require(type(manifest["matched"]) is bool, _METADATA)
    report_check.check_software(z, version)
    expected = {
        "kind": "path-descent",
        "version": version,
        "software": attribution.ATTRIBUTION,
        "commit": commit,
        "matched": manifest["matched"],
        "neb_log_sha256": z.hashes["neb/events.jsonl"],
        "curvature_log_sha256": z.hashes["curvature/events.jsonl"],
        "descent_log_sha256": [z.hashes[k + "/events.jsonl"] for k in ("negative", "positive")],
        "files": sorted(_FILES),
    }
    z.match("manifest.json", encode(expected), _METADATA)
    return manifest


def _inspect(z):
    manifest = _metadata(z)
    version = manifest["version"]
    review = z.json("review.json")
    require(
        review.keys() == {"schema", "version", "coordinate_unit", "source", "peak", "result"}
        and review["schema"] == "molweave.path-descent/1"
        and review["version"] == version
        and review["coordinate_unit"] == "angstrom",
        _METADATA,
    )
    # Only pretty-print after the replay has bounded the entire review tree.
    seed, parent, neb, peak, result, logs = path_replay_audit.replay(z, review)
    z.match("review.json", encode(review), _METADATA)
    require(manifest["matched"] is result["matched"], path_replay_audit.REVIEW)
    for folder, side in zip(("negative", "positive"), result["sides"], strict=True):
        name = folder + "/trajectory.xyz"
        z.match(
            name, path_descent_report.trajectory(side), f"{name} 和重放的接受步、原子顺序或坐标不符。"
        )
    # Only for byte checking the sender's rendering, use their audited last
    # decimal places (e.g. SVD round-off on another platform). Never return
    # any uploaded document, markup or self-reported summary to the UI.
    for name, content in path_descent_report.tables(review["result"], logs).items():
        z.match(name, content, f"{name} 的行序、数值或编码与求值记录不一致。")
    html = path_descent_report._html(
        review["result"], path_report._SOURCES[seed["kind"]], version=version
    )
    z.match("report.html", html, "离线报告与核对记录不符，未打开包内页面。请索取原包。")
    seed["source_digest"] = digest(encode(review["source"]))
    limits = list(_LIMITS)
    if seed["kind"] == "xtb":
        limits.append(
            "已复核两份规范末态 XYZ 的摘要。原项目的松弛、频率和输出文件未随包提供，不能独立核实其摘要。"
        )
    data = {
        "kind": "path-descent",
        "version": __version__,
        "package_version": version,
        "file_count": len(z.entries),
        "seed": seed,
        "neb": neb,
        "peak": peak,
        "result": result,
        "limits": limits,
    }
    return data, manifest, parent, logs


def verified_chain(source, expected=None):
    """Keep the exact checked parent job and accepted steps for dependent audits."""
    with source.getbuffer() as raw:
        if len(raw) > MAX_UPLOAD:
            raise Limit(_LIMIT)
        actual = digest(raw)
        if expected is not None and expected.lower() != actual:
            raise report_check.Mismatch("整包 SHA-256 与另行提供的值不符，请核对文件和摘要。")
        try:
            data, manifest, parent, logs = _inspect(_Package(source, raw))
        except Limit as exc:
            raise Limit(_LIMIT) from exc
        data.update(sha256=actual, compared=expected is not None, bytes=len(raw))
        data["figure_svg"] = path_replay_figure.render(data)
        return data, manifest, parent, logs


def check(source, expected=None):
    return verified_chain(source, expected)[0]


def headers(req, error, layout=_LAYOUT, *, exchange=False):
    allowed = {"x-molweave-token", "x-molweave-sha256", "x-molweave-check"}
    if exchange:
        allowed.add("x-molweave-export")
        if req.headers.getlist("x-molweave-export") != ["confirm"]:
            return error(422, "请明确确认将原包再次送交本机核对并导出路径三点。")
        if not req.headers.getlist("x-molweave-sha256"):
            return error(422, "请先核对末态频率原包，导出须附上同一份原包的 SHA-256。")
    if req.headers.getlist("content-type") != ["application/zip"]:
        return error(415, layout)
    if any(h.startswith("x-molweave-") and h not in allowed for h in req.headers):
        return error(422, "本机核对不接受额外参数。")
    return report_check.headers(req, error)


def register(app, error):
    def receive(source, headers):
        return JSONResponse(check(source, headers.get("x-molweave-sha256")))

    report_check.register_reader(app, error, ROUTE, receive, _INVALID)
