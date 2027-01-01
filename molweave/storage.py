"""Private, versioned artifact bundles. The JSON manifest is the atomic commit point."""

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import weakref
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from uuid import uuid4

from . import literature, reference_day
from .literature.byline import check_reference

ID = re.compile("[a-f0-9]{32}")
INVALID_PART = re.compile(r'[<>:"\\|?*\x00-\x1f\x7f]|[ .]$')
RESERVED = re.compile(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])($|\.)", re.IGNORECASE)
GRID_INDEXES = ("grid_runs", "kpoint_runs", "volume_runs")
HEADER_INDEXES = ("media_runs", "frontier_runs", "esp_runs", "li_basis_runs", "xrd_runs")
BATCH_INDEXES = (*GRID_INDEXES, *HEADER_INDEXES)
MAX_FILES = 500
MAX_TOTAL = 256 * 1024**2
SITE_DIRECTORY = "site-grid-local"
SITE_LIMIT = 8
SITE_RESERVE = 16 * 1024**2
SITE_FILES = 25
METAL_DIRECTORY = "metal-spin-local"
METAL_LIMIT = 16
METAL_RESERVE = 2 * 1024**2
METAL_FILES = 5
PBE0_DIRECTORY = "xtb-pbe0-local"
PBE0_LIMIT = 16
PBE0_RESERVE = 2 * 1024**2
PBE0_FILES = 7


class Missing(Exception):
    pass


class Conflict(Exception):
    pass


class Forbidden(Exception):
    pass


def uid():
    return uuid4().hex


def timestamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def check_id(value):
    if not ID.fullmatch(value):
        raise Missing("项目或文件不存在")
    return value


def safe_path(root, relative, *, regular=True):
    """Reject traversal, Windows devices, links, junctions and ambiguous path spellings."""
    path = root
    if not isinstance(relative, str) or len(relative.encode()) > 320:
        raise ValueError("输出文件路径无效")
    for part in relative.split("/"):
        if (
            part in ("", ".", "..")
            or INVALID_PART.search(part)
            or RESERVED.match(part)
            or len(part.encode()) > 200
        ):
            raise ValueError("输出路径包含不可移植的文件名")
        path = path / part
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
            raise ValueError("不接受链接或重定向目录")
    if regular and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("只接受普通输出文件")
    return path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _grid_index(item):
    """Private receipt paths and internal bundle keys are never part of the client index."""
    result = {k: item[k] for k in ("id", "created_at", "plan_id", "status")}
    if "origin" in item:
        origin = item["origin"] if isinstance(item["origin"], dict) else {}
        keys = (
            "kind",
            "archive_sha256",
            "archive_version",
            "run_version",
            "run_id",
            "created_at",
            "cp2k_version",
            "source_sha256",
        )
        result["origin"] = {k: v for k in keys if isinstance(v := origin.get(k), str) and len(v) <= 64}
    return result


def public_project(p, *, as_of=None):
    """Reassess the public view without writing today's decisions back into the project."""
    if not p.get("literature") or not p.get("selected_plan_id"):
        return project_fields(p)
    day = as_of or reference_day.current()
    rows = literature.apply_rankings(p["literature"], p["rankings"], as_of=day)
    return {
        **project_fields({**p, "literature": rows}),
        "reference_window": reference_day.window(day),
    }


def project_fields(p):
    """Project data shared by the live view and the separately evaluated report snapshot."""
    return {
        **{
            k: v
            for k, v in p.items()
            if k
            not in {
                "rankings",
                "reference_window",
                "review_originals",
                "saved_bibliographies",
                "model_question_sha256",
                "search_returns",
                *BATCH_INDEXES,
            }
        },
        **{k: [_grid_index(row) for row in p[k]] for k in GRID_INDEXES if p.get(k)},
        **{kind: [r["header"] for r in p[kind]] for kind in HEADER_INDEXES if p.get(kind)},
        "literature": literature.reference_view(p),
        "ranking_counts": {k: len(v) for k, v in p["rankings"].items()},
    }


class Bundle:
    def __init__(self, project, root):
        self.project, self.root, self.key = project, root, uid()
        self.names = {f["path"].casefold() for f in project["files"]}
        self.size, self.count = usage(project)

    def collect(self, prefix, scope, writer, **tags):
        """Only declared artifacts become addressable, downloadable or exportable."""
        directory = self.root / prefix
        directory.mkdir(parents=True, exist_ok=False)
        data = writer(directory)
        files = {}
        for f in data.get("files", []):
            local = f["path"]
            full = f"{prefix}/{local}"
            if full.casefold() in self.names:
                raise ValueError("存在重名输出文件")
            self.names.add(full.casefold())
            path = safe_path(directory, local)
            size = path.stat().st_size
            self.size += size
            self.count += 1
            if self.size > MAX_TOTAL or self.count > MAX_FILES:
                raise ValueError("项目超过 256 MiB 或 500 个文件的限制，请另建项目")
            fid = uid()
            artifact = dict(
                f,
                id=fid,
                scope=scope,
                bundle=self.key,
                path=full,
                url=f"/api/projects/{self.project['id']}/files/{fid}",
                size=size,
                sha256=digest(path),
                **tags,
            )
            self.project["files"].append(artifact)
            files[local] = artifact
        for figure in data.get("figures", []):
            item = files.get(figure["path"])
            if not item:
                raise ValueError("结构图缺少对应文件")
            self.project["figures"].append(
                dict(figure, scope=scope, path=item["path"], url=item["url"], **tags)
            )
        self.project["warnings"].extend(data.get("warnings", []))
        return data


def usage(p):
    """Private batches share the project quota but never join the primary file catalog."""
    runs = [r for index in BATCH_INDEXES for r in p.get(index, ())]
    return (
        sum(f["size"] for f in p["files"]) + sum(r["size"] for r in runs),
        len(p["files"]) + sum(r["count"] for r in runs),
    )


def site_capacity(project, batches):
    """Reserve the whole per-batch envelope even when only diagnostics remain."""
    size, count = usage(project)
    return (
        batches <= SITE_LIMIT
        and size + batches * SITE_RESERVE <= MAX_TOTAL
        and count + batches * SITE_FILES <= MAX_FILES
    )


def check_private_capacity(root, project, *, extra_metal=0, extra_pbe0=0):
    # Independent records reserve their full envelope, including failures.
    def batches(name, limit):
        if not os.path.lexists(root / name):
            return 0
        folder = safe_path(root, name, regular=False)
        if not folder.is_dir():
            raise Conflict("本机记录目录异常，无法核对项目余量。")
        return sum(1 for _ in islice(folder.iterdir(), limit + 1))

    sites = batches(SITE_DIRECTORY, SITE_LIMIT)
    metals = batches(METAL_DIRECTORY, METAL_LIMIT) + extra_metal
    refinements = batches(PBE0_DIRECTORY, PBE0_LIMIT) + extra_pbe0
    if sites and not site_capacity(project, sites):
        raise Conflict("位点网格记录已占用项目余量，请核对本机目录或另建项目。")
    if metals:
        size, count = usage(project)
        if (
            metals > METAL_LIMIT
            or size + sites * SITE_RESERVE + metals * METAL_RESERVE > MAX_TOTAL
            or count + sites * SITE_FILES + metals * METAL_FILES > MAX_FILES
        ):
            raise Conflict("本机两态试算每项目最多 16 批，且与原项目共享容量。请检查余量或另建项目。")

    if refinements:
        size, count = usage(project)
        if (
            refinements > PBE0_LIMIT
            or size + sites * SITE_RESERVE + metals * METAL_RESERVE + refinements * PBE0_RESERVE
            > MAX_TOTAL
            or count + sites * SITE_FILES + metals * METAL_FILES + refinements * PBE0_FILES > MAX_FILES
        ):
            raise Conflict("两点复核每个 A 项目最多 16 批，且与原项目共享容量。请检查余量或另建项目。")


class Store:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._manifest_locks = weakref.WeakValueDictionary()
        self._lock_table = threading.Lock()

    def _manifest_lock(self, pid):
        # Keep one lock per active project, not per ID ever requested. Never
        # wait for a project while holding the short-lived table mutex.
        with self._lock_table:
            return self._manifest_locks.setdefault(pid, threading.Lock())

    @contextmanager
    def staging_project(self, pid):
        """Publish a new project only after all its ordinary transactions have succeeded."""
        target = self.root / check_id(pid)
        with tempfile.TemporaryDirectory(prefix=".new-", dir=self.root) as tmp:
            staged = Store(tmp)
            yield staged
            # Same filesystem. Keep the separate structure and input bundles so
            # that a later change of plan can remove the old inputs as usual.
            if target.exists() or target.is_symlink():
                raise Conflict("新项目编号冲突，请重新预览。")
            staged.project_dir(pid).rename(target)

    def project_dir(self, pid):
        path = self.root / check_id(pid)
        if not path.is_dir() or path.is_symlink():
            raise Missing("未找到该项目")
        return safe_path(self.root, pid, regular=False)

    def _manifest(self, pid):
        try:
            # An atomic replacement may unlink the checked inode (nlink=0)
            # while another thread is checking it. Keep all link checks intact.
            with self._manifest_lock(check_id(pid)):
                path = safe_path(self.project_dir(pid), "project.json")
                raw = path.read_bytes()
            p = json.loads(raw)
            if p["id"] != pid:
                raise ValueError("项目编号与目录不一致")
            return p
        except FileNotFoundError as e:
            raise Missing("项目尚未保存或已被移除") from e

    def load(self, pid):
        # A child frame is independently verifiable even if the parent was archived.
        # Listing projects must not inspect their geometries or hide a damaged receipt.
        from . import complete_model, frame_origin

        p = self._manifest(pid)
        # A diagnostic from a modified local file must not be served, copied
        # into reports or applied to an unrelated byline. Older files lack it.
        for ref in p.get("literature") or []:
            check_reference(ref)
        frame_origin.verify(self, p)
        complete_model.verify(p)
        return p

    def manifests(self):
        """Enumerate local indexes, never the structure, log or Cube files."""
        for d in self.root.iterdir():
            if ID.fullmatch(d.name):
                try:
                    yield self._manifest(d.name)
                except (
                    OSError,
                    ValueError,
                    Missing,
                    KeyError,
                    TypeError,
                    RecursionError,
                    OverflowError,
                ):
                    continue

    def summaries(self):
        items = []
        for p in self.manifests():
            try:
                item = {k: p[k] for k in ("id", "name", "direction", "updated_at", "selected_plan_id")}
                if not all(isinstance(item[k], str) for k in ("name", "direction", "updated_at")):
                    continue
                plan = next(
                    (r for r in p.get("plans", []) if r.get("id") == item["selected_plan_id"]), {}
                )
                for k in ("method", "basis"):
                    value = plan.get(k)
                    item[k] = value if isinstance(value, str) and len(value) <= 256 else None
                item["frame_summary"] = None
                o = p.get("frame_origin")
                if isinstance(o, dict) and o.get("schema") == "molweave.original-frame.v1":
                    # Only a navigation hint. Opening the child checks the complete receipt.
                    frame = {
                        k: o.get(k)
                        for k in ("source", "frame", "source_project_id", "source_run_id", "system_id")
                    }
                    frame["position"] = (o.get("sdf") or {}).get("position")
                    if all(
                        v is None or type(v) is int or isinstance(v, str) and len(v) <= 32
                        for v in frame.values()
                    ):
                        item["frame_summary"] = frame
                items.append(item)
            except (TypeError, KeyError, AttributeError):
                continue
        return sorted(items, key=lambda p: p["updated_at"], reverse=True)

    def save(self, p):
        p["updated_at"] = timestamp()
        root = self.project_dir(p["id"])
        data = encode(p)
        target = root / "project.json"
        tmp = root / (uid() + ".tmp")
        try:
            with tmp.open("xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            with self._manifest_lock(root.name):
                os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)

    @contextmanager
    def transaction(self, p, *, new=False):
        pid = check_id(p["id"])
        if new:
            (self.root / pid).mkdir(mode=0o700)
        root = self.project_dir(pid)
        dest = None
        try:
            (root / "files").mkdir(exist_ok=True)
            base = safe_path(root, "files", regular=False)
            with tempfile.TemporaryDirectory(prefix=".work-", dir=root) as tmp:
                bundle = Bundle(p, Path(tmp))
                yield bundle
                check_private_capacity(root, p)
                active = {check_id(f["bundle"]) for f in p["files"]}
                for name in BATCH_INDEXES:
                    active.update(check_id(r["bundle"]) for r in p.get(name, ()))
                if bundle.key in active:
                    dest = base / bundle.key
                    os.replace(tmp, dest)
                self.save(p)
        except Exception:
            if dest:
                shutil.rmtree(dest, ignore_errors=True)
            if new:
                shutil.rmtree(root, ignore_errors=True)
            raise
        # Old plan artifacts are removed only after the new manifest is durable.
        for d in base.iterdir():
            if ID.fullmatch(d.name) and d.name not in active and not d.is_symlink():
                shutil.rmtree(d, ignore_errors=True)

    def file(self, p, item):
        path = safe_path(self.project_dir(p["id"]), f"files/{check_id(item['bundle'])}/{item['path']}")
        if path.stat().st_size != item["size"] or digest(path) != item["sha256"]:
            raise Conflict("文件与项目校验值不符，请重新生成")
        return path

    def exports(self, pid):
        root = self.project_dir(pid)
        (root / "exports").mkdir(exist_ok=True)
        return safe_path(root, "exports", regular=False)
