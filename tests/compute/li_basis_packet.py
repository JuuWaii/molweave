"""A real PySCF 2.15.0 ten-point water complex, re-bound only inside offline tests.

The coordinates and path-free SCF records in li-basis-water.json come from
the built-in teaching guess. No calculation is substituted in the application.
"""

import io
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from molweave import __version__, li_basis_export
from molweave import frontier_records as records
from molweave.compute import _li_basis as calc
from molweave.compute import _li_basis_worker as worker
from molweave.compute._li_basis_worker import digest, encode

FIXTURE = Path(__file__).parent / "evidence" / "li-basis-water.json"
RID = "0123456789ab"


def job():
    return worker.job(json.loads(FIXTURE.read_bytes())["atoms"], "0" * 64, "b" * 64)


def replay(data, rid=RID, *, cancelled=None, deadline=None, progress=None, change=None):
    fixture = json.loads(FIXTURE.read_bytes())
    assert data["atoms"] == fixture["atoms"]
    points = list(worker.points(data, rid))
    logs, rows = [], []
    for point, record in zip(points, fixture["points"], strict=True):
        logs.append(("\n".join(record.pop("transcript")) + "\n").encode())
        assert record["basis"] == point["basis"] and record["key"] == point["key"]
        rows.append(dict(point, **record, converged=True))
    if change:
        change(rows, logs)
    # Re-pack modified data even in negative tests. Consistent hashes alone are insufficient.
    return _originals(data, rid, points, rows, logs)


def _originals(data, rid, points, rows, logs):
    done = encode({"schema": data["schema"], "points": rows})
    log = b"".join(
        worker.heading(p) + body + b"result_sha256=" + digest(encode(r)).encode() + b"\n"
        for p, body, r in zip(points, logs, rows, strict=False)
    )
    return {
        "job.json": encode(data),
        "run.txt": rid.encode(),
        "geometry.xyz": worker.base.xyz(data["atoms"]),
        "output.log": log + b"done_sha256=" + digest(done).encode() + b"\n",
        "done.json": done,
    }


def packet(rid=RID):
    data = job()
    raw = replay(data, rid)
    return _archive(data, rid, raw)


def _archive(data, rid, raw):
    values = calc.verify(data, rid, raw)
    field = records.LI_BASIS
    header = records._header(data, rid, "2026-12-30T02:10:00.000+00:00", values, field)
    raw["receipt.json"] = records._receipt(header, __version__, raw)
    view = {**records.describe(data, field), **header, **values, "producer_version": __version__}
    return li_basis_export.archive(view, raw).body


def synthetic(atoms, *, rid="feed00000001", offsets=(0.0, 0.0), versions=None, change=None):
    """Algorithm test ONLY. All point energies and iteration records below are invented.

    Never run this as a calculation or distribute the generated packets as evidence.
    Use intentionally simple one-cycle numbers independent of the water measurements.
    """
    data = worker.job(atoms, digest(b"synthetic unit test"), digest(b"synthetic pair"))
    versions = versions or json.loads(FIXTURE.read_bytes())["points"][0]["versions"]
    points = list(worker.points(data, rid))
    rows, logs = [], []
    for i, p in enumerate(points):
        j = i // 5
        energy = (-83.05 + offsets[j], -7.0, -76.0, -7.001, -76.005)[i % 5] - (0.002 * j)
        final = format(energy, ".15g")
        log = (
            "method = RKS\nSCF conv_tol = 1e-10\nSCF max_cycles = 80\ndirect_scf = True\n"
            f"XC library pyscf.dft.libxc version {versions['libxc']}\nXC functionals = PBE0\n"
            f"init E= {final}\ncycle= 1 E= {final}  delta_E= 0  |g|= 0  |ddm|= 0\n"
            f"Extra cycle  E= {final}  delta_E= 0  |g|= 0  |ddm|= 0\nconverged SCF energy = {final}\n"
        ).encode()
        logs.append(log)
        rows.append(
            dict(
                p,
                converged=True,
                versions=versions,
                energy_eh=energy,
                scf_history_eh=[energy],
                cycles=1,
                trace_ds=float(p["electrons"]),
                grid_points=100 + i,
                scf_log_sha256=digest(log),
            )
        )
    if change:
        change(rows)
    return _archive(data, rid, _originals(data, rid, points, rows, logs))


def repack(files):
    buf = io.BytesIO()
    sums = "".join(f"{digest(v)}  {k}\n" for k, v in sorted(files.items()) if k != "SHA256SUMS")
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as z:
        for k, v in {**files, "SHA256SUMS": sums.encode()}.items():
            z.writestr(k, v)
    return buf.getvalue()


def samples(directory):
    water = packet()
    with ZipFile(io.BytesIO(water)) as z:
        files = {k: z.read(k) for k in z.namelist()}
    summary = json.loads(files["summary.json"])
    summary["delta_cp_kj_mol"] += 1
    files["summary.json"] = json.dumps(summary, sort_keys=True, ensure_ascii=False, indent=2).encode()
    moved = job()["atoms"]
    moved[1][1][1] = -2.35
    reordered = [moved[1], moved[0], *moved[2:]]
    directory.mkdir(exist_ok=True)
    for name, raw in (
        ("water", water),
        ("shifted", synthetic(moved, offsets=(0.002, 0.001))),
        ("mismatch", synthetic(reordered, rid="feed00000002")),
        ("other", packet("abcdef012345")),
        ("inputs", li_basis_export.inputs(job()).body),
        ("bad", repack(files)),
    ):
        with (directory / f"{name}.zip").open("xb") as fp:
            fp.write(raw)


if __name__ == "__main__":
    samples(Path(sys.argv[1]))
