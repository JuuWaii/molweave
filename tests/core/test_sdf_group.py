"""Local, ordinary non-biological SDF records. No names or properties become project data."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from rdkit import Chem
from rdkit.Chem.rdMolTransforms import GetDihedralDeg

from molweave import __version__, molfile, sdf_group
from molweave import molfile_import as reader
from molweave.server import create_app
from molweave.storage import Store
from tests.core.test_batches import requires_xtb
from tests.core.test_molfile_import import (
    ION,
    MOL,
    PREVIEW,
    PROPERTY,
    SECRET,
    SELECT,
    SEP,
    reject,
    select,
    sha,
    upload,
)
from tests.core.test_workbench import archive, reset_plan, submit
from tests.release.project_guards import check_sdf_group

GROUP = "/api/molfile/group"
PROJECT = "/api/molfile/project"
PLAN = {"plan_id": "xtb-gfn2"}
EXAMPLE = sdf_group.example()
FIRST = EXAMPLE.split(SEP)[0]
THREE = [3, 1, 2]
# Two transition-metal graph vertices exercise the serialized CTAB fields only.
GRAPH = b"""private
     RDKit          3D

  0  0  0  0  0  0  0  0  0  0999 V3000
M  V30 BEGIN CTAB
M  V30 COUNTS 2 1 0 0 0
M  V30 BEGIN ATOM
M  V30 1 Fe 0 0 0 0 CHG=2
M  V30 2 Fe 0 0 2.45 0 CHG=3
M  V30 END ATOM
M  V30 BEGIN BOND
M  V30 1 9 1 2
M  V30 END BOND
M  V30 END CTAB
M  END
"""


def prepare(c, raw=EXAMPLE, ids=THREE):
    v = submit(c, PREVIEW, **upload(raw))
    return v, dict(upload(raw), preview_id=v["preview_id"], file_sha256=v["file_sha256"], positions=ids)


def checked(c, raw=EXAMPLE, ids=THREE):
    view, args = prepare(c, raw, ids)
    g = submit(c, GROUP, **args)
    receipt = g["receipt"]
    del args["preview_id"]
    req = dict(
        args,
        group_id=g["group_id"],
        xyz_sha256=receipt["xyz_sha256"],
        name="构型",
        direction="GFN2-xTB 气相固定几何单点能",
        charge=0,
        multiplicity=1,
        confirmed=True,
    )
    return view, g, req


def selected(c):
    _, _, req = checked(c)
    p = submit(c, PROJECT, **req)
    path = "/api/projects/" + p["id"]
    return path, submit(c, path + "/select", **PLAN)


def analyze(p, measure=True):
    return dict(
        PLAN,
        system_id="s1",
        updated_at=p["updated_at"],
        group_sha256=p["sdf_group"]["group_sha256"],
        confirmed=True,
        measurements=[{"atoms": [1, 2, 3, 9]}] if measure else [],
    )


def batch(row):
    return dict(PLAN, source="trajectory", source_run_id=row["run_id"], indices=[2, 1, 3])


def test_synthesized_rotations_match_rdkit_and_source_positions(service, tmp_path, capfd):
    c, _ = service
    before = list(tmp_path.rglob("*"))
    response = c.get("/api/sdf-example")
    assert (
        response.content == EXAMPLE
        and "MolWeave-ethanol.sdf" in response.headers["content-disposition"]
    )
    # Include a bad record, a complete record with foreign tags and a trailing truncation.
    recs = EXAMPLE.split(SEP)[:-1]
    supplied = [b"bad\n", recs[0] + PROPERTY, recs[1], recs[2].replace(b"\n", b"\r\n")]
    data = SEP.join(supplied) + SEP + MOL
    view, g, req = checked(c, data, [4, 2, 3])
    assert view["valid_count"] == 3 and view["record_count"] == 5
    assert list(tmp_path.rglob("*")) == before
    assert g["expires_in"] == 600 and len(g["frames"]) == 3
    r = g["receipt"]
    assert r["method"] == "molweave-sdf-group-v1" and r["file_sha256"] == sha(data)
    assert r["record_count"] == 5 and r["formula"] == "C2H6O" and r["version"] == __version__
    assert r["graph_sha256"] == sha(
        json.dumps(r["graph"], separators=(",", ":"), sort_keys=True).encode()
    )
    assert r["xyz_sha256"] == sha(sdf_group.xyz_bytes(g["frames"]))
    angles = []
    for i, position in enumerate([4, 2, 3]):
        original = supplied[position - 1]
        mol = Chem.MolFromMolBlock(original.split(b"> <")[0].decode(), removeHs=False)
        assert mol is not None
        angles.append(GetDihedralDeg(mol.GetConformer(), 0, 1, 2, 8))
        frame = g["frames"][i]
        xyz = frame["xyz"]
        assert r["frames"][i] == {
            "frame": i + 1,
            "position": position,
            "version": "V2000",
            "record_sha256": sha(original),
            "xyz_sha256": sha(xyz.encode()),
        }
        for j, line in enumerate(xyz.splitlines()[2:]):
            element, *coords = line.split()
            assert element == mol.GetAtomWithIdx(j).GetSymbol()
            assert tuple(map(float, coords)) == tuple(mol.GetConformer().GetAtomPosition(j))
        assert xyz == molfile.select_molfile(data, "sdf", position)["xyz"]
    p = submit(c, PROJECT, **req)
    assert not p["selected_plan_id"] and not p["results"] and not p["literature"]
    assert p["systems"][0]["text"] == p["structures"][0]["original"] == g["frames"][0]["xyz"]
    assert p["sdf_group"] == dict(r, group_sha256=p["sdf_group"]["group_sha256"])
    assert {x["scope"] for x in p["files"]} == {"structure"}
    reject(c, req, 409, PROJECT)
    path = "/api/projects/" + p["id"]
    s = submit(c, path + "/select", **PLAN)
    q = analyze(s)
    updated = submit(c, path + "/trajectory/sdf", **q)
    reject(c, q, 409, path + "/trajectory/sdf")
    (row,) = updated["results"]
    assert row["sdf_positions"] == [4, 2, 3] and row["sdf_group_sha256"] == q["group_sha256"]
    assert row["measurements"][0]["series"] == pytest.approx(angles, abs=1e-9)
    files = archive(c, path)
    assert files["structures/sdf/frames.xyz"] == sdf_group.xyz_bytes(g["frames"])
    assert (
        files["structures/sdf/frames.xyz"]
        == files[f"results/{row['run_id']}/trajectory/trajectory.xyz"]
    )
    assert json.loads(files["structures/sdf/mapping.json"]) == p["sdf_group"]
    table = list(csv.DictReader(io.StringIO(files["structures/sdf/frames.csv"].decode())))
    assert [t["sdf_record"] for t in table] == ["4", "2", "3"]
    assert json.loads(files["manifest.json"])["sdf_frame_count"] == 3
    for report in ("report.md", "report.html"):
        assert "SDF 原条号" in files[report].decode() and sha(data).encode() in files[report]
    stdout, stderr = capfd.readouterr()
    for secret in (
        SECRET,
        view["preview_id"].encode(),
        g["group_id"].encode(),
        b"<script>",
        b"> <label>",
    ):
        assert (
            secret not in (stdout + stderr).encode()
            and secret not in json.dumps([g["frames"], g["receipt"]]).encode()
        )
        assert not any(secret in b for b in files.values())
        assert not any(secret in f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    assert len(c.get("/api/bootstrap").json()["projects"]) == 1


def test_multiformat_and_exact_tokens_through_project_and_analytics(service):
    c, _ = service
    other = ION.replace(b"-1.900000000012300", b"-2.000000000012300").replace(
        b"1 1 2 3\nM  V30 2 1 3 4", b"1 1 4 3\nM  V30 2 1 3 2"
    )
    raw = other + SEP + ION + SEP
    v, g, req = checked(c, raw, [2, 1])
    assert "Li +0.000 0 -1.900000000012300" in g["frames"][0]["xyz"]
    assert "9.27e-1" in g["frames"][1]["xyz"]
    assert g["receipt"]["formal_charge"] == 1 and g["receipt"]["fragment_count"] == 2
    p = submit(c, PROJECT, **dict(req, charge=1))
    url = "/api/projects/" + p["id"]
    s = submit(c, url + "/select", **PLAN)
    data = analyze(s, False)
    data["measurements"] = [{"atoms": [1, 3]}]
    row = submit(c, url + "/trajectory/sdf", **data)["results"][0]
    assert row["measurements"][0]["series"] == pytest.approx(
        [1.9000000000123, 2.0000000000123], abs=1e-14
    )
    assert row["sdf_positions"] == [2, 1] and v["record_count"] == 2
    # CTAB with equivalent explicit ordinary bonds compares by endpoint, not bond line number.
    normalized = Chem.MolToMolBlock(
        Chem.MolFromMolBlock(FIRST.decode(), removeHs=False), forceV3000=True
    ).encode()
    _, g, _ = checked(c, FIRST + SEP + normalized + SEP, [1, 2])
    assert [x["version"] for x in g["receipt"]["frames"]] == ["V2000", "V3000"]


@pytest.mark.parametrize(
    "one,two,reason",
    [
        (FIRST, MOL, "原子数"),
        (
            MOL,
            Chem.MolToMolBlock(
                Chem.RenumberAtoms(Chem.MolFromMolBlock(MOL.decode(), removeHs=False), [1, 0, 2])
            ).encode(),
            "元素",
        ),
        (FIRST, FIRST.replace(b"  1  4  1", b"  1  7  1").replace(b"  2  7  1", b"  2  4  1"), "连接"),
        (GRAPH, GRAPH.replace(b"9 1 2", b"9 2 1"), "配位键方向"),
        (GRAPH, GRAPH.replace(b"9 1 2", b"1 1 2"), "键级"),
        (GRAPH.replace(b"9 1 2", b"1 1 2"), GRAPH.replace(b"9 1 2", b"2 1 2"), "键级"),
        (
            GRAPH,
            GRAPH.replace(b"CHG=2", b"CHG=8").replace(b"CHG=3", b"CHG=2").replace(b"CHG=8", b"CHG=3"),
            "形式电荷",
        ),
        (
            FIRST.replace(b"  1  2  1  0", b"  1  2  1  1"),
            FIRST.replace(b"  1  2  1  0", b"  1  2  1  6"),
            "楔形",
        ),
        (ION, ION.replace(b"1 1 2 3", b"1 1 2 3 CFG=3"), "楔形"),
        (ION, ION.replace(b"COUNTS 4 2 0 0 0", b"COUNTS 4 2 0 0 1"), "手性"),
        (ION, ION.replace(b"CHG=1", b"CHG=1 VAL=-1"), "价态"),
    ],
)
def test_two_usable_records_do_not_imply_same_indexed_graph(service, one, two, reason):
    c, _ = service
    v, args = prepare(c, b"bad\n" + SEP + two + SEP + one + SEP, [3, 2])
    assert v["valid_count"] == 2
    message = reject(c, args, path=GROUP)
    assert message.startswith("原第 2 条：") and reason in message and "原第 3 条" in message
    assert submit(c, SELECT, **select(v, 2, b"bad\n" + SEP + two + SEP + one + SEP))["xyz"]
    assert c.get("/api/bootstrap").json()["projects"] == []


def test_conflicting_outer_chirality_cannot_silently_join_a_v3000_group(service):
    c, _ = service
    header = ION.splitlines()[3]
    mismatch = ION.replace(header, header[:12] + b"  1" + header[15:])
    v, args = prepare(c, ION + SEP + mismatch + SEP, [1, 2])
    assert v["valid_count"] == 2
    assert reject(c, args, path=GROUP).startswith("原第 2 条：外层手性标记")


def test_limit_of_one_hundred_with_invalid_rows_and_duplicates(service):
    c, _ = service
    data = (MOL + SEP) * 100
    _, g, _ = checked(c, data, list(range(100, 0, -1)))
    assert g["receipt"]["frame_count"] == 100 and g["frames"][-1]["position"] == 1
    assert "重复" in "".join(g["receipt"]["warnings"])
    v, args = prepare(c, MOL + SEP + b"bad\n" + SEP + MOL + SEP, [1, 2])
    assert v["valid_count"] == 2
    assert reject(c, args, path=GROUP).startswith("原第 2 条：")
    assert reject(c, dict(args, positions=[1, 4]), path=GROUP).startswith("原第 4 条：")
    for ids in ([1], [1, True], [1, 2.0], [1, 1], [0, 1], [1, 101], list(range(1, 102)), ["1", 2]):
        reject(c, dict(args, positions=ids), path=GROUP)


def test_source_bytes_selection_and_lifetime_are_session_bound(service, tmp_path, monkeypatch):
    c, _ = service
    clock = SimpleNamespace(now=1.0)
    monkeypatch.setattr(reader, "time", SimpleNamespace(monotonic=lambda: clock.now))
    before = list(tmp_path.rglob("*"))
    v, args = prepare(c)
    altered = EXAMPLE.replace(b"Teaching", SECRET)
    reject(c, dict(args, **upload(altered)), 409, GROUP)
    reject(c, dict(args, file_sha256="1" * 64), 409, GROUP)
    reject(c, dict(args, preview_id="1" * 32), 409, GROUP)
    reject(c, dict(args, kind="mol"), 422, GROUP)
    for field in ("xyz", "path", "source", "name", "receipt", "graph", "project_id"):
        reject(c, dict(args, **{field: SECRET.decode()}), 422, GROUP)
    reject(
        c,
        None,
        path=GROUP,
        content=json.dumps(args)[:-1] + ',"positions":[2,1]}',
        headers={"content-type": "application/json"},
    )
    reject(c, args, path=GROUP + "?filename=x")
    reject(c, args, path=GROUP, headers={"x-api-key": "test-value"})
    group = submit(c, GROUP, **args)

    def request(group):
        return dict(
            upload(EXAMPLE),
            file_sha256=v["file_sha256"],
            positions=THREE,
            group_id=group["group_id"],
            xyz_sha256=group["receipt"]["xyz_sha256"],
            name="示例",
            direction="气相固定几何单点",
            charge=0,
            multiplicity=1,
            confirmed=True,
        )

    req = request(group)
    for change in (
        {"positions": [1, 2, 3]},
        upload(altered),
        {"file_sha256": "0" * 64},
        {"xyz_sha256": "0" * 64},
        {"group_id": v["preview_id"]},
    ):
        reject(c, req | change, 409, PROJECT)
    for change in (
        {"confirmed": 1},
        {"charge": True},
        {"multiplicity": None},
        {"charge": 0.0},
        {"direction": " "},
        {"name": " "},
        {"charge": 1000},
        {"text": SECRET.decode()},
        {"positions": [1, 1]},
        {"multiplicity": 2},
        {"graph": group["receipt"]["graph"]},
        {"kind": "mol"},
        {"fragments": []},
    ):
        reject(c, req | change, 422, PROJECT)
    reject(c, dict(req, confirmed=False), 403, PROJECT)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as fresh:
        fresh.headers["X-MolWeave-Token"] = fresh.get("/api/bootstrap").json()["token"]
        reject(fresh, args, 409, GROUP)
        reject(fresh, req, 409, PROJECT)
    next_group = submit(c, GROUP, **args)
    reject(c, req, 409, PROJECT)
    clock.now += 600
    reject(c, args, 409, GROUP)
    reject(c, request(next_group), 409, PROJECT)
    assert list(tmp_path.rglob("*")) == before


def test_selection_digest_checked_again_on_creation(service, monkeypatch):
    c, _ = service
    _, _, req = checked(c)
    parse = reader._parse

    def mismatch(*args):
        data = parse(*args)
        data["records"][0]["warnings"].append("测试预览已变化")
        return data

    monkeypatch.setattr(reader, "_parse", mismatch)
    reject(c, req, 409, PROJECT)
    assert c.get("/api/bootstrap").json()["projects"] == []


def test_only_current_project_and_confirmed_selection_can_add_statistics(service):
    c, _ = service
    url, p = selected(c)
    url2, p2 = selected(c)
    args = analyze(p)
    assert p["sdf_group"]["xyz_sha256"] == p2["sdf_group"]["xyz_sha256"]
    assert p["sdf_group"]["group_sha256"] != p2["sdf_group"]["group_sha256"]
    reject(c, dict(args, updated_at=p2["updated_at"]), 409, url2 + "/trajectory/sdf")
    action = url + "/trajectory/sdf"
    reject(c, dict(args, confirmed=False), 403, action)
    reject(c, dict(args, updated_at="stale"), 409, action)
    reject(c, dict(args, plan_id="no-longer-selected"), 409, action)
    for change in (
        {"system_id": "s2"},
        {"confirmed": 1},
        {"measurements": [{"atoms": [1, 2]}, {"atoms": [2, 1]}]},
        {"measurements": [{"atoms": [1, 19]}]},
        {"text": "not accepted"},
        {"sdf_positions": THREE},
        {"xyz_sha256": "1" * 64},
        {"measurements": [{"atoms": [1, True]}]},
    ):
        reject(c, args | change, 422, action)
    reject(
        c,
        None,
        path=action,
        content=json.dumps(args)[:-1] + ',"confirmed":true}',
        headers={"content-type": "application/json"},
    )
    assert c.get(url).json() == p and c.get(url2).json() == p2
    plain = submit(
        c,
        url + "/trajectory",
        **PLAN,
        system_id="s1",
        text=c.get(next(f["url"] for f in p["files"] if f["path"] == "structures/sdf/frames.xyz")).text,
    )
    assert "sdf_positions" not in plain["results"][0]
    assert "sdf_positions" not in submit(c, url + "/xtb/preview", **batch(plain["results"][0]))
    reject(c, args, 409, action)
    stats = submit(c, action, **analyze(plain, False))
    row = stats["results"][-1]
    assert row["sdf_positions"] == THREE and "measurements" not in row
    q = batch(row)
    v = submit(c, url + "/xtb/preview", **q)
    assert v["sdf_positions"] == [1, 3, 2] and v["sdf_group_sha256"] == args["group_sha256"]
    reject(c, dict(q, sdf_positions=[3, 1, 2]), 422, url + "/xtb/preview")
    reject(c, q, 409, url2 + "/xtb/preview")
    reject(c, dict(q, consent=False, preview_id=v["preview_id"]), 403, url + "/xtb/run")
    assert c.get(url).json() == stats
    # Plan reset intentionally retires the old runs, while keeping the structure group.
    other = next(t["id"] for t in stats["plans"] if t["id"] != PLAN["plan_id"])
    switched = reset_plan(c, url, other)
    assert c.get(url).json() == switched and switched["sdf_group"] == p["sdf_group"]
    back = submit(c, url + "/select", **PLAN)
    reject(c, analyze(stats), 409, action)
    assert submit(c, action, **analyze(back))["results"][0]["sdf_positions"] == THREE


def test_tampered_artifacts_and_mapping_block_reopen_export_and_execution(service, tmp_path):
    c, _ = service
    url, p = selected(c)
    p = submit(c, url + "/trajectory/sdf", **analyze(p))
    store = Store(tmp_path)
    original = store.load(p["id"])
    q = batch(p["results"][0])
    direct = [
        f["url"] for f in p["files"] if f["path"].endswith(("sdf/frames.csv", "trajectory/source.json"))
    ]
    assert len(direct) == 2 and all(c.get(path).status_code == 200 for path in direct)

    def blocked():
        assert c.get(url).status_code == 409
        assert all(c.get(path).status_code == 409 for path in direct)
        reject(c, {}, 409, url + "/export")
        reject(c, q, 409, url + "/xtb/preview")
        reject(c, analyze(p), 409, url + "/trajectory/sdf")

    for suffix in (
        "sdf/frames.xyz",
        "sdf/mapping.json",
        "sdf/frames.csv",
        "trajectory/trajectory.xyz",
        "trajectory/source.json",
        "s1-original.xyz",
    ):
        f = next(x for x in p["files"] if x["path"].endswith(suffix))
        file = store.file(original, f)
        saved = file.read_bytes()
        file.write_bytes(saved + b" ")
        blocked()
        file.write_bytes(saved)
    doc = tmp_path / p["id"] / "project.json"

    def drop(x):
        x.pop("sdf_group")

    for mutation in (
        drop,
        lambda x: x["sdf_group"]["frames"][0].update(position=2),
        lambda x: x["sdf_group"]["graph"]["bonds"][0].update(order=2),
        lambda x: x["results"][0].pop("sdf_positions"),
        lambda x: x["results"][0]["sdf_positions"].reverse(),
        lambda x: x["structures"][0]["atoms"][0].update(x=1.5),
        lambda x: x["systems"][0].update(charge=2),
        lambda x: x["events"][0].update(sdf_group_sha256="0" * 64),
    ):
        changed = deepcopy(original)
        mutation(changed)
        doc.write_text(json.dumps(changed), encoding="utf-8")
        blocked()
    doc.write_text(json.dumps(original), encoding="utf-8")
    assert c.get(url).json() == p
    assert not list(tmp_path.rglob("*.zip"))


def test_native_guard_with_real_local_rdkit_report(service):
    from tests.core.test_conformer_pbe0 import sample

    d, _ = sample(service)
    current = d.read()
    bundle = archive(d.c, d.url)
    (raw,) = [v for k, v in bundle.items() if k.endswith("-conformers.sdf")]

    def request(path, payload=None, expected=200):
        response = d.c.get(path) if payload is None else d.c.post(path, json=payload)
        assert response.status_code == expected, response.text[:160]
        return response.json()

    check_sdf_group(SimpleNamespace(request=request), raw, frame=True)
    assert d.read() == current


@requires_xtb
def test_real_trajectory_subset_restored_without_engine(service, tmp_path, monkeypatch):
    from tests.core.test_batches import BatchDesk

    c, _ = service
    url, p = selected(c)
    saved = submit(c, url + "/trajectory/sdf", **analyze(p))
    cmd = batch(saved["results"][0])
    view = submit(c, url + "/xtb/preview", **cmd)
    assert view["ready"] and view["sdf_positions"] == [1, 3, 2]
    req = dict(cmd, preview_id=view["preview_id"], consent=True)
    after = BatchDesk.job(
        SimpleNamespace(c=c, url=url, post=lambda path, body: submit(c, url + path, **body)),
        "/xtb/run",
        req,
    )
    row = after["results"][-1]
    assert row["complete"] and row["sdf_positions"] == [1, 3, 2]
    reject(c, req, 409, url + "/xtb/run")
    monkeypatch.delenv("MOLWEAVE_XTB_PYTHON")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4070)
    ) as fresh:
        state = fresh.get("/api/bootstrap").json()
        fresh.headers["X-MolWeave-Token"] = state["token"]
        assert not state["capabilities"]["xtb"]["available"]
        assert fresh.get(url).json() == after
        data = archive(fresh, url)
        csv_file = next(k for k in data if k.endswith("trajectory-comparison.csv"))
        table = list(csv.DictReader(io.StringIO(data[csv_file].decode())))
        assert [(t["frame_index"], t["source_index"], t["sdf_record"]) for t in table] == [
            ("1", "2", "1"),
            ("2", "1", "3"),
            ("3", "3", "2"),
        ]
        assert [float(t["energy_eh"]) for t in table] == [v["energy_eh"] for v in row["frames"]]
        project = json.loads(data["metadata/project.json"])
        assert project["sdf_group"] == after["sdf_group"]
        assert hashlib.sha256(data["structures/sdf/frames.xyz"]).hexdigest() == row["source_sha256"]
