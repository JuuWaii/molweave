"""Rebuild native three-point receipts. Never parse the supplier's HTML or derived tables."""

from __future__ import annotations

import io
import re
import zipfile
import zlib

from . import (
    attribution,
    path_g09_report,
    path_pbe0_report,
    path_pbe0_runner,
    report_check,
)
from ._report_zip import MIB, Archive, Invalid, Limit, digest, require
from .compute import _g09_path
from .storage import encode

_LAYOUT = "仅接收单独导出的 MW-path-PBE0 或 MW-path-G09 原始结果 ZIP，请勿选择交接包、日志或重看报告。"
_BAD = "结果包缺项、压缩数据损坏或记录格式不符，请重新取得原件。"
_SIZE = "结果 ZIP 限 2 MiB，展开合计限 4 MiB，单项或数据结构超限。"
_PRODUCERS = {
    "pyscf": ("0.127.0", "0.128.0", "0.129.0", "0.130.0"),
    "g09": ("0.128.0", "0.129.0", "0.130.0"),
}
_KINDS = {"pyscf": "path-pbe0", "g09": "path-g09"}
_ROLES = path_pbe0_runner.ROLES
_FIXED = {
    "manifest.json",
    "SHA256SUMS",
    "LICENSE",
    "NOTICE",
    "software/CITATION.cff",
    "software/ATTRIBUTION.txt",
    "software/MolWeave.ris",
    "software/MolWeave.enw",
    "software/MolWeave.bib",
}
_EXPECTED = {
    key: _FIXED
    | {"frames.json", "frames.csv", "report.html"}
    | extra
    | {f"{role}/{name}" for role in _ROLES for name in names}
    for key, extra, names in (
        ("pyscf", set(), ("geometry.xyz", "job.json", "result.json", "output.log")),
        ("g09", {"differences.csv"}, ("geometry.xyz", "single.gjf", "evidence.json")),
    )
}


class _Receipt(Archive):
    def check_layout(self):
        # Both original writers use this deterministic ZIP dialect. Enforce
        # permissions, order, exact paths and per-member bounds before inflate.
        self.method = next((k for k, names in _EXPECTED.items() if self.entries.keys() == names), "")
        require(self.method and list(self.entries) == sorted(self.entries), _LAYOUT)
        for name, (_, info) in self.entries.items():
            require(
                info.create_system == 3
                and info.external_attr == 0o100644 << 16
                and info.date_time == (1980, 1, 1, 0, 0, 0)
                and info.file_size > 0,
                _BAD,
            )
            if self.total > 4 * MIB or self.size(name) > (512 if name == "frames.json" else 256) * 1024:
                raise Limit(_SIZE)

    def compare(self, files):
        require(files.keys() == self.entries.keys() - _FIXED)
        for name, content in files.items():
            message = (
                "离线页面与重建内容不符，未打开上传的 HTML。"
                if name == "report.html"
                else f"{name} 与重建的结构、原始记录或计算表不符。"
            )
            require(self.hashes[name] == digest(content), message)


def _metadata(z, report):
    meta = z.json("manifest.json", 16384)
    version = meta["version"]
    commit = meta["commit"]
    require(
        version in _PRODUCERS[z.method]
        and meta["kind"] == _KINDS[z.method]
        and int(version.split(".")[1]) >= int(report["package_version"].split(".")[1])
        and (commit is None or re.fullmatch("[0-9a-f]{40}", commit)),
        "报告类型、生成版本或来源版本不兼容。PySCF 支持 0.127–0.130，G09 支持 0.128–0.130。",
    )
    expected = {
        "kind": _KINDS[z.method],
        "version": version,
        "software": attribution.ATTRIBUTION,
        "commit": commit,
        "minima_zip_sha256": report["sha256"],
        "descent_zip_sha256": report["descent"]["sha256"],
    }
    if z.method == "g09":
        require(type(meta.get("synthetic")) is bool, _BAD)
        expected["synthetic"] = meta["synthetic"]
    for key in ("minima_zip_sha256", "descent_zip_sha256"):
        require(
            meta[key] == expected[key],
            "与这份末态频率原包或内层松弛包摘要不符。即使几何相同也须用原文件。",
        )
    expected["files"] = sorted(z.entries)
    require(digest(encode(expected)) == z.hashes["manifest.json"], "清单的类型、字段或原件信息不符。")
    report_check.check_software(z, version)
    return expected


def _pyscf(z, report, version):
    plan, reason = path_pbe0_runner.plan(report)
    require(not reason, "三点超出 PySCF 原单点的规模限制。")
    require(
        all(
            z.hashes[role + "/job.json"] == digest(job)
            for role, job in zip(_ROLES, plan.inputs, strict=True)
        ),
        "PySCF 三份输入与这组构型、指派或控制不符。",
    )
    files = tuple(
        {name: z.read(f"{role}/{name}") for name in ("result.json", "output.log")} for role in _ROLES
    )
    try:
        result = path_pbe0_runner.audit(plan, files)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        ArithmeticError,
        RecursionError,
    ):
        raise Invalid("PySCF 原生输出、参数、电子数、收敛记录或结果摘要不一致。") from None
    z.compare(path_pbe0_report.members(plan, files, result, version))
    simulated = any("synthetic" in v.lower() for v in result["versions"].values())
    return result["frames"], "PySCF " + result["versions"]["pyscf"], simulated


def _gaussian(z, report, inputs, version, synthetic):
    records = [z.json(f"{role}/evidence.json") for role in _ROLES]
    try:
        parsed = _g09_path.replay(inputs, records, report["descent"]["seed"]["electrons"])
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError):
        raise Invalid(
            "Gaussian 09 的取向、修订、行号、打印能量或迭代证据不符，请核对三份原日志。"
        ) from None
    result = path_g09_report.projection(report, inputs, parsed, synthetic)
    z.compare(path_g09_report.members(result, inputs, parsed, version))
    return result["frames"], "Gaussian 09 Rev. " + result["revision"]


def _read(blob, report, inputs, index):
    if len(blob) > 2 * MIB:
        raise Limit(_SIZE)
    with io.BytesIO(blob) as source, source.getbuffer() as raw:
        z = _Receipt(source, raw)
        z.json_budget = 24000
        meta = _metadata(z, report)
        version = meta["version"]
        synthetic = meta.get("synthetic", False)
        if z.method == "pyscf":
            rows, engine, synthetic = _pyscf(z, report, version)
        else:
            rows, engine = _gaussian(z, report, inputs, version, synthetic)
        return {
            "method": z.method,
            "version": version,
            "sha256": digest(blob),
            "index": index,
            "engine": engine,
            "synthetic": synthetic,
        }, rows


def verify(report, inputs, blobs):
    require(len(blobs) in (1, 2), "请选择一份三点结果，或两个程序的结果各一份。")
    selected = {}
    for index, blob in enumerate(blobs, 1):
        prefix = f"第 {index} 份三点结果未通过核对。"
        try:
            info, rows = _read(blob, report, inputs, index)
        except Limit:
            raise Limit(prefix + _SIZE) from None
        except Invalid as exc:
            raise Invalid(prefix + str(exc)) from None
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            ArithmeticError,
            OSError,
            zipfile.BadZipFile,
            zlib.error,
            RuntimeError,
        ):
            raise Invalid(prefix + _BAD) from None
        method = info["method"]
        require(
            method not in selected, "两份都是同一程序的结果。请仅选一份，或为 PySCF 与 G09 各选一份。"
        )
        selected[method] = info, rows
    return {k: selected[k] for k in _PRODUCERS if k in selected}
