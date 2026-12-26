"""Read-only selections, identity changes and the small portable archive. Only synthetic data."""

import csv
import io
import json
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from molweave import __version__, assistant, ensemble, neighbors
from molweave.attribution import notices, software_files
from molweave.server import create_app
from molweave.storage import Store, encode
from tests.core.test_trajectory import water
from tests.core.test_trajectory_batch import BatchDesk, source
from tests.core.test_workbench import submit

ROUTE = "/neighbors"
PREVIEW = ROUTE + "/preview"
PAGE = ROUTE + "/page"
DOWNLOAD = ROUTE + "/download"
MARKER = "PRIVATE-TEST-DO-NOT-EXPORT"


def query(p, center=24, element="O", cutoffs=None):
    row = p["results"][-1]
    rid = row["run_id"]
    raw = next(f for f in p["files"] if f["path"] == f"results/{rid}/trajectory/trajectory.xyz")
    return {
        "plan_id": p["selected_plan_id"],
        "run_id": rid,
        "system_id": row["system_id"],
        "trajectory_sha256": raw["sha256"],
        "center": center,
        "element": element,
        "cutoffs": [2.1, 2.3, 2.5] if cutoffs is None else cutoffs,
    }


def content(client, url, args):
    response = client.post(url + DOWNLOAD, json=args)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"] == 'attachment; filename="neighbors.zip"'
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert len(archive.namelist()) == len(set(archive.namelist())) and not archive.testzip()
        files = {name: archive.read(name) for name in archive.namelist()}
    return files


def rows(files, name):
    return list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))


def tree(root):
    return {
        p.relative_to(root): sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()
    }


def test_demo_three_cutoffs_original_precision_identity_swaps_and_no_job(
    service, tmp_path, monkeypatch
):
    d = BatchDesk(service)
    p = source(d)
    before = tree(tmp_path)
    args = query(p)
    assert args == {
        **d.plan,
        "run_id": p["results"][0]["run_id"],
        "system_id": "s1",
        **d.state["xtb_trajectory_example"]["neighbors"],
    }

    def forbidden(*a, **kw):
        pytest.fail("A neighbor analysis must not submit a job, invoke a model or write a project")

    with monkeypatch.context() as isolated:
        from molweave.jobs import Jobs

        for module, key in [
            (Jobs, "submit"),
            (assistant, "advise"),
            (Store, "save"),
            (Store, "transaction"),
        ]:
            isolated.setattr(module, key, forbidden)
        view = d.post(PREVIEW, args)
        use = args | {"preview_id": view["preview_id"]}
        assert set(view) == set(use) | {
            "center_element",
            "atom_count",
            "candidate_count",
            "frame_count",
            "frames",
            "summaries",
            "warnings",
        }
        assert view["center_element"] == "Li" and view["atom_count"] == 24
        assert view["frame_count"] == view["candidate_count"] == 3
        assert [r["counts"] for r in view["frames"]] == [[2, 3, 3], [2, 2, 3], [0, 2, 3]]
        assert [r["changed"] for r in view["frames"]] == [
            [False, False, False],
            [True, True, False],
            [True, True, False],
        ]
        assert [r["nearest_atom"] for r in view["frames"]] == [8, 2, 8]
        assert [r["same_count_changes"] for r in view["summaries"]] == [1, 1, 0]
        assert view["summaries"][0]["histogram"] == [
            {"count": 0, "frames": 1, "fraction": 1 / 3},
            {"count": 2, "frames": 2, "fraction": 2 / 3},
        ]
        first = d.post(PAGE, use | {"section": "frame", "frame": 1, "offset": 0})
        assert first["total"] == 3 and first["preview_id"] == use["preview_id"]
        assert [r["atom"] for r in first["rows"]] == [8, 2, 5]
        assert all(round(r["distance"], 3) == 2.1 for r in first["rows"])
        assert first["rows"][1]["distance"] < 2.1 < first["rows"][2]["distance"]
        assert first["rows"][2]["inside"] == [False, True, True]
        atoms = d.post(PAGE, use | {"section": "atoms", "offset": 0})
        assert [r["atom"] for r in atoms["rows"]] == [2, 5, 8]
        assert [r["occurrences"] for r in atoms["rows"]] == [[2, 2, 3], [1, 3, 3], [1, 2, 3]]
        assert atoms["rows"][2]["fractions"] == [1 / 3, 2 / 3, 1]
        data = content(d.c, d.url, use)
        assert content(d.c, d.url, use) == data
        assert tree(tmp_path) == before and d.c.get(d.url).json() == p
    # A separately submitted frame selection still needs its own fresh batch preview.
    d.post("/xtb/run", d.args | {"preview_id": view["preview_id"], "consent": True}, 409)
    batch = d.preview()
    assert batch["indices"] == [3, 1, 2] and batch["preview_id"] != view["preview_id"]
    assert batch["source_sha256"] == view["trajectory_sha256"]
    d.post(DOWNLOAD, args | {"preview_id": batch["preview_id"]}, 409)
    assert tree(tmp_path) == before


def test_archive_uses_original_frame_order_not_aligned_geometry_or_input_comments(service, tmp_path):
    c, base, _, data = water(service)
    data.pop("measurements")
    data["text"] = "".join(
        f"6\n{MARKER} /test/example.xyz\nO 0 0 0\nH 2 0 0\nH -2 0 0\nO 0 {y} 0\nH 0 0 3\nH 0 0 4\n"
        for y in ("2.000000000001", "2", "1.999999999999")
    )
    p = submit(c, base + "/trajectory", **data)
    assert "trajectory_sha256" not in p["results"][0]
    before = tree(tmp_path)
    args = query(p, 1, "O", [2])
    v = submit(c, base + PREVIEW, **args)
    assert v["candidate_count"] == 1
    assert [f["counts"] for f in v["frames"]] == [[0], [1], [1]]
    assert all(f["nearest_atom"] == 4 for f in v["frames"])
    files = content(c, base, {**args, "preview_id": v["preview_id"]})
    names = {
        "frames.csv",
        "atoms.csv",
        "histogram.csv",
        "members.csv",
        "neighbors.json",
        "README.txt",
        "source.json",
        "manifest.json",
        "SHA256SUMS",
    }
    extra = {**notices(), **{"software/" + name: raw for name, raw in software_files().items()}}
    assert set(files) == names | set(extra) and all(files[k] == data for k, data in extra.items())
    manifest = json.loads(files["manifest.json"])
    proof = json.loads(files["source.json"])
    assert manifest["kind"] == "neighbors" and manifest["version"] == __version__
    assert set(manifest["files"]) == set(files) and manifest["trajectory"] == proof
    assert proof["trajectory_sha256"] == sha256(data["text"].encode()).hexdigest()
    assert proof["trajectory_bytes"] == len(data["text"].encode())
    assert proof["system_id"] == args["system_id"] and proof["run_id"] == args["run_id"]
    assert proof["distance_unit"] == "Å" and proof["frame_count"] == 3
    stats = json.loads(files["neighbors.json"])
    assert stats["frames"] == v["frames"] and stats["definitions"]["index_base"] == 1
    assert [int(r["frame"]) for r in rows(files, "frames.csv")] == [1, 2, 3]
    assert [int(r["inside_1"]) for r in rows(files, "members.csv")] == [0, 1, 1]
    assert rows(files, "atoms.csv")[0]["occurrences_1"] == "2"
    assert float(rows(files, "atoms.csv")[0]["fraction_1"]) == 2 / 3
    assert [(r["count"], r["frames"]) for r in rows(files, "histogram.csv")] == [("0", "1"), ("1", "2")]
    assert sorted(files["SHA256SUMS"].decode().splitlines()) == sorted(
        f"{sha256(raw).hexdigest()}  {name}" for name, raw in files.items() if name != "SHA256SUMS"
    )
    combined = b"".join(files.values()) + json.dumps(v, ensure_ascii=False).encode()
    for hidden in (MARKER, "/test/example.xyz", p["id"], p["direction"], data["text"], "_details"):
        assert hidden.encode() not in combined
    assert v["preview_id"].encode() not in b"".join(files.values())
    args = query(p, 1, "H", [1, 2])
    other = submit(c, base + PREVIEW, **args)
    assert all(r["nearest_atom"] == 2 for r in other["frames"])
    assert other["summaries"][0]["empty_frames"] == 3
    assert tree(tmp_path) == before


def test_only_strict_parameters_and_authorized_local_session(service):
    d = BatchDesk(service)
    p = source(d)
    args = query(p)
    route = d.url + PREVIEW
    for headers in ({"Origin": "null"}, {"X-MolWeave-Token": "TEST"}, {"Sec-Fetch-Site": "cross-site"}):
        assert d.c.post(route, json=args, headers=headers).status_code == 403
    assert d.c.post(route + "?run=1", json=args).status_code == 422
    assert d.c.post(route, json=args, headers={"Authorization": MARKER}).status_code == 422
    assert d.c.post(route, json={"text": MARKER * 200}).status_code == 413
    assert d.c.get(route).status_code == 405
    for bad in [
        {"center": False},
        {"center": 1.0},
        {"center": 0},
        {"center": "1"},
        {"center": 25},
        {"element": "o"},
        {"element": "Li"},
        {"element": "Og"},
        {"element": ".O"},
        {"cutoffs": None},
        {"cutoffs": 0},
        *({"cutoffs": [x]} for x in (0, -0.1, False, True, "1.2", 1_000_001, None)),
        *({"cutoffs": x} for x in ([], [1, 1.0], [2, 1], [1, 2, 3, 4])),
        {"system_id": "s0"},
        {"trajectory_sha256": "b"},
        {"run_id": "../file"},
        *({k: MARKER} for k in ("path", "text", "api_key", "charges", "frames", "preview_id", MARKER)),
    ]:
        assert MARKER not in str(d.post(PREVIEW, args | bad, 422))
    for invalid in ("NaN", "Infinity", "-Infinity", "1e999"):
        raw = json.dumps(dict(args, cutoffs=[0])).replace("[0]", f"[{invalid}]")
        assert (
            d.c.post(route, content=raw, headers={"Content-Type": "application/json"}).status_code
            == 422
        )
    v = d.post(PREVIEW, args)
    h = args | {"preview_id": v["preview_id"]}
    page = h | {"section": "atoms", "offset": 0}
    for bad in (
        {"section": "other"},
        {"frame": None},
        {"frame": 1},
        {"offset": True},
        {"offset": -1},
        {"offset": 3},
        {"limit": 50},
        {"section": "frame"},
        {"section": "frame", "frame": False},
        {"section": "frame", "frame": 4},
    ):
        d.post(PAGE, page | bad, 422)
    d.post(DOWNLOAD, page, 422)
    d.post(DOWNLOAD, args, 422)
    assert d.c.get(d.url).json() == p


def test_source_and_selection_cannot_cross_runs_projects_revisions_or_restarts(service, tmp_path):
    d = BatchDesk(service)
    earlier = source(d)
    p = source(d, measurements=False)
    args = query(p)
    use = args | {"preview_id": d.post(PREVIEW, args)["preview_id"]}
    another = BatchDesk(service)
    other = source(another)
    another.post(PREVIEW, args, 409)
    another.post(DOWNLOAD, dict(query(other), preview_id=use["preview_id"]), 409)
    for bad in [
        {"run_id": query(earlier)["run_id"]},
        {"center": 1},
        {"element": "C"},
        {"cutoffs": [2.2]},
        {"trajectory_sha256": "1" * 64},
        {"plan_id": "other"},
        {"system_id": "s2"},
    ]:
        d.post(PAGE, use | bad | {"section": "atoms", "offset": 0}, 409)
        d.post(DOWNLOAD, use | bad, 409)
    for bad in ({"system_id": "s2"}, {"run_id": "1" * 12}, {"trajectory_sha256": "2" * 64}):
        d.post(PREVIEW, args | bad, 409)
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 4321)
    ) as c:
        c.headers["X-MolWeave-Token"] = c.get("/api/bootstrap").json()["token"]
        assert c.post(d.url + DOWNLOAD, json=use).status_code == 409
        assert submit(c, d.url + PREVIEW, **args)["frames"][2]["counts"] == [0, 2, 3]
    source(d)
    d.post(DOWNLOAD, use, 409)


def test_altered_artifacts_and_changed_origin_rejected_on_preview_and_reuse(service, tmp_path):
    d = BatchDesk(service)
    p = source(d)
    args = query(p)
    use = args | {"preview_id": d.post(PREVIEW, args)["preview_id"]}
    directory = tmp_path / p["id"]
    project_file = directory / "project.json"
    before = project_file.read_bytes()
    for suffix in (
        "trajectory/trajectory.xyz",
        "trajectory/s1-trajectory.csv",
        "trajectory/source.json",
        "trajectory/s1-trajectory-measurements.csv",
        "structures/s1/s1.xyz",
        "structures/s1/s1-original.xyz",
        "inputs/xtb/s1-xtb-job.json",
    ):
        item = next(f for f in p["files"] if f["path"].endswith(suffix))
        file = directory / "files" / item["bundle"] / item["path"]
        raw = file.read_bytes()
        file.write_bytes(raw[:-1] + b"!")
        d.post(DOWNLOAD, use, 409)
        d.post(PAGE, use | {"section": "atoms", "offset": 0}, 409)
        d.post(PREVIEW, args, 409)
        file.write_bytes(raw)
    for key, value in (
        ("status", "partial"),
        ("source", "import"),
        ("system_id", "s2"),
        ("plan_id", "other"),
        ("origin_sha256", "0" * 64),
        ("frame_count", 4),
    ):
        changed = json.loads(before)
        changed["results"][0][key] = value
        project_file.write_bytes(encode(changed))
        d.post(PREVIEW, args, 409)
        d.post(DOWNLOAD, use, 409)
    for area, key, value in (
        ("structures", "periodic", True),
        ("systems", "role", "macromolecule"),
        ("events", "statuses", ["failed"]),
        ("structures", "pbc", [True, False, False]),
    ):
        changed = json.loads(before)
        changed[area][-1][key] = value
        project_file.write_bytes(encode(changed))
        d.post(PREVIEW, args, 409)
    project_file.write_bytes(before)
    assert d.c.get(d.url).json() == p


def test_bounded_handles_and_no_recalculation_on_paging(service, monkeypatch):
    d = BatchDesk(service)
    args = query(source(d))
    views = [d.post(PREVIEW, args) for _ in range(5)]
    d.post(DOWNLOAD, args | {"preview_id": views[0]["preview_id"]}, 409)

    def forbidden(*a, **kw):
        pytest.fail("Paging reran the full trajectory")

    monkeypatch.setattr(ensemble, "neighbor_statistics", forbidden)
    for v in views[1:]:
        part = d.post(
            PAGE, args | {"preview_id": v["preview_id"], "section": "frame", "offset": 1, "frame": 3}
        )
        assert [r["atom"] for r in part["rows"]] == [5, 2]
    monkeypatch.setattr(neighbors, "monotonic", lambda: 1e18)
    d.post(DOWNLOAD, args | {"preview_id": views[-1]["preview_id"]}, 409)


@pytest.mark.parametrize("fmt,sid", [("smiles", "s1"), ("xyz", "s2")])
def test_identities_belong_to_the_selected_prepared_structure(service, fmt, sid):
    c, boot = service
    model = next(
        x
        for x in boot["examples"]
        if x["systems"][0]["format"] == fmt and len(x["systems"]) == int(sid[1])
    )
    new = submit(c, "/api/projects", **{k: v for k, v in model.items() if k != "description"})
    plan = next(item for item in new["plans"] if sid in item["system_ids"])
    url = "/api/projects/" + new["id"]
    p = submit(c, url + "/select", plan_id=plan["id"])
    st = next(s for s in p["structures"] if s["id"] == sid)
    p = submit(c, url + "/trajectory", system_id=sid, text=st["xyz"] * 2, plan_id=plan["id"])
    args = query(p, 1, "H", [1, 3])
    v = submit(c, url + PREVIEW, **args)
    assert v["system_id"] == sid and v["candidate_count"] == sum(
        a["element"] == "H" for a in st["atoms"][1:]
    )
    assert v["frames"][0]["counts"] == v["frames"][1]["counts"]
    if sid == "s2":
        assert c.post(url + PREVIEW, json=dict(args, system_id="s1")).status_code == 409
    args["preview_id"] = v["preview_id"]
    request = {**args, "frame": 2, "cutoff_index": 1}
    view = submit(c, url + ROUTE + "/structure", **request)
    assert view["system_id"] == sid and view["center_element"] == st["atoms"][0]["element"]
    assert view["entered"] == view["left"] == 0 and view["count"] == view["retained"]
    assert view["center_xyz"] == list(map(float, st["xyz"].splitlines()[2].split()[1:]))
    if sid == "s2":
        other = c.post(url + ROUTE + "/structure", json=dict(request, system_id="s1"))
        assert other.status_code == 409 and "center_xyz" not in other.text
    assert json.loads(content(c, url, args)["source.json"])["system_id"] == sid
    assert c.get(url).json() == p
