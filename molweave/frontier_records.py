"""A private bundle per restricted SCF. No artifact is borrowed from an ordinary job."""

import json
import re
from datetime import datetime

from . import (
    __version__,
    frame_origin,
    lithium,
    schema_versions,
    sdf_origin,
    storage,
    torsion_followup,
    visual,
    workflow,
)
from .compute import _frontier as calc
from .compute import _frontier_worker as worker
from .compute import _run
from .compute._frontier_worker import digest, encode, require
from .geometry_source import fingerprint
from .storage import Conflict, Missing, check_id, safe_path
from .visual.prepare import check_smiles_graph

ENGINE = "pyscf-frontier"
INVALID = "前线轨道原件、摘要或计算条件不一致，无法使用。请检查项目与备份。"
_BAD = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    OSError,
    Missing,
)
MAX_RUNS = 8
LIMITATIONS = [
    "一轮气相闭壳层固定几何 SCF。只算完整体系，不优化、不算片段或反平衡校正。",
    "同一空间盒内取 HOMO、LUMO 及两侧各一条可用邻轨道。49³ 离散采样可能漏掉节点附近细节，有限盒会截断尾部。",
    "振幅单位 bohr⁻³ᐟ²。正负表示相位，整条轨道可同时翻号，不代表电荷或电子密度。近简并时单条形状可变。",
    "基组不含额外弥散函数，虚轨道尤其需核对。轨道能差不能直接当作吸收能、实验带隙、反应性或机理证据。",
]


def _smiles_coordinates(st):
    """The saved RDKit V2000 copy is rounded to four decimals. Never re-embed it."""
    from rdkit import Chem, rdBase

    with rdBase.BlockLogs():
        mol = Chem.MolFromMolBlock(st["sdf"], sanitize=False, removeHs=False)
    require(mol is not None and mol.GetNumConformers() == 1)
    require(mol.GetNumAtoms() == len(st["atoms"]))
    coords = mol.GetConformer().GetPositions()
    for atom, pos, original in zip(mol.GetAtoms(), coords, st["atoms"], strict=True):
        require(atom.GetSymbol() == original["element"])
        require(all(abs(x - original[k]) <= 0.000050001 for k, x in zip("xyz", pos, strict=True)))


def _original(store, p, system, st):
    def read(name):
        (item,) = [f for f in p["files"] if f["path"] == "structures/s1/s1" + name]
        require(item["scope"] == "structure" and item["system_id"] == "s1" and not item.get("run_id"))
        return store.file(p, item).read_bytes()

    require(st["xyz"].encode() == read(".xyz"))
    fmt = system["format"]
    require(fmt == st["format"] and fmt in ("xyz", "pdb", "smiles"))
    if fmt == "smiles":
        check_smiles_graph(system, st)
        if st.get("sdf"):
            require(read(".sdf") == st["sdf"].encode())
            _smiles_coordinates(st)
    else:
        require(system["text"] == st["original"] == read("-original." + fmt).decode())
        parsed = visual.prepare_structure(system)
        require(parsed["xyz"] == st["xyz"] and not any(parsed["pbc"]))


def prepare(store, p):
    plan = workflow.selected(p)
    if not plan.get("ready") or plan["id"] not in worker.PLANS or len(p["systems"]) != 1:
        raise Conflict("请选择已就绪的单体系 HF/STO-3G、PBE0/def2-SVP 或单锂 PBE0 气相方案。")
    try:
        frame_origin.verify(store, p)
        sdf_origin.verify(store, p)
        torsion_followup.verify_project(store, p, replay=False)
        (system,), (st,) = p["systems"], p["structures"]
        require(system["id"] == st["id"] == "s1")
        require(
            not any(
                obj.get("cell")
                or obj.get("periodic")
                or any(obj.get("pbc", []))
                or obj.get("solvent_model")
                for obj in (p, system, st)
            )
        )
        structures = _run._structures(p, plan, "pyscf")
        ((sid, _, payload),) = _run._open_jobs(p, plan, structures)
        require(sid == "s1")
        if plan["id"] == lithium.PLAN:
            lithium._inputs(store, p)
        _original(store, p, system, st)
        selection = next((e for e in reversed(p["events"]) if e["action"] == "select"), {})
        require(selection.get("plan_id") == plan["id"])
        binding = fingerprint([p["id"], selection, plan, digest(payload)])
        data = worker.job(
            plan["id"],
            json.loads(payload)["atoms"],
            digest(system["text"].encode()),
            binding,
            st.get("fragments", []),
        )
        require(digest(st["xyz"].encode()) == data["geometry_sha256"])
        for field in ("charge", "multiplicity"):
            require(type(system[field]) is int and system[field] == st[field] == data[field])
        return data
    except _BAD as error:
        raise Conflict(
            "请核对原始结构及方案。仅限非周期气相 H/C/N/O/F 中性单重态或单锂专项 +1 单重态，2–24 个原子（HF 至多 12），至多 80 电子，原子间距 0.35–20 Å。"
        ) from error


def describe(data):
    _, origin, step = worker.grid(data)
    return {
        **{k: v for k, v in data.items() if k not in {"origin_sha256", "input_groups"}},
        "xyz": worker.xyz(data["atoms"]).decode(),
        "atoms": [
            {"index": i, "element": e, "xyz_angstrom": pos}
            for i, (e, pos) in enumerate(data["atoms"], 1)
        ],
        "input_sha256": digest(encode(data)),
        "fragment_count": len(data["input_groups"]),
        "grid": {
            "size": worker.SIZE,
            "origin_angstrom": [x * worker.BOHR for x in origin],
            "step_angstrom": [x * worker.BOHR for x in step],
            "margin_bohr": worker.MARGIN,
        },
        "limitations": LIMITATIONS,
    }


def fits(p, data):
    size, count = storage.usage(p)
    limits = calc.limits(data)
    return (
        len(p.get("frontier_runs", [])) < MAX_RUNS
        and size + sum(limits.values()) + 16384 <= storage.MAX_TOTAL
        and count + len(limits) + 1 <= storage.MAX_FILES
    )


def _header(data, rid, created, verified):
    require(datetime.fromisoformat(created).tzinfo is not None)
    return dict(
        run_id=rid,
        created_at=created,
        status="success",
        **{k: data[k] for k in ("system_id", "plan_id", "method", "basis")},
        **{k: verified[k] for k in ("homo", "lumo", "gap_ev")},
    )


def _receipt(header, version, files):
    return encode(
        {"header": header, "version": version, "sha256": {k: digest(v) for k, v in files.items()}}
    )


def save(store, p, data, rid, files, verified):
    require(fits(p, data) and not any(e.get("frontier_run_id") == rid for e in p["events"]))
    header = _header(data, rid, storage.timestamp(), verified)
    receipt = _receipt(header, __version__, files)
    contents = dict(files, **{"receipt.json": receipt})
    size = sum(map(len, contents.values()))
    with store.transaction(p) as bundle:
        require(
            bundle.size + size <= storage.MAX_TOTAL
            and bundle.count + len(contents) <= storage.MAX_FILES
        )
        for name, content in contents.items():
            path = bundle.root / name
            path.write_bytes(content)
            require(path.read_bytes() == content)
        index = {
            "header": header,
            "count": len(contents),
            "size": size,
            "bundle": bundle.key,
            "sha256": digest(receipt),
        }
        p.setdefault("frontier_runs", []).append(index)
        workflow.event(
            p, ENGINE, frontier_run_id=rid, plan_id=header["plan_id"], index_sha256=fingerprint(index)
        )
    return True


def _replay(store, p, data, index, viewer):
    def read(name, limit):
        with safe_path(folder, name).open("rb") as stream:
            b = stream.read(limit + 1)
        require(0 < len(b) <= limit)
        return b

    folder = safe_path(store.project_dir(p["id"]), "files/" + check_id(index["bundle"]), regular=False)
    receipt = read("receipt.json", 16384)
    require(digest(receipt) == index["sha256"])
    files = {k: read(k, n) for k, n in calc.limits(data).items()}
    row = index["header"]
    version = json.loads(receipt)["version"]
    require(version in schema_versions(55) and receipt == _receipt(row, version, files))
    require(
        index["size"] == len(receipt) + sum(map(len, files.values()))
        and index["count"] == len(files) + 1
    )
    result = calc.verify(data, row["run_id"], files, viewer=viewer)
    require(encode(row) == encode(_header(data, row["run_id"], row["created_at"], result)))
    return {**describe(data), **row, **result, "producer_version": version}, dict(
        files, **{"receipt.json": receipt}
    )


def verified(store, p, rid=None, *, viewer=False):
    try:
        rows = p.get("frontier_runs", [])
        events = []
        for event in reversed(p["events"]):
            if event["action"] == "select":
                break
            if event["action"] == ENGINE or "frontier_run_id" in event:
                events.append(event)
        require(type(rows) is list and len(rows) == len(events) <= MAX_RUNS)
        data = prepare(store, p) if rows else None
        found, seen = [], set()
        for index, event in zip(rows, reversed(events), strict=True):
            key = index["header"]["run_id"]
            require(
                re.fullmatch("[0-9a-f]{12}", key)
                and key not in seen
                and event["action"] == ENGINE
                and event["frontier_run_id"] == key
                and event["plan_id"] == p["selected_plan_id"]
                and event["index_sha256"] == fingerprint(index)
            )
            seen.add(key)
            if rid is None or key == rid:
                found.append(_replay(store, p, data, index, viewer))
        require(rid is None or len(found) == 1)
        return found
    except _BAD as error:
        raise Conflict(INVALID) from error
