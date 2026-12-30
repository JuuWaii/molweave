"""A private bundle per restricted SCF task. No artifact is borrowed from an ordinary job."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from types import ModuleType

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
from .compute import _esp, _esp_worker, _li_basis, _li_basis_worker, _run
from .compute import _frontier as calc
from .compute import _frontier_worker as worker
from .compute._common import EH_KJ
from .compute._frontier_worker import digest, encode, require
from .geometry_source import fingerprint
from .storage import Conflict, Missing, check_id, safe_path
from .visual.prepare import check_smiles_graph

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


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    first_version: int
    worker: ModuleType
    calc: ModuleType
    indicators: tuple[str, ...]
    limitations: list[str]

    @property
    def engine(self):
        return "pyscf-" + self.key.replace("_", "-")

    @property
    def index(self):
        return f"{self.key}_runs"

    @property
    def tag(self):
        return f"{self.key}_run_id"


FRONTIER = Field("frontier", "前线轨道对照", 55, worker, calc, ("homo", "lumo", "gap_ev"), LIMITATIONS)
ESP = Field(
    "esp",
    "分子表面静电势",
    58,
    _esp_worker,
    _esp,
    ("point_count", "minimum_au", "maximum_au"),
    [
        LIMITATIONS[0],
        "从同一次自洽的密度矩阵计算电子密度和静电势。无穷远为零，正试探电荷在负势处势能降低，在正势处升高。",
        "在 49³ 共同格网上沿格边线性插值。ρ = 0.001 e/bohr³ 交点只给出采样范围，连续曲面的极值和细节可能不同。",
        "红负蓝正，白色为零，±0.05 Eh/e 外仅颜色饱和。请复核构型、步长、等值、相关效应和基组弥散性。",
        "静电势不直接给出原子电荷、活性位点、酸碱性、反应能垒或溶剂化自由能。",
    ],
)


LI_BASIS = Field(
    "li_basis",
    "换基组复算",
    84,
    _li_basis_worker,
    _li_basis,
    ("svp_cp_kj_mol", "tzvp_cp_kj_mol", "delta_cp_kj_mol"),
    [
        "两档各做 5 次独立 RKS 单点，不使用旧能量。固定气相构型、+1 单重态和 Li⁺ / 其余全部中性配体两片段。",
        "PBE0 固定交换相关近似。含极化的 def2-SVP 双 ζ 先给小基组参照，def2-TZVP 三 ζ 增加轨道展开自由度，成本更高。",
        "未加弥散函数或额外色散修正。CP 补偿片段借用对方基函数的影响，不消除所有基组误差。两档差异不能证明基组收敛。",
        "比较固定构型相互作用能，不含片段松弛、温度、熵或溶剂效应，不代表溶液结合自由能或逐个配体解离能。",
    ],
)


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


def prepare(store, p, field=FRONTIER):
    plan = workflow.selected(p)
    if field is LI_BASIS:
        if plan["id"] != lithium.CP or not plan.get("ready") or len(p["systems"]) != 1:
            raise Conflict(
                "请先选择就绪的 Li⁺ 相互作用能与差分密度方案。仅支持原方案的气相单锂水或醚配体。"
            )
    elif not plan.get("ready") or plan["id"] not in worker.PLANS or len(p["systems"]) != 1:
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
        if field is LI_BASIS:
            parent = lithium._inputs(store, p).view
            data = field.worker.job(json.loads(payload)["atoms"], parent["source_sha256"], binding)
            require(digest(payload) == parent["input_sha256"] == data["parent_input_sha256"])
            require(data["geometry_sha256"] == parent["geometry_sha256"])
            return data
        data = field.worker.job(
            plan["id"],
            json.loads(payload)["atoms"],
            digest(system["text"].encode()),
            binding,
            st.get("fragments", []),
        )
        require(digest(st["xyz"].encode()) == data["geometry_sha256"])
        for state in ("charge", "multiplicity"):
            require(type(system[state]) is int and system[state] == st[state] == data[state])
        return data
    except _BAD as error:
        if field is LI_BASIS:
            raise Conflict(
                "换基组复算需要完整的原 XYZ、气相 Li⁺ 与中性水或醚分片、单重态和已生成的方案输入。请核对原件。"
            ) from error
        raise Conflict(
            "请核对原始结构及方案。仅限非周期气相 H/C/N/O/F 中性单重态或单锂专项 +1 单重态，2–24 个原子（HF 至多 12），至多 80 电子，原子间距 0.35–20 Å。"
        ) from error


def describe(data, field=FRONTIER, project=None):
    if field is LI_BASIS:
        view = {k: v for k, v in data.items() if k not in ("origin_sha256", "atoms")}
        if project is not None:
            system = project["systems"][0]
            view.update(project_id=project["id"], name=system["name"], xyz=system["text"])
        return dict(
            view, input_sha256=digest(encode(data)), eh_to_kj_mol=EH_KJ, limitations=field.limitations
        )
    _, origin, step = field.worker.grid(data)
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
            "margin_bohr": field.worker.MARGIN,
        },
        "limitations": field.limitations,
    }


def fits(p, data, field=FRONTIER):
    size, count = storage.usage(p)
    limits = field.calc.limits(data)
    return (
        len(p.get(field.index, [])) < MAX_RUNS
        and size + sum(limits.values()) + 16384 <= storage.MAX_TOTAL
        and count + len(limits) + 1 <= storage.MAX_FILES
    )


def _header(data, rid, created, verified, field):
    require(datetime.fromisoformat(created).tzinfo is not None)
    return dict(
        run_id=rid,
        created_at=created,
        status="success",
        **{k: data[k] for k in ("system_id", "plan_id", "method", "basis")},
        **{k: verified[k] for k in field.indicators},
    )


def _receipt(header, version, files):
    return encode(
        {"header": header, "version": version, "sha256": {k: digest(v) for k, v in files.items()}}
    )


def save(store, p, data, rid, files, verified, field=FRONTIER):
    require(fits(p, data, field) and not any(e.get(field.tag) == rid for e in p["events"]))
    header = _header(data, rid, storage.timestamp(), verified, field)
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
        p.setdefault(field.index, []).append(index)
        workflow.event(
            p,
            field.engine,
            plan_id=header["plan_id"],
            index_sha256=fingerprint(index),
            **{field.tag: rid},
            **(
                {"confirmed_fragments": True, "scf_count": 10, "input_sha256": digest(encode(data))}
                if field is LI_BASIS
                else {}
            ),
        )
    return True


def _replay(store, p, data, index, viewer, field):
    def read(name, limit):
        with safe_path(folder, name).open("rb") as stream:
            b = stream.read(limit + 1)
        require(0 < len(b) <= limit)
        return b

    folder = safe_path(store.project_dir(p["id"]), "files/" + check_id(index["bundle"]), regular=False)
    receipt = read("receipt.json", 16384)
    require(digest(receipt) == index["sha256"])
    files = {k: read(k, n) for k, n in field.calc.limits(data).items()}
    require(
        index["size"] == len(receipt) + sum(map(len, files.values()))
        and index["count"] == len(files) + 1
    )
    return replay_record(data, index["header"], files, receipt, field, project=p, viewer=viewer)


def replay_record(data, row, files, receipt, field, *, project=None, viewer=False):
    """Verify the receipt and reconstruct results identically from disk or a bounded reader."""
    version = json.loads(receipt)["version"]
    require(
        version in schema_versions(field.first_version) and receipt == _receipt(row, version, files)
    )
    result = field.calc.verify(data, row["run_id"], files, viewer=viewer)
    require(encode(row) == encode(_header(data, row["run_id"], row["created_at"], result, field)))
    return {**describe(data, field, project), **row, **result, "producer_version": version}, dict(
        files, **{"receipt.json": receipt}
    )


def verified(store, p, rid=None, *, viewer=False, field=FRONTIER):
    try:
        rows = p.get(field.index, [])
        events = []
        for event in reversed(p["events"]):
            if event["action"] == "select":
                break
            if event["action"] == field.engine or field.tag in event:
                events.append(event)
        require(type(rows) is list and len(rows) == len(events) <= MAX_RUNS)
        data = prepare(store, p, field) if rows else None
        found, seen = [], set()
        for index, event in zip(rows, reversed(events), strict=True):
            key = index["header"]["run_id"]
            require(
                re.fullmatch("[0-9a-f]{12}", key)
                and key not in seen
                and event["action"] == field.engine
                and event[field.tag] == key
                and event["plan_id"] == p["selected_plan_id"]
                and event["index_sha256"] == fingerprint(index)
            )
            if field is LI_BASIS:
                require(
                    event["confirmed_fragments"] is True
                    and event["scf_count"] == 10
                    and event["input_sha256"] == digest(encode(data))
                )
            seen.add(key)
            if rid is None or key == rid:
                found.append(_replay(store, p, data, index, viewer, field))
        require(rid is None or len(found) == 1)
        return found
    except _BAD as error:
        raise Conflict(
            f"{field.label}原件、摘要或计算条件不一致，无法使用。请检查项目与备份。"
        ) from error
