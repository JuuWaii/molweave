"""Pure counting, no engine. Check real files, a cold restart and the single-use boundary."""

import csv
import io
import json
import math
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import combinations
from threading import Event
from xml.etree import ElementTree

import pytest

from molweave import __version__, chemistry, examples, metal_spin, metal_spin_files, workflow
from molweave.consent import Previews
from molweave.models import NewProject, Selection
from molweave.storage import Store, encode
from tests.core.test_frame_project import reject, snapshot, url
from tests.core.test_instances import request, server
from tests.core.test_report_check import unpack
from tests.core.test_site_energy import _post
from tests.core.test_workbench import submit

AQUA = next(e for e in examples.EXAMPLES if e["name"] == "六水合铁(II)")
MODEL = {k: v for k, v in AQUA.items() if k != "description"}
OXYGENS = [2, 5, 8, 11, 14, 17]
IRON = {
    "center": 1,
    "donors": OXYGENS,
    "oxidation": 2,
    "closed_shell_ligands": True,
    "multiplicities": [1, 5],
}
CUSTOM = "3\r\nprivate-marker /local/path <draft>\r\nF 2.000000004 0 0\r\nCo 0 0 0\r\nF 0 2.3 0\r\n"
COBALT = dict(IRON, center=2, donors=[3, 1], multiplicities=[4, 2])


def _input(text=CUSTOM, **params):
    return {
        "name": "private-marker",
        "direction": "配合物的自旋态如何核对",
        "systems": [dict({"name": "本机模型", "text": text, "format": "xyz", "charge": 0}, **params)],
    }


def _project(data=MODEL):
    p = workflow.prepare(NewProject(**data))
    p["plans"] = chemistry.project_plans(p)
    return p


def _base(p):
    return url(p) + "/metal-spin/"


def _identity(p):
    return {"updated_at": p["updated_at"], "plan_id": p["selected_plan_id"]}


def _query(p, choice=IRON):
    return dict(
        _identity(p), source_sha256=sha256(p["systems"][0]["text"].encode()).hexdigest(), **choice
    )


def _grant(c, p, choice=IRON):
    q = _query(p, choice)
    v = submit(c, _base(p) + "preview", **q)
    return dict(q, confirmed=True, preview_id=v["preview_id"])


def _table(files, name):
    return list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))


def _verify_archive(raw, view, private):
    files = unpack(raw)
    assert len(files) == 16
    assert json.loads(files["manifest.json"])["files"] == sorted(files)
    checks = {s[66:]: s[:64] for s in files.pop("SHA256SUMS").decode().splitlines()}
    assert checks == {name: sha256(v).hexdigest() for name, v in files.items()}
    assert not any(secret.encode() in b"\n".join(files.values()) for secret in private)
    record = json.loads(files["preparation.json"])
    assert record["version"] == __version__
    assert record["kind"] == "metal-spin" and record["quantity"] == "preparation_only"
    assert record["structure_file_sha256"] == checks["structure.xyz"]
    assert all(record[k] == v for k, v in view.items() if k not in {"expires_in", "preview_id"})
    assert b"energy_eh" not in files["preparation.json"]
    svg = files["structure.svg"]
    assert b"<script" not in svg and b"href=" not in svg
    assert {
        int(g.get("data-atom")) for g in ElementTree.fromstring(svg).iter() if g.get("data-atom")
    } == set(range(1, view["structure"]["atom_count"] + 1))
    assert "未计算能量" in svg.decode() and "不认证来源" in files["README.txt"].decode()
    assert [float(r["target_s2"]) for r in _table(files, "states.csv")] == [
        x["s2"] for x in view["states"]
    ]
    assert [float(r["angle_deg"]) for r in _table(files, "angles.csv")] == [
        x["degrees"] for x in view["angles"]
    ]
    assert [float(r["distance_angstrom"]) for r in _table(files, "donors.csv")] == [
        x["distance"] for x in view["distances"]
    ]
    return files


def test_http_cold_restart_example_no_runs_or_writes(tmp_path):
    root = tmp_path / "models"
    store = Store(root)
    p = workflow.create(store, NewProject(**MODEL))
    assert [a["id"] for a in p["plans"]] == ["metal-dft", "metal-casscf"]
    assert all(not a["engines"] and not a["ready"] and a["task"] == "manual" for a in p["plans"])
    path = _base(p)
    before = snapshot(root / p["id"])
    grant = None
    for trial in range(2):
        with server(root, tmp_path / f"log-{trial}.txt") as (_, port):
            bootstrap = request(port, "/api/bootstrap")
            assert AQUA in bootstrap["examples"]
            token = bootstrap["token"]
            if trial:
                _post(port, token, path + "export", grant, 409)
            s = request(port, path + "inspect", _identity(p), token)
            assert s["example"] and s["formula"] == "FeH12O6"
            assert s["metal_index"] == 1 and s["charge"] == 2 and s["electrons"] == 84
            assert s["source_sha256"] == sha256(examples.AQUA_IRON.encode()).hexdigest()
            assert [r["index"] for r in s["atoms"] if r["eligible"]] == OXYGENS
            for i in OXYGENS:
                o, h, h2 = [[r[axis] for axis in "xyz"] for r in s["atoms"][i - 1 : i + 2]]
                assert math.dist(o, h) == pytest.approx(0.96, abs=1e-9)
                assert math.dist(o, h2) == pytest.approx(0.96, abs=1e-9)
                assert math.dist(h, h2) == pytest.approx(
                    1.92 * math.sin(math.radians(104.5 / 2)), abs=1e-9
                )
            v = request(port, path + "preview", _query(p), token)
            assert v["structure"] == s and v["selection"] == IRON and v["expires_in"] == 600
            assert v["d_electrons"] == 6 and v["ligand_charge"] == 0
            assert v["states"] == [
                {"multiplicity": 1, "spin": 0, "n_alpha": 42, "n_beta": 42, "s2": 0},
                {"multiplicity": 5, "spin": 2, "n_alpha": 44, "n_beta": 40, "s2": 6},
            ]
            assert [r["distance"] for r in v["distances"]] == [
                2.135,
                2.112,
                2.126,
                2.106,
                2.155,
                2.1025,
            ]
            assert [(r["a"], r["b"]) for r in v["angles"]] == list(combinations(OXYGENS, 2))
            assert sorted(r["degrees"] for r in v["angles"]) == [90] * 12 + [180] * 3
            grant = dict(_query(p), confirmed=True, preview_id=v["preview_id"])
            if trial:
                raw = _post(port, token, path + "export", grant, 200)
                _post(port, token, path + "export", grant, 409)
                files = _verify_archive(raw, v, [p["id"], p["direction"], token, grant["preview_id"]])
                assert files["structure.xyz"] == examples.AQUA_IRON.encode()
    assert snapshot(root / p["id"]) == before


def test_second_row_metal_odd_electrons_private_comment_and_legacy_plan(service, tmp_path, monkeypatch):
    c, _ = service
    store = Store(tmp_path)
    p = workflow.create(store, NewProject(**_input()))
    p = workflow.select(store, p, Selection(plan_id="metal-casscf"))
    p["version"] = "0.106.0"
    (tmp_path / p["id"] / "project.json").write_bytes(encode(p))
    before = snapshot(tmp_path / p["id"])
    path = _base(p)

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected network or process")

    monkeypatch.setattr("socket.create_connection", unexpected)
    monkeypatch.setattr("subprocess.Popen", unexpected)
    s = submit(c, path + "inspect", **_identity(p))
    assert s["multiplicity"] is None and not s["example"]
    assert s["metal_index"] == 2 and s["charge"] == 0 and s["electrons"] == 45
    assert "private-marker" not in str(s)
    q = _query(p, COBALT)
    v = submit(c, path + "preview", **q)
    assert v["ligand_charge"] == -2 and v["d_electrons"] == 7
    assert [r["index"] for r in v["distances"]] == [3, 1]
    assert [r["distance"] for r in v["distances"]] == [2.3, 2.000000004]
    assert v["angles"] == [{"a": 3, "b": 1, "degrees": 90}]
    assert v["states"] == [
        {"multiplicity": 4, "spin": 1.5, "n_alpha": 24, "n_beta": 21, "s2": 3.75},
        {"multiplicity": 2, "spin": 0.5, "n_alpha": 23, "n_beta": 22, "s2": 0.75},
    ]
    r = c.post(path + "export", json=dict(q, confirmed=True, preview_id=v["preview_id"]))
    assert r.status_code == 200 and "MolWeave-metal-spin.zip" in r.headers["content-disposition"]
    assert "no-store" in r.headers["cache-control"]
    files = _verify_archive(
        r.content, v, ["private-marker", "/local/path", p["id"], p["direction"], v["preview_id"]]
    )
    assert files["structure.xyz"].decode().splitlines()[2:] == CUSTOM.splitlines()[2:]
    assert s["source_sha256"] != sha256(files["structure.xyz"]).hexdigest()
    v = submit(c, path + "preview", **dict(q, closed_shell_ligands=False, multiplicities=[6, 8]))
    assert v["d_electrons"] is None
    assert snapshot(tmp_path / p["id"]) == before


def test_distance_window_collinear_same_and_opposite_nonaxis_directions():
    source = "7\n\nFe 0 0 0\nO 0 0 1.3\nO 0 0 3.5\nO 0 0 -2\nO 1.2 1.6 0\nO 1.29999 0 0\nO -3.50001 0 0"
    s = metal_spin.model(_project(_input(source, charge=2)))
    assert [a["eligible"] for a in s["atoms"]] == [False, True, True, True, True, False, False]
    choice = metal_spin.Selection(**dict(IRON, donors=[4, 5, 3, 2]))
    data = metal_spin.prepare(s, choice)
    assert [a["degrees"] for a in data["angles"]] == [90, 180, 180, 90, 90, 0]
    assert [d["index"] for d in data["distances"]] == choice.donors
    moved = "3\n\nO 1001.6 1001.2 5\nFe 1000 1000 5\nN 1000 1002 5"
    s = metal_spin.model(_project(_input(moved, charge=1)))
    data = metal_spin.prepare(
        s, metal_spin.Selection(**dict(IRON, center=2, donors=[1, 3], closed_shell_ligands=False))
    )
    assert data["angles"][0]["degrees"] == pytest.approx(math.degrees(math.acos(0.6)), abs=1e-10)
    assert data["distances"][0]["distance"] == pytest.approx(2)


def test_simplified_local_capacity_and_whole_system_parity_are_separate():
    # Removing one electron from a closed-shell ligand inventory needs review.
    iron = metal_spin.model(_project())
    for change, reason in [
        ({"oxidation": -1}, "氧化数"),
        ({"oxidation": 8}, "氧化数"),
        ({"oxidation": 3}, "奇数"),
        ({"multiplicities": [1, 7]}, "最高"),
        ({"multiplicities": [3, 3]}, "不同"),
        ({"multiplicities": [2, 4]}, "奇数"),
        ({"multiplicities": [1, 13], "closed_shell_ligands": False}, "1–11"),
    ]:
        with pytest.raises(metal_spin.Invalid, match=reason):
            metal_spin.prepare(iron, metal_spin.Selection(**dict(IRON, **change)))
    # Many electrons do not imply that tetrahedral/octahedral spin labels apply.
    for element, ox, reason in [("Zn", 0, "d¹⁰"), ("Zn", 2, "最高"), ("Sc", 4, "氧化数")]:
        xyz = f"3\n\nF 2 0 0\n{element} 0 0 0\nF -2 0 0"
        model = metal_spin.model(_project(_input(xyz)))
        with pytest.raises(metal_spin.Invalid, match=reason):
            metal_spin.prepare(
                model, metal_spin.Selection(**dict(COBALT, oxidation=ox, multiplicities=[1, 3]))
            )


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (CUSTOM.replace("Co ", "O "), "Sc–Zn"),
        (CUSTOM.replace("F 2", "Fe 2"), "Sc–Zn"),
        (CUSTOM.replace("F 2", "Na 2"), "配体仅"),
        (CUSTOM.replace("0 2.3 0", "2 0 0"), "重合"),
        (CUSTOM.replace("private-marker", "Lattice=bad"), "晶胞"),
        (CUSTOM.replace("private-marker", "units=bohr"), "单位"),
        (CUSTOM.replace("private-marker", "charge=+2"), "电子态"),
        (CUSTOM.replace("2.000000004", "NaN"), "普通 XYZ"),
        (CUSTOM.replace("2.000000004", "1e999"), "单位"),
        (CUSTOM + CUSTOM, "XYZ"),
        ("129\n\nFe 0 0 0\n" + "H 1 2 3\n" * 128, "128"),
        (CUSTOM + " " * (128 * 1024), "128 KiB"),
    ],
    ids=(
        "none",
        "multiple",
        "extra-metal",
        "overlap",
        "lattice",
        "bohr",
        "charge",
        "nan",
        "overflow",
        "frames",
        "atoms",
        "bytes",
    ),
)
def test_reject_unsupported_original_before_preparing(text, reason):
    with pytest.raises(metal_spin.Invalid, match=reason):
        metal_spin.model(_project(_input(text)))


def test_reject_unsupported_state_environment_and_ambiguous_inputs():
    for change in (
        {"charge": None},
        {"charge": 7},
        {"multiplicity": 3},
        {"role": "fragment"},
        {"format": "description"},
    ):
        case = _project(_input())
        case["systems"][0].update(change)
        with pytest.raises(metal_spin.Invalid):
            metal_spin.model(case)
    for change in (
        {"solvent": "乙醇"},
        {"solvent_model": "PCM"},
        {"systems": []},
        {"selected_plan_id": "mp2-cp"},
        {"structures": []},
    ):
        with pytest.raises(metal_spin.Invalid):
            metal_spin.model(dict(_project(), **change))
    few = metal_spin.model(_project(_input(CUSTOM.replace("2.000000004", "4.0"))))
    assert "不足" in few["warnings"][-1]
    with pytest.raises(metal_spin.Invalid, match="供体"):
        metal_spin.prepare(few, metal_spin.Selection(**COBALT))


@pytest.fixture
def aqua(service, tmp_path):
    c, _ = service
    store = Store(tmp_path)
    p = workflow.create(store, NewProject(**MODEL))
    return c, store, p


def test_no_client_results_or_bad_identity_options_and_limits(aqua):
    c, store, p = aqua
    q = _query(p)
    route = _base(p) + "preview"
    for invalid in [
        {"energy": 1},
        {"coordinates": True},
        {"electrons": 84},
        {"angles": []},
        {"center": True},
        {"center": 0},
        {"center": 2},
        {"oxidation": "2"},
        {"closed_shell_ligands": 1},
        *[
            {"donors": v}
            for v in ([], [2], [2, 2], [2, 1], [0, 2], [2, 3], [2, -1], [2, 20], OXYGENS + [3, 4, 6])
        ],
        *[{"multiplicities": v} for v in ([1], [1, 3, 5], [1.0, 5], [1, 0], [1, 4])],
    ]:
        reject(c, route, dict(q, **invalid), 422)
    reject(c, route, dict(q, updated_at="changed"))
    reject(c, route, dict(q, source_sha256="f" * 64))
    reject(c, route, dict(q, plan_id="metal-casscf"))
    assert c.post(route, json=q, headers={"X-MolWeave-Token": "invalid"}).status_code == 403
    assert c.post(route, json=q, headers={"Authorization": "private-marker"}).status_code == 422
    assert c.post(route + "?file=foo", json=q).status_code == 422
    assert c.post(route, json={"title": "s" * (24 * 1024)}).status_code == 413
    assert (
        c.post(
            route, content=b'{"center":1,"center":1}', headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    old = _grant(c, p)
    selected = workflow.select(store, p, Selection(plan_id="metal-dft"))
    reject(c, _base(p) + "export", old)
    assert _grant(c, selected)["plan_id"] == "metal-dft" and not selected["results"]


def test_one_use_revoke_expiry_different_scope_and_edit(aqua, monkeypatch):
    c, store, p = aqua
    path = _base(p)
    for change, code in [
        ({"confirmed": False}, 403),
        ({"confirmed": 1}, 422),
        ({"oxidation": 4}, 409),
        ({"center": 2}, 409),
        ({"multiplicities": [5, 1]}, 409),
        ({"donors": OXYGENS[::-1]}, 409),
        ({"closed_shell_ligands": False}, 409),
        ({"source_sha256": "e" * 64}, 409),
    ]:
        grant = _grant(c, p)
        reject(c, path + "export", dict(grant, **change), code)
        reject(c, path + "export", grant)
    other = workflow.create(store, NewProject(**MODEL))
    one, two = _grant(c, p), _grant(c, p)
    foreign = _base(other)
    reject(c, foreign + "export", {**one, **_identity(other)})
    key = {"preview_id": one["preview_id"]}
    reject(c, foreign + "revoke", key)
    assert submit(c, path + "revoke", **key) == {"revoked": True}
    reject(c, path + "export", one)
    assert c.post(path + "export", json=two).status_code == 200
    monkeypatch.setattr(Previews, "TTL", -1)
    reject(c, path + "export", _grant(c, p))


def test_recheck_both_sources_and_metadata_even_with_unchanged_revision(aqua):
    c, store, p = aqua
    path = _base(p)
    doc = store.project_dir(p["id"]) / "project.json"
    original = doc.read_bytes()
    for filename in ("s1.xyz", "s1-original.xyz"):
        item = next(f for f in p["files"] if f["path"].endswith("/" + filename))
        file = store.file(p, item)
        raw = file.read_bytes()
        live = _grant(c, p)
        file.unlink()
        reject(c, path + "export", live)
        file.write_bytes(raw.replace(b"2.135", b"2.195"))
        reject(c, path + "inspect", _identity(p))
        changed = json.loads(original)
        entry = next(f for f in changed["files"] if f["path"] == item["path"])
        entry["sha256"] = sha256(file.read_bytes()).hexdigest()
        doc.write_bytes(encode(changed))
        reject(c, path + "preview", _query(p))
        file.write_bytes(raw)
        doc.write_bytes(original)
        reject(c, path + "export", live)
    for mutate in ("system", "coordinates", "controls", "version", "same_revision"):
        live = _grant(c, p)
        changed = json.loads(original)
        if mutate == "system":
            changed["systems"][0]["text"] = examples.AQUA_IRON.replace("2.135", "2.110")
        elif mutate == "coordinates":
            changed["structures"][0]["atoms"][2]["x"] += 0.00001
        elif mutate == "controls":
            changed["plans"][0]["ready"] = True
        elif mutate == "version":
            changed["version"] = "0.999.0"
        else:
            changed["direction"] = "更改的问题"
        doc.write_bytes(encode(changed))
        reject(c, path + "export", live)
        if mutate != "same_revision":
            reject(c, path + "inspect", _identity(p))
        doc.write_bytes(original)
    assert _grant(c, p)


def test_cancel_or_damage_during_delivery(aqua, monkeypatch):
    c, store, p = aqua
    path = _base(p)
    created, go = Event(), Event()
    original = metal_spin_files.archive

    def delayed(*args):
        result = original(*args)
        created.set()
        assert go.wait(10)
        return result

    monkeypatch.setattr(metal_spin_files, "archive", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for cancel in (True, False):
            created.clear()
            go.clear()
            grant = _grant(c, p)
            future = pool.submit(c.post, path + "export", json=grant)
            try:
                assert created.wait(10)
                if cancel:
                    submit(c, path + "revoke", preview_id=grant["preview_id"])
                else:
                    item = next(f for f in p["files"] if f["path"].endswith("s1-original.xyz"))
                    store.file(p, item).unlink()
            finally:
                go.set()
            assert future.result(timeout=15).status_code == 409


def test_largest_model_and_eight_donors_retain_every_atom_and_pair():
    ligand = [
        "Br 2 0 0",
        "Br -2 0 0",
        "Br 0 2 0",
        "Br 0 -2 0",
        "Br 0 0 2",
        "Br 0 0 -2",
        "Br 2 2 0",
        "Br -2 -2 0",
    ]
    # Deliberately spread the remaining atoms. A geometry budget case, not a proposed complex.
    atoms = ligand + [f"H {5 + i} 0 0" for i in range(119)] + ["Fe 0 0 0"]
    xyz = "128\n\n" + "\n".join(atoms) + "\n"
    s = metal_spin.model(_project(_input(xyz, charge=1)))
    picked = metal_spin.Selection(**dict(IRON, center=128, donors=list(range(8, 0, -1))))
    data = metal_spin.prepare(s, picked)
    assert len(data["angles"]) == 28 and data["angles"][0] == {"a": 8, "b": 7, "degrees": 180}
    assert [d["index"] for d in data["distances"]] == picked.donors
    raw = metal_spin_files.archive(data, xyz)
    files = _verify_archive(raw, data, [])
    assert files["structure.xyz"].decode().splitlines()[2:] == atoms
    assert len(raw) < 512 * 1024
