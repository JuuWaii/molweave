"""End-to-end checks for a trusted native portable ZIP. Host Python 3.11+, stdlib only."""

import argparse
import hashlib
import io
import json
import math
import os
import platform
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from zipfile import ZipFile

PLAN = "rdkit-conformers"


def release_series(version):
    return tuple(map(int, version.split(".")[:2]))


def native_target():
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    targets = {
        ("win32", "x86_64"): "windows-x64",
        ("linux", "x86_64"): "linux-x86_64",
        ("linux", "arm64"): "linux-arm64",
        ("darwin", "arm64"): "macos-arm64",
    }
    if (sys.platform, arch) not in targets or sys.maxsize <= 2**32:
        raise RuntimeError(f"No native bundle for {sys.platform} {machine}")
    return targets[sys.platform, arch]


def install(source, root, target, commit):
    if source.is_dir():
        matches = list(source.glob(f"MolWeave-*-{target}.zip"))
        if len(matches) != 1:
            raise ValueError(f"Expected one {target} ZIP in {source}, found {len(matches)}")
        source = matches[0]
    checksum = source.with_suffix(".zip.sha256").read_text("ascii").split()
    with source.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        if checksum != [digest, source.name]:
            raise ValueError(f"SHA-256 or filename mismatch for {source.name}")
        with ZipFile(file) as archive:
            build = json.loads(archive.read("MolWeave/BUILD.json"))
            preview = build["commit"] == commit == "PREVIEW"
            if build["target"] != target or not (
                preview or re.fullmatch("[0-9a-f]{40}", build["commit"])
            ):
                raise ValueError(f"Expected a native {target} build with a full Git SHA")
            if commit is not None and build["commit"] != commit:
                raise ValueError("Unexpected build commit")
            manifest = json.loads(archive.read("MolWeave/MANIFEST.json"))
            names = ["MolWeave/" + n for n in [*manifest, "MANIFEST.json"]]
            if sorted(names) != sorted(archive.namelist()):
                raise ValueError("ZIP contents differ from manifest")
            print(f"{target} {build['commit']} ZIP sha256={digest}", flush=True)
            for entry in archive.infolist():
                parts = entry.filename.split("/")
                mode = entry.external_attr >> 16
                if not stat.S_ISREG(mode) or any(
                    p in ("", ".", "..") or "\\" in p or ":" in p for p in parts
                ):
                    raise ValueError("Invalid bundle entry")
                dest = root.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as out:
                    out.write(archive.read(entry))
                if os.name != "nt" and mode & stat.S_IXUSR:
                    dest.chmod(0o700)
    return build


def environment(root, xtb_python=None):
    # No inherited engine settings, Python paths, proxies, credentials or application home.
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "COMSPEC") if key in os.environ}
    env["PATH"] = os.defpath
    if os.name == "nt":
        env["PATH"] = str(Path(env["SYSTEMROOT"]) / "System32")
    for name in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR"):
        env[name] = str(root)
    env["MOLWEAVE_HOME"] = str(root / "实验 数据")
    if xtb_python is not None:
        # Keep the venv interpreter symlink intact. The packaged worker manages conda DLLs.
        env["MOLWEAVE_XTB_PYTHON"] = str(xtb_python)
    return env


def stop_tree(proc):
    if os.name == "nt":
        # The batch launcher waits for Python. Kill its whole tree, never by executable name.
        if proc.poll() is None:
            taskkill = Path(os.environ["SYSTEMROOT"]) / "System32/taskkill.exe"
            try:
                subprocess.run([taskkill, "/T", "/F", "/PID", str(proc.pid)], check=True, timeout=20)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=10)
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=10)


def runtime(root):
    return root / "MolWeave" / ("runtime/python.exe" if os.name == "nt" else "runtime/bin/python3.11")


def recompute(root, **inputs):
    """Use the installed NumPy in a clean process, without loading the application or tblite."""
    subprocess.run(
        [runtime(root), "-IB", "-X", "utf8", Path(__file__).resolve().with_name("recompute.py")],
        cwd=root / "MolWeave",
        env=environment(root),
        input=json.dumps(inputs, allow_nan=False).encode(),
        check=True,
        timeout=60,
    )


@contextmanager
def launch(root, name, *args, xtb_python=None, audit=False, deny_second=False):
    command = ["cmd.exe", "/d", "/c", "Start-MolWeave.cmd"] if os.name == "nt" else ["sh", "start.sh"]
    if audit:
        command = [
            runtime(root),
            "-IB",
            "-X",
            "utf8",
            Path(__file__).resolve().with_name("offline.py"),
        ]
        if deny_second:
            command.append("--deny-second")
    log = root / f"{name}.log"
    with log.open("xb") as output:
        proc = subprocess.Popen(
            [*command, *args],
            cwd=root / "MolWeave",
            env=environment(root, xtb_python),
            start_new_session=os.name != "nt",
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            try:
                yield proc, log
            finally:
                stop_tree(proc)
            if audit:
                data = log.read_bytes()
                assert b"QA_SOCKET_AUDIT_ACTIVE" in data and b"QA_NETWORK_DENIED" not in data
                if deny_second:
                    assert data.count(b"QA_DENIED_FRAME_TWO") == 1
                print("Python socket audit: no non-loopback attempts by the workbench")
        except BaseException:
            print(name, log.read_bytes()[-3000:].decode("utf-8", errors="replace"), file=sys.stderr)
            raise


# Run only in our installed copy, independently of the server. Each view uses
# every field of one on-disk revision, with no response values substituted.
_REPLAY = """
import json, os, sys
from datetime import date
sys.path.insert(0, os.getcwd())
from molweave.storage import Store, public_project
project = Store(os.environ["MOLWEAVE_HOME"]).load(sys.argv[1])
views = [public_project(project, as_of=date.fromisoformat(d)) for d in sys.argv[2:]]
print(json.dumps(views, ensure_ascii=True, allow_nan=False))
"""


def comparison_view(root, payload, observed, baseline):
    """Keep all native exercise assertions on one day, after checking the actual day in full."""
    if (
        not isinstance(payload, dict)
        or not payload.get("literature")
        or "schema_version" not in payload
    ):
        return payload
    day = payload["reference_window"]["as_of"]
    assert day in {d.isoformat() for d in observed}
    end = date.fromisoformat(day)
    start = date(end.year - 2, end.month, 28 if (end.month, end.day) == (2, 29) else end.day)
    assert payload["reference_window"] == {"as_of": day, "window_start": start.isoformat()}
    if end == baseline:
        return payload
    print(f"Local day changed to {day}. Checking both complete views against {baseline}.", flush=True)
    checked, earlier = json.loads(
        subprocess.check_output(
            [
                runtime(root),
                "-IB",
                "-X",
                "utf8",
                "-c",
                _REPLAY,
                payload["id"],
                day,
                baseline.isoformat(),
            ],
            cwd=root / "MolWeave",
            env=environment(root),
            timeout=60,
        )
    )
    assert json.dumps(payload, sort_keys=True, allow_nan=False) == json.dumps(
        checked, sort_keys=True, allow_nan=False
    )
    return earlier


class Client:
    def __init__(self, port, root=None, comparison_day=None):
        self.root = root
        self.comparison_day = comparison_day
        self.port = port
        self.origin = f"http://127.0.0.1:{port}"
        self.state = self.request("/api/bootstrap")

    def request(self, path, payload=None, expected=200, origin=None, *, filename=None, private=False):
        assert path.startswith("/") and not path.startswith("//")
        started = date.today()
        http = HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            if payload is None:
                http.request("GET", path)
            else:
                headers = {
                    "Content-Type": "application/json",
                    "X-MolWeave-Token": self.state["token"],
                    "Origin": origin or self.origin,
                }
                if isinstance(payload, bytes):
                    assert path == "/api/report/check"
                    headers.update(
                        {
                            "Content-Type": "application/zip",
                            "X-MolWeave-Check": "confirm",
                            "X-MolWeave-SHA256": hashlib.sha256(payload).hexdigest(),
                        }
                    )
                    http.request("POST", path, payload, headers)
                else:
                    http.request("POST", path, json.dumps(payload).encode(), headers)
            response = http.getresponse()
            body = response.read()
            if private:
                import openalex_privacy

                assert response.getheader("Cache-Control") == "no-store"
                openalex_privacy.check_bytes(response.headers.as_bytes())
                openalex_privacy.check_bytes(body)
            if response.status != expected:
                if private:
                    raise RuntimeError(f"{path}: expected {expected}, got {response.status}")
                raise RuntimeError(f"{path}: expected {expected}, got {response.status} {body[:200]!r}")
            if filename:
                assert response.getheader("Content-Disposition") == f'attachment; filename="{filename}"'
            if response.getheader("Content-Type", "").startswith("application/json"):
                data = json.loads(body)
                if self.comparison_day is not None:
                    return comparison_view(
                        self.root, data, (started, date.today()), self.comparison_day
                    )
                return data
            return body
        finally:
            http.close()


@contextmanager
def service(root, name, xtb_python=None, *, audit=False, deny_second=False, comparison_day=None):
    with launch(
        root,
        name,
        "--no-browser",
        "--port",
        "0",
        xtb_python=xtb_python,
        audit=audit,
        deny_second=deny_second,
    ) as (proc, log):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and proc.poll() is None:
            match = re.search(rb"http://127\.0\.0\.1:(\d+)/", log.read_bytes())
            if match:
                port = int(match[1])
                # The server already owns its listening socket when it prints this URL.
                client = Client(port, root, comparison_day)
                client.audited = audit and b"QA_SOCKET_AUDIT_ACTIVE" in log.read_bytes()
                client.credits = None
                if release_series(client.state["version"]) >= (0, 8):
                    import software_citation

                    client.credits = software_citation.download(client, root / "MolWeave")
                yield client
                if deny_second and client.credits is not None:
                    assert log.read_bytes().count(b"QA_DENIED_ALPB") == 1
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Local service failed to start")
    with socket.socket() as sock:
        sock.settimeout(2)
        assert sock.connect_ex(("127.0.0.1", port)) != 0, "Service still listening after shutdown"


def calculate(client):
    assert client.state["capabilities"]["rdkit"]["available"] and not client.state["projects"]
    example = next(
        ex
        for ex in client.state["examples"]
        if ex["systems"][0]["format"] == "smiles" and ex["systems"][0]["text"] == "CCCC"
    )
    payload = {key: example[key] for key in ("name", "direction", "solvent", "systems")}
    request = client.request
    request("/api/projects", payload, expected=403, origin="null")
    project = request("/api/projects", payload)
    path = "/api/projects/" + project["id"]
    selected = request(path + "/select", {"plan_id": PLAN})
    assert selected["selected_plan_id"] == PLAN and not selected["results"]
    assert any(e["action"] == "select" and e["online"] is False for e in selected["events"])
    if client.state["version"] != "0.1.0":
        assert not client.state["capabilities"]["xtb"]["available"]
        check_preview(client, path, PLAN)
    request(path + "/literature", {"online": True, "consent": False}, expected=403)
    completed = run_job(client, selected, "rdkit")
    (result,) = completed["results"]
    assert "MMFF94s" in result["method"]
    print(f"Offline selection, consent gates and RDKit {result['parameters']['rdkit_version']} OK")
    return completed


def run_job(client, selected, engine):
    request = client.request
    path = "/api/projects/" + selected["id"]
    run = {"engine": engine, "plan_id": selected["selected_plan_id"]}
    request(path + "/run", {**run, "consent": False}, expected=403)
    assert request(path) == selected, "Rejected requests changed project state"
    job = request(path + "/run", {**run, "consent": True})
    completed = wait_job(client, selected, engine, job)
    (result,) = completed["results"]
    assert result["status"] == "success" and result["engine"] == result["source"] == engine
    assert result["plan_id"] == run["plan_id"]
    return completed


def wait_job(client, selected, engine, job, expected="success"):
    request = client.request
    path = "/api/projects/" + selected["id"]
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        current = request("/api/jobs/" + job["id"])
        assert current["project_id"] == selected["id"]
        if current["status"] == expected:
            break
        if current["status"] not in ("queued", "running"):
            details = [r["summary"] for r in request(path)["results"] if r["engine"] == engine]
            raise RuntimeError(f"{engine} failed: {current['message']} {details}")
        time.sleep(0.2)
    else:
        raise TimeoutError(f"{engine} job did not finish")
    return request(path)


def check_preview(client, path, plan):
    assistant = client.state["assistant"]
    assert assistant["available"] and assistant["provider"] == "deepseek"
    assert not assistant["local"] and not assistant["has_key"]
    request = client.request
    query = {"plan_id": plan, "terms": ["butane", "MMFF94s"], "sources": ["crossref", "europe_pmc"]}
    preview = request(path + "/literature/preview", query)
    assert preview["preview_id"] and preview["terms"] == query["terms"]
    assert sorted(q["source"] for q in preview["queries"] if q["query"]) == sorted(query["sources"])
    fields = ("preview_id", "terms", "sources", "date_from", "date_to", "limit")
    request(
        path + "/literature",
        {**{key: preview[key] for key in fields}, "plan_id": plan, "online": True, "consent": False},
        expected=403,
    )
    assert not request(path).get("search_history")
    print("Local Crossref and Europe PMC preview, no online consent, no configured AI key OK")


@contextmanager
def archive_for(client, project, *, inspect_report=False):
    """Validate the inventory, independent reference selection and every ZIP checksum."""
    path = "/api/projects/" + project["id"]
    export = client.request(path + "/export", {})
    strict = project["selected_literature_ids"]
    expected = {"references.ris", "references.enw"} if strict else set()
    assert {f["path"] for f in export["files"]} == expected
    raw = client.request(export["url"])
    with ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        if inspect_report and release_series(client.state["version"]) >= (0, 77):
            checked = client.request("/api/report/check", raw)
            assert checked["compared"] and checked["sha256"] == hashlib.sha256(raw).hexdigest()
            assert checked["file_count"] == len(names) == checked["checked_count"] + 1
            assert checked["counts"]["results"] == len(project["results"])
            assert checked["counts"]["references"] == len(strict)
            assert checked["plan"]["id"] == project["selected_plan_id"]
            assert client.request(path) == project
        assert len(names) == len(set(names))
        manifest = json.loads(archive.read("manifest.json"))
        assert sorted(manifest["files"]) == sorted(names)
        assert (
            manifest["project_id"] == project["id"]
            and manifest["plan_id"] == project["selected_plan_id"]
        )
        assert manifest["result_count"] == len(project["results"])
        assert manifest["reference_count"] == len(strict)
        assert {n for n in names if n.startswith("references/") and n.endswith((".ris", ".enw"))} == {
            "references/" + name for name in expected
        }
        for f in export["files"]:
            assert client.request(f["url"]) == archive.read("references/" + f["path"])
        checks = archive.read("SHA256SUMS").decode().splitlines()
        assert sorted(checks) == sorted(
            f"{hashlib.sha256(archive.read(n)).hexdigest()}  {n}" for n in names if n != "SHA256SUMS"
        )
        snapshot = json.loads(archive.read("metadata/project.json"))
        assert snapshot["results"] == project["results"]
        if client.credits is not None:
            import software_citation

            software_citation.check_archive(client.credits, archive, project)
        yield archive


def check_export(client, project, batch=None, relax=None):
    path = "/api/projects/" + project["id"]
    with archive_for(client, project, inspect_report=True) as archive:
        assert len(project["results"]) == (4 if relax else 2 if batch else 1)
        allowed = {"software/MolWeave.ris", "software/MolWeave.enw"} if client.credits else set()
        assert {n for n in archive.namelist() if n.endswith((".ris", ".enw"))} == allowed
        checks = archive.read("SHA256SUMS").splitlines()
        if client.state["version"] != "0.1.0":
            pending = [ref for ref in project["literature"] if not ref["verified"]]
            if pending:
                rows = json.loads(archive.read("candidates/candidates.json"))
                assert {r["id"] for r in rows} == {r["id"] for r in pending}
                assert client.request(path + "/candidates.csv") == archive.read(
                    "candidates/candidates.csv"
                )
                if any(ref.get("candidate_exportable") for ref in pending):
                    for ext in ("ris", "enw"):
                        assert "待核实候选" in client.request(path + "/candidates." + ext).decode(
                            "utf-8"
                        )
        if batch:
            batch.check_archive(client, archive, project)
        if relax:
            relax.check_archive(client, archive, project)
        result = project["results"][0]
        markers = ("MMFF94s", "kcal/mol") if result["engine"] == "rdkit" else ("GFN2", "Eh")
        for name in ("report.md", "report.html"):
            report = archive.read(name).decode("utf-8")
            assert all(value in report for value in [project["name"], *markers])
        files = [item for item in project["files"] if item.get("run_id") == result["run_id"]]
        for item in files:
            data = archive.read(item["path"])
            assert data and hashlib.sha256(data).hexdigest() == item["sha256"]
            assert data == client.request(item["url"])
        png = next(f["path"] for f in files if f["path"].endswith(".png"))
        assert archive.read(png).startswith(b"\x89PNG\r\n\x1a\n")
        assert any(fig["path"] == png and fig["analysis"] for fig in project["figures"])
        if result["engine"] == "xtb":
            raw_file = next(f for f in files if f["path"].endswith("-raw.json"))
            assert raw_file["sha256"] == result["raw_sha256"]
            raw = json.loads(archive.read(raw_file["path"]))
            assert raw["converged"] and raw["versions"]["tblite"] == "0.8.0"
            assert raw["energy_eh"] == result["energy_eh"]
            assert raw["atomic_charges_e"] == result["atomic_charges_e"]
            assert [[-x for x in v] for v in raw["gradient_eh_bohr"]] == result["force_vectors_au"]
            print(f"GFN2-xTB restored project, reports and ZIP OK ({len(checks)} hashes)")
            return
        sdf = archive.read(next(f["path"] for f in files if f["path"].endswith(".sdf")))
        energies = [float(v) for v in re.findall(rb"<Relative_kcal_mol>[^\n]*\n(\S+)", sdf)]
        assert len(energies) == sdf.count(b"$$$$") >= 2
        assert all(map(math.isfinite, energies)) and energies == sorted(energies)
        assert energies[0] == 0 and energies[-1] > 0
        if release_series(client.state["version"]) >= (0, 41) and not batch:
            import project_guards

            project_guards.check_molfile(client, sdf)
            if release_series(client.state["version"]) >= (0, 43):
                project_guards.check_sdf_group(
                    client, sdf, frame=release_series(client.state["version"]) >= (0, 44)
                )
        print(
            f"Restored project, reports and ZIP OK ({len(checks)} hashes, {len(energies)} conformers)"
        )


def verify_glyme(result):
    """All atoms in the built-in diglyme-Li(+) order. Forces are negative gradients."""
    ref = json.loads(Path(__file__).with_name("glyme.json").read_bytes())
    assert result["method"] == "GFN2-xTB" and result["atom_count"] == 24
    assert result["charge"] == 1 and result["multiplicity"] == 1
    energy = result["energy_eh"]
    charges = result["atomic_charges_e"]
    forces = result["force_vectors_au"]
    assert len(charges) == len(forces) == 24 and all(len(v) == 3 for v in forces)
    assert all(math.isfinite(x) for v in forces for x in v) and all(map(math.isfinite, charges))
    assert abs(energy - ref["energy_eh"]) < 1e-6, f"Energy mismatch: {energy} Eh"
    assert abs(math.fsum(charges) - 1) < 1e-5
    assert all(abs(math.fsum(column)) < 1e-5 for column in zip(*forces))
    dq = df = 0.0
    for q, vector, row in zip(charges, forces, ref["charge_e_and_force_au"], strict=True):
        dq = max(dq, abs(q - row[0]))
        df = max(df, *(abs(a - b) for a, b in zip(vector, row[1:], strict=True)))
    assert dq < 5e-5 and df < 1e-5, f"Maximum errors: {dq} e, {df} Eh/bohr"
    print(
        f"GFN2-xTB E={energy:.10f} Eh, max errors (24 charges / 72 forces) {dq:.3g} e, {df:.3g} Eh/bohr"
    )


def check_xtb_inputs(client, run):
    example = next(ex for ex in client.state["examples"] if "二甘醇二甲醚" in ex["name"])
    project = client.request(
        "/api/projects", {key: example[key] for key in ("name", "direction", "solvent", "systems")}
    )
    plan = next(p for p in project["plans"] if p["id"] == "xtb-gfn2")
    assert plan["ready"] and "xtb" in plan["engines"]
    path = "/api/projects/" + project["id"]
    selected = client.request(path + "/select", {"plan_id": plan["id"]})
    assert not selected["results"] and selected["systems"][0]["charge"] == 1
    inputs = [item for item in selected["files"] if item["path"].startswith("inputs/xtb/")]
    assert inputs and all(client.request(item["url"]) for item in inputs)
    job = json.loads(client.request(next(f["url"] for f in inputs if f["path"].endswith("-job.json"))))
    assert job["method"] == "GFN2-xTB" and job["charge"] == 1 and job["multiplicity"] == 1
    assert len(job["positions_angstrom"]) == 24 and job["elements"][-1] == "Li"
    assert client.state["capabilities"]["xtb"]["available"] is run
    if run:
        completed = run_job(client, selected, "xtb")
        verify_glyme(completed["results"][0])
        return completed
    print("GFN2-xTB charged example inputs OK (no external calculation)")
    return selected


def check_force_map(client, project):
    """Recover the original real point even if newer batches or relaxations exist."""
    base = "/api/projects/" + project["id"]
    point = next(r for r in project["results"] if r["source"] == "xtb")
    args = {
        k: point[k]
        for k in ("plan_id", "engine", "system_id", "run_id", "input_sha256", "output_sha256")
    }
    args["updated_at"] = project["updated_at"]
    view = client.request(base + "/forces/preview", args)
    key = view.pop("preview_id")
    assert view.pop("expires_in") > 0
    assert view["source"]["run_id"] == args["run_id"] and not view["periodic"]
    assert view["energy_eh"] == point["energy_eh"] and len(view["atoms"]) == 24
    for i, (a, g, site) in enumerate(
        zip(view["atoms"], point["gradient_eh_bohr"], project["structures"][0]["atoms"], strict=True), 1
    ):
        assert (a["index"], a["element"], a["xyz"]) == (i, site["element"], [site[j] for j in "xyz"])
        assert a["force"] == [-x for x in g]
        assert math.isclose(a["norm"], math.hypot(*g), rel_tol=1e-14)
    assert view["max_atoms"] == [point["max_force_atom"]]
    payload = client.request(
        base + "/forces/download", dict(args, preview_id=key), filename="MolWeave-forces.zip"
    )
    with ZipFile(io.BytesIO(payload)) as archive:
        assert archive.testzip() is None and json.loads(archive.read("forces.json")) == view
        assert len(archive.read("forces.csv").splitlines()) == 25
        assert len(archive.read("structure.xyz").splitlines()) == 26
        assert b"data-arrow=" in archive.read("forces.svg")
        assert json.loads(archive.read("manifest.json"))["kind"] == "atomic-forces"
        for line in archive.read("SHA256SUMS").decode().splitlines():
            checksum, name = line.split("  ")
            assert hashlib.sha256(archive.read(name)).hexdigest() == checksum
    assert client.request(base) == project
    print("GFN2-xTB force replay, 24 positions, 72 signs and offline package verified")
    return view


def exercise(root, version, xtb_python):
    if xtb_python and version == "0.1.0":
        raise ValueError("GFN2-xTB requires a v0.2.0 or newer build")
    with launch(root, "selfcheck", "--check") as (proc, log):
        assert proc.wait(timeout=150) == 0
        assert b"SHA-256 OK" in log.read_bytes()
        print(log.read_bytes().decode("utf-8", errors="replace").strip(), flush=True)
    # Only this extended exercise compares projects through several application restarts.
    # Actual responses and clocks remain untouched on the server.
    comparison_day = date.today() if release_series(version) >= (0, 111) else None
    with service(root, "start", comparison_day=comparison_day) as first:
        assert first.state["version"] == version
        with launch(root, "lock", "--no-browser", "--port", "0") as (proc, log):
            assert proc.wait(timeout=45) != 0 and "已有机理谱工作台运行" in log.read_text("utf-8")
        completed = calculate(first)
    batch = None
    relax = None
    frequency = None
    refine = None
    distance = None
    alpb = None
    series = release_series(version)
    privacy = tuple(map(int, version.split("."))) >= (0, 8, 1)
    if series >= (0, 3):
        import xtb_batch as batch

    if series >= (0, 4):
        import curation
        import xtb_relax as relax
    if series >= (0, 5):
        import project_guards
        import xtb_frequencies as frequency

    if series >= (0, 6):
        import xtb_refine as refine

    if series >= (0, 7):
        import xtb_distance as distance
    if series >= (0, 8):
        import xtb_alpb as alpb
    with service(
        root, "restart", xtb_python, audit=batch is not None, comparison_day=comparison_day
    ) as second:
        assert first.state["token"] != second.state["token"]
        assert [p["id"] for p in second.state["projects"]] == [completed["id"]]
        restored = second.request("/api/projects/" + completed["id"])
        assert restored == completed
        check_export(second, restored)
        if version != "0.1.0":
            glyme = check_xtb_inputs(second, xtb_python is not None)
        if series >= (0, 49) and xtb_python:
            original_forces = check_force_map(second, glyme)
        if batch:
            check_preview(second, "/api/projects/" + restored["id"], PLAN)
            completed = batch.exercise(second, restored, wait_job)
            glyme = batch.exercise(second, glyme, wait_job)
        if relax:
            catalog = root / "MolWeave/molweave/literature/catalog.json"
            reading = curation.exercise(second, catalog, archive_for)
            glyme = relax.exercise(second, glyme, wait_job)
        if frequency:
            project_guards.check_examples(second)
            project_guards.check_sources(second, reading)
            project_guards.check_plan(second, reading)
            project_guards.check_plan(second, completed)
            spectra = frequency.exercise(second, glyme, completed, wait_job)
            if series >= (0, 53):
                for asset in ("isotopes.js", "isotope-view.js"):
                    script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                    assert script and second.request("/assets/" + asset) == script
        if refine:
            project_guards.check_pages(second, reading)
            refine.check_preview(second, glyme)
            if xtb_python:
                (linear,) = [p for p in spectra if p["results"][-1]["linear"]]
                refined = refine.exercise(second, linear, wait_job)
                spectra.remove(linear)  # Both CO2 spectra are verified together after restart.
        if distance:
            project_guards.check_issn(second, reading)
            sampled = distance.exercise(second, wait_job)
        if alpb:
            assert first.credits == second.credits
            pairs = alpb.exercise(second, wait_job)
        if series >= (0, 52):
            for asset in ("solvents.js", "solvent-view.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            media_project = alpb.exercise_media(second, wait_job)
        if privacy:
            import openalex_privacy

            openalex_privacy.check(second, reading, archive_for)
        if series >= (0, 9):
            import trajectory

            measured = trajectory.exercise(second)
        if series >= (0, 44):
            independent = trajectory.frame_child(second, measured)
        if series >= (0, 45):
            points = trajectory.original_points(second, measured, run_job)
        if series >= (0, 10):
            sampled_trajectory = trajectory.sample(second, wait_job)
        if series >= (0, 11):
            import csl_libraries

            citations = csl_libraries.exercise(second)
        if series >= (0, 12):
            project_guards.check_domestic_dates(second, reading)
        if series >= (0, 13):
            project_guards.check_lithium(
                second, archive_for, cp=series >= (0, 24), basis=series >= (0, 84)
            )
        if series >= (0, 85):
            script = (root / "MolWeave" / "web" / "assets" / "li-receive.js").read_bytes()
            assert script and second.request("/assets/li-receive.js") == script
        if series >= (0, 94):
            view = (root / "MolWeave" / "web" / "assets" / "site-energy.js").read_bytes()
            assert view and second.request("/assets/site-energy.js") == view
        if series >= (0, 96):
            view = (root / "MolWeave" / "web" / "assets" / "site-methods.js").read_bytes()
            assert view and second.request("/assets/site-methods.js") == view
        if series >= (0, 98):
            view = (root / "MolWeave" / "web" / "assets" / "site-grid.js").read_bytes()
            assert view and second.request("/assets/site-grid.js") == view
        if series >= (0, 99):
            view = (root / "MolWeave" / "web" / "assets" / "site-grid-run.js").read_bytes()
            assert view and second.request("/assets/site-grid-run.js") == view
        if series >= (0, 100):
            view = (root / "MolWeave" / "web" / "assets" / "doi-file.js").read_bytes()
            assert view and second.request("/assets/doi-file.js") == view
        if series >= (0, 102):
            view = (root / "MolWeave" / "web" / "assets" / "site-grid-compare.js").read_bytes()
            assert view and second.request("/assets/site-grid-compare.js") == view
        if series >= (0, 103):
            view = (root / "MolWeave" / "web" / "assets" / "complete-model.js").read_bytes()
            assert view and second.request("/assets/complete-model.js") == view
        if series >= (0, 104):
            view = (root / "MolWeave" / "web" / "assets" / "focus-screen.js").read_bytes()
            assert view and second.request("/assets/focus-screen.js") == view
        if series >= (0, 105):
            view = (root / "MolWeave" / "web" / "assets" / "sibling-energy.js").read_bytes()
            assert view and second.request("/assets/sibling-energy.js") == view
        if series >= (0, 106):
            view = (root / "MolWeave" / "web" / "assets" / "sibling-geometry.js").read_bytes()
            assert view and second.request("/assets/sibling-geometry.js") == view
        if series >= (0, 107):
            view = (root / "MolWeave" / "web" / "assets" / "metal-spin.js").read_bytes()
            assert view and second.request("/assets/metal-spin.js") == view
        if series >= (0, 108):
            view = (root / "MolWeave" / "web" / "assets" / "metal-pair.js").read_bytes()
            assert view and second.request("/assets/metal-pair.js") == view
        if series >= (0, 109):
            view = (root / "MolWeave" / "web" / "assets" / "metal-compare.js").read_bytes()
            assert view and second.request("/assets/metal-compare.js") == view
        if series >= (0, 130):
            view = (root / "MolWeave" / "web" / "assets" / "reference-updates.js").read_bytes()
            assert view and second.request("/assets/reference-updates.js") == view
        if series >= (0, 129):
            for asset in ("path-match.js", "path-match-data.js", "path-match-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 128):
            for asset in ("path-energy.js", "path-g09.js", "path-g09-data.js", "path-g09-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 127):
            for asset in ("path-pbe0.js", "path-pbe0-data.js", "path-pbe0-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 126):
            view = (root / "MolWeave" / "web" / "assets" / "path-exchange.js").read_bytes()
            assert view and second.request("/assets/path-exchange.js") == view
        if series >= (0, 125):
            view = (root / "MolWeave" / "web" / "assets" / "end-replay.js").read_bytes()
            assert view and second.request("/assets/end-replay.js") == view
        if series >= (0, 124):
            for asset in ("path-minima.js", "path-minima-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 123):
            for asset in ("path-replay.js", "path-replay-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 122):
            for asset in ("path-descent.js", "path-descent-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 121):
            view = (root / "MolWeave" / "web" / "assets" / "path-budget.js").read_bytes()
            assert view and second.request("/assets/path-budget.js") == view
        if series >= (0, 120):
            for asset in ("path-curvature.js", "path-curvature-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 119):
            for asset in ("path-neb.js", "path-neb-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 118):
            for asset in ("path-seed.js", "path-seed-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 117):
            view = (root / "MolWeave" / "web" / "assets" / "bib-files.js").read_bytes()
            assert (
                b"export function filesRequest(" in view
                and second.request("/assets/bib-files.js") == view
            )
        if series >= (0, 116):
            view = (root / "MolWeave" / "web" / "assets" / "bib-return.js").read_bytes()
            assert (
                b"export function returnBaseline(" in view
                and second.request("/assets/bib-return.js") == view
            )
        if series >= (0, 115):
            view = (root / "MolWeave" / "web" / "assets" / "doi-compare.js").read_bytes()
            assert (
                b"export function doiCompare(" in view
                and second.request("/assets/doi-compare.js") == view
            )
        if series >= (0, 114):
            for asset in ("xtb-pbe0.js", "xtb-pbe0-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 113):
            for asset in ("xtb-pair.js", "xtb-pair-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 112):
            for asset in ("xtb-thermo.js", "xtb-thermo-view.js"):
                view = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert view and second.request("/assets/" + asset) == view
        if series >= (0, 111):
            view = (root / "MolWeave" / "web" / "assets" / "reference-day.js").read_bytes()
            assert view and second.request("/assets/reference-day.js") == view
            assert set(second.request("/api/reference-day")) == {"as_of", "window_start"}
        if series >= (0, 110):
            view = (root / "MolWeave" / "web" / "assets" / "journal-retry.js").read_bytes()
            assert view and second.request("/assets/journal-retry.js") == view
        if series >= (0, 101):
            view = (root / "MolWeave" / "web" / "assets" / "preview-leave.js").read_bytes()
            assert view and second.request("/assets/preview-leave.js") == view
        if series >= (0, 97):
            view = (root / "MolWeave" / "web" / "assets" / "doi-finder.js").read_bytes()
            assert view and second.request("/assets/doi-finder.js") == view
        if series >= (0, 95):
            view = (root / "MolWeave" / "web" / "assets" / "site-receive.js").read_bytes()
            assert view and second.request("/assets/site-receive.js") == view
        if series >= (0, 93):
            view = (root / "MolWeave" / "web" / "assets" / "chemical-hits.js").read_bytes()
            assert view and second.request("/assets/chemical-hits.js") == view
        if series >= (0, 92):
            view = (root / "MolWeave" / "web" / "assets" / "byline-review.js").read_bytes()
            assert view and second.request("/assets/byline-review.js") == view
        if series >= (0, 91):
            view = (root / "MolWeave" / "web" / "assets" / "surface-plan.js").read_bytes()
            assert b"surface_study" in view and second.request("/assets/surface-plan.js") == view
        if series >= (0, 90):
            form = (root / "MolWeave" / "web" / "assets" / "model.js").read_bytes()
            assert b"textStart" in form and b"start-tools" in form
            assert second.request("/assets/model.js") == form
            for guide in ("README.md", "README_AI.md", "MANUAL.md", "AI_MANUAL.md"):
                assert (root / "MolWeave" / guide).is_file()
        if series >= (0, 89):
            asset = (root / "MolWeave" / "web" / "assets" / "neutral-cp.js").read_bytes()
            assert asset and second.request("/assets/neutral-cp.js") == asset
        if series >= (0, 88):
            asset = (root / "MolWeave" / "web" / "assets" / "assembly.js").read_bytes()
            assert asset and second.request("/assets/assembly.js") == asset
        if series >= (0, 87):
            pc = (root / "MolWeave" / "web" / "assets" / "pubchem.js").read_bytes()
            assert pc and second.request("/assets/pubchem.js") == pc
        if series >= (0, 86):
            pair = (root / "MolWeave" / "web" / "assets" / "li-pair.js").read_bytes()
            assert pair and second.request("/assets/li-pair.js") == pair
        if series >= (0, 15):
            project_guards.check_terms(second, reading)
        if series >= (0, 16):
            trajectory.check_neighbors(second, sampled_trajectory)
        if series >= (0, 17):
            trajectory.check_neighbor_structure(second, sampled_trajectory)
        if series >= (0, 28):
            questions = project_guards.check_questions(second)
        if series >= (0, 29):
            completed = project_guards.check_geometry(second, completed, wait_job, archive_for)
        if series >= (0, 18):
            prior_checklist = csl_libraries.checklist(second, citations)
        if series >= (0, 19):
            import cp2k_grid

            grids = cp2k_grid.exercise(second)
        if series >= (0, 21):
            parent = csl_libraries.trace_preview(second, citations)
        if series >= (0, 22):
            # The original files never go through the API. Verify that the browser
            # receives the local parser, reader and view from this exact package.
            for asset in ("trace-compare.js", "trace-files.js", "trace-review.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            print("Offline comparison scripts served verbatim from the portable ZIP OK")
        if series >= (0, 23):
            for asset in ("difference.js", "difference-plot.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            print("Signed density viewer modules served verbatim from the portable ZIP OK")
        if series >= (0, 24):
            script = (root / "MolWeave" / "web" / "assets" / "li-cp.js").read_bytes()
            assert script and second.request("/assets/li-cp.js") == script
        if series >= (0, 25):
            for asset in ("difference-line.js", "difference-line-plot.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            print("Direct density line viewer modules served verbatim from the portable ZIP OK")
        if series >= (0, 26):
            script = (root / "MolWeave" / "web" / "assets" / "journal.js").read_bytes()
            assert script and second.request("/assets/journal.js") == script
            journal = csl_libraries.journal_text(second)
        if series >= (0, 30):
            script = (root / "MolWeave" / "web" / "assets" / "citing.js").read_bytes()
            assert script and second.request("/assets/citing.js") == script
            incoming = csl_libraries.citing_preview(second, citations)
        if series >= (0, 31):
            script = (root / "MolWeave" / "web" / "assets" / "stored.js").read_bytes()
            assert script and second.request("/assets/stored.js") == script
            stored = csl_libraries.stored_preview(second)
        if series >= (0, 32):
            script = (root / "MolWeave" / "web" / "assets" / "reading.js").read_bytes()
            assert script and second.request("/assets/reading.js") == script
            title_screen = csl_libraries.reading_screen(second, stored[0])
        if series >= (0, 33):
            script = (root / "MolWeave" / "web" / "assets" / "conformer-pbe0.js").read_bytes()
            assert script and second.request("/assets/conformer-pbe0.js") == script
            project_guards.check_conformer_inputs(second, completed)
        if series >= (0, 34):
            script = (root / "MolWeave" / "web" / "assets" / "conformer-g09.js").read_bytes()
            assert script and second.request("/assets/conformer-g09.js") == script
            project_guards.check_gaussian_exchange(second, completed)
        if series >= (0, 38):
            for asset in ("conformer-job.js", "torsion.js", "torsion-view.js", "torsion-point.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            project_guards.check_torsion_inputs(second, completed, xtb_python is not None)
        if series >= (0, 37):
            script = (root / "MolWeave" / "web" / "assets" / "import-review.js").read_bytes()
            assert script and second.request("/assets/import-review.js") == script
            selection = csl_libraries.import_subset(second)
        if series >= (0, 69):
            wos = csl_libraries.wos_subset(second)
        if series >= (0, 42):
            script = (root / "MolWeave" / "web" / "assets" / "journal-favorites.js").read_bytes()
            assert script and second.request("/assets/journal-favorites.js") == script
            favorites = project_guards.check_favorites(second, reading)
        if series >= (0, 43):
            for asset in ("sdf-group.js", "sdf-origin.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
        if series >= (0, 44):
            script = (root / "MolWeave" / "web" / "assets" / "frame-project.js").read_bytes()
            assert script and second.request("/assets/frame-project.js") == script
        if series >= (0, 45):
            script = (root / "MolWeave" / "web" / "assets" / "frame-energy.js").read_bytes()
            assert script and second.request("/assets/frame-energy.js") == script
        if series >= (0, 46):
            script = (root / "MolWeave" / "web" / "assets" / "search-source.js").read_bytes()
            assert script and second.request("/assets/search-source.js") == script
            project_guards.check_article_wait(second, reading)
        if series >= (0, 47):
            script = (root / "MolWeave" / "web" / "assets" / "frame-geometry.js").read_bytes()
            assert script and second.request("/assets/frame-geometry.js") == script
        if series >= (0, 48):
            for asset in ("periodic-neighbors.js", "periodic-map.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
        if series >= (0, 49):
            for asset in ("force-view.js", "force-map.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
        if series >= (0, 54):
            for asset in ("merged-library.js", "merged-view.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            merged = csl_libraries.merged_library(second, citations, journal)
        if series >= (0, 65):
            for asset in ("evidence-matrix.js", "matrix-view.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            matrix = csl_libraries.evidence_matrix(second, citations, journal)
        if series >= (0, 66):
            for asset in ("periodic-rdf.js", "rdf-view.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            rdf_request = trajectory.periodic_rdf(second)
        if series >= (0, 67):
            script = (root / "MolWeave" / "web" / "assets" / "lammps-dump.js").read_bytes()
            assert script and second.request("/assets/lammps-dump.js") == script
            dump_request = trajectory.lammps_dump(second)
        if series >= (0, 68):
            script = (root / "MolWeave" / "web" / "assets" / "rdf-neighbors.js").read_bytes()
            assert script and second.request("/assets/rdf-neighbors.js") == script
            detail_request = trajectory.rdf_neighbors(second, rdf_request, dump_request)
        if series >= (0, 55):
            for asset in ("frontier.js", "frontier-view.js", "frontier-plot.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            project_guards.check_frontier(second)
        if series >= (0, 56):
            script = (root / "MolWeave/web/assets/research-doc.js").read_bytes()
            assert script and second.request("/assets/research-doc.js") == script
            project_guards.check_research_doc(second)
        if series >= (0, 57):
            script = (root / "MolWeave/web/assets/rank-preview.js").read_bytes()
            assert script and second.request("/assets/rank-preview.js") == script
            project_guards.check_rank_preview(second)
        if series >= (0, 58):
            for asset in ("esp.js", "esp-view.js", "esp-plot.js", "pyscf-task.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            project_guards.check_esp(second)
        if series >= (0, 59):
            for asset in ("xrd.js", "xrd-view.js", "xrd-plot.js"):
                script = (root / "MolWeave" / "web" / "assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            project_guards.check_xrd(second)
        if series >= (0, 60):
            for asset, name in (
                ("method-reader.js", "web/assets/method-reader.js"),
                ("method-clues.mjs", "molweave/literature/method_clues.mjs"),
            ):
                script = (root / "MolWeave" / name).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            project_guards.check_method_reader(second)
        if series >= (0, 63):
            for asset, name in (
                ("ir-compare.js", "web/assets/ir-compare.js"),
                ("ir-compare-view.js", "web/assets/ir-compare-view.js"),
                ("ir-compare.mjs", "molweave/compute/ir_compare.mjs"),
            ):
                script = (root / "MolWeave" / name).read_bytes()
                assert script and second.request("/assets/" + asset) == script
        if series >= (0, 64):
            for asset, name in (
                ("finder.js", "web/assets/finder.js"),
                ("task-finder.mjs", "molweave/task_finder.mjs"),
            ):
                script = (root / "MolWeave" / name).read_bytes()
                assert script and second.request("/assets/" + asset) == script
        if series >= (0, 70):
            for asset in ("g09-opt.js", "g09-opt-view.js"):
                script = (root / "MolWeave/web/assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            opt_request = project_guards.check_g09_opt(second)
        if series >= (0, 71):
            for asset in ("g09-pair.js", "g09-pair-view.js"):
                script = (root / "MolWeave/web/assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            pair_request = project_guards.check_g09_pair(second)
        if series >= (0, 72):
            for asset in ("g09-thermo.js", "g09-thermo-view.js"):
                script = (root / "MolWeave/web/assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            thermo_request = project_guards.check_g09_thermo(second)
        if series >= (0, 73):
            for asset in ("lammps-msd.js", "lammps-msd-view.js"):
                script = (root / "MolWeave/web/assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            msd_request = project_guards.check_lammps_msd(second)
        if series >= (0, 74):
            for asset in ("g09-combined.js", "g09-combined-view.js"):
                script = (root / "MolWeave/web/assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            combined_request = project_guards.check_g09_combined(second)
        if series >= (0, 75):
            for asset in ("g09-input.js", "g09-input-view.js"):
                script = (root / "MolWeave/web/assets" / asset).read_bytes()
                assert script and second.request("/assets/" + asset) == script
            input_request = project_guards.check_g09_input(second)
        if series >= (0, 76):
            for asset, name in (
                ("study-routes.js", "web/assets/study-routes.js"),
                ("study-routes.mjs", "molweave/study_routes.mjs"),
            ):
                script = (root / "MolWeave" / name).read_bytes()
                assert script and second.request("/assets/" + asset) == script
        if series >= (0, 77):
            checker = (root / "MolWeave/web/assets/report-check.js").read_bytes()
            assert checker and second.request("/assets/report-check.js") == checker
    if privacy:
        openalex_privacy.check_files(root, reading)
    if xtb_python or relax:
        # Reopen and verify that a historical result exports without an installed engine.
        with service(root, "recover", comparison_day=comparison_day) as third:
            assert not third.state["capabilities"]["xtb"]["available"]
            restored = third.request("/api/projects/" + glyme["id"])
            assert restored == glyme
            if series >= (0, 49) and xtb_python:
                assert check_force_map(third, restored) == original_forces
            if relax:
                curation.restored(third, reading, archive_for)
            if series >= (0, 42):
                project_guards.check_favorites(third, restored, favorites)
            if frequency:
                for item in spectra:
                    frequency.restored(third, item, archive_for, lambda **data: recompute(root, **data))
            if refine and xtb_python:
                refine.restored(third, refined, archive_for, lambda **data: recompute(root, **data))
                if series >= (0, 53):
                    for item in [*spectra, refined]:
                        frequency.isotopes(third, item)
                        if series >= (0, 61):
                            frequency.infrared(third, item)
            if distance:
                distance.restored(third, sampled, archive_for)
            if alpb:
                assert third.credits == first.credits
                alpb.restored(third, pairs, archive_for)
                if series >= (0, 52):
                    alpb.restored_media(third, media_project, archive_for)
                print("Standalone software citations and separate paper exports verified")
            if series >= (0, 9):
                trajectory.restored(third, measured, archive_for)
            if series >= (0, 44):
                trajectory.check_frame_child(third, independent, archive_for)
            if series >= (0, 45):
                trajectory.check_points(third, measured, points)
            if series >= (0, 10):
                trajectory.check_sample(third, sampled_trajectory, archive_for)
            if series >= (0, 11):
                csl_libraries.restored(third, citations, archive_for)
            if series >= (0, 26):
                csl_libraries.restored(third, journal, archive_for)
            if series >= (0, 54):
                csl_libraries.merged_library(third, citations, journal, merged)
            if series >= (0, 65):
                csl_libraries.evidence_matrix(third, citations, journal, matrix)
            if series >= (0, 66):
                third.request("/api/periodic-rdf/download", rdf_request, expected=409)
            if series >= (0, 67):
                third.request("/api/periodic-rdf/download", dump_request, expected=409)
            if series >= (0, 68):
                third.request("/api/periodic-rdf/download", detail_request, expected=409)
            if series >= (0, 70):
                third.request("/api/gaussian/optimization/download", opt_request, expected=409)
            if series >= (0, 71):
                third.request("/api/gaussian/pair/download", pair_request, expected=409)
            if series >= (0, 72):
                third.request("/api/gaussian/thermo/download", thermo_request, expected=409)
            if series >= (0, 73):
                third.request("/api/lammps-msd/download", msd_request, expected=409)
            if series >= (0, 74):
                third.request("/api/gaussian/combined/download", combined_request, expected=409)
            if series >= (0, 75):
                third.request("/api/gaussian/input/download", input_request, expected=409)
            if series >= (0, 37):
                csl_libraries.restored_subset(third, selection, archive_for)
            if series >= (0, 69):
                csl_libraries.restored_wos(third, wos, archive_for)
            if series >= (0, 18):
                csl_libraries.checklist(third, citations, prior_checklist)
            if series >= (0, 28):
                for project in questions:
                    assert third.request("/api/projects/" + project["id"]) == project
            if series >= (0, 29):
                assert third.request("/api/projects/" + completed["id"]) == completed
            if series >= (0, 19):
                cp2k_grid.restored(third, grids)
            if series >= (0, 21):
                csl_libraries.trace_preview(third, citations, parent)
            if series >= (0, 30):
                csl_libraries.citing_preview(third, citations, incoming)
            if series >= (0, 31):
                csl_libraries.stored_preview(third, stored)
            if series >= (0, 32):
                csl_libraries.reading_screen(third, stored[0], title_screen)
            if series >= (0, 14):
                trajectory.check_li_draft(third, sampled_trajectory)
            if xtb_python:
                check_export(third, restored, batch, relax)
            if batch and xtb_python:
                rdkit = third.request("/api/projects/" + completed["id"])
                assert rdkit == completed
                check_export(third, rdkit, batch)
        if batch and xtb_python:
            with service(root, "partial", xtb_python, audit=True, deny_second=True) as partial:
                failed = batch.check_failure(partial, glyme, wait_job)
                if relax:
                    relax.reject_partial(partial, failed)
                if alpb:
                    alpb.check_failure(partial, wait_job, archive_for)


def main():
    if not __debug__:
        raise SystemExit("Tests require assertions. Run without -O.")
    if os.name == "nt":
        # Redirected Python streams can otherwise inherit a legacy Windows code page.
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="Native ZIP or directory containing it and .zip.sha256"
    )
    parser.add_argument(
        "--commit", help="Require this full build commit SHA (PREVIEW for local development)"
    )
    parser.add_argument("--work-dir", type=Path, help="Parent of a disposable installation")
    parser.add_argument(
        "--xtb-python",
        type=Path,
        help="Authorize the built-in GFN2-xTB release checks with this absolute local Python (tblite 0.8.0)",
    )
    args = parser.parse_args()
    exe = args.xtb_python
    if exe and (
        not exe.is_absolute()
        or exe.as_posix().startswith("//")
        or not exe.is_file()
        or not os.access(exe, os.X_OK)
    ):
        parser.error("--xtb-python requires an executable absolute local path")
    if args.work_dir:
        args.work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mw 测试 ", dir=args.work_dir) as tmp:
        root = Path(tmp).resolve()
        build = install(args.source, root, native_target(), args.commit)
        exercise(root, build["version"], exe)
    print("PASS: native ZIP, launcher, lock, service restart and cleanup")


if __name__ == "__main__":
    # -I excludes even this trusted test directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
