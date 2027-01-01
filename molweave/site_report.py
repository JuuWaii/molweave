"""Replay fixed-cell points directly from an inventoried report, never extract its files."""

from __future__ import annotations

import re
from datetime import datetime

from . import (
    __version__,
    report,
    report_check,
    schema_versions,
    site_energy,
    site_energy_export,
    storage,
)
from ._report_zip import MIB, Archive, Invalid, Limit, require
from .attribution import ATTRIBUTION, CREDIT, TERMS

MAX_SITE = 2 * MIB
VERSIONS = (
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
_DETAIL = "请取得“结果图谱 → 位点能量对照”下载的独立 ZIP，另附同一次计算的完整报告。"
_FILES = {
    "site-energy.json": MIB,
    "manifest.json": 4096,
    "SHA256SUMS": 4096,
    "systems.csv": 65536,
    "differences.csv": 16384,
    "comparison.svg": 16384,
    "mapping.csv": 128 * 1024,
    "README.txt": 16384,
    **{
        n: 65536
        for n in (
            "NOTICE",
            "LICENSE",
            "software/ATTRIBUTION.txt",
            "software/CITATION.cff",
            "software/MolWeave.bib",
            "software/MolWeave.enw",
            "software/MolWeave.ris",
        )
    },
}
_ORDER = ["A", "B", "S", "GA", "GB"]
_BAD = "位点包的运行、方案、体系顺序或登记格式不符。" + _DETAIL
_MISSING = "完整报告缺少同次、同方法的成功单点。请核对原项目、运行号及 CP2K 方案。"
_UNVERIFIED = "无法从报告重建单点。请检查原始周期结构、输入、运行登记、收敛日志、力表与结果文件。"


class Packet(Archive):
    """Establish the narrow member set and limits before any DEFLATE stream is opened."""

    def check_layout(self):
        require(self.entries.keys() in (_FILES.keys(), _FILES.keys() - {"mapping.csv"}), _DETAIL)
        if (
            len(self.raw) > MAX_SITE
            or self.total > MAX_SITE
            or any(self.size(k) > _FILES[k] for k in self.entries)
        ):
            raise Limit("位点包、展开内容或成员超过限额。请选择不超过 2 MiB 的原包。")


def _selection(z):
    m = z.json("manifest.json", 4096)
    require(
        type(m) is dict and m.get("version") in VERSIONS,
        "仅支持 0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0 导出的位点对照 ZIP。",
    )
    require(
        m.keys() == {"kind", "version", "software", "commit", "plan_id", "run_id", "files"}
        and m["kind"] == "site-energy"
        and m["files"] == sorted(z.entries)
        and m["software"] == ATTRIBUTION
        and (
            m["commit"] is None
            or isinstance(m["commit"], str)
            and re.fullmatch("[0-9a-f]{40}", m["commit"])
        ),
        _BAD,
    )
    report_check.check_software(z, m["version"])
    # Use the untrusted JSON solely to request these records. Every displayed field
    # must come back from a fresh replay of the other archive.
    claims = z.json("site-energy.json", MIB)
    require(type(claims) is dict, _BAD)
    rows = claims.get("records")
    require(
        type(rows) is list
        and len(rows) in (2, 3, 5)
        and ("mapping.csv" in z.entries) == (len(rows) > 2)
        and all(type(r) is dict and "system_id" in r for r in rows)
        and [r.get("role") for r in rows] == _ORDER[: len(rows)]
        and m["plan_id"] == claims.get("plan_id")
        and m["run_id"] == claims.get("run_id"),
        _BAD,
    )
    return m, [r["system_id"] for r in rows]


def _evidence(p, view, rid, ids):
    require(any(r["run_id"] == rid for r in view["site_runs"]), _MISSING)
    require(
        len(ids) in (2, 3, 5)
        and all(isinstance(s, str) and re.fullmatch("s[1-8]", s) for s in ids)
        and len(set(ids)) == len(ids),
        _BAD,
    )
    require(
        p["version"] in schema_versions(49)
        and int(p["version"].split(".")[1]) <= int(view["report_version"].split(".")[1]),
        _UNVERIFIED,
    )
    require(
        1 <= len(p["structures"]) == len(p["systems"]) <= 8
        and all(
            s["periodic"] is True
            and s["format"] in ("xyz", "cif", "poscar")
            and 1 <= len(s["atoms"]) <= 512
            and len(s["cell"]) == 3
            and all(len(v) == 3 for v in s["cell"])
            for s in p["structures"]
        ),
        _UNVERIFIED,
    )
    # The exporter deliberately strips private storage IDs and application URLs.
    require(all("bundle" not in f and "url" not in f for f in p["files"]), _UNVERIFIED)
    rows = [r for r in p["results"] if r["run_id"] == rid]
    by_id = {r["system_id"]: r for r in rows if r["status"] == "success"}
    require(all(s in by_id for s in ids), _MISSING)
    (event,) = (e for e in p["events"] if e.get("run_id") == rid)
    stamps = [event["time"], *(by_id[s]["recorded_at"] for s in ids)]
    require(
        all(isinstance(t, str) and len(t) <= 64 and datetime.fromisoformat(t).tzinfo for t in stamps),
        _UNVERIFIED,
    )
    proofs = event["force_bindings"]
    require(
        proofs.keys() == by_id.keys()
        and all(re.fullmatch("[0-9a-f]{64}", v) for v in proofs.values())
        and len(set(proofs.values())) == len(proofs),
        _UNVERIFIED,
    )
    return site_energy.Query(
        updated_at=p["updated_at"],
        plan_id=p["selected_plan_id"],
        run_id=rid,
        records=[{k: by_id[s][k] for k in ("system_id", "input_sha256", "output_sha256")} for s in ids],
    )


def _paths(z, p, point, rid):
    sid = point["system_id"]
    stem = f"{sid}-{p['selected_plan_id']}"
    root = f"results/{rid}/output/{stem}"
    files = {
        "source": f"source/{sid}.{report.SUFFIX[point['source_format']]}",
        "structure": f"structures/{sid}/{sid}.xyz",
        "input": f"inputs/cp2k/{stem}.inp",
        "output": root + ".out",
        "result": root + "-result.json",
    }
    require(all(z.hashes[path] == point[f"{k}_sha256"] for k, path in files.items()), _UNVERIFIED)
    return {"system_id": sid, **files}


def _compare_files(z, version, result):
    original = result.copy()
    if version == "0.94.0":
        original.pop("registration_sha256")
    # Format-specific bytes, including printed decimal strings, not a semantic
    # float comparison. ZIP timestamps, deflation level and member order are immaterial.
    expected = site_energy_export.files(original, version)
    for name, content in expected.items():
        if z.read(name, _FILES[name]) != content:
            raise Invalid(f"位点包的 {name} 与完整报告重算内容不一致。请核对项目、运行、角色和原件。")


def replay(z, view, p, site, selection):
    if site is not None:
        m, ids = _selection(site)
        require(m["plan_id"] == p["selected_plan_id"], "两个包的方案不同。请分开复核 PBE 和 PBE-D3。")
        rid = m["run_id"]
        meta = {"version": m["version"], "commit": m["commit"]}
    else:
        rid, ids = selection.run_id, selection.systems
        meta = None
    if view["report_version"] not in schema_versions(91):
        raise Invalid("位点复核需要 0.91.0 至 0.130.0 导出的完整报告。请用保留原件的项目重新导出。")
    try:
        query = _evidence(p, view, rid, ids)
        if site is not None:
            require(
                int(p["version"].split(".")[1]) <= int(m["version"].split(".")[1]),
                "原项目版本晚于位点包所声明的导出版本，请核对发件人提供的原件。",
            )
        data, _, points = site_energy.inspect_points(z, p, query)
        locations = [_paths(z, p, r, rid) for r in data["records"]]
    except Invalid:
        raise
    except storage.Conflict as issue:
        # site_energy emits only controlled roles and validated identifiers.
        raise Invalid(str(issue)) from None
    except (
        ArithmeticError,
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        StopIteration,
        RuntimeError,
    ):
        raise Invalid(_UNVERIFIED) from None
    if site is not None:
        _compare_files(site, m["version"], data)
    return data, locations, meta, points


def format_energy(value):
    return f"{value['exact_eh']} Eh　{value['ev']} eV　{value['kj_mol']} kJ/mol"


def review(report, site, result, locations):
    notes = [
        "按整胞计。正差表示 B 侧电子能数值较高。未消除周期镜像和 BSSE，不能当作孤立分子吸附能、自由能或稳定性判据。",
        "仅核对所选原件的内部一致性。运行、软件版本与提交号为包内声明，不能据此认证作者或实际执行。",
    ]
    if site is None:
        title = "仅用完整报告自选复算"
        notes.insert(0, "没有位点附件。本次角色由收件人指定，未核对发件人的选序或对照结论。")
    elif site["version"] == "0.94.0":
        title = "双包复核"
        notes.insert(
            0,
            "0.94 位点包未写项目登记摘要。按运行号、体系、原文件摘要和全部数值交叉核对，不能单独证明项目身份。",
        )
    else:
        title = "双包复核"
        notes.insert(
            0,
            "已对照项目、运行及所选文件的登记摘要。完整报告不含本机私有存储键，不能还原原机的私有校验过程。",
        )
    lines = [f"机理谱 MolWeave {__version__} · {title}", "本机只读重算，未启动求解器。"]
    for label, doc in (("完整报告", report), ("位点包", site)):
        if doc:
            other = "另行提供的摘要一致" if doc["compared"] else "未提供独立摘要"
            lines.extend(
                [f"{label} {doc['version']}　{doc['bytes']} 字节　{other}", f"SHA-256  {doc['sha256']}"]
            )
    if site:
        lines.append("位点包自报提交号　" + (site["commit"] or "未记录"))
    lines += [
        f"原项目版本 {result['project_version']}　运行 {result['run_id']}　CP2K {result['version']}　{result['method']}　{result['basis']}",
        f"三维周期，k 点 {result['k_mesh']}，网格 {result['cutoff_ry']} / {result['rel_cutoff_ry']} Ry。原子和日志行从 1 编号。",
        "B − A　" + format_energy(result["delta"]),
    ]
    if f := result["frozen"]:
        lines += [
            label + "　" + format_energy(f[key])
            for key, label in (
                ("a", "A − S − A′"),
                ("b", "B − S − B′"),
                ("guest_delta", "B′ − A′"),
                ("delta", "冻结片段差（整胞差 − 客体差）"),
            )
        ]
    if site and site["version"] != "0.94.0":
        lines.append("本次项目与原件登记 SHA-256  " + result["registration_sha256"])
    for row in result["records"]:
        role = {"GA": "A′", "GB": "B′"}.get(row["role"], row["role"])
        lines += [
            f"{role}　{row['system_id']}　{row['energy_printed']} Eh（能量行 {row['evidence_lines']['energy']}）　最大力 {row['max_force']} Eh/bohr，编号 {', '.join(map(str, row['max_atoms']))}（力表行 {row['evidence_lines']['forces']}）",
            "输入 SHA-256  " + row["input_sha256"],
            "输出 SHA-256  " + row["output_sha256"],
        ]
    lines += [*result["warnings"], *notes, CREDIT, TERMS, ""]
    return {
        "version": __version__,
        "mode": "paired" if site else "manual",
        "report": report,
        "site": site,
        "result": result,
        "locations": locations,
        "notes": notes,
        "receipt": "\n".join(lines),
    }
