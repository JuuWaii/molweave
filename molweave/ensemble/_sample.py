"""Bounded, single-threaded RDKit worker. Only receives a validated SMILES on stdin."""

from __future__ import annotations

import json
import math
import re
import sys

import numpy as np
from rdkit import Chem, rdBase
from rdkit.Chem import rdDistGeom, rdMolDescriptors
from rdkit.Chem import rdForceFieldHelpers as ff

SEED = 1729
COUNT = 24
EMBED_TRIES = 30
MMFF_STEPS = 500
ALLOWED = {"C", "N", "O", "F", "P", "S", "Cl", "Br", "I"}


def molecule(text):
    """Parse the same plain SMILES subset as visual, with a stricter eligibility check."""
    if not isinstance(text, str) or not 1 <= len(text) <= 512:
        raise ValueError("请使用不超过 512 字符的单个有机分子 SMILES。")
    text = text.strip()
    if (
        not text
        or not text.isascii()
        or not text.isprintable()
        or re.search(r"[\s|.*~><$]|\[[0-9]|:[0-9]+\]", text)
    ):
        raise ValueError("只支持普通单组分 SMILES，不支持同位素、原子映射或扩展语法。")
    params = Chem.SmilesParserParams()
    params.parseName = params.allowCXSMILES = False
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(text, params)
    if mol is None or not 1 <= mol.GetNumAtoms() <= 40 or len(Chem.GetMolFrags(mol)) != 1:
        raise ValueError("请核对 SMILES 语法和价态，限一个连通分子、最多 40 个重原子。")
    atoms = list(mol.GetAtoms())
    if not any(a.GetSymbol() == "C" for a in atoms) or any(
        a.GetSymbol() not in ALLOWED
        or a.GetFormalCharge()
        or a.GetNumRadicalElectrons()
        or a.GetAtomMapNum()
        or a.GetIsotope()
        for a in atoms
    ):
        raise ValueError("仅筛查常见有机分子，不接受金属、带形式电荷的原子、同位素或自由基。")
    if any(
        sum(b.GetBondType() == Chem.BondType.DOUBLE for b in a.GetBonds()) > 1 and a.GetSymbol() == "C"
        for a in atoms
    ):
        raise ValueError("当前不处理累积双键及可能的轴手性。")
    stereo = list(Chem.FindPotentialStereo(mol))
    if any(
        s.specified != Chem.StereoSpecified.Specified
        or s.type not in (Chem.StereoType.Atom_Tetrahedral, Chem.StereoType.Bond_Double)
        for s in stereo
    ) or len(re.findall("@@?", text)) != sum(
        s.type == Chem.StereoType.Atom_Tetrahedral for s in stereo
    ):
        raise ValueError("请明确且正确指定所有四面体手性和双键 E/Z 构型。")
    if rdMolDescriptors.CalcNumRotatableBonds(mol) > 10:
        raise ValueError("分子超过 10 个可旋转键，有限构象采样不适用。")
    mol = Chem.AddHs(mol)
    if mol.GetNumAtoms() > 96:
        raise ValueError("构象筛查限加氢后 96 个原子。")
    # MMFF atom typing can change aromaticity. Preserve the original graph for export.
    if ff.MMFFGetMoleculeProperties(Chem.Mol(mol), mmffVariant="MMFF94s") is None:
        raise ValueError("MMFF94s 未覆盖全部原子类型，无法进行构象筛查。")
    return mol


def validated_molecule(system):
    if (
        not isinstance(system, dict)
        or system.get("format") != "smiles"
        or type(system.get("charge")) is not int
        or system["charge"] != 0
        or type(system.get("multiplicity")) is not int
        or system["multiplicity"] != 1
        or system.get("fragments")
        or system.get("role") in ("macromolecule", "surface", "bulk", "complex", "ts")
    ):
        raise ValueError("构象筛查需单一有机 SMILES、明确的电荷 0 和多重度 1，无片段分组。")
    try:
        return molecule(system.get("text"))
    except (RuntimeError, OverflowError, TypeError) as exc:
        raise ValueError("无法解析有机分子或检查 MMFF94s 参数，请核对 SMILES。") from exc


def rdkit_ready(system: dict) -> bool:
    """Eligibility only. Does not embed coordinates, run a worker or prepare files."""
    try:
        validated_molecule(system)
        return True
    except ValueError:
        return False


def _stereo(mol):
    return {(s.type, s.centeredOn): s.descriptor for s in Chem.FindPotentialStereo(mol)}


def stereo_matches(original, conf):
    check = Chem.Mol(original)
    check.AddConformer(conf, assignId=True)
    Chem.RemoveStereochemistry(check)
    Chem.AssignStereochemistryFrom3D(check, replaceExistingTags=True)
    return _stereo(check) == _stereo(original)


def sample(text):
    original = molecule(text)
    mol = Chem.Mol(original)
    params = rdDistGeom.ETKDGv3()
    params.numThreads = 1
    params.maxIterations = EMBED_TRIES
    params.randomSeed = SEED
    params.enforceChirality = True
    params.pruneRmsThresh = -1.0
    ids = list(rdDistGeom.EmbedMultipleConfs(mol, COUNT, params))
    if not ids:
        raise RuntimeError("ETKDGv3 未生成可用构象。")
    optimized = ff.MMFFOptimizeMoleculeConfs(
        mol, numThreads=1, maxIters=MMFF_STEPS, mmffVariant="MMFF94s"
    )
    samples = []
    for cid, (code, energy) in zip(ids, optimized, strict=True):
        conf = mol.GetConformer(cid)
        xyz = conf.GetPositions()
        record = {"id": cid, "code": code}
        if code != 0:
            record["status"] = "unconverged" if code == 1 else "force_field_failed"
        elif not math.isfinite(energy) or not np.isfinite(xyz).all() or np.max(abs(xyz)) > 1e5:
            record["status"] = "nonfinite_or_out_of_range"
        elif not stereo_matches(original, conf):
            record["status"] = "stereo_mismatch"
        else:
            record.update(status="ok", xyz=xyz.tolist(), energy=energy)
        samples.append(record)
    return samples


if __name__ == "__main__":
    try:
        data = sample(sys.stdin.buffer.read(513).decode("ascii"))
        print(json.dumps({"samples": data, "version": rdBase.rdkitVersion}, allow_nan=False))
    except (ValueError, RuntimeError, OverflowError, TypeError):
        sys.exit(1)
