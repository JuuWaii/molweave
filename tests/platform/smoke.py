"""Opt-in test for a trusted, extracted native bundle. Never invokes an external engine."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from http.client import HTTPConnection
from pathlib import Path
from zipfile import ZipFile


def exercise(port):
    token = ""

    def request(url, payload=None):
        http = HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            if payload is None:
                http.request("GET", url)
            else:
                headers = {"Content-Type": "application/json", "X-MolWeave-Token": token}
                http.request("POST", url, json.dumps(payload).encode(), headers)
            response = http.getresponse()
            body = response.read()
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status} {url} {body[:200]!r}")
            if response.getheader("Content-Type", "").startswith("application/json"):
                return json.loads(body)
            return body
        finally:
            http.close()

    assert b"/assets/app.js" in request("/")
    assert request("/assets/app.js") and request("/assets/style.css")
    assert b"LicenseRef-MolWeave-NC-Attribution-1.0" in request("/license")
    assert b"https://github.com/JuuWaii/molweave" in request("/notice")
    state = request("/api/bootstrap")
    token = state["token"]
    assert not state["projects"]
    engines = state["capabilities"]
    assert engines["rdkit"]["available"]
    assert not any(
        engines[name]["available"] for name in ("gaussian", "pyscf", "cp2k", "vmd", "pymol", "xtb")
    )
    for fmt, engine, suffix in (("xyz", "gaussian", ".gjf"), ("poscar", "cp2k", ".inp")):
        example = next(ex for ex in state["examples"] if ex["systems"][0]["format"] == fmt)
        p = request(
            "/api/projects", {k: example[k] for k in ("name", "direction", "solvent", "systems")}
        )
        assert p["structures"] and p["figures"]
        plan = next(plan for plan in p["plans"] if plan["ready"] and engine in plan["engines"])
        url = "/api/projects/" + p["id"]
        selected = request(url + "/select", {"plan_id": plan["id"]})
        assert not selected["results"]
        if fmt == "xyz":
            item = state["trajectory_example"]
            imported = request(
                url + "/trajectory", {"system_id": item["system_id"], "text": item["text"]}
            )
            assert any(
                r["engine"] == "trajectory" and r["status"] == "success" for r in imported["results"]
            )
        archive = request(request(url + "/export", {})["url"])
        with ZipFile(io.BytesIO(archive)) as z:
            assert z.testzip() is None
            assert {"report.html", "report.md", "manifest.json", "SHA256SUMS"} <= set(z.namelist())
            assert any(n.endswith(".png") for n in z.namelist())
            assert any(n.endswith(suffix) for n in z.namelist())
            print(example["name"], plan["id"], len(z.namelist()), "files OK")


def main(folder):
    if not __debug__:
        raise SystemExit("Run without -O")
    python = folder / ("runtime/python.exe" if os.name == "nt" else "runtime/bin/python3.11")
    if not python.is_file():
        python = folder / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    launcher = ["cmd.exe", "/d", "/c", "Start-MolWeave.cmd"] if os.name == "nt" else ["sh", "start.sh"]
    work = Path(__file__).resolve().parents[2] / ".local/pack"
    work.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC"}
        }
        env.update(MOLWEAVE_HOME=tmp, HOME=tmp, USERPROFILE=tmp, TMPDIR=tmp, TEMP=tmp, TMP=tmp)
        subprocess.run([*launcher, "--check"], env=env, cwd=folder, check=True, timeout=120)
        log = Path(tmp) / "server.log"
        with log.open("wb") as out:
            proc = subprocess.Popen(
                [python, "-IB", "-X", "utf8", "start.py", "--port", "0", "--no-browser"],
                env=env,
                cwd=folder,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
            try:
                for _ in range(600):
                    text = log.read_bytes()
                    port = re.search(rb"http://127\.0\.0\.1:(\d+)/", text)
                    if port and b"Application startup complete" in text:
                        exercise(int(port[1]))
                        return
                    if proc.poll() is not None:
                        break
                    time.sleep(0.1)
                raise RuntimeError(log.read_text("utf-8", errors="replace"))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
