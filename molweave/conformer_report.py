"""Render an already verified selection. No imported text, HTML or free-form command is run."""

from __future__ import annotations

import csv
import io
from hashlib import sha256
from html import escape
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi.responses import Response

from . import __version__
from .attribution import ATTRIBUTION, notices, software_files
from .conformer_source import SCOPE
from .storage import encode

KJ_PER_HARTREE = 2625.49964
KJ_PER_KCAL = 4.184
COMPARE = (
    "两列各以本批所选构象中该方法的最低值归零。差值换算采用 1 kcal/mol = 4.184 kJ/mol，"
    "1 Eh = 2625.49964 kJ/mol。不沿用 RDKit 全部代表的零点。"
)
LABELS = {
    "geometry.xyz": "原代表 XYZ",
    "input.json": "固定单点输入",
    "result.json": "计算记录",
    "output.log": "求解日志",
    "source.json": "代表来源与设置",
    "comparison.csv": "按选择顺序对照",
    "comparison.svg": "选集相对能对照图",
}
COLUMNS = (
    "position",
    "rank",
    "rdkit_id",
    "status",
    "mmff_kcal_mol",
    "energy_eh",
    "mmff_relative_kj_mol",
    "pbe0_relative_kj_mol",
    "cycles",
    "pyscf_version",
    "xyz_sha256",
)


def _csv(rows):
    body = io.StringIO(newline="")
    writer = csv.DictWriter(body, fieldnames=COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return body.getvalue().encode("utf-8-sig")


def _svg(result):
    """An actual vector chart. All row geometry comes from the checked numerical columns."""
    rows = result["frames"]
    cols = (
        ("mmff_relative_kj_mol", "MMFF94s · 势能", "#087568", 236),
        ("pbe0_relative_kj_mol", "PBE0 / def2-SVP · 电子能", "#335bac", 655),
    )
    # A tiny numerical residual must not expand into a full-width bar.
    peak = max(1.0, max(row[key] for row in rows for key, *_ in cols))
    h = 254 + 72 * len(rows)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{h}" viewBox="0 0 1100 {h}" role="img">',
        "<title>本次选集内的相对势能与相对电子能，各自以最低值归零</title>",
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="system-ui, sans-serif" fill="#17333a">',
    ]

    def text(x, y, value, size=16, bold=False):
        svg.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{650 if bold else 400}">{escape(str(value))}</text>'
        )

    text(34, 43, "代表构象  /  固定几何单点", 26, True)
    text(
        34,
        76,
        f"气相 · 相对能 (kJ/mol) · 各列按本次选集独立归零 · 条长共用刻度，范围 0 至 {peak:.6g}",
        17,
    )
    text(34, 119, "代表  /  RDKit ID", 17, True)
    for _, label, _, x in cols:
        text(x, 119, label, 17, True)
    for i, row in enumerate(rows):
        top = 138 + 72 * i
        svg.append(f'<rect x="24" y="{top}" width="1052" height="62" rx="8" fill="#f2f6f7"/>')
        text(36, top + 38, f"#{row['rank']}  /  {row['rdkit_id']}", 19, True)
        for key, _, color, x in cols:
            value = row[key]
            width = value / peak * 256
            svg.append(f'<rect x="{x}" y="{top + 21}" width="256" height="20" fill="#dfe8eb" rx="3"/>')
            svg.append(
                f'<rect x="{x}" y="{top + 21}" width="{width:.7f}" height="20" fill="{color}" rx="3"/>'
            )
            text(x + 270, top + 37, f"{value:.6g}", 16, True)
    text(34, h - 74, "行按选择顺序排列。小能差需复核。固定几何结果不能给出热布居、全局最低或自由能。")
    text(
        34,
        h - 43,
        f"MolWeave 机理谱 · MolWeave contributors   /   RDKit {result['source_run_id']}   /   PySCF {result['run_id']}",
        14,
    )
    text(34, h - 21, ATTRIBUTION["source"], 13)
    return ("\n".join(svg) + "\n</g></svg>\n").encode()


def derived(result):
    data = {"result.json": encode(result), "comparison.csv": _csv(result["frames"])}
    if result["status"] == "success" and len(result["frames"]) > 1:
        data["comparison.svg"] = _svg(result)
    return data


def write(folder, data, *, labels=LABELS):
    entries = []
    for path, content in data.items():
        target = folder / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(content)
        label = labels[target.name]
        if path.startswith("frames/"):
            label = f"批内第 {int(path.split('/')[1])} 帧 · {label}"
        entries.append({"path": path, "label": label, "kind": target.suffix[1:], "system_id": "s1"})
    return {"files": entries}


def _readme(info, completed):
    lines = [
        "MolWeave 机理谱 · 代表构象的气相固定几何单点",
        "RDKit 来源运行 "
        + info["source_run_id"]
        + " · 代表序号（依本次选择）"
        + ", ".join(map(str, info["ranks"])),
        "每帧按批内号存放在 frames/01/ 等目录中。rank 是原代表序号，rdkit_id 是 RDKit 内部编号。",
        "geometry.xyz 保留原始 Å 坐标。input.json 是 MolWeave 单点作业描述，不能直接作为 PySCF 脚本运行。",
        "中性单重态 · PySCF 2.15.0 · RKS PBE0/def2-SVP · 3 级网格 · SCF 收敛阈值 1e-10，最多 80 轮。",
        info["rationale"],
    ]
    if completed:
        lines.extend(
            [
                f"复算记录 {info['run_id']} · {info['status']} · {info['summary']}",
                "result.json 和 comparison.csv 提供批内逐行对照。原始势能单位 kcal/mol，电子能 energy_eh 单位 Eh。",
                "各帧目录内如有 result.json 与 output.log，可核对该单点来源、收敛、能量及软件。",
            ]
        )
    else:
        lines.append("这是计算前的输入包，不含电子能结果，也未授权计算。")
    lines.extend(
        [
            *info["warnings"],
            *info["references"],
            "SHA256SUMS 检查文件是否变化，不认证实验或计算真实性。",
        ]
    )
    return ("\n".join(lines) + "\n").encode()


def archive(info, files, *, completed):
    name = "results" if completed else "inputs"
    label = info["run_id"] if completed else info["source_run_id"]
    return package(
        info,
        files,
        kind=f"{SCOPE}-{name}",
        label=f"{SCOPE}-{label}-{name}",
        description=_readme(info, completed),
    )


def package(info, files, *, kind, label, description, metadata=None):
    """A deterministic file list, attribution and checksums for both conformer workflows."""
    data = {
        **files,
        **notices(),
        **{"software/" + path: content for path, content in software_files().items()},
        "README.txt": description,
    }
    data["manifest.json"] = encode(
        {
            "kind": kind,
            **(metadata or {}),
            "version": __version__,
            "software": ATTRIBUTION,
            "source_run_id": info["source_run_id"],
            "ranks": info["ranks"],
            "run_id": info.get("run_id"),
            "status": info.get("status", "inputs"),
            "files": sorted([*data, "manifest.json", "SHA256SUMS"]),
        }
    )
    data["SHA256SUMS"] = "".join(
        f"{sha256(content).hexdigest()}  {path}\n" for path, content in sorted(data.items())
    ).encode()
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
        for path, content in data.items():
            z.writestr(path, content)
    return Response(
        out.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="MolWeave-{label}.zip"'},
    )


def section(doc, results):
    def number(value):
        return "—" if value is None else repr(value)

    for result in results:
        rid = result["run_id"]
        root = f"{SCOPE}/{rid}/"
        doc.line(f"代表构象复算 · PBE0/def2-SVP · {rid}", "h3")
        doc.line(
            f"RDKit 原运行 {result['source_run_id']} · {result['source_recorded_at']}。PySCF 批次 {result['recorded_at']}。"
        )
        doc.line("气相 RKS 单点，电荷 0，单重态，3 级积分网格，SCF 阈值 1e-10，至多 80 轮。")
        doc.line(result["rationale"])
        doc.line(result["summary"], "aside")
        doc.table(
            [
                "批内号",
                "代表序号",
                "RDKit ID",
                "状态",
                "MMFF94s (kcal/mol)",
                "PBE0 (Eh)",
                "相对势能 (kJ/mol)",
                "相对电子能 (kJ/mol)",
            ],
            [
                [
                    r["position"],
                    r["rank"],
                    r["rdkit_id"],
                    r["message"],
                    *[number(r[k]) for k in COLUMNS[4:8]],
                ]
                for r in result["frames"]
            ],
        )
        if result["status"] == "success" and len(result["frames"]) > 1:
            doc.figure(
                {
                    "title": "所选代表构象的两种相对能",
                    "path": root + "comparison.svg",
                    "caption": "条长按同一刻度显示。原始值可查 CSV。",
                }
            )
        doc.items(result["warnings"])
        doc.links(
            [(root + file, LABELS[file]) for file in ("source.json", "result.json", "comparison.csv")]
        )
        doc.items(result["references"])
