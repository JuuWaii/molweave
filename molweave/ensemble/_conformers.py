"""Validated, consent-gated by the caller, isolated ETKDGv3/MMFF94s runs."""

from __future__ import annotations

import io
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from rdkit import Chem, rdBase
from rdkit.Chem import rdMolTransforms

from ..visual.output import Output
from . import _plots, _sample
from ._common import fit, selected_structure, value, vmd, xyz

METHOD = "ETKDGv3 + MMFF94s"
BASIS = "分子力场，无轨道基组"
RMS_TOL = 0.35  # Å
ENERGY_TOL = 0.10  # kcal/mol


def _validate(project, plan):
    if (
        not isinstance(project, dict)
        or not isinstance(plan, dict)
        or plan.get("id") != "rdkit-conformers"
        or plan.get("ready") is not True
        or plan.get("engines") != ["rdkit"]
        or plan.get("method") != METHOD
        or plan.get("basis") != BASIS
        or plan.get("system_ids") != ["s1"]
        or len(project.get("systems", [])) != 1
        or len(project.get("structures", [])) != 1
    ):
        raise ValueError("请选择已准备完整单分子结构的 ETKDGv3 + MMFF94s 构象筛查方案。")
    system, st, elements = selected_structure(project, plan, "s1")
    mol = _sample.validated_molecule(system)
    if str(project.get("solvent", "")).strip().casefold() not in {
        "",
        "气相",
        "真空",
        "无",
        "无溶剂",
        "gas",
        "vacuum",
        "gas phase",
        "none",
    } or plan.get("solvent_model"):
        raise ValueError("本次力场筛查不含溶剂，请选择无溶剂条件。")
    bonds = sorted(
        [*sorted((b.GetBeginAtomIdx() + 1, b.GetEndAtomIdx() + 1)), b.GetBondTypeAsDouble()]
        for b in mol.GetBonds()
    )
    if (
        type(st.get("charge")) is not int
        or st["charge"] != 0
        or type(st.get("multiplicity")) is not int
        or st["multiplicity"] != 1
        or st.get("fragments")
        or st.get("bonds") != bonds
        or [a.GetSymbol() for a in mol.GetAtoms()] != elements
        or st.get("role") != system.get("role", "primary")
    ):
        raise ValueError("已准备结构的原子、键、片段或电子态与输入不匹配，请重新准备结构。")
    positions = np.array([[a[k] for k in "xyz"] for a in st["atoms"]])
    distances = np.linalg.norm(positions[:, None] - positions, axis=2)
    if np.any(distances[np.triu_indices(len(elements), k=1)] < 0.35):
        raise ValueError("已准备结构存在重叠原子，请核对坐标。")
    if not _sample.stereo_matches(mol, _conformer(positions)):
        raise ValueError("已准备结构与 SMILES 立体化学不符，请重新准备。")
    return system["text"].strip(), mol, elements, bonds


def _conformer(positions):
    conf = Chem.Conformer(len(positions))
    for i, position in enumerate(positions):
        conf.SetAtomPosition(i, position.tolist())
    conf.Set3D(True)
    return conf


def _worker(text, folder, timeout):
    """Hard timeout also bounds time spent in native RDKit code."""
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE") if k in os.environ}
    for key in ("TMP", "TEMP", "TMPDIR", "HOME", "USERPROFILE"):
        env[key] = str(folder.resolve())
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        env[key] = "1"
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(_sample.__file__).resolve())],
            cwd=folder,
            env=env,
            input=text.encode("ascii"),
            timeout=timeout,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        response = json.loads(proc.stdout)
        if response["version"] != rdBase.rdkitVersion:
            raise RuntimeError("内置 RDKit 与工作台版本不一致，请检查安装。")
        return response["samples"]
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("RDKit 构象采样或优化超时，已终止，未保留结果。") from exc
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("内置 RDKit 未能完成构象生成或优化，请检查结构和本地依赖。") from exc


def _rank(samples, elements):
    if not 1 <= len(samples) <= _sample.COUNT:
        raise RuntimeError("构象采样数量异常，未生成结果。")
    valid = []
    for row in samples:
        if row["status"] != "ok" or row["code"] != 0:
            continue
        pos = np.array(row["xyz"], dtype=float)
        if (
            pos.shape != (len(elements), 3)
            or not np.isfinite(pos).all()
            or np.max(abs(pos)) > 1e5
            or not math.isfinite(row["energy"])
        ):
            raise RuntimeError("RDKit 返回异常能量或坐标。")
        valid.append(row)
    if not valid:
        raise RuntimeError("没有同时通过 MMFF94s 收敛、有限值和立体化学校验的构象。")
    valid.sort(key=lambda s: (s["energy"], s["id"]))
    heavy = np.array(elements) != "H"
    representatives = []
    for row in valid:
        row["delta"] = row["energy"] - valid[0]["energy"]
        if not representatives:
            row["aligned"], row["rmsd"] = np.asarray(row["xyz"]), 0.0
        else:
            row["aligned"], row["rmsd"] = fit(np.asarray(row["xyz"]), valid[0]["aligned"], heavy)
        for other in representatives:
            if row["energy"] - other["energy"] > ENERGY_TOL:
                continue
            _, deviation = fit(row["aligned"], other["aligned"], heavy)
            if deviation <= RMS_TOL:
                row.update(rank=other["rank"], duplicate=True, distance=deviation)
                break
        else:
            row.update(rank=len(representatives) + 1, duplicate=False, distance=0.0)
            representatives.append(row)
    return valid, representatives


def _torsion(mol):
    """First non-ring heavy-atom single bond with non-terminal, non-linear ends."""
    for bond in mol.GetBonds():
        if bond.IsInRing() or bond.GetBondType() != Chem.BondType.SINGLE:
            continue
        b, c = bond.GetBeginAtom(), bond.GetEndAtom()
        if any(atom.GetHybridization() == Chem.HybridizationType.SP for atom in (b, c)):
            continue
        pair = (b.GetIdx(), c.GetIdx())
        neighbors = [
            sorted(
                n.GetIdx()
                for n in atom.GetNeighbors()
                if n.GetIdx() not in pair and n.GetAtomicNum() > 1
            )
            for atom in (b, c)
        ]
        if all(neighbors):
            return (neighbors[0][0], *pair, neighbors[1][0])
    return None


def _export(out, mol, elements, bonds, samples, reps):
    sid, stem = "s1", "s1-conformers"
    torsion = _torsion(mol)
    label = "-".join(str(i + 1) for i in torsion) if torsion else None
    stream = io.StringIO()
    writer = Chem.SDWriter(stream)
    frames = []
    for rep in reps:
        conf = _conformer(rep["aligned"])
        item = Chem.Mol(mol)
        item.AddConformer(conf, assignId=True)
        rank = rep["rank"]
        item.SetProp("_Name", f"MolWeave representative {rank}")
        item.SetIntProp("Representative_rank", rank)
        item.SetIntProp("RDKit_conformer_id", rep["id"])
        item.SetDoubleProp("MMFF94s_kcal_mol", rep["energy"])
        item.SetDoubleProp("Relative_kcal_mol", rep["delta"])
        if torsion:
            angle = rdMolTransforms.GetDihedralDeg(conf, *torsion)
            if math.isfinite(angle):
                rep["angle"] = angle
                item.SetDoubleProp(f"Dihedral_{label}_deg", angle)
        writer.write(item)
        title = f"Representative {rank} MMFF94s relative {rep['delta']:.8f} kcal/mol"
        frames.append(xyz(elements, rep["aligned"], title))
    writer.close()
    out.add(sid, stem + ".sdf", "代表构象、键表及 MMFF94s 势能", stream.getvalue())
    out.add(sid, stem + ".xyz", "按相对势能排序的代表构象", "".join(frames))
    out.add(sid, stem + "-lowest.xyz", "本次最低势能构象", frames[0])
    out.add(sid, stem + "-view.tcl", "VMD 代表构象浏览", vmd(stem + ".xyz", elements, len(reps), bonds))
    out.table(
        sid,
        stem,
        "代表构象与相对势能",
        ["rank", "rdkit_id", "MMFF94s_kcal_mol", "relative_kcal_mol", "heavy_RMSD_to_rank1_A"]
        + ([f"dihedral_{label}_deg"] if torsion else []),
        (
            [r["rank"], r["id"], r["energy"], r["delta"], r["rmsd"]]
            + ([r.get("angle")] if torsion else [])
            for r in reps
        ),
    )
    out.table(
        sid,
        stem + "-audit",
        "各嵌入构象的收敛与归并记录",
        [
            "rdkit_id",
            "mmff_code",
            "status",
            "MMFF94s_kcal_mol",
            "relative_kcal_mol",
            "representative_rank",
            "duplicate",
            "heavy_RMSD_to_representative_A",
        ],
        (
            [
                r["id"],
                r["code"],
                r["status"],
                r.get("energy"),
                r.get("delta"),
                r.get("rank"),
                r.get("duplicate"),
                r.get("distance"),
            ]
            for r in samples
        ),
    )
    if label and all("angle" in r for r in reps):
        angles = "、".join(f"{r['angle']:.1f}°" for r in reps[:4])
        info = f"按势能排序，前 {min(4, len(reps))} 个代表的 {label} 二面角为 {angles}。"
        if Chem.MolToSmiles(Chem.RemoveHs(mol)) == "CCCC":
            info += "正丁烷中，接近 ±180° 为反式，接近 ±60° 为旁式。"
        return info, label
    return "", None


def run_calculation(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    engine: str = "rdkit",
    inputs: list[Path],
    timeout: int = 300,
) -> dict:
    """Only the selected RDKit route, with no browser-supplied files or executable."""
    if engine != "rdkit" or inputs != [] or type(timeout) is not int or not 1 <= timeout <= 300:
        raise ValueError("仅接受内置 rdkit、空输入文件列表和 1–300 秒超时。")
    text, mol, elements, bonds = _validate(project, plan)
    out = Output(out_dir)
    samples = _worker(text, Path(out_dir), timeout)
    valid, reps = _rank(samples, elements)
    angles, torsion = _export(out, mol, elements, bonds, samples, reps)
    minimum, span = reps[0]["energy"], reps[-1]["delta"]
    converged = sum(row["code"] == 0 for row in samples)
    caption = (
        f"RDKit {rdBase.rdkitVersion}，ETKDGv3 种子 {_sample.SEED}，单线程，目标 {_sample.COUNT} 个，"
        f"每个最多 {_sample.EMBED_TRIES} 次嵌入尝试，MMFF94s 最多 {_sample.MMFF_STEPS} 步。"
        f"按势能升序，重原子等权刚体对齐 RMSD ≤ {RMS_TOL} Å 且势能差 ≤ {ENERGY_TOL:.2f} kcal/mol 时归并。"
    )
    if torsion and len(reps) <= 5:
        caption += (
            f"下方为 {torsion} 二面角示意，沿中间键观察。青色指向近端取代原子，橙色指向远端取代原子。"
        )
    summary = (
        f"嵌入 {len(samples)} 个，优化收敛 {converged} 个，校验通过 {len(valid)} 个，"
        f"归并重复项 {len(valid) - len(reps)} 个，保留 {len(reps)} 个代表构象。"
        f"本次最低 MMFF94s 势能 {minimum:.5f} kcal/mol。"
    )
    if len(reps) > 1:
        summary += (
            f"第二个代表高 {reps[1]['delta']:.5f} kcal/mol，代表构象的势能跨度为 {span:.5f} kcal/mol。"
        )
    else:
        summary += "仅一个代表，无法比较不同构象的势能。"
    partial = len(valid) < _sample.COUNT
    if partial:
        out.warnings.append(
            f"有 {_sample.COUNT - len(samples)} 个未嵌入，{len(samples) - converged} 个优化失败或未收敛，"
            f"{converged - len(valid)} 个未通过坐标、能量或立体检查。仅列出通过校验的部分结果。"
        )
    out.warnings.extend(
        [
            "从原始 SMILES 重新采样，未含溶剂、电子结构或热熵修正。相对势能和采样次数不能给出自由能、平衡布居或动力学。",
            "有限采样不能保证全局最低。归并使用固定重原子编号，不交换对称原子，可能合并氢取向不同的构象或保留等价构象。",
        ]
    )
    out.figure(
        "s1",
        "s1-conformers",
        "代表构象的相对势能",
        caption,
        summary + angles + "请用相同理论水平复核候选结构和排序。",
        _plots.energies([r["delta"] for r in reps], torsion, [r.get("angle") for r in reps]),
    )
    result = {
        "engine": "rdkit",
        "system_id": "s1",
        "status": "partial" if partial else "success",
        "representative_count": len(reps),
        "method": METHOD,
        "basis": BASIS,
        "summary": summary + angles,
        "values": [
            value("实际嵌入", len(samples), "个"),
            value("优化收敛", converged, "个"),
            value("校验通过", len(valid), "个"),
            value("代表构象数", len(reps), "个"),
            value("最低 MMFF94s 势能", minimum, "kcal/mol"),
            *(
                [
                    value("第二个代表的相对势能", reps[1]["delta"], "kcal/mol"),
                    value("代表构象势能跨度", span, "kcal/mol"),
                ]
                if len(reps) > 1
                else []
            ),
        ],
        "parameters": {
            "rdkit_version": rdBase.rdkitVersion,
            "seed": _sample.SEED,
            "threads": 1,
            "requested": _sample.COUNT,
            "max_embed_attempts_per_conformer": _sample.EMBED_TRIES,
            "max_mmff_steps": _sample.MMFF_STEPS,
            "heavy_rmsd_A": RMS_TOL,
            "energy_tolerance_kcal_mol": ENERGY_TOL,
        },
        "warnings": out.warnings.copy(),
    }
    return {**out.result(), "results": [result]}
