"""Bounded manifest reads for read-only comparisons of explicitly selected projects."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256

from pydantic import Field

from . import schema_versions
from .models import Payload
from .storage import Conflict, Missing, safe_path

MAX_PROJECT = 32 * 1024**2
MAX_TOTAL = 96 * 1024**2
VERSIONS = {*schema_versions(1), "0.8.1"}


class Project(Payload):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    plan_id: str | None = Field(min_length=1, max_length=128)
    updated_at: str = Field(min_length=1, max_length=64)


@contextmanager
def claim(jobs, ids):
    """Claim every participant in stable order or release all without waiting."""
    with ExitStack() as locks:
        for project_id in sorted(ids):
            jobs.claim(project_id)
            locks.callback(jobs.release, project_id)
        yield


def read_index(store, pid, remaining, *, max_project=MAX_PROJECT):
    # Only the manifest is needed. Do not open a project's molecular structures or
    # logs, or follow its parent/copy provenance to projects outside the selection.
    try:
        path = safe_path(store.project_dir(pid), "project.json")
        limit = min(max_project, remaining)
        if path.stat().st_size <= limit:
            with path.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) <= limit:
                return raw
    except (Missing, ValueError, OSError) as exc:
        raise Conflict("项目已移除或无法安全读取，请刷新项目列表并重新选择。") from exc
    raise Conflict("项目索引超过限制（每项 32 MiB、合计 96 MiB），请减少项目或分开导出。")


def recheck(store, projects, hashes):
    # Detect even an out-of-band atomic replacement during processing. These
    # digests bind the ticket only and are never included in the shared archive.
    for key, expected in zip(projects, hashes, strict=True):
        if sha256(read_index(store, key.id, MAX_PROJECT)).digest() != expected:
            raise Conflict("项目内容发生变化，请刷新项目列表并重新预览。")
