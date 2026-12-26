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
    print("Independent CP2K PBE and PBE-D3 grid inputs and checksums OK (no engine)")
    return snapshots


def restored(client, snapshots):
    for root, args, raw in snapshots:
        client.request(root + "inputs", args, expected=409)
        preview = client.request(root + "preview", {"plan_id": args["plan_id"]})
        fresh = dict(args, preview_id=preview["preview_id"])
        assert client.request(root + "inputs", fresh, filename="MolWeave-grid-inputs.zip") == raw
        client.request(root + "run", dict(fresh, consent=True), expected=409)
    print("Grid restart rejected old tickets and reproduced both input archives")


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
