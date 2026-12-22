"""Batch inputs, independently checked diagnostics, and optional real tblite runs."""

import csv
import json
import math
import os
from copy import deepcopy
from hashlib import sha256

import pytest
from PIL import Image

from molweave import chemistry, compute, ensemble, visual
from molweave.examples import DIGLYME_LI, EXAMPLES


def project(source="xyz", *, custom=None):
    name = "丁烷" if source == "rdkit" else "二甘醇二甲醚与锂离子"
    p = deepcopy(next(x for x in EXAMPLES if x["name"] == name))
    s = p["systems"][0]
    s.update(id="s1", fragments=[])
    if custom is not None:
        s.update(text=custom, charge=0, role="primary")
        p.update(direction="GFN2-xTB 固定几何气相单点", name="规模边界测试")
        s["name"] = "有限模型"
    p.update(
        structures=[visual.prepare_structure(s)],
        selected_plan_id="rdkit-conformers" if source == "rdkit" else "xtb-gfn2",
    )
    p["plans"] = chemistry.propose_plans(p)
    return p


def rename(frame, header):
    lines = frame.splitlines()
    return "\n".join([lines[0], header, *lines[2:]]) + "\n"


FRAME = DIGLYME_LI.strip() + "\n"


def test_charge_precision_title_and_bom():
    p = project()
    original = deepcopy(p)
    first = rename(FRAME, 'charge=+1 multiplicity="1" ; [untrusted] $do_not_copy').replace(
        "2.64706715", "2.647067151234567D0"
    )
    second = rename(FRAME, "总电荷：＋１，自旋多重度：１")
    third = rename(FRAME, "1 1")
    text = "\ufeff" + (first + second + third).replace("\n", "\r\n")
    out = ensemble.prepare_xtb_frames(p, text=text)
    assert (
        p == original
        and out["indices"] == [1, 2, 3]
        and out["frame_count"] == out["available_count"] == 3
    )
    assert out["atom_count"] == 24 and all(
        "untrusted" not in f and "do_not_copy" not in f for f in out["frames"]
    )
    assert float(out["frames"][0].splitlines()[2].split()[1]) == 2.647067151234567
    assert "charge=1 multiplicity=1" in out["frames"][0]
    assert any("同元素" in s for s in out["warnings"]) and any("完全相同" in s for s in out["warnings"])
    assert ensemble.prepare_xtb_frames(p, text="".join(out["frames"]))["frames"] == out["frames"]


@pytest.mark.parametrize(
    "title",
    [
        "Charge=-1",
        "charge=0 multiplicity=1",
        "charge=1 charge=0",
        "total_charge: 0",
        "mult=2",
        "0 1",
        "q=+1 m=3",
        "自旋多重度：３",
        "charge=0.1",
        "charge=1.0",
        "电荷 −1",
        "uhf 1",
        "S=1",
        "Ms=0.5",
        "magmoms=2",
        "Spin 1",
        "Lattice=1",
        "Properties=species:S:1:pos:R:3",
        "pbc=F F F",
        "cell=1",
        "wrapped",
        "bohr",
        "nm",
        "units=cm",
        "triplet",
        "分数坐标",
        "开壳层",
        "晶胞",
        "a.u.",
        "\u202e",
        "q=\x00",
        "title" * 900,
    ],
)
def test_conflicting_or_nonstandard_headers(title):
    with pytest.raises(ValueError):
        ensemble.prepare_xtb_frames(project(), text=FRAME + rename(FRAME, title))


@pytest.mark.parametrize(
    "bad",
    [
        "",
        None,
        FRAME,
        FRAME * 9,
        "x" * 1_000_001,
        "\ud800",
        FRAME + FRAME.replace("24\n", "23\n", 1),
        FRAME + FRAME.rsplit("\n", 2)[0],
        FRAME + FRAME.replace("C ", "O ", 1),
        FRAME + FRAME.replace("C ", "13C ", 1),
        FRAME + FRAME.replace("2.64706715", "nan", 1),
        FRAME + FRAME.replace("2.64706715", "inf", 1),
        FRAME + FRAME.replace("2.64706715", "1d-999", 1),
        FRAME + FRAME.replace("2.64706715", "100000", 1),
        FRAME + FRAME.replace("2.64706715", "2.6 123", 1),
        FRAME + FRAME.replace(FRAME.splitlines()[2], "C 0.0 0.0 0.0", 1),
        FRAME + FRAME.replace(FRAME.splitlines()[2], "C 0.0 0.0 0.49999", 1),
    ],
)
def test_bad_frames(bad):
    with pytest.raises(ValueError):
        ensemble.prepare_xtb_frames(project(), text=bad)


def test_selection_and_state_are_rechecked():
    for target, k, bad in (
        ("systems", "charge", None),
        ("structures", "charge", 0),
        ("systems", "multiplicity", 3),
        ("structures", "multiplicity", True),
        ("structures", "periodic", True),
        ("structures", "pbc", [False, True, False]),
        ("systems", "text", FRAME + "additional input"),
        ("systems", "role", "macromolecule"),
    ):
        p = project()
        p[target][0][k] = bad
        with pytest.raises(ValueError):
            ensemble.prepare_xtb_frames(p, text=FRAME * 2)
    for kwargs in ({"indices": [2, 1]}, {"indices": []}, {"source": "rdkit"}, {"source": "url"}):
        with pytest.raises(ValueError):
            ensemble.prepare_xtb_frames(project(), text=FRAME * 2, **kwargs)
    p = project()
    p["solvent"] = "水"
    with pytest.raises(ValueError):
        ensemble.prepare_xtb_frames(p, text=FRAME * 2)


def test_original_xyz_metadata_cannot_be_overridden():
    p = project()
    s = p["systems"][0]
    s["text"] = rename(FRAME, "charge=0")
    p["structures"] = [visual.prepare_structure(s)]
    with pytest.raises(ValueError, match="原体系"):
        ensemble.prepare_xtb_frames(p, text=FRAME * 2)


def test_valid_eight_frame_selection():
    selected = ensemble.prepare_xtb_frames(project(), text=FRAME * 8)
    assert selected["frame_count"] == 8 and selected["indices"] == list(range(1, 9))


def test_total_atom_budget_inclusive():
    # Artificial coordinates for parser boundaries only, never submitted to an engine.
    frame = "256\nparser limits\n" + "".join(f"C {i * 1.5} 0 0\n" for i in range(256))
    p = project(custom=frame)
    out = ensemble.prepare_xtb_frames(p, text=frame * 4)
    assert out["frame_count"] * out["atom_count"] == 1024
    with pytest.raises(ValueError, match="1024"):
        ensemble.prepare_xtb_frames(p, text=frame * 5)


def representatives(p, folder):
    folder.mkdir()
    plan = next(x for x in p["plans"] if x["id"] == "rdkit-conformers")
    data = ensemble.run_calculation(p, plan, folder, inputs=[])
    result = data["results"][0]
    assert result["representative_count"] == 3 and result["status"] == "success"
    return (folder / "s1-conformers.xyz").read_text(encoding="utf-8")


def test_rdkit_real_representatives_order_and_limits(tmp_path):
    p = project("rdkit")
    original = deepcopy(p)
    text = representatives(p, tmp_path / "rdkit")
    default = ensemble.prepare_xtb_frames(p, text=text, source="rdkit")
    assert default["available_count"] == 3 and default["indices"] == [1, 2, 3]
    assert any("默认" in s for s in default["warnings"])
    chosen = ensemble.prepare_xtb_frames(p, text=text, source="rdkit", indices=[3, 1])
    assert chosen["indices"] == [3, 1] and chosen["frames"] == [
        default["frames"][2],
        default["frames"][0],
    ]
    assert "MMFF" not in "".join(chosen["frames"]) and "kcal" not in "".join(chosen["frames"])
    assert p == original
    for indices in (
        [],
        [1],
        [1, True],
        [1, 1],
        [3, 4],
        [1, 0],
        [1, -1],
        [1, "2"],
        (2, 1),
        list(range(1, 10)),
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_xtb_frames(p, text=text, source="rdkit", indices=indices)
    for invalid in (
        text.replace("Representative 1 ", "Representative 2 "),
        text.replace("MMFF94s", "xTB"),
        text * 2,
    ):
        with pytest.raises(ValueError):
            ensemble.prepare_xtb_frames(p, text=invalid, source="rdkit")
    # Extended synthetic filenames/headers exercise the parser only, no claims about extra conformers.
    combined = "".join(
        rename(default["frames"][0], f"Representative {i} MMFF94s relative 0.00000000 kcal/mol")
        for i in range(1, 25)
    )
    selected = ensemble.prepare_xtb_frames(p, text=combined, source="rdkit")
    assert selected["indices"] == list(range(1, 9)) and selected["available_count"] == 24
    with pytest.raises(ValueError):
        ensemble.prepare_xtb_frames(p, text=combined + text, source="rdkit")


def test_rdkit_rejects_reflected_stereocenter():
    p = project("rdkit")
    system = p["systems"][0]
    system.update(text="C[C@H](O)F", name="手性分子")
    structure = visual.prepare_structure(system)
    p.update(structures=[structure], name="手性核对")
    p["plans"] = chemistry.propose_plans(p)
    # Geometry-only parser fixtures. The mirrored frame must never reach the engine.
    first = rename(structure["xyz"], "Representative 1 MMFF94s relative 0.00000000 kcal/mol")
    reflected = [f"{a['element']} {-a['x']} {a['y']} {a['z']}" for a in structure["atoms"]]
    second = "\n".join(
        [str(len(reflected)), "Representative 2 MMFF94s relative 0.00000000 kcal/mol", *reflected]
    )
    with pytest.raises(ValueError, match="第 2 个代表与 SMILES 的立体化学不一致"):
        ensemble.prepare_xtb_frames(p, source="rdkit", text=first + second)


def synthetic():
    """Controlled numbers for testing math and rejection only. Not simulator results."""
    p = project()
    data = ensemble.prepare_xtb_frames(p, text=chemistry.xtb_batch_example())
    results = []
    for i, (frame, energy) in enumerate(
        zip(data["frames"], [-3.999, -4.0, -3.99900001], strict=True), 1
    ):
        digest = sha256(frame.encode()).hexdigest()
        forces = [[0.0, 0.0, 0.0] for _ in range(data["atom_count"])]
        forces[1] = [0.003, -0.004, 0.0]
        results.append(
            {
                "engine": "xtb",
                "frame_index": i,
                "charge": 1,
                "multiplicity": 1,
                "atom_count": 24,
                "method": "GFN2-xTB",
                "system_id": "s1",
                "basis": "内置参数化原子轨道",
                "medium": "gas",
                "status": "success",
                "converged": True,
                "electronic_temperature_k": 300,
                "xyz": frame,
                "frame_sha256": digest,
                "xyz_sha256": digest,
                "energy_eh": energy,
                "force_vectors_au": forces,
                "gradient_eh_bohr": [[-v for v in row] for row in forces],
                "max_force_atom": 2,
                "max_force_eh_bohr": 0.005,
                "rms_gradient_eh_bohr": 0.005 / math.sqrt(72),
                "versions": {"tblite": "0.8.0"},
            }
        )
    return {
        "project": p,
        "plan": chemistry.batch_xtb_plan(p),
        "frames": data["frames"],
        "source": "xyz",
        "indices": data["indices"],
        "results": results,
    }


def test_energy_force_and_traceability(tmp_path):
    args = synthetic()
    args["results"].reverse()
    args["results"][1]["warnings"] = ["分数占据"]
    before = deepcopy(args)
    out = ensemble.compare_xtb(out_dir=tmp_path, **args)
    assert before == args
    summary = out["results"][0]
    assert summary["engine"] == "xtb-batch" and summary["status"] == "success" and summary["complete"]
    assert summary["frame_count"] == summary["success_count"] == 3
    assert summary["lowest_frame"] == 2 and summary["spread_kj_mol"] == pytest.approx(2.62549964)
    assert summary["frames"][1]["relative_kj_mol"] == 0.0
    assert [r["energy_rank"] for r in summary["frames"]] == [3, 1, 2]
    assert [r["close_pair_le_1_kj_mol"] for r in summary["frames"]] == [1, 0, 1]
    assert summary["frames"][0]["closest_gap_kj_mol"] == pytest.approx(0.000026255)
    assert all(r["force_site"] == "O2" and r["max_force_eh_bohr"] == 0.005 for r in summary["frames"])
    assert all(
        any(keyword in w for w in summary["warnings"]) for keyword in ("近简并", "分数占据", "布居")
    )
    assert json.dumps(out, allow_nan=False)
    assert (tmp_path / "s1-xtb-batch-lowest.xyz").read_bytes() == args["frames"][1].encode()
    table = list(
        csv.DictReader((tmp_path / "s1-xtb-batch.csv").read_text(encoding="utf-8").splitlines())
    )
    assert len(table) == 3
    assert table[0]["frame_sha256"] == sha256(args["frames"][0].encode()).hexdigest()
    assert float(table[0]["relative_kj_mol"]) == pytest.approx(2.62549964)
    assert len(out["figures"]) == 3
    for fig in out["figures"]:
        path = tmp_path / fig["path"]
        assert path.with_suffix(".svg").is_file() and fig["analysis"]
        with Image.open(path) as img:
            assert img.size == (2880, 1680)
    chart = (tmp_path / "s1-xtb-batch.svg").read_text(encoding="utf-8")
    assert "kJ/mol" in chart and "Eh/bohr" in chart and "kcal" not in chart


def test_exact_tie_and_zero_force(tmp_path):
    args = synthetic()
    for r in args["results"]:
        zeros = [[0.0] * 3] * 24
        r.update(
            energy_eh=-10.0,
            force_vectors_au=zeros,
            gradient_eh_bohr=zeros,
            max_force_atom=1,
            max_force_eh_bohr=0.0,
            rms_gradient_eh_bohr=0.0,
        )
    out = ensemble.compare_xtb(out_dir=tmp_path, **args)
    row = out["results"][0]
    assert row["lowest_frame"] == 1 and row["spread_kj_mol"] == 0.0
    assert [r["energy_rank"] for r in row["frames"]] == [1, 1, 1]
    assert any("并列" in w for w in row["warnings"])


@pytest.mark.parametrize(
    "bad",
    [
        {"engine": "rdkit"},
        {"method": "MMFF94s"},
        {"basis": "another"},
        {"charge": 0},
        {"charge": True},
        {"multiplicity": 3},
        {"atom_count": 23},
        {"system_id": "s2"},
        {"electronic_temperature_k": 500},
        {"medium": "solvent"},
        {"converged": False},
        {"status": "partial"},
        {"status": "failed", "summary": "已超时。"},
        {"xyz": "unexpected"},
        {"xyz_sha256": "unknown"},
        {"job_label": "s1-xtb-f03"},
        {"input_sha256": "not a digest"},
        {"frame_sha256": "unknown"},
        {"energy_eh": float("nan")},
        {"energy_eh": float("inf")},
        {"energy_eh": False},
        {"energy_eh": None},
        {"gradient_eh_bohr": None},
        {"force_vectors_au": [[1.0, 2.0, 3.0]]},
        {"max_force_eh_bohr": 0.0},
        {"max_force_atom": 1},
        {"rms_gradient_eh_bohr": float("inf")},
        {"versions": {}},
    ],
)
def test_invalid_record_prevents_any_rank(tmp_path, bad):
    args = synthetic()
    args["results"][1].update(bad)
    out = ensemble.compare_xtb(out_dir=tmp_path, **args)
    row = out["results"][0]
    assert row["status"] == "failed" and row["success_count"] == 2 and not row["complete"]
    assert row["lowest_frame"] is row["spread_kj_mol"] is None
    assert all(r["relative_kj_mol"] is None and "energy_rank" not in r for r in row["frames"])
    assert row["frames"][1]["energy_eh"] is None and row["frames"][0]["energy_eh"] == -3.999
    assert not out["figures"] and [f.name for f in tmp_path.iterdir()] == ["s1-xtb-batch.csv"]
    if "summary" in bad:
        assert "超时" in row["frames"][1]["summary"]
    assert json.dumps(out, allow_nan=False)


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "all-missing",
        "extra",
        "counterfeit",
        "duplicate",
        "force-sign",
        "mixed-versions",
        "unsafe",
    ],
)
def test_invalid_result_sets(tmp_path, issue):
    args = synthetic()
    records = args["results"]
    if issue == "missing":
        records.pop()
    if issue == "all-missing":
        records.clear()
    if issue == "extra":
        records.append({"frame_index": 9})
    if issue == "counterfeit":
        records[0]["frame_index"] = True
    if issue == "duplicate":
        records.append(records[0])
    if issue == "force-sign":
        records[0]["force_vectors_au"][1][0] *= -1
    if issue == "mixed-versions":
        records[1]["versions"] = {"tblite": "0.9.0"}
    if issue == "unsafe":
        records[1].update(status="failed", summary="=cmd + injected\n/TEMP/secret")
    out = ensemble.compare_xtb(out_dir=tmp_path, **args)
    row = out["results"][0]
    assert not row["complete"] and not out["figures"] and row["lowest_frame"] is None
    assert all(r["relative_kj_mol"] is None for r in row["frames"])
    assert not list(tmp_path.glob("*.xyz"))
    assert "secret" not in json.dumps(out) and "injected" not in (
        tmp_path / "s1-xtb-batch.csv"
    ).read_text(encoding="utf-8")


def test_compare_rejects_modified_origin_and_plan(tmp_path):
    for patch in (
        {"plan": {}},
        {"source": "rdkit"},
        {"indices": [1, 2]},
        {"indices": [1, 3, 2]},
        {"frames": [FRAME] * 3},
        {"frames": []},
        {"frames": None},
    ):
        with pytest.raises(ValueError):
            ensemble.compare_xtb(out_dir=tmp_path, **{**synthetic(), **patch})
    assert not any(tmp_path.iterdir())


def test_refuse_stale_comparison_artifacts(tmp_path):
    old = tmp_path / "s1-xtb-batch-lowest.xyz"
    old.write_bytes(b"preserve existing data")
    with pytest.raises(ValueError, match="空目录"):
        ensemble.compare_xtb(out_dir=tmp_path, **synthetic())
    assert list(tmp_path.iterdir()) == [old] and old.read_bytes() == b"preserve existing data"


@pytest.mark.skipif(os.environ.get("MOLWEAVE_TEST_XTB") != "1", reason="需明确启用本机 tblite 验收")
@pytest.mark.parametrize("source", ["xyz", "rdkit"])
def test_real_xtb_batch(tmp_path, source):
    p = project(source)
    before = deepcopy(p)
    plan = chemistry.batch_xtb_plan(p)
    if source == "rdkit":
        text = representatives(p, tmp_path / "sample")
        indices = [3, 1, 2]
    else:
        text = chemistry.xtb_batch_example()
        indices = None
    data = ensemble.prepare_xtb_frames(p, text=text, source=source, indices=indices)
    raw = tmp_path / "raw"
    raw.mkdir()
    executed = compute.run_xtb_batch(p, plan, raw, frames=data["frames"], timeout=120)
    comp = tmp_path / "comparison"
    comp.mkdir()
    report = ensemble.compare_xtb(
        p,
        plan,
        comp,
        frames=data["frames"],
        results=executed["results"],
        indices=data["indices"],
        source=source,
    )
    summary = report["results"][0]
    assert summary["complete"] and summary["success_count"] == 3 and p == before
    rows = summary["frames"]
    assert [r["source_index"] for r in rows] == data["indices"]
    assert summary["lowest_frame"] == (2 if source == "rdkit" else 1)
    low = summary["lowest_frame"] - 1
    assert (comp / "s1-xtb-batch-lowest.xyz").read_bytes() == data["frames"][low].encode()
    for row, r in zip(rows, executed["results"], strict=True):
        assert row["job_label"] == r["job_label"]
        for suffix, key in (
            ("-job.json", "input_sha256"),
            (".out", "output_sha256"),
            ("-raw.json", "raw_sha256"),
        ):
            assert row[key] == sha256((raw / (r["job_label"] + suffix)).read_bytes()).hexdigest()
        assert row["energy_eh"] == r["energy_eh"] and row["max_force_eh_bohr"] == r["max_force_eh_bohr"]
        assert row["relative_kj_mol"] == pytest.approx(
            (r["energy_eh"] - rows[low]["energy_eh"]) * 2625.49964
        )
    if source == "rdkit":
        assert abs(rows[0]["relative_kj_mol"] - rows[2]["relative_kj_mol"]) < 0.01
        assert any("近简并" in w for w in report["warnings"])
        assert 2.3 < summary["spread_kj_mol"] < 2.7
    else:
        assert summary["spread_kj_mol"] == pytest.approx(17.19846, abs=0.02)
