"""A real local RDKit screen with synthetic text fixtures. No Gaussian or VMD is invoked."""

import base64
import csv
import io
import json
from copy import deepcopy
from hashlib import sha256
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from molweave import compute, consent
from molweave import gaussian_records as records
from molweave.server import create_app
from molweave.storage import Store
from tests.compute.g09_synthetic import synthetic_log
from tests.core.test_conformer_pbe0 import PLAN, sample, unpack
from tests.core.test_relaxation import Desk
from tests.core.test_workbench import archive, reset_plan

BASE = "/conformer-g09"
PREVIEW = BASE + "/preview"
INPUTS = BASE + "/inputs"
CHECK = BASE + "/check"
SAVE = BASE + "/save"
RESULT = BASE + "/result"
DOWNLOAD = BASE + "/download"
PRIVATE = b"LOCAL_FIXTURE_NAME_8123"
MARK = b"SYNTHETIC TEST ONLY"


@pytest.fixture
def sampled(service, monkeypatch):
    monkeypatch.delenv("MOLWEAVE_PYSCF_PYTHON", raising=False)
    d, q = sample(service)
    for name in ("run_calculation", "run_conformer_pbe0"):
        monkeypatch.setattr(compute, name, lambda *_a, **_kw: pytest.fail("no engines"))
    return d, q


def logs(view):
    return [
        synthetic_log(f["gjf"], energy=-150.002 + 0.001 * f["rank"]).replace(
            MARK, b"/private/tmp/" + PRIVATE + b"/my-job <script>test</script>\n " + MARK
        )
        for f in reversed(view["frames"])
    ]


def b64(data):
    return base64.b64encode(data).decode()


def checked(d, q):
    view = d.post(PREVIEW, q)
    files = logs(view)
    msg = dict(q, preview_id=view["preview_id"], logs=list(map(b64, files)))
    result = d.post(CHECK, msg)
    return view, result, dict(msg, check_id=result["check_id"], consent=True)


def table(files, key):
    return list(csv.DictReader(io.StringIO(files[key].decode("utf-8-sig"))))


def test_original_coordinates_for_both_consumers(sampled):
    d, q = sampled
    before = d.read()
    view = d.post(PREVIEW, q)
    assert (
        view["electrons"] == 34
        and view["atom_count"] == 14
        and view["charge"] == 0
        and view["multiplicity"] == 1
    )
    assert view["basis"] == "6-31G(d,p)" and view["method"] == "PBE1PBE"
    assert not any(k in view for k in ("energy_eh", "available", "input_json", "check_id", "logs"))
    files = unpack(d, INPUTS, dict(q, preview_id=view["preview_id"]))
    manifest = json.loads(files["manifest.json"])
    assert manifest["kind"] == "conformer-g09-inputs" and manifest["batch_id"] == view["batch_id"]
    assert not {"result.json", "comparison.csv", "comparison.svg"} & files.keys()
    assert not any(b"preview_id" in v or b"input.json" in v for v in files.values())
    trajectory = next(f for f in before["files"] if f["path"].endswith("/s1-conformers.xyz"))
    lines = d.c.get(trajectory["url"]).content.splitlines(keepends=True)
    stride = view["atom_count"] + 2
    expected = b""
    for pos, f in enumerate(view["frames"], 1):
        rank = q["ranks"][pos - 1]
        xyz = b"".join(lines[stride * (rank - 1) : stride * rank])
        prefix = f"frames/{pos:02}/"
        assert files[prefix + "geometry.xyz"] == xyz == f["xyz"].encode()
        assert f["rank"] == rank and f["position"] == pos and sha256(xyz).hexdigest() == f["xyz_sha256"]
        assert view["batch_id"] in f["title"] and f["xyz_sha256"][:20] in f["title"]
        header = f"{records.ROUTE}\n\n{f['title']}\n\n0 1\n".encode("ascii")
        assert (
            files[prefix + "single.gjf"]
            == header + xyz.split(b"\n", 2)[2] + b"\n"
            == f["gjf"].encode("ascii")
        )
        expected += xyz
    assert files["representatives.xyz"] == expected
    assert b"representatives.xyz" in files["view.tcl"] and b"exec" not in files["view.tcl"]
    index = table(files, "index.csv")
    assert all(
        r["source_run_id"] == q["source_run_id"] and r["batch_id"] == view["batch_id"] for r in index
    )
    assert [r["rank"] for r in index] == ["2", "1"] and [r["vmd_frame"] for r in index] == ["0", "1"]
    bonds = json.loads(files["source.json"])["sdf_bonds_1based"]
    assert bonds == before["structures"][0]["bonds"] and len(bonds) == 13
    svg = ElementTree.fromstring(files["structures.svg"])
    assert len(svg.findall(".//{*}line")) == 3 * len(bonds) * len(q["ranks"])
    assert len(svg.findall(".//{*}circle")) >= 84 and b"script" not in files["structures.svg"]
    assert d.read() == before
    again = d.post(PREVIEW, q)
    assert again["batch_id"] == view["batch_id"] and again["preview_id"] != view["preview_id"]
    d.post(INPUTS, dict(q, preview_id=view["preview_id"]), 409)
    assert d.post(PREVIEW, dict(q, ranks=[1, 2]))["batch_id"] != view["batch_id"]


def test_four_frames_share_one_checked_batch_and_keep_both_index_orders(service):
    client, state = service
    example = next(e for e in state["examples"] if "丁烷" in e["name"])
    payload = {k: v for k, v in example.items() if k != "description"}
    payload.update(name="戊烷", systems=[dict(example["systems"][0], text="CCCCC")])
    reply = client.post("/api/projects", json=payload)
    assert reply.status_code == 200
    d = Desk.__new__(Desk)
    d.c, d.url, d.plan = client, "/api/projects/" + reply.json()["id"], PLAN
    d.post("/select", {"plan_id": PLAN})
    run = d.job("/run", {"engine": "rdkit", "plan_id": PLAN, "consent": True})["results"][0]
    ranks = [4, 1, 3, 2]
    q = {"plan_id": PLAN, "source_run_id": run["run_id"], "ranks": ranks}
    view, preview, request = checked(d, q)
    assert [f["log_index"] for f in preview["frames"]] == [4, 3, 2, 1]
    assert [f["rank"] for f in preview["frames"]] == ranks
    assert len({f["rdkit_id"] for f in preview["frames"]}) == 4
    assert [f["relative_kj_mol"] for f in preview["frames"]] == pytest.approx(
        [3 * 2.62549964, 0, 2 * 2.62549964, 2.62549964]
    )
    saved = d.post(SAVE, request)
    (entry,) = saved["gaussian_batches"]
    assert entry["batch_id"] == view["batch_id"]
    hist = {"plan_id": PLAN, "run_id": entry["run_id"]}
    reopened = d.post(RESULT, hist)
    assert reopened["frames"] == preview["frames"]
    files = unpack(d, DOWNLOAD, dict(hist, preview_id=reopened["preview_id"]))
    assert [row["vmd_frame"] for row in table(files, "index.csv")] == ["0", "1", "2", "3"]
    assert [int(row["rank"]) for row in table(files, "comparison.csv")] == ranks
    assert len([name for name in files if name.endswith("/evidence.json")]) == 4


def test_approval_reordered_evidence_restart_reports_and_reset(sampled, tmp_path):
    d, q = sampled
    original = d.read()
    v, peek, save = checked(d, q)
    assert d.read() == original
    assert [f["log_index"] for f in peek["frames"]] == [2, 1]
    assert [f["rank"] for f in peek["frames"]] == [2, 1]
    assert [f["relative_kj_mol"] for f in peek["frames"]] == pytest.approx([2.62549964, 0])
    for row, data in zip(peek["frames"], reversed(logs(v)), strict=True):
        assert (
            row["log_sha256"] == sha256(data).hexdigest()
            and 0 <= row["max_error_angstrom"] <= 5.00001e-7
        )
        assert row["cycles"] == 9
    inputs = unpack(d, INPUTS, dict(q, preview_id=v["preview_id"]))
    done = d.post(SAVE, save)
    d.post(SAVE, save, 409)
    assert d.read() == done
    for key in (
        "results",
        "figures",
        "selected_plan_id",
        "selected_literature_ids",
        "literature",
        "structures",
    ):
        assert original[key] == done[key]
    assert "conformer_batches" not in done
    (entry,) = done["gaussian_batches"]
    assert entry["origin"] == "external-gaussian09" and entry["batch_id"] == v["batch_id"]
    hist = {"plan_id": PLAN, "run_id": entry["run_id"]}
    review = d.post(RESULT, hist)
    assert review["frames"] == peek["frames"] and "check_id" not in review
    req = dict(hist, preview_id=review["preview_id"])
    files = unpack(d, DOWNLOAD, req)
    manifest = json.loads(files["manifest.json"])
    assert manifest["origin"] == "external-gaussian09" and manifest["kind"] == "conformer-g09-review"
    assert all(
        files[name] == data
        for name, data in inputs.items()
        if name not in ("README.txt", "manifest.json", "SHA256SUMS")
    )
    assert "comparison.svg" in files and not any(n.endswith((".log", ".out")) for n in files)
    assert [r["log_index"] for r in table(files, "comparison.csv")] == ["2", "1"]
    report = archive(d.c, d.url)
    assert json.loads(report["manifest.json"])["gaussian_batch_count"] == 1
    prefix = f"conformer-g09/{entry['run_id']}/"
    for name in (
        "frames/02/evidence.json",
        "frames/01/single.gjf",
        "comparison.svg",
        "result.json",
        "comparison.csv",
        "structures.svg",
        "view.tcl",
    ):
        assert files[name] == report[prefix + name]
    for name in ("report.html", "report.md"):
        assert entry["run_id"].encode() in report[name] and "外部日志核对" in report[name].decode()
    for content in [
        *files.values(),
        *report.values(),
        json.dumps(peek).encode(),
        json.dumps(done).encode(),
    ]:
        assert (
            PRIVATE not in content and MARK not in content and save["logs"][0].encode() not in content
        )
    assert all(PRIVATE not in path.read_bytes() for path in tmp_path.rglob("*") if path.is_file())
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1", client=("127.0.0.1", 4401)) as c:
        c.headers.update({"X-MolWeave-Token": c.get("/api/bootstrap").json()["token"]})
        assert c.get(d.url).json() == done
        assert c.post(d.url + RESULT, json=hist).json()["frames"] == review["frames"]
        assert c.post(d.url + DOWNLOAD, json=req).status_code == 409
        assert c.post(d.url + PREVIEW, json=q).json()["batch_id"] == v["batch_id"]
    second = d.post(SAVE, checked(d, dict(q, ranks=[1]))[-1])
    one = {"plan_id": PLAN, "run_id": second["gaussian_batches"][-1]["run_id"]}
    solo = d.post(RESULT, one)
    assert solo["frames"][0]["relative_kj_mol"] is None
    solo_files = unpack(d, DOWNLOAD, dict(one, preview_id=solo["preview_id"]))
    assert (
        "comparison.svg" not in solo_files
        and table(solo_files, "comparison.csv")[0]["relative_kj_mol"] == ""
    )
    d.post(DOWNLOAD, req, 409)
    assert d.post(RESULT, hist)["frames"] == review["frames"]
    target = next(p["id"] for p in done["plans"] if p["id"] != PLAN)
    confirmation = d.post("/select/preview", {"plan_id": target})
    assert "Gaussian 09" in str(confirmation)
    changed = reset_plan(d.c, d.url, target)
    assert "gaussian_batches" not in changed and not any(
        f.get("gaussian_batch_id") for f in changed["files"]
    )
    assert d.read() == changed


def test_tokens_are_bound_to_exact_project_file_order_and_content(sampled, service, monkeypatch):
    d, q = sampled
    original = d.read()
    other, r = sample(service)
    _, _, wrong = checked(d, q)
    other.post(SAVE, dict(wrong, source_run_id=r["source_run_id"]), 409)
    _, _, req = checked(d, q)
    d.post(SAVE, dict(req, consent=False), 403)
    d.post(SAVE, req, 409)
    _, _, req = checked(d, q)
    d.post(SAVE, dict(req, ranks=[1, 2]), 409)
    d.post(SAVE, req, 409)
    _, _, req = checked(d, q)
    d.post(SAVE, dict(req, logs=req["logs"][::-1]), 409)
    d.post(SAVE, req, 409)
    v, _, req = checked(d, q)
    raw = logs(v)
    # Same observation, different original bytes.
    d.post(SAVE, dict(req, logs=[b64(x.replace(PRIVATE, b"OTHER")) for x in raw]), 409)
    d.post(SAVE, req, 409)
    v, _, req = checked(d, q)
    d.post(CHECK, dict(q, preview_id=v["preview_id"], logs=req["logs"]))
    d.post(SAVE, req, 409)
    _, _, req = checked(d, q)
    d.post(PREVIEW, dict(q, ranks=[2]))
    d.post(SAVE, req, 409)
    monkeypatch.setattr(consent.Previews, "TTL", 0)
    expired = d.post(PREVIEW, q)
    d.post(CHECK, dict(q, preview_id=expired["preview_id"], logs=req["logs"]), 409)
    assert d.read() == original


def test_no_duplicate_or_cross_run_acceptance(sampled):
    d, q = sampled
    before, _, req = checked(d, q)
    p = d.post(SAVE, req)
    v = d.post(PREVIEW, q)
    repeated = dict(q, preview_id=v["preview_id"], logs=req["logs"][::-1])
    another = d.post(CHECK, repeated)
    d.post(SAVE, dict(repeated, consent=True, check_id=another["check_id"]), 409)
    assert d.read() == p
    later = d.job("/run", {"engine": "rdkit", "plan_id": PLAN, "consent": True})
    newer = dict(q, source_run_id=later["results"][-1]["run_id"])
    view = d.post(PREVIEW, newer)
    assert before["batch_id"] != view["batch_id"]
    d.post(CHECK, dict(newer, preview_id=view["preview_id"], logs=req["logs"]), 422)
    assert d.read() == later
    assert d.post(PREVIEW, q)["batch_id"] == before["batch_id"]


def test_no_script_path_forged_record_or_reused_local_pyscf_ticket(sampled):
    d, q = sampled
    for patch in (
        {"path": "/tmp/untrusted.log"},
        {"route": "#p opt"},
        {"ranks": [True]},
        {"ranks": [2, 2]},
        {"ranks": []},
        {"ranks": [1, 2, 3, 4, 5]},
        {"ranks": ["1"]},
        {"ranks": [1.0]},
        {"ranks": [0]},
        {"source_run_id": "../other"},
        {"gjf": "%chk=f"},
        {"logs": []},
        {"consent": True},
        {"api_key": "not-allowed"},
    ):
        d.post(PREVIEW, dict(q, **patch), 422)
    d.post(PREVIEW + "?key=hidden", q, 422)
    for key in ("Authorization", "X-API-Key"):
        assert d.c.post(d.url + PREVIEW, json=q, headers={key: "test-only"}).status_code == 422
    raw = json.dumps(q)[:-1] + ',"ranks":[1]}'
    response = d.c.post(d.url + PREVIEW, content=raw, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert d.c.post(d.url + BASE + "/run", json=q).status_code == 404
    view = d.post(PREVIEW, q)
    d.post("/conformer-pbe0/inputs", dict(q, preview_id=view["preview_id"]), 409)
    raw = list(map(b64, logs(view)))
    req = dict(q, preview_id=view["preview_id"])
    for logs_in in (
        [],
        [raw[0]],
        [raw[0]] * 2,
        ["", raw[0]],
        raw + [raw[0]],
        ["data:text/plain;base64," + raw[0], raw[1]],
        ["eA==\n", raw[1]],
        ["YQ===", raw[1]],
        [raw[0], b64(b"0" * (2097152 + 1))],
        [{"path": "file.out"}, raw[1]],
    ):
        d.post(CHECK, dict(req, logs=logs_in), 422)
    d.post(CHECK, dict(req, logs=raw, filenames=["secret.out", "a.log"]), 422)
    d.post(CHECK, dict(req, logs=raw, energy_eh=-1), 422)
    d.post(CHECK, dict(req, logs=["a" * (12 * 1024**2)]), 413)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"#P SP PBE1PBE/6-31G(d,p)", b"#P PBE1PBE/6-31G(d,p) SP"),
        (b"6-31G(d,p)", b"def2-SVP"),
        (b" SCF=Tight", b" SCF=Loose"),
        (b"5D", b"6D"),
        (b"UltraFine", b"Fine"),
        (b"Normal termination", b"Error termination"),
        (b"SCF Done:", b"SCF failed:"),
        (b"RPBE1PBE", b"RPBE"),
        (b"Multiplicity = 1", b"Multiplicity = 3"),
        (b"RevD.01", b"RevC.01"),
        (b"MW034-", b"MW035-"),
        (b"NoSymm", b"Symm"),
    ],
)
def test_one_bad_log_means_no_partial_values_or_projection(sampled, old, new, tmp_path):
    d, q = sampled
    before = d.read()
    view = d.post(PREVIEW, q)
    first, second = logs(view)
    assert old in second
    payload = dict(
        q, preview_id=view["preview_id"], logs=list(map(b64, [first, second.replace(old, new)]))
    )
    error = d.post(CHECK, payload, 422)
    assert set(error) == {"error"} and PRIVATE.decode() not in error["error"]
    assert before == d.read()
    assert not any(PRIVATE in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())


def test_replay_validates_evidence_after_outer_hash_replacement(sampled, tmp_path):
    d, q = sampled
    saved = d.post(SAVE, checked(d, q)[-1])
    hist = {"plan_id": PLAN, "run_id": saved["gaussian_batches"][0]["run_id"]}
    pid = saved["id"]
    store = Store(tmp_path)
    original = store.load(pid)
    rid = hist["run_id"]
    prefix = f"conformer-g09/{rid}/"

    def blocked():
        d.post(RESULT, hist, 409)
        d.post("/export", {}, 409)
        assert d.c.get(d.url).status_code == 409

    for key in ("gaussian_batches", "events", "files"):
        copy = deepcopy(original)
        copy[key].pop()
        store.save(copy)
        blocked()
    store.save(original)
    for name in (
        "frames/01/evidence.json",
        "frames/02/single.gjf",
        "frames/02/geometry.xyz",
        "comparison.csv",
        "comparison.svg",
        "structures.svg",
        "view.tcl",
        "representatives.xyz",
        "source.json",
        "result.json",
    ):
        p = deepcopy(original)
        items = {
            f["path"].removeprefix(prefix): f for f in p["files"] if f.get("gaussian_batch_id") == rid
        }
        f = items[name]
        path = store.file(p, f)
        untouched = path.read_bytes()
        if name.endswith("evidence.json"):
            data = store.file(p, items["frames/02/evidence.json"]).read_bytes()
        else:
            data = untouched + b" "
        path.write_bytes(data)
        f.update(size=len(data), sha256=sha256(data).hexdigest())
        event = next(e for e in p["events"] if e["action"] == records.SCOPE)
        event["evidence_sha256"] = records._digest(
            p, p["gaussian_batches"][0], {k: store.file(p, x).read_bytes() for k, x in items.items()}
        )
        store.save(p)
        blocked()
        assert d.c.get(f["url"]).status_code == 409
        path.write_bytes(untouched)
        store.save(original)
    assert d.post(RESULT, hist)["ranks"] == q["ranks"]


def test_missing_source_and_atomic_failure(sampled, tmp_path, monkeypatch):
    d, q = sampled
    before = d.read()
    v, _, req = checked(d, q)
    store = Store(tmp_path)
    project = store.load(before["id"])
    path = store.file(
        project, next(f for f in project["files"] if f["path"].endswith("/s1-conformers.sdf"))
    )
    original = path.read_bytes()
    path.write_bytes(original[:-1])
    d.post(INPUTS, dict(q, preview_id=v["preview_id"]), 409)
    d.post(SAVE, req, 409)
    path.write_bytes(original)
    d.post(SAVE, req, 409)
    req = checked(d, q)[-1]
    with monkeypatch.context() as old:

        def fail(_self, _p):
            raise OSError("TEST STORAGE ERROR")

        old.setattr(Store, "save", fail)
        reply = d.c.post(d.url + SAVE, json=req)
        assert reply.status_code in (409, 500) and "TEST STORAGE" not in reply.text
    assert not any(item.name == "conformer-g09" for item in store.root.rglob("*"))
    assert before == d.read()
    d.post(SAVE, req, 409)
