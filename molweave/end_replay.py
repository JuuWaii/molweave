"""One local read of a two-end frequency ZIP. No solver, project or run capability."""

import io
import threading

from starlette.responses import JSONResponse, Response

from . import (
    __version__,
    attribution,
    end_replay_audit,
    end_replay_figure,
    path_exchange,
    path_minima_report,
    path_replay,
    report_check,
)
from ._report_zip import MIB, Archive, Limit, digest, require
from .storage import encode

ROUTE = "/api/end-replay/check"
EXCHANGE = "/api/end-replay/exchange"
ROUTES = (ROUTE, EXCHANGE)
VERSIONS = ("0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0", "0.130.0")
MAX_UPLOAD = 48 * MIB
MAX_TOTAL = 64 * MIB
LIMIT = "末态频率原包限 48 MiB，展开合计限 64 MiB，内含一份不超过 32 MiB 的两侧松弛 ZIP。"
LAYOUT = "请选择两侧末态频率的原始 ZIP，须含完整松弛包及两侧记录，无需解压。"
_INVALID = "无法重放两侧末态频率。请向发送者索取未改动的原始 ZIP。"
_METADATA = "末态频率与内含松弛包的版本、文件清单、授权声明或原件摘要不一致。"
_SOURCE = "source/path-descent.zip"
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
            "summary.csv",
        ),
        65536,
    ),
    "modes.csv": 256 * 1024,
    "report.html": 256 * 1024,
    "review.json": 4 * MIB,
    **{
        f"{side}/{name}": cap
        for side in ("negative", "positive")
        for name, cap in (
            ("end.xyz", 65536),
            ("job.json", 256 * 1024),
            ("events.jsonl", 4 * MIB),
            ("hessian.json", 8 * MIB),
        )
    },
    _SOURCE: path_replay.MAX_UPLOAD,
}
_LIMITS = [
    "依据包内梯度重放数学步骤，只检查内部一致性。未重新计算电子结构，不能证明来源、实际执行或作者身份。",
    "提交号、环境版本和端点来历由发送方声明。原文件名、注释、授权与原项目未随包提供。",
    "振型可整体反号。近简并组核对子空间，接收机重建的组内箭头可能不同。位移与谱线不表示强度、时间或 IRC。",
]


class _Package(Archive):
    def check_layout(self):
        require(
            "comparisons.csv" not in self.entries or _SOURCE in self.entries,
            "这可能是两侧松弛 ZIP。请改选「两侧松弛」后再核对。",
        )
        require(self.entries.keys() == _FILES.keys() and all(self.size(k) for k in _FILES), LAYOUT)
        if self.total > MAX_TOTAL or any(self.size(k) > n for k, n in _FILES.items()):
            raise Limit(LIMIT)

    def match(self, name, content, problem):
        require(self.hashes[name] == digest(content), problem)


def _verify_html(z, saved, version, commit):
    html = path_minima_report._html(saved, version=version)
    if z.hashes["report.html"] == digest(html):
        return
    # Two fixed explanatory phrases changed together before the 0.124
    # release. Match the entire earlier locally built template exactly;
    # never open or normalize the supplied HTML.
    problem = "离线报告与末态频率记录不一致。未打开包内页面。"
    require(version == "0.124.0" and commit is None, problem)
    early = (
        html.decode()
        .replace("质量加权振型交叉重合矩阵的最小奇异值", "质量加权子空间的最小奇异值")
        .replace(
            "由同批原件重新打包，含原路径、曲率与松弛证据，不含源项目目录。可用",
            "含完整上游原件，可用",
        )
    )
    z.match("report.html", early.encode(), problem)


def _inspect(z):
    manifest = z.json("manifest.json")
    version = manifest["version"]
    require(
        version in VERSIONS and manifest["kind"] == "path-minima",
        "仅支持机理谱 0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0 的两侧末态频率原包。",
    )
    report_check.check_software(z, version)
    with io.BytesIO(z.read(_SOURCE, path_replay.MAX_UPLOAD)) as inner:
        descent, origin, parent, logs = path_replay.verified_chain(inner)
    require(descent["package_version"] == version and descent["sha256"] == z.hashes[_SOURCE], _METADATA)
    review = z.json("review.json")
    result = end_replay_audit.replay(z, parent, descent["result"], logs, review["result"])
    derived = {
        "kind": "path-minima",
        "version": version,
        "software": attribution.ATTRIBUTION,
        "commit": origin["commit"],
        "descent_zip_sha256": descent["sha256"],
        "both_positive": result["both_positive"],
        "log_sha256": [s["log_sha256"] for s in result["sides"]],
        "files": sorted(_FILES),
    }
    z.match("manifest.json", encode(derived), _METADATA)
    # Use the audited sender's last bits only for deterministic byte checks.
    # None of these documents or their strings become the UI representation.
    saved = review["result"]
    expected = {
        "schema": "molweave.path-minima/1",
        "result": saved,
        "descent_zip_sha256": descent["sha256"],
    }
    z.match("review.json", encode(expected), _METADATA)
    for name, data in path_minima_report.tables(saved).items():
        z.match(name, data, f"{name} 的数值、次序或编码与末态记录不符。")
    _verify_html(z, saved, version, origin["commit"])
    return {
        "kind": "path-minima",
        "version": __version__,
        "package_version": version,
        "file_count": len(z.entries),
        "result": result,
        "descent": descent,
        "limits": list(_LIMITS),
    }


def check(source, expected=None):
    with source.getbuffer() as raw:
        if len(raw) > MAX_UPLOAD:
            raise Limit(LIMIT)
        actual = digest(raw)
        if expected is not None and expected.lower() != actual:
            raise report_check.Mismatch("整包 SHA-256 与另行提供的值不符，请核对文件和摘要。")
        try:
            package = _Package(source, raw)
        except Limit as exc:
            raise Limit(LIMIT) from exc
        data = _inspect(package)
        data.update(sha256=actual, compared=expected is not None, bytes=len(raw))
        data["exchange"] = path_exchange.preview(data)
        data["figure_svg"] = end_replay_figure.render(data)
        return data


def headers(req, error):
    return path_replay.headers(req, error, LAYOUT, exchange=req.url.path == EXCHANGE)


def register(app, error):
    def receive(source, headers):
        return JSONResponse(check(source, headers.get("x-molweave-sha256")))

    def exchange(source, headers):
        # A digest identifies bytes, never authorization or a cached result.
        reviewed = check(source, headers["x-molweave-sha256"])
        body = path_exchange.archive(reviewed)
        return Response(
            body,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="MW-path.zip"',
                "X-MolWeave-Source-SHA256": reviewed["sha256"],
                "X-MolWeave-Zip-SHA256": digest(body),
            },
        )

    busy = threading.Lock()
    report_check.register_reader(app, error, ROUTE, receive, _INVALID, busy=busy)
    report_check.register_reader(app, error, EXCHANGE, exchange, _INVALID, busy=busy)
    return busy
