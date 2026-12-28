"""Portable, no-engine CP2K grid contract. Use only the installed silicon example."""

import io
import json
from hashlib import sha256
from zipfile import ZipFile


def exercise(client):
    request = client.request
    demo = next(x for x in client.state["examples"] if x["name"] == "晶体硅")
    payload = {k: demo[k] for k in ("name", "direction", "solvent", "systems")}
    snapshots = []
    for plan in ("cp2k-pbe", "cp2k-pbe-d3"):
        path = "/api/projects/" + request("/api/projects", payload)["id"]
        root = path + "/cp2k/grid/"
        query = {"plan_id": plan}
        project = request(path + "/select", query)
        view = request(root + "preview", query)
        assert not view["ready"] and view["atom_count"] == 8 and view["k_mesh"] == [4, 4, 4]
        args = dict(query, preview_id=view["preview_id"])
        request(root + "run", dict(args, consent=False), expected=403)
        request(root + "run", dict(args, consent=True, cutoff=800), expected=422)
        raw = request(root + "inputs", args, filename="MolWeave-grid-inputs.zip")
        with ZipFile(io.BytesIO(raw)) as z:
            assert z.testzip() is None
            meta = json.loads(z.read("manifest.json"))
            assert meta["status"] == "not_run" and meta["source"]["plan_id"] == plan
            assert meta["files"] == sorted(z.namelist()) and "grid.json" not in z.namelist()
            for line in z.read("SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ", 1)
                assert sha256(z.read(name)).hexdigest() == digest
            for k, cut, rel in (("a", 500, 60), ("b", 650, 60), ("c", 500, 80), ("d", 650, 80)):
                text = z.read(k + "/input.inp")
                assert b"RUN_TYPE ENERGY_FORCE" in text and b"MONKHORST-PACK 4 4 4" in text
                assert (b"TYPE DFTD3" in text) == plan.endswith("-d3")
                assert f"      CUTOFF {cut}\n      REL_CUTOFF {rel}\n".encode() in text
                assert sha256(text).hexdigest() == view["inputs_sha256"][k]
        assert request(path) == project and not project.get("grid_runs")
        if tuple(map(int, client.state["version"].split(".")[:2])) >= (0, 20):
            message = send_zip(client, root, plan, raw, expected=409)
            assert "输入包" in message["error"]
            send_zip(client, root, plan, b"damaged synthetic archive", expected=409)
            send_zip(client, root, plan, raw, ticket=args["preview_id"], expected=409)
            assert request(path) == project
        snapshots.append((root, args, raw))
        if tuple(map(int, client.state["version"].split(".")[:2])) >= (0, 27):
            snapshots.append(_sampling(client, path, plan, args, project))
        if tuple(map(int, client.state["version"].split(".")[:2])) >= (0, 36):
            snapshots.append(_volume(client, path, plan, args, project, raw))
        if tuple(map(int, client.state["version"].split(".")[:2])) >= (0, 48):
            snapshots.append(_neighbors(client, path, project, args["preview_id"]))
    print("Independent CP2K PBE and PBE-D3 grid inputs and checksums OK (no engine)")
    return snapshots


def _sampling(client, path, plan, grid_args, project):
    request = client.request
    root = path + "/cp2k/kpoints/"
    view = request(root + "preview", {"plan_id": plan})
    assert not view["ready"] and view["experiment"] == "kpoints"
    assert [r["nominal_points"] for r in view["points"]] == [27, 64, 125]
    assert [r["target_spacing_inv_a"] for r in view["points"]] == [0.40, 0.32, 0.24]
    args = {"plan_id": plan, "preview_id": view["preview_id"]}
    request(root + "run", dict(args, consent=False), expected=403)
    request(root + "run", dict(args, consent=True, k_mesh=[1] * 3), expected=422)
    request(root + "inputs", grid_args, expected=409)
    raw = request(root + "inputs", args, filename="MolWeave-kpoints-inputs.zip")
    with ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None
        meta = json.loads(z.read("manifest.json"))
        assert meta["kind"] == "cp2k-kpoints-inputs" and meta["status"] == "not_run"
        assert meta["source"]["points"] == view["points"]
        assert meta["files"] == sorted(z.namelist()) and "d/input.inp" not in z.namelist()
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ", 1)
            assert sha256(z.read(name)).hexdigest() == digest
        for key, n in zip("abc", (3, 4, 5), strict=True):
            deck = z.read(f"{key}/input.inp")
            assert deck == view["decks"][key].encode("ascii")
            assert f"SCHEME MONKHORST-PACK {n} {n} {n}".encode() in deck
            assert b"CUTOFF 500\n      REL_CUTOFF 60\n" in deck
            assert (b"TYPE DFTD3" in deck) == plan.endswith("-d3")
            assert sha256(deck).hexdigest() == view["inputs_sha256"][key]
    send_zip(client, root, plan, raw, expected=409)
    assert request(path) == project and not project.get("kpoint_runs")
    print(f"Independent CP2K k-point series {plan} inputs and checksums OK (no engine)")
    return root, args, raw


def _volume(client, path, plan, grid_args, project, grid_archive):
    request = client.request
    root = path + "/cp2k/volume/"
    view = request(root + "preview", {"plan_id": plan})
    assert not view["ready"] and view["experiment"] == "volume" and view["timeout"] == 2100
    assert [r["volume_percent"] for r in view["points"]] == list(range(94, 107, 2))
    args = {"plan_id": plan, "preview_id": view["preview_id"]}
    request(root + "run", dict(args, consent=False), expected=403)
    request(root + "run", dict(args, consent=True, scale=1), expected=422)
    request(root + "inputs", grid_args, expected=409)
    raw = request(root + "inputs", args, filename="MolWeave-volume-inputs.zip")
    with ZipFile(io.BytesIO(raw)) as z, ZipFile(io.BytesIO(grid_archive)) as grid:
        assert z.testzip() is None
        meta = json.loads(z.read("manifest.json"))
        assert meta["kind"] == "cp2k-volume-inputs" and meta["status"] == "not_run"
        assert meta["source"]["points"] == view["points"] and meta["files"] == sorted(z.namelist())
        assert z.read("d/input.inp") == grid.read("a/input.inp").replace(b"_a\n", b"\n", 1)
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ", 1)
            assert sha256(z.read(name)).hexdigest() == digest
        for key, row in zip("abcdefg", view["points"], strict=True):
            deck = z.read(f"{key}/input.inp")
            assert deck == view["decks"][key].encode("ascii")
            assert sha256(deck).hexdigest() == view["inputs_sha256"][key]
            assert b"MONKHORST-PACK 4 4 4" in deck and row["k_mesh"] == [4] * 3
            assert b"CUTOFF 500\n      REL_CUTOFF 60\n" in deck
            assert (b"TYPE DFTD3" in deck) == plan.endswith("-d3")
            assert abs(row["volume_a3"] - (5.43**3) * row["volume_percent"] / 100) < 1e-10
    send_zip(client, root, plan, raw, expected=409)
    assert request(path) == project and not project.get("volume_runs")
    print(f"Seven CP2K volume inputs and fixed mesh {plan} OK (no engine)")
    return root, args, raw


def _neighbors(client, path, project, grid_ticket=None):
    """Read the actual installed cell, independently of an engine or grid run."""
    root = path + "/periodic-neighbors/"
    query = {
        "system_id": "s1",
        "updated_at": project["updated_at"],
        "plan_id": project["selected_plan_id"],
        "center": 1,
        "element": "Si",
        "cutoffs": [2.3, 2.5, 4],
    }
    result = client.request(root + "preview", query)
    assert [s["count"] for s in result["shells"]] == [0, 4, 16]
    assert result["shells"][1]["shifted_count"] == 3
    if grid_ticket:
        client.request(root + "download", dict(query, preview_id=grid_ticket), expected=409)
    args = dict(query, preview_id=result.pop("preview_id"))
    assert result.pop("expires_in") == 600
    client.request(root + "download", dict(args, center=2), expected=409)
    raw = client.request(root + "download", args, filename="MolWeave-periodic-neighbors.zip")
    with ZipFile(io.BytesIO(raw)) as z:
        assert json.loads(z.read("neighbors.json")) == result
        assert sha256(z.read("cell.xyz")).hexdigest() == result["source"]["structure_sha256"]
        assert z.read("shell-1.xyz").splitlines()[0] == b"1"
        assert z.read("shell-3.xyz").splitlines()[0] == b"17"
        assert b"<svg" in z.read("shell-2.svg")
        assert len(z.read("images.csv").splitlines()) == 17
        assert sorted(z.namelist()) == json.loads(z.read("manifest.json"))["files"]
        for line in z.read("SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ", 1)
            assert sha256(z.read(name)).hexdigest() == digest
    assert client.request(path) == project
    print("Silicon periodic images, raw cell, checksums and ticket boundaries OK")
    return root, args, result


def restored(client, snapshots):
    for root, args, raw in snapshots:
        if root.endswith("/periodic-neighbors/"):
            client.request(root + "download", args, expected=409)
            path = root.removesuffix("/periodic-neighbors/")
            assert _neighbors(client, path, client.request(path))[2] == raw
            continue
        client.request(root + "inputs", args, expected=409)
        preview = client.request(root + "preview", {"plan_id": args["plan_id"]})
        fresh = dict(args, preview_id=preview["preview_id"])
        kind = root.rstrip("/").rsplit("/", 1)[1]
        assert kind in ("grid", "kpoints", "volume")
        assert client.request(root + "inputs", fresh, filename=f"MolWeave-{kind}-inputs.zip") == raw
        client.request(root + "run", dict(fresh, consent=True), expected=409)
    print("Grid restart rejected old tickets and reproduced all input archives")


def send_zip(client, root, plan_id, data, *, ticket=None, expected=200):
    """Use the local binary upload path. Do not send a filename, URL or executable."""
    from http.client import HTTPConnection

    headers = {
        "Origin": client.origin,
        "Content-Type": "application/zip",
        "X-MolWeave-Token": client.state["token"],
        "X-Grid-Plan": plan_id,
    }
    if ticket:
        headers.update({"X-Grid-Preview": ticket, "X-Grid-Consent": "true"})
    conn = HTTPConnection("127.0.0.1", client.port, timeout=60)
    try:
        conn.request("POST", root + "import/" + ("save" if ticket else "preview"), data, headers)
        response = conn.getresponse()
        body = response.read()
        assert response.status == expected, (response.status, body[:200])
        assert response.getheader("Cache-Control") == "no-store"
        return json.loads(body)
    finally:
        conn.close()
