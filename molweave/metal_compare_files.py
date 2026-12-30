"""Deterministic, data-minimised handoff of verified vertical spin gaps."""

from __future__ import annotations

import io
from decimal import Decimal
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from . import attribution, storage
from .compute._common import EH_KJ
from .compute._metal_worker import digest, encode, require
from .literature.software import credit_lines
from .metal_compare_plot import page, plot
from .metal_spin_files import _csv

FILES = (
    "README.txt",
    "index.html",
    "comparison.svg",
    "states.csv",
    "gaps.csv",
    "scf.csv",
    "review.json",
    "structure.xyz",
    "SHA256SUMS",
)


def _take(data, names):
    return {k: data[k] for k in names.split()}


def _record(item):
    """Allowlist only validated settings, numbers, fixed messages and digests."""
    record = _take(
        item.view,
        "method producer_version selection settings versions waters observations "
        "occupations warnings delta_eh delta_kj_mol record_sha256 source_sha256 xyz_sha256",
    )
    record["files_sha256"] = item.hashes
    record["states"] = []
    for row, original in zip(item.view["states"], item.done["states"], strict=True):
        # Detailed scalar convergence history replaces the two-column UI trace.
        # No wavefunction arrays, raw log, batch identifiers or timestamps.
        record["states"].append(
            {
                **row,
                **_take(original, "input_sha256 scf_log_sha256 components trace occupations"),
                "state_sha256": digest(encode(original)),
            }
        )
    return record


def _xyz(atoms):
    lines = [str(len(atoms)), "MolWeave | Fe(H2O)6 | charge +2 | fixed geometry (Angstrom)"]
    for element, pos in atoms:
        lines.append(" ".join([element, *(format(Decimal(str(v)), "f") for v in pos)]))
    return ("\n".join(lines) + "\n").encode("ascii")


def _document(view, evidence, xyz):
    first = evidence[0]
    model = _take(
        first.job,
        "schema charge unit symmetry cart ecp medium electrons basis_functions aux_functions atoms",
    )
    model.update(
        structure_file_sha256=digest(xyz),
        shell_sha256=first.done["states"][0]["shell_sha256"],
        aux_sha256=first.done["states"][0]["aux_sha256"],
    )
    return {
        "kind": "metal-review",
        **_take(view, "version change_eh change_kj_mol sign_changed warnings"),
        "software": attribution.ATTRIBUTION,
        "model": model,
        "kj_mol_per_eh": EH_KJ,
        "gap_definition": "E(M=5) - E(M=1)",
        "change_definition": "gap(PBE0) - gap(PBE)",
        "records": [_record(r) for r in evidence],
    }


def _tables(data):
    gaps, states, steps = [], [], []
    for record in data["records"]:
        method = record["method"].upper()
        gaps.append((method, record["delta_eh"], record["delta_kj_mol"]))
        for s, occ in zip(record["states"], record["occupations"], strict=True):
            key = method, s["multiplicity"]
            states.append(
                (
                    *key,
                    s["formalism"],
                    s["energy_eh"],
                    s["spin"],
                    occ["alpha"],
                    occ["beta"],
                    occ["orbitals"],
                    s["target_s2"],
                    s["s2"],
                    s["s2_deviation"],
                    s["grid_points"],
                    s["cycles"],
                    s["converged"],
                    s["scf_log_sha256"],
                )
            )
            steps.extend(
                (*key, t["cycle"], t["previous_eh"], t["energy_eh"], t["gradient"], t["ddm"])
                for t in s["trace"]
            )
    if data["change_eh"] is not None:
        gaps.append(("PBE0_minus_PBE", data["change_eh"], data["change_kj_mol"]))
    return {
        "gaps.csv": _csv("quantity value_eh value_kj_mol", gaps),
        "states.csv": _csv(
            "method multiplicity formalism energy_eh spin n_alpha n_beta orbitals_per_spin target_s2 s2 s2_deviation grid_points cycles converged scf_log_sha256",
            states,
        ),
        "scf.csv": _csv("method multiplicity cycle previous_eh energy_eh norm_gorb norm_ddm", steps),
    }


def _readme(data):
    citations = credit_lines()
    lines = [
        f"机理谱 MolWeave {data['version']} · 六水合铁(II)固定几何的垂直自旋差",
        "解压后双击 index.html，在本机阅读。comparison.svg 可单独放大。文件均无需执行脚本或安装 PySCF。",
        "先查 structure.xyz 和 review.json 中的原子顺序、Fe 中心与六个水的 O 编号（从 1 起）。",
        "坐标按实际 job.json 的 Å 数值输出，替换原注释并规范数字写法。Fe(II) 为形式价态，闭壳层水为模型假设。",
        "",
        "复算顺序",
        "1. states.csv 按方法取最终收敛的总电子能（Eh）。M=1 用 RKS，M=5 用 UKS。PySCF 的 spin = M−1。",
        "2. 每种方法先算 Δ = E(M=5) − E(M=1)。有两份时，再算 Δ(PBE0) − Δ(PBE)。正变化表示 Δ 增大。",
        f"3. 用未舍入的 Eh 差乘 {EH_KJ} 得 kJ/mol，对照 gaps.csv。CSV 为 UTF-8 BOM。保留浮点精度请读 JSON。",
        (
            "4. scf.csv 记录 SCF 回调的前后电子能、轨道梯度范数和密度矩阵变化范数。最终能量另经收敛检查，"
            "不能以轨迹末行替代。S² 以 ℏ² 计。review.json 含按轨道顺序的占据数，RKS 一组，UKS 依次为 α、β。"
        ),
        "   components 中 e1、coul、exc、nuc 为单电子、库仑、交换相关与核排斥能（Eh）。",
        (
            "5. 两态用相同有限基组、辅助基组和网格级别。GGA 与杂化泛函会改变交换处理和自洽电子解。"
            "两种近似的差异不等于单独交换能，也不衡量哪种更准确。"
        ),
        *data["warnings"],
        "",
        "回查与转交",
        "在原项目按方法及 record_sha256 对照 record.json。producer_version 指试算写入版本，version 指此次复核版本。",
        "source_sha256 指原输入，xyz_sha256 指项目整理后的 XYZ，model.structure_file_sha256 指本包坐标。",
        (
            "files_sha256 对应原批次的 geometry.xyz、job.json、done.json、output.log。state_sha256 对应原 done.json 中的"
            "完整态对象，scf_log_sha256 对应该态受控日志段。原件校验在导出端完成。包内只保留复核所需的派生数据与摘要，"
            "未附原日志、原登记、重叠矩阵或轨道系数，不能替代原目录做完整重放。"
        ),
        "SHA256SUMS 覆盖其余文件。核验传输完整性时请另向发送者索取可信摘要。校验和不认证执行者、来源或科学结论。",
        "",
        "署名与引用建议",
        citations["zh"],
        citations["en"],
        "另列各次计算实用的 PySCF、Libxc 版本及方法、基组、密度拟合和自旋限制，按相应原始文献另行引用。",
    ]
    for name, raw in attribution.notices().items():
        lines.extend(["", name, raw.decode("utf-8")])
    return ("\n".join(lines) + "\n").encode()


def archive(view, evidence):
    xyz = _xyz(evidence[0].job["atoms"])
    data = _document(view, evidence, xyz)
    svg = plot(data)
    files = {
        "README.txt": _readme(data),
        "index.html": page(data, svg).encode(),
        "comparison.svg": svg.encode(),
        **_tables(data),
        "review.json": storage.encode(data),
        "structure.xyz": xyz,
    }
    files["SHA256SUMS"] = "".join(f"{digest(files[k])}  {k}\n" for k in sorted(files)).encode()
    require(files.keys() == set(FILES) and sum(map(len, files.values())) < 1024 * 1024)
    out = io.BytesIO()
    with ZipFile(out, "w") as archive:
        for name in FILES:
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, files[name], compress_type=ZIP_STORED)
    return out.getvalue()
