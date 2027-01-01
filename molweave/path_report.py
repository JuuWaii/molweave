"""Offline data for a checked initial path. No user titles, paths, IDs or commands."""

import csv
import io
from hashlib import sha256

from . import __version__, path_geometry
from .review_archive import build_commit, review_zip
from .storage import encode

_SOURCES = {
    "xtb": "两份本机精细 GFN2-xTB 松弛末态，由双构型频率原件重新核对。未据此判定极小值。",
    "example": "团队自建甲酸反式与顺式构象的精细 GFN2-xTB 松弛坐标，用作教学。未读取用户项目。",
    "butane": "团队从理想锯齿碳链自建正丁烷反式与旁式，取本机气相精细 GFN2-xTB 松弛末态作教学坐标。未读取用户项目。",
    "xyz": "用户提供的单帧 XYZ，未核验任何优化或能量。",
}


def _csv(frames):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "image",
            "fraction",
            "dihedral_deg",
            "kl_Angstrom",
            "nearest_i",
            "nearest_j",
            "nearest_Angstrom",
            "nonneighbor_i",
            "nonneighbor_j",
            "nonneighbor_Angstrom",
            "warnings",
            "risks",
        ]
    )
    for f in frames:
        row = [f["index"], f["t"], f["dihedral_deg"], f["kl_angstrom"]]
        for field in ("closest", "closest_nonbonded"):
            pair = f[field]
            row.extend([pair[k] if pair else None for k in ("i", "j", "distance")])
        writer.writerow([*row, len(f["warnings"]), len(f["risks"])])
    return buf.getvalue().encode("utf-8-sig")


def archive(view):
    if not view["ready"] or any(f["risks"] for f in view["frames"]):
        raise ValueError("路径仍有几何风险，请调整后再导出。")
    label = _SOURCES[view["kind"]]
    frames = view["frames"]
    path = "".join(path_geometry.coordinates(f["atoms"]) for f in frames).encode()
    digest = sha256(path).hexdigest()
    # source_digest is a transient selection binding and never a portable identity.
    report = {
        k: view[k]
        for k in (
            "kind",
            "formula",
            "electrons",
            "atoms_count",
            "a",
            "b",
            "bonds",
            "alignment",
            "method",
            "images",
            "atoms",
            "direction",
            "moving",
            "turn_deg",
            "frames",
            "radii_angstrom",
            "warnings",
            "limits",
        )
    }
    if "archive_sha256" in view:
        report["archive_sha256"] = view["archive_sha256"]
    report.update(
        schema="molweave.path-seed/1",
        version=__version__,
        source=label,
        path_sha256=digest,
        length_unit="angstrom",
        angle_unit="degree",
        charge=0,
        multiplicity=1,
        mapping="same-index-1-based",
        alignment_rule="B_aligned = B @ rotation + translation",
    )
    method = "笛卡尔直线" if view["method"] == "linear" else f"绕单键转动 {view['turn_deg']:+.8g}°"
    readme = (
        f"""机理谱 MolWeave {__version__} · 构象变化初值
{label}
{view["formula"]} · 用户核实同号对应、同连接、气相中性闭壳层单重态。{method}，共 {len(frames)} 帧。
先看 frames.csv，编号从 1 开始。距离 Å，二面角 °，kl_Angstrom 为所选四编号的末段距离，留空表示未选或无定义。
A.xyz 和 B.xyz 是去除原注释后按原顺序重写的两端（Å，十进制），geometry_sha256 对应各自文件。
path.xyz 是多帧 XYZ，首帧 A，末帧 B 经全原子等权正旋转与平移对齐到 A。无缩放、反射或重排。
review.json 提供端点、行向量变换、逐帧坐标与核对说明。atoms 为二面角 i,j,k,l，
正向按 j→k 右手定则，moving 是 k 一侧（含轴上 k）。弧线在局部去扭坐标中插值，
逐帧约束近邻距离到两端距离的线性内插值，再施加指定转角。请另核键级与旋向。
SHA256SUMS 用于核对文件完整性。包内含真实坐标，分享前请检查权限。

"""
        + "\n".join(view["warnings"] + view["limits"])
        + "\n"
    )
    files = {
        "path.xyz": path,
        "review.json": encode(report),
        "frames.csv": _csv(frames),
        "README.txt": readme.encode(),
    }
    for side in ("a", "b"):
        files[side.upper() + ".xyz"] = path_geometry.coordinates(view[side]["atoms"]).encode()
    return review_zip(files, "path-seed", commit=build_commit(), path_sha256=digest)
