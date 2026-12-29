"""Input-cell records. Keep them outside the current plan, job list and literature."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from . import __version__, powder, schema_versions, storage, workflow
from .compute import _it92
from .compute._it92_worker import encode
from .geometry_source import fingerprint
from .periodic_neighbors import verified_cell
from .storage import Conflict

MAX_RUNS = 8
LIMITS = {"input.json": 128 * 1024, "pattern.json": 16 * 1024**2, "factors.json": _it92.MAX_OUTPUT}
SETTINGS = ("wavelength", "two_theta_min", "two_theta_max")
_NOT_BULK = re.compile(
    r"薄膜|薄板|表面|真空|二维|单层|吸附|非晶|石墨烯|无序|slab|surface|vacuum|monolayer|graphene|adsorp|film|amorphous|(?<![a-z0-9])2d(?![a-z0-9])",
    re.IGNORECASE,
)


@dataclass
class Pattern:
    data: dict
    origin: str
    inputs: bytes
    xyz: bytes
    factors: bytes | None = None

    def files(self):
        result = {"input.json": self.inputs, "pattern.json": encode(self.data)}
        if self.factors is not None:
            result["factors.json"] = self.factors
        return result

    def header(self):
        return dict(
            status="success",
            **{
                k: self.data[k]
                for k in (
                    "run_id",
                    "created_at",
                    "system_id",
                    "mode",
                    *SETTINGS,
                    "reflection_count",
                    "peak_count",
                    "cancelled_count",
                )
            },
        )

    def receipt(self, project, target):
        return {"binding": fingerprint([project, self.origin, self.data, target])}

    def apply(self, raw):
        job = _it92.request(self.data, self.data["run_id"])
        powder.weight(self.data, _it92.verify(job, raw))
        self.factors = raw


def _require(valid):
    if not valid:
        raise Conflict("粉末衍射记录、晶胞或来源文件不一致。请核对原项目和保存的文件。")


def _cell(store, project, query):
    system, st, files, source = verified_cell(
        store,
        project,
        query,
        require_project_url=True,
        stale="项目或方案已变化，请重新打开粉末衍射并核对输入。",
    )
    first = system["text"].strip("\r\n").splitlines()[int(system["format"] == "xyz")]
    if system["role"] not in ("primary", "bulk", "reference") or any(
        _NOT_BULK.search(s) for s in (project["direction"], project["name"], system["name"], first)
    ):
        raise powder.Unsupported(
            "仅处理明确的三维体相晶胞。表面、薄板、真空层或非晶不适用，请核对体系角色及描述。"
        )
    _require(sha256(st["xyz"].encode("ascii")).hexdigest() == source["structure_sha256"])
    origin = fingerprint(
        [project["id"], project["version"], project["created_at"], system, source, files]
    )
    return st, source, origin


def prepare(store, project, query, settings, *, version=__version__):
    st, source, origin = _cell(store, project, query)
    _require(version in schema_versions(59) and all(type(v) is float for v in settings.values()))
    data = powder.geometry(st["cell"], st["atoms"], **settings)
    if source["format"] == "cif":
        data["warnings"].append("采用 P1 CIF 所列晶胞与分数坐标的中心值，未传播标准不确定度。")
    inputs = encode(
        dict(
            schema=powder.SCHEMA,
            **source,
            **settings,
            cell=data["cell"],
            sites=[[a["element"], *a["xyz"]] for a in data["atoms"]],
        )
    )
    data.update(
        **source,
        input_sha256=sha256(inputs).hexdigest(),
        run_id=None,
        created_at=None,
        producer_version=version,
    )
    return Pattern(data, origin, inputs, st["xyz"].encode("ascii"))


def unchanged(store, p, q, origin):
    reread = store.load(p["id"])
    _require(fingerprint(p) == fingerprint(reread) and _cell(store, reread, q)[2] == origin)
    if getattr(q, "run_id", None):
        # Recheck attachments after generating a possibly large archive.
        (idx,) = (r for r in _indexes(reread) if r["header"]["run_id"] == q.run_id)
        _files(store, reread, idx)


def _indexes(p):
    rows = p.get("xrd_runs", [])
    events = [event for event in p["events"] if event["action"] == "xrd"]
    _require(
        type(rows) is list
        and len(rows) <= MAX_RUNS
        and len({r["header"]["run_id"] for r in rows}) == len(rows)
    )
    for event, idx in zip(events, rows, strict=True):
        _require(
            event["xrd_run_id"] == idx["header"]["run_id"] and event["index_sha256"] == fingerprint(idx)
        )
    return rows


def capacity(p, pattern, mode):
    if len(_indexes(p)) >= MAX_RUNS:
        return "本项目已保存 8 次粉末衍射。仍可预览和下载几何结果。"
    size, count = storage.usage(p)
    n = pattern.data["reflection_count"]
    # Reserve for JSON float expansion, including f0 and all individual F.
    reserve = sum(map(len, pattern.files().values())) + 1024
    if mode == "it92":
        reserve += n * (196 + 54 * len(pattern.data["elements"])) + 512
    if count + 2 + int(mode == "it92") > storage.MAX_FILES or size + reserve > storage.MAX_TOTAL:
        return "本项目的文件或空间余量不足，请缩小窗口，或下载几何结果。"
    return ""


def save(store, p, q, pattern, target):
    problem = capacity(p, pattern, q.mode)
    if problem:
        raise Conflict(problem)
    run_id = storage.uid()[:12]
    _require(all(r["header"]["run_id"] != run_id for r in _indexes(p)))
    pattern.data.update(run_id=run_id, created_at=storage.timestamp())
    if q.mode == "it92":
        ok, reason = _it92.capability(pattern.data["elements"], target)
        if not ok:
            raise Conflict(reason)
        if not pattern.data["reflections"]:
            raise Conflict("窗口内没有反射，无需求形状因子。请调整范围并重新预览。")
        raw = _it92.calculate(_it92.request(pattern.data, run_id), target)
        pattern.apply(raw)
        _require(target == _it92.target())
    blobs = pattern.files()
    _require(all(len(v) <= LIMITS[k] for k, v in blobs.items()))
    size, count = storage.usage(p)
    total = sum(map(len, blobs.values()))
    _require(size + total <= storage.MAX_TOTAL and count + len(blobs) <= storage.MAX_FILES)
    with store.transaction(p) as bundle:
        for name, raw in blobs.items():
            (bundle.root / name).write_bytes(raw)
        idx = {
            "header": pattern.header(),
            "bundle": bundle.key,
            "size": total,
            "count": len(blobs),
            "sha256": {k: sha256(v).hexdigest() for k, v in blobs.items()},
            "origin": pattern.origin,
            "version": __version__,
        }
        unchanged(store, p, q, pattern.origin)
        p.setdefault("xrd_runs", []).append(idx)
        workflow.event(p, "xrd", xrd_run_id=run_id, index_sha256=fingerprint(idx))


def replay(store, p, q):
    (idx,) = (r for r in _indexes(p) if r["header"]["run_id"] == q.run_id)
    h = idx["header"]
    _require(
        h["system_id"] == q.system_id
        and h["mode"] in ("geometry", "it92")
        and datetime.fromisoformat(h["created_at"]).isoformat(timespec="milliseconds")
        == h["created_at"]
    )
    pattern = prepare(store, p, q, {k: h[k] for k in SETTINGS}, version=idx["version"])
    _require(idx["origin"] == pattern.origin)
    blobs = _files(store, p, idx)
    _require(pattern.inputs == blobs["input.json"])
    pattern.data.update(run_id=q.run_id, created_at=h["created_at"])
    powder.replay_geometry(pattern.data, json.loads(blobs["pattern.json"]))
    if h["mode"] == "it92":
        pattern.apply(blobs["factors.json"])
    _require(encode(h) == encode(pattern.header()) and blobs["pattern.json"] == encode(pattern.data))
    return pattern


def _files(store, p, idx):
    folder = storage.safe_path(
        store.project_dir(p["id"]), "files/" + storage.check_id(idx["bundle"]), regular=False
    )
    names = {"input.json", "pattern.json"}
    if idx["header"]["mode"] == "it92":
        names.add("factors.json")
    _require(
        idx["sha256"].keys() == names
        and idx["count"] == len(names)
        and {f.name for f in folder.iterdir()} == names
    )
    blobs = {}
    for name in names:
        path = storage.safe_path(folder, name)
        _require(0 < path.stat().st_size <= LIMITS[name])
        with path.open("rb") as stream:
            raw = stream.read(LIMITS[name] + 1)
        _require(len(raw) <= LIMITS[name] and sha256(raw).hexdigest() == idx["sha256"][name])
        blobs[name] = raw
    _require(sum(map(len, blobs.values())) == idx["size"])
    return blobs
