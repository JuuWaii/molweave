"""A self-contained receipt for one chosen geometry. Never follow links back to a parent."""

from __future__ import annotations

import re
from hashlib import sha256

from . import schema_versions
from .sdf_group import fingerprint
from .storage import Conflict, Missing, encode
from .visual.formats import read_xyz, xyz_text
from .visual.prepare import _fragments

ROOT = "structures/frame/"
SCHEMA = "molweave.original-frame.v1"
BROKEN = "所选原帧的来源记录、原子编号、电子态或坐标不一致。请恢复完整项目或从原件重新核对。"
NOTE = "来源是建项时核对的快照。重开和导出仅核对本项目留存的原帧及摘要，不重新读取父项目。"


def require(ok):
    if not ok:
        raise Conflict(BROKEN)


def _sha(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def _check_graph(data, elements):
    """Allow only an indexed, explicit CTAB graph, never SDF user properties."""
    g = data["graph"]
    require(
        set(g) == {"atoms", "bonds", "chiral_flag", "stereo_format"}
        and fingerprint(g) == data["graph_sha256"]
        and g["stereo_format"] in {"", data["version"]}
        and type(g["chiral_flag"]) is int
        and g["chiral_flag"] in (0, 1)
        and 2 <= len(elements) == len(g["atoms"]) <= 512
        and len(g["bonds"]) <= 1024
    )
    for a, symbol in zip(g["atoms"], elements, strict=True):
        require(
            set(a) == {"element", "formal_charge", "valence", "parity"}
            and a["element"] == symbol
            and all(type(a[k]) is int for k in ("formal_charge", "valence", "parity"))
            and abs(a["formal_charge"]) <= 15
            and -1 <= a["valence"] <= 14
            and a["parity"] in (0, 1, 2)
        )
    require(
        type(data["formal_charge"]) is int
        and sum(a["formal_charge"] for a in g["atoms"]) == data["formal_charge"]
    )
    seen = set()
    for b in g["bonds"]:
        pair = (min(b["a"], b["b"]), max(b["a"], b["b"]))
        require(
            set(b) == {"a", "b", "order", "wedge"}
            and all(type(x) is int for x in b.values())
            and 1 <= pair[0] < pair[1] <= len(elements)
            and pair not in seen
            and b["order"] in (1, 2, 3, 4, 9)
            and b["wedge"] in (-1, 0, 1)
            and (not b["wedge"] or b["order"] == 1)
        )
        seen.add(pair)


def check_origin(o, xyz, elements):
    """Check index spaces and the exact selected bytes without assuming a charge from CTAB."""
    require(
        o["schema"] == SCHEMA
        and o["source_version"] in (*schema_versions(1), "0.8.1")
        and re.fullmatch(r"[a-f0-9]{32}", o["source_project_id"])
        and re.fullmatch(r"s[1-8]", o["system_id"])
        and 1 <= int(o["system_id"][1]) <= o["system_count"] <= 8
        and o["units"] == "angstrom"
        and o["role"] in ("primary", "complex", "polymer")
        and _sha(o["source_sha256"])
        and type(o["frame"]) is type(o["frame_count"]) is type(o["atom_count"]) is int
        and 1 <= o["frame"] <= o["frame_count"] <= 2000
        and o["frame_count"] >= 2
        and 2 <= len(elements) == o["atom_count"] <= 20000
        and o["atom_count"] * o["frame_count"] <= 250000
        and xyz.startswith(f"{len(elements)}\nMolWeave XYZ (Angstrom)\n")
        and sha256(xyz.encode("ascii")).hexdigest() == o["xyz_sha256"]
        and _fragments(o["fragments"], len(elements)) == o["fragments"]
    )
    if o["plan_id"] is not None:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", o["plan_id"]))
    if o["source"] == "sdf":
        require(o["source_run_id"] is None and o["sdf"] is not None)
    else:
        require(
            o["source"] == "trajectory"
            and o["plan_id"]
            and re.fullmatch("[a-f0-9]{12}", o["source_run_id"])
        )
    s = o["sdf"]
    if s is not None:
        require(
            o["system_id"] == "s1"
            and o["system_count"] == 1
            and type(s["group_frame"]) is type(s["position"]) is type(s["record_count"]) is int
            and 1 <= s["position"] <= s["record_count"] <= 100
            and s["group_frame"] == o["frame"]
            and o["frame_count"] <= s["record_count"]
            and s["version"] in ("V2000", "V3000")
            and all(_sha(s[k]) for k in ("file_sha256", "group_sha256", "record_sha256"))
        )
        _check_graph(s, elements)


def _binding(p, origin):
    # Names and prose are not chemical identifiers. Bind the actual geometry, state and fragments.
    st = p["structures"][0]
    geometry = {k: st[k] for k in ("atoms", "bonds", "fragments", "charge", "multiplicity", "role")}
    return fingerprint([p["id"], p["version"], geometry, origin])


def persist(bundle, p):
    origin = p["frame_origin"]
    binding = _binding(p, origin)
    origin["origin_sha256"] = binding

    def write(folder):
        files = []
        for path, label, payload in (
            ("selected.xyz", "原始帧 · 去注释的原坐标", p["systems"][0]["text"].encode("ascii")),
            ("origin.json", "原始帧 · 建项来源快照", encode(origin)),
        ):
            (folder / path).write_bytes(payload)
            files.append({"path": path, "system_id": "s1", "label": label, "kind": path.split(".")[1]})
        return {"files": files}

    bundle.collect(ROOT.rstrip("/"), "structure", write)
    return binding


def _file(store, p, path, data):
    (f,) = [a for a in p["files"] if a["path"] == path]
    require(
        f["scope"] == "structure"
        and f["system_id"] == "s1"
        and "run_id" not in f
        and f["kind"] == path.rsplit(".", 1)[-1]
        and f["url"] == f"/api/projects/{p['id']}/files/{f['id']}"
        and f["size"] == len(data)
        and f["sha256"] == sha256(data).hexdigest()
        and store.file(p, f).read_bytes() == data
    )
    return f["bundle"]


def verify(store, p):
    try:
        markers = [e for e in p.get("events", []) if "frame_origin_sha256" in e]
        files = [f for f in p.get("files", []) if f["path"].startswith(ROOT)]
        if "frame_origin" not in p:
            require(not markers and not files)
            return
        (event,) = markers
        (s,), (st,) = p["systems"], p["structures"]
        origin = p["frame_origin"]
        view = dict(origin)
        sha = view.pop("origin_sha256")
        require(
            len(files) == 2
            and event["action"] == "create"
            and sha == event["frame_origin_sha256"] == _binding(p, view)
            and origin["source_project_id"] != p["id"]
            and "sdf_group" not in p
            and "torsion_origin" not in p
            and not p["solvent"]
            and not st["periodic"]
            and not st["cell"]
            and not any(st["pbc"])
            and s["id"] == st["id"] == "s1"
            and s["format"] == st["format"] == "xyz"
            and s["fragments"] == st["fragments"] == origin["fragments"]
            and s["role"] == st["role"] == origin["role"]
            and s["text"] == st["original"]
            and xyz_text(st) == st["xyz"]
        )
        for key in ("charge", "multiplicity"):
            require(
                type(s[key]) is type(st[key]) is int
                and s[key] == st[key] == origin["selected_" + key]
                and (origin[key] is None or origin[key] == s[key])
            )
        raw = s["text"].encode("ascii")
        require(
            _file(store, p, ROOT + "selected.xyz", raw)
            == _file(store, p, ROOT + "origin.json", encode(origin))
            == _file(store, p, "structures/s1/s1-original.xyz", raw)
            == _file(store, p, "structures/s1/s1.xyz", st["xyz"].encode())
        )
        atoms = read_xyz(s["text"]).atoms
        require(atoms == st["atoms"])
        check_origin(origin, s["text"], [a["element"] for a in atoms])
    except (
        Missing,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
    ):
        raise Conflict(BROKEN) from None
