"""Offline CTAB conversion with checked coordinates and original byte identities."""

import hashlib
import json

import pytest
from rdkit import Chem, rdBase

from molweave import molfile
from molweave.molfile import preview_molfile, select_molfile
from molweave.visual import prepare_structure

# Hand-written water in the xy plane; a genuine planar 3D geometry is possible.
WATER = b"""
     RDKit          3D

  3  2  0  0  0  0  0  0  0  0999 V2000
    0.0000    0.0000   -0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0
    0.9572    0.0000    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0
   -0.2400    0.9270    0.0000 H   0  0  0  0  0  0  0  0  0  0  0  0
  1  2  1  0
  1  3  1  0
M  END
"""
# High precision, non-canonical atom order and a separate lithium ion.
CLUSTER = b"""
     RDKit          3D

  0  0  0  0  0  0  0  0  0  0999 V3000
M  V30 BEGIN CTAB
M  V30 COUNTS 4 2 0 0 0
M  V30 BEGIN ATOM
M  V30 1 H 0.957200000000000012 0.0 0.000 0
M  V30 2 Li -0.0000 0.00 -1.96 0 CHG=1 VAL=-1
M  V30 3 H -0.2400 9.27E-1 0 0
M  V30 4 O 0 0 0 0
M  V30 END ATOM
M  V30 BEGIN BOND
M  V30 1 1 4 1
M  V30 2 1 4 3
M  V30 END BOND
M  V30 END CTAB
M  END
"""
SEP = b"$$$$\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def reject(data, match, kind="mol"):
    info = preview_molfile(data, kind)
    assert info["record_count"] == 1 and info["valid_count"] == 0
    row = info["records"][0]
    assert not row["valid"]
    assert set(row) == {"position", "record_sha256", "valid", "error"}
    with pytest.raises(ValueError, match=match) as exc:
        select_molfile(data, kind, 1)
    assert str(exc.value) == row["error"]


def test_original_numbers_order_and_unknown_electronic_state():
    info = preview_molfile(CLUSTER, "mol")
    assert info["method"] == "molweave-ctab-xyz-v1"
    assert info["rdkit_version"] == rdBase.rdkitVersion
    assert info["record_count"] == info["valid_count"] == 1
    assert info["file_sha256"] == sha(CLUSTER)
    assert info["file_bytes"] == len(CLUSTER)
    (row,) = info["records"]
    assert row["version"] == "V3000"
    assert row["record_sha256"] == sha(CLUSTER)
    assert row["fragment_count"] == 2 and row["atom_count"] == 4 and row["bond_count"] == 2
    assert row["formal_charge"] == 1 and row["formula"] == "H2LiO" and row["hydrogen_count"] == 2
    assert "自旋" in "".join(row["warnings"]) and "仅供参考" in "".join(row["warnings"])
    assert "xyz" not in row and "xyz" not in info
    selected = select_molfile(CLUSTER, "mol", 1)
    assert selected["record"] == row
    xyz = selected["xyz"]
    assert xyz == (
        "4\nMolWeave XYZ (Angstrom)\nH 0.957200000000000012 0.0 0.000\n"
        "Li -0.0000 0.00 -1.96\nH -0.2400 9.27E-1 0\nO 0 0 0\n"
    )
    assert sha(xyz.encode()) == row["xyz_sha256"]
    prepared = prepare_structure({"id": "s1", "format": "xyz", "text": xyz})
    assert prepared["original"] == xyz and prepared["formula"] == row["formula"]
    assert prepared["charge"] is None and prepared["multiplicity"] is None
    assert [a["element"] for a in prepared["atoms"]] == ["H", "Li", "H", "O"]


def test_raw_record_numbers_binary_fields_titles_and_no_log_echo(capfd):
    secret = b"not-a-path<script>private</script>"
    prefix = b"\xff\x00" + secret
    good = WATER.replace(b"\n\n", b"\n" + prefix + b"\n", 1)
    good = (prefix + good + ">  <中文>\n".encode() + b"\x00\xff" + secret + b" $$$$\n\n").replace(
        b"\n", b"\r\n"
    )
    bad = WATER.replace(b" O ", b" * ").replace(b"M  END", secret + b"\nM  END")
    data = bad + SEP + SEP + good + b"$$$$\r\n" + CLUSTER + b"$$$$"
    info = preview_molfile(data, "sdf")
    assert info["file_sha256"] == sha(data) and info["record_count"] == 4 and info["valid_count"] == 2
    rows = info["records"]
    assert [r["position"] for r in rows] == [1, 2, 3, 4]
    assert [r["valid"] for r in rows] == [False, False, True, True]
    assert [r["record_sha256"] for r in rows] == list(map(sha, [bad, b"", good, CLUSTER]))
    with pytest.raises(ValueError) as exc:
        select_molfile(data, "sdf", 1)
    selected = select_molfile(data, "sdf", 3)
    assert selected["record"] == rows[2] and selected["file_sha256"] == sha(data)
    assert selected["xyz"] == select_molfile(WATER, "mol", 1)["xyz"]
    assert "O 0.0000 0.0000 -0.0000\n" in selected["xyz"]
    assert select_molfile(data, "sdf", 4)["record"] == rows[3]
    out, err = capfd.readouterr()
    response = json.dumps([info, selected, str(exc.value)], allow_nan=False) + out + err
    assert "private" not in response and "not-a-path" not in response
    assert "RDKit" not in selected["xyz"] and "script" not in selected["xyz"]


def test_distinct_file_record_and_xyz_digests():
    tagged = CLUSTER + b">  <tag>\nanything\n\n"
    records = preview_molfile(CLUSTER + SEP + tagged + SEP, "sdf")["records"]
    assert records[0]["xyz_sha256"] == records[1]["xyz_sha256"]
    assert records[0]["record_sha256"] != records[1]["record_sha256"]
    changed = CLUSTER.replace(b"0.957200000000000012", b"0.957200000000000011")
    assert records[0]["xyz_sha256"] != select_molfile(changed, "mol", 1)["record"]["xyz_sha256"]


def test_truncated_sdf_does_not_invalidate_the_first_record():
    data = WATER + SEP + CLUSTER
    info = preview_molfile(data, "sdf")
    assert info["valid_count"] == 1 and info["record_count"] == 2
    assert select_molfile(data, "sdf", 1)["record"]["formula"] == "H2O"
    assert info["records"][1]["record_sha256"] == sha(CLUSTER)
    with pytest.raises(ValueError, match="截断"):
        select_molfile(data, "sdf", 2)
    reject(WATER + CLUSTER + SEP, "分隔", "sdf")
    reject(WATER + CLUSTER, "MOL")
    reject(WATER.replace(b"M  END", b""), "截断")
    reject(WATER + SEP.rstrip() + b"   \n", "截断", "sdf")


@pytest.mark.parametrize("position", [True, False, None, -1, 0, 2, "1", 1.0])
def test_no_fallback_selection(position):
    with pytest.raises(ValueError, match="序号"):
        select_molfile(WATER, "mol", position)


@pytest.mark.parametrize("smiles,formula", [("O", "H2O"), ("CCCC", "C4H10"), ("COCC", "C3H8O")])
def test_round_trip_actual_structure_sdf_and_rdkit_v3000(smiles, formula):
    st = prepare_structure({"id": "s1", "format": "smiles", "text": smiles})
    raw = st["sdf"].encode()
    mol = Chem.MolFromMolBlock(raw.removesuffix(SEP), removeHs=False, strictParsing=True)
    assert mol.GetNumAtoms() == len(st["atoms"])
    for source, kind in [(raw, "sdf"), (Chem.MolToMolBlock(mol, forceV3000=True).encode(), "mol")]:
        result = select_molfile(source, kind, 1)
        assert result["record"]["formula"] == formula
        assert result["record"]["bond_count"] == mol.GetNumBonds()
        assert result["record"]["fragment_count"] == 1
        lines = result["xyz"].splitlines()[2:]
        assert [line.split()[0] for line in lines] == [a.GetSymbol() for a in mol.GetAtoms()]
        for i, line in enumerate(lines):
            assert list(map(float, line.split()[1:])) == pytest.approx(
                list(mol.GetConformer().GetAtomPosition(i)), abs=1e-12, rel=0
            )


def test_real_butane_representative_sdf(tmp_path):
    from molweave.ensemble import run_calculation

    system = {
        "id": "s1",
        "role": "primary",
        "text": "CCCC",
        "format": "smiles",
        "charge": 0,
        "multiplicity": 1,
        "fragments": [],
    }
    plan = {
        "id": "rdkit-conformers",
        "ready": True,
        "system_ids": ["s1"],
        "engines": ["rdkit"],
        "method": "ETKDGv3 + MMFF94s",
        "basis": "分子力场，无轨道基组",
    }
    project = {
        "systems": [system],
        "structures": [prepare_structure(system)],
        "selected_plan_id": plan["id"],
    }
    run_calculation(project, plan, tmp_path, engine="rdkit", inputs=[])
    data = (tmp_path / "s1-conformers.sdf").read_bytes()
    info = preview_molfile(data, "sdf")
    assert info["record_count"] == info["valid_count"] >= 2
    assert len({row["xyz_sha256"] for row in info["records"]}) == info["valid_count"]
    for row in info["records"]:
        assert row["formula"] == "C4H10" and row["hydrogen_count"] == 10
        result = select_molfile(data, "sdf", row["position"])
        assert result["record"] == row
        assert "representative" not in result["xyz"] and "MMFF" not in result["xyz"]


@pytest.mark.parametrize("v3", [False, True])
def test_salt_and_v2000_charge_encodings(v3):
    mol = Chem.MolFromSmiles("[Na+].[Cl-]")
    conf = Chem.Conformer(2)
    conf.SetAtomPosition(0, (0, 0, 0))
    conf.SetAtomPosition(1, (0, 0, 2.4))
    mol.AddConformer(conf)
    raw = Chem.MolToMolBlock(mol, forceV3000=v3).encode()
    row = select_molfile(raw, "mol", 1)["record"]
    assert row["formal_charge"] == row["bond_count"] == row["hydrogen_count"] == 0
    assert row["fragment_count"] == 2 and row["formula"] == "ClNa"
    if v3:
        return
    inline = raw.splitlines()
    inline[4] = inline[4][:36] + b"  3" + inline[4][39:]
    inline[5] = inline[5][:36] + b"  5" + inline[5][39:]
    del inline[6]
    encoded = b"\n".join(inline)
    assert select_molfile(encoded, "mol", 1)["record"]["formal_charge"] == 0
    reject(encoded.replace(b"M  END", b"M  CHG  1   1   1\nM  END"), "电荷")
    reject(raw.replace(b"M  END", b"M  CHG  1   1   1\nM  END"), "电荷")
    reject(raw.replace(b"M  CHG", b"M  ISO"), "同位素")


def test_zinc_water_explicit_v3000_coordination_bonds():
    mol = Chem.AddHs(Chem.MolFromSmiles("O->[Zn+2]<-O"))
    conf = Chem.Conformer(7)
    coords = [
        (-2, 0, 0),
        (0, 0, 0),
        (2, 0, 0),
        (-2.59, 0.75, 0),
        (-2.59, -0.75, 0),
        (2.59, 0, 0.75),
        (2.59, 0, -0.75),
    ]
    for i, pos in enumerate(coords):
        conf.SetAtomPosition(i, pos)
    mol.AddConformer(conf)
    block = Chem.MolToMolBlock(mol, forceV3000=True).encode()
    row = select_molfile(block, "mol", 1)["record"]
    assert row["formula"] == "H4O2Zn" and row["formal_charge"] == 2
    assert row["fragment_count"] == 1 and row["bond_count"] == 6
    assert "配位" in "".join(row["warnings"])


def test_dimensional_conflicts_and_planar_water():
    planar = select_molfile(WATER, "mol", 1)
    assert "平面" in "".join(planar["record"]["warnings"])
    reject(WATER.replace(b"3D", b"2D"), "2D")
    reject(WATER.replace(b"3D", b"  "), "二维")
    reject(WATER.replace(b"  1  2  1  0", b"  1  2  1  1"), "楔形键")
    reject(WATER.replace(b"  1  2  1  0", b"  1  2  1  6"), "楔形键")
    # Even if RDKit would reclassify a 2D block with nonzero z, do not import.
    reject(CLUSTER.replace(b"3D", b"2D"), "2D")
    unmarked = select_molfile(CLUSTER.replace(b"3D", b"  "), "mol", 1)
    assert "未标 3D" in "".join(unmarked["record"]["warnings"])
    wedged = CLUSTER.replace(b"1 1 4 1\n", b"1 1 4 1 CFG=1\n")
    assert "立体" in "".join(select_molfile(wedged, "mol", 1)["record"]["warnings"])
    reject(wedged.replace(b"0.00 -1.96", b"-1.96 0"), "楔形键")


@pytest.mark.parametrize(
    "old,new,match",
    [
        (b"  3  2  0", b"  4  2  0", "截断"),
        (b"  3  2  0", b"513  2  0", "512"),
        (b"  3  2  0", b"  3  2  1", "查询"),
        (b"V2000", b"V4000", "版本"),
        (b"    0.9572", b"       NaN", "坐标"),
        (b"    0.9572", b"       Inf", "坐标"),
        (b"    0.9572", b"    0.3499", "重叠"),
        (b"    0.9572", b"    0.0000", "重叠"),
        (b" O   0", b" D   0", "同位素"),
        (b" O   0", b" *   0", "查询"),
        (b" O   0", b" O   1", "同位素"),
        (b" O   0  0", b" O   0  4", "自由基"),
        (b" O   0  0", b" O   0  8", "电荷"),
        (b" O   0  0  0  0", b" O   0  0  0  1", "氢"),
        (b"  1  2  1  0", b"  1  2  5  0", "查询键"),
        (b"  1  2  1  0", b"  1  2  1  4", "立体"),
        (b"  1  2  1  0", b"  1  2  1  0  0  1", "查询"),
        (b"  1  2  1  0", b"  1  1  1  0", "同一原子"),
        (b"  1  2  1  0", b"  3  1  1  0", "重复键"),
        (b"  1  2  1  0", b"  4  2  1  0", "编号"),
        (b"  1  2  1  0", b"  0  2  1  0", "编号"),
        (b"M  END", b"M  CHG  1   4  -1\nM  END", "电荷"),
        (b"M  END", b"M  CHG  1   1   1   2   1\nM  END", "电荷"),
        (b"M  END", b"M  RAD  1   1   2\nM  END", "自由基"),
        (b"M  END", b"A    1\nalias\nM  END", "别名"),
        (b"M  END", b"M  ALS   1  1 F O\nM  END", "查询"),
        (b"M  END", b"M  STY  1   1 SRU\nM  END", "聚合物"),
        (b"0.9572", b"\x000.9572", "控制符"),
        (b"0.9572", b"1" * 1025, "1024"),
    ],
)
def test_invalid_v2000_preflight(monkeypatch, old, new, match):
    assert old in WATER
    monkeypatch.setattr(Chem, "RWMol", lambda: pytest.fail("invalid graph reached native code"))
    reject(WATER.replace(old, new, 1), match)


@pytest.mark.parametrize(
    "old,new,match",
    [
        (b"COUNTS 4 2", b"COUNTS 4 1025", "1024"),
        (b"COUNTS 4 2", b"COUNTS 513 2", "512"),
        (b"COUNTS 4 2", b"COUNTS 0 0", "512"),
        (b"COUNTS 4 2", b"COUNTS 4 7", "原子对"),
        (b"COUNTS 4 2 0", b"COUNTS 4 2 1", "结构组"),
        (b"V30 2 Li", b"V30 1 Li", "原子编号"),
        (b"V30 2 Li", b"V30 3 Li", "原子编号"),
        (b"V30 2 Li", b"V30 2 [Li,Na]", "查询"),
        (b"V30 2 1 4 3", b"V30 1 1 4 3", "键编号"),
        (b"V30 2 1 4 3", b"V30 2 1 4 0", "编号"),
        (b"V30 2 1 4 3", b"V30 2 8 4 3", "查询键"),
        (b"V30 2 1 4 3", b"V30 2 1 4 3 CFG=2", "立体"),
        (b"V30 2 1 4 3", b"V30 2 1 4 3 TOPO=1", "查询"),
        (b"CHG=1", b"CHG=1 CHG=2", "扩展"),
        (b"CHG=1", b"CHG=16", "电荷"),
        (b"CHG=1", b"CHG=1 MASS=7", "同位素"),
        (b"CHG=1", b"CHG=1 RAD=2", "自由基"),
        (b"CHG=1", b"CHG=1 HCOUNT=1", "氢"),
        (b"0 CHG=1", b"5 CHG=1", "映射"),
        (b"0 CHG=1", b"0 CHG=1 -\nM  V30", "续行"),
        (b"END CTAB", b"BEGIN SGROUP\nM  V30 END SGROUP\nM  V30 END CTAB", "扩展"),
        (b"END CTAB", b"END CTAB\nM  V30 BEGIN COLLECTION", "扩展"),
        (b"-1.96", b"NaN", "坐标"),
        (b"-1.96", b"1e999", "坐标"),
        (b"-1.96", b"1e-999", "坐标"),
        (b"-1.96", b"-100001", "坐标"),
        (b"-1.96", b"0" * 49, "坐标"),
        (b"-1.96", b"0.0", "重叠"),
    ],
)
def test_invalid_v3000_preflight(monkeypatch, old, new, match):
    assert old in CLUSTER
    monkeypatch.setattr(Chem, "RWMol", lambda: pytest.fail("invalid graph reached native code"))
    reject(CLUSTER.replace(old, new, 1), match)


@pytest.mark.parametrize("v3", [False, True])
def test_missing_hydrogen_cannot_be_suppressed_by_valence(v3):
    if v3:
        raw = CLUSTER.replace(b"COUNTS 4 2", b"COUNTS 3 1")
        raw = raw.replace(b"M  V30 3 H -0.2400 9.27E-1 0 0\n", b"")
        raw = raw.replace(b"4 O 0 0 0 0", b"3 O 0 0 0 0 VAL=1")
        raw = raw.replace(b"1 1 4 1", b"1 1 3 1").replace(b"M  V30 2 1 4 3\n", b"")
    else:
        lines = WATER.splitlines()
        lines[3] = lines[3].replace(b"  3  2", b"  2  1")
        lines[4] = lines[4][:48] + b"  1" + lines[4][51:]
        raw = b"\n".join(lines[:6] + [lines[7], lines[9]])
    reject(raw, "氢")
    data = raw + b"\n" + SEP + WATER + SEP
    info = preview_molfile(data, "sdf")
    assert info["valid_count"] == 1 and info["records"][1]["valid"]


def test_no_hydrogen_addition_stereo_embedding_or_file_reader(monkeypatch, capfd):
    from rdkit.Chem import rdDistGeom, rdForceFieldHelpers

    def unexpected(*args, **kwargs):
        pytest.fail("import cannot read an external path, change H or create new coordinates")

    for name in ("AddHs", "RemoveHs", "MolFromMolFile", "MolFromMolBlock", "SDMolSupplier"):
        monkeypatch.setattr(Chem, name, unexpected)
    monkeypatch.setattr(rdDistGeom, "EmbedMolecule", unexpected)
    monkeypatch.setattr(rdForceFieldHelpers, "UFFOptimizeMolecule", unexpected)
    assert select_molfile(WATER, "mol", 1)["record"]["atom_count"] == 3
    reject(WATER.replace(b"  1  2  1  0", b"  1  2  2  0"), "价态")
    assert capfd.readouterr() == ("", "")

    def native_failure(*args, **kwargs):
        raise RuntimeError("native details must stay private")

    monkeypatch.setattr(Chem, "SanitizeMol", native_failure)
    reject(WATER, "价态")
    assert "private" not in json.dumps(preview_molfile(WATER, "mol"))


@pytest.mark.parametrize(
    "data,kind,match",
    [
        (b"", "mol", "非空"),
        ("file.mol", "mol", "非空"),
        (bytearray(WATER), "mol", "非空"),
        (WATER, "SDF", "格式"),
        (WATER, None, "格式"),
        (WATER, [], "格式"),
        (WATER + SEP, "mol", "SDF"),
        (b" \r\n", "sdf", "没有"),
        (b"x" * (molfile.MAX_BYTES + 1), "sdf", "4 MiB"),
        (b"\n" * molfile.MAX_LINES + b"x", "sdf", "行"),
        (SEP * (molfile.MAX_RECORDS + 1), "sdf", "100"),
        (SEP * molfile.MAX_RECORDS + WATER, "sdf", "100"),
    ],
)
def test_file_limits_apply_to_preview_and_selection(data, kind, match, monkeypatch):
    monkeypatch.setattr(Chem, "RWMol", lambda: pytest.fail("file limits must apply first"))
    with pytest.raises(ValueError, match=match):
        preview_molfile(data, kind)
    with pytest.raises(ValueError, match=match):
        select_molfile(data, kind, 1)


def test_inclusive_limits_and_empty_sdf_records():
    data = SEP * (molfile.MAX_RECORDS - 1) + WATER + SEP
    info = preview_molfile(data, "sdf")
    assert info["record_count"] == molfile.MAX_RECORDS and info["valid_count"] == 1
    assert select_molfile(data, "sdf", molfile.MAX_RECORDS)["record"]["valid"]
    padded = WATER + b">  <data>\n\n" + SEP
    near_max = padded.replace(b"<data>", b"<data>\n" + b"x" * (molfile.MAX_BYTES - len(padded) - 1))
    assert len(near_max) == molfile.MAX_BYTES
    assert select_molfile(near_max, "sdf", 1)["record"]["valid"]
    lines = WATER + SEP + b"\n" * (molfile.MAX_LINES - WATER.count(b"\n") - 1)
    assert preview_molfile(lines, "sdf")["valid_count"] == 1


def test_bad_structure_line_cannot_swallow_next_valid_record():
    data = b"".join((WATER[:i] + b"\n" + SEP) for i in range(0, len(WATER) - 6, 8))
    info = preview_molfile(data + CLUSTER + SEP, "sdf")
    assert info["valid_count"] == 1 and info["records"][-1]["formula"] == "H2LiO"
    assert all(not row["valid"] for row in info["records"][:-1])


def test_lithium_v2000_charge_block_or_inline_not_inferred():
    mol = Chem.AddHs(Chem.MolFromSmiles("[Li+].O"))
    conf = Chem.Conformer(4)
    for i, pos in enumerate([(0, 0, 1.96), (0, 0, 0), (0.9572, 0, 0), (-0.24, 0.927, 0)]):
        conf.SetAtomPosition(i, pos)
    mol.AddConformer(conf)
    raw = Chem.MolToMolBlock(mol).encode()
    row = select_molfile(raw, "mol", 1)["record"]
    assert row["formal_charge"] == 1 and row["formula"] == "H2LiO"
    fields = raw.splitlines()
    fields[4] = fields[4][:36] + b"  3" + fields[4][39:]
    inline = b"\n".join(line for line in fields if not line.startswith(b"M  CHG"))
    assert select_molfile(inline, "mol", 1)["record"]["formal_charge"] == 1
    reject(inline.replace(b"M  END", b"M  CHG  1   1  -1\nM  END"), "电荷")
    reject(raw.replace(b"M  CHG  1   1   1\n", b""), "氢")


def test_signed_mass_delta_and_flat_stereochemistry():
    reject(WATER.replace(b" O   0", b" O  -1"), "同位素")
    reject(WATER.replace(b" O   0  0  0", b" O   0  0  1"), "立体")
    reject(WATER.replace(b"  3  2  0", b"  3  1  0"), "计数")
