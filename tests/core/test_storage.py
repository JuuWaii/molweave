import pytest
from pydantic import ValidationError

from molweave.examples import EXAMPLES
from molweave.models import NewProject, References, StartJob
from molweave.storage import Conflict, Missing, Store, encode, public_project, safe_path, uid


def test_payloads():
    for item in EXAMPLES:
        NewProject.model_validate({k: v for k, v in item.items() if k != "description"})
    assert NewProject(name="晶体", direction="电子结构").systems[0].multiplicity is None
    for extra in ({"consent": 1}, {"consent": True, "executable": "/bin/echo"}):
        with pytest.raises(ValidationError):
            StartJob(engine="gaussian", **extra)
    with pytest.raises(ValidationError):
        References(ids=["ref"], scheme="cas", ranks=["Q1"])


def test_transaction_rollback_and_integrity(tmp_path):
    store = Store(tmp_path)
    p = {"id": uid(), "files": [], "figures": [], "warnings": []}

    def write(out):
        (out / "a.xyz").write_bytes(b"test")
        return {"files": [{"path": "a.xyz", "kind": "xyz", "label": "test"}]}

    with store.transaction(p, new=True) as bundle:
        bundle.collect("structures/s1", "structure", write)
    first = store.load(p["id"])
    with pytest.raises(ValueError), store.transaction(p) as bundle:
        bundle.collect("inputs", "plan", write)
        p["invalid"] = float("nan")
    assert first == store.load(p["id"])
    item = first["files"][0]
    store.file(first, item).write_bytes(b"edit")
    with pytest.raises(Conflict):
        store.file(first, item)
    with pytest.raises(Missing):
        store.load("../abc")


def test_legacy_coordination_label_only_updates_generated_clause_in_memory(tmp_path):
    store = Store(tmp_path)
    pid = uid()
    path = store.root / pid / "project.json"
    path.parent.mkdir()
    note = "部分覆盖。本条未核实 ion solvation、transition metal。文中采用 GFN2-xTB。"
    ref = {
        "plan_id": "xtb-gfn2",
        "sources": ["builtin"],
        "method_verified": True,
        "matched_topics": ["singlepoint", "forces"],
        "relevance": note,
    }
    others = [
        {**ref, "plan_id": "metal-dft"},
        {**ref, "user_review": {"method": "reviewed"}},
        {**ref, "sources": ["crossref"]},
        {**ref, "relevance": "transition metal"},
    ]
    project = {
        "id": pid,
        "rankings": {},
        "plans": [
            {"id": "xtb-gfn2", "keywords": ["ion solvation", "coordination chemistry"]},
            {"id": "metal-dft", "keywords": ["ion solvation", "transition metal"]},
        ],
        "literature": [ref, *others],
    }
    path.write_bytes(encode(project))
    fixed = {**ref, "relevance": note.replace("transition metal", "coordination chemistry")}
    loaded = store.load(pid)
    assert public_project(loaded)["literature"] == [fixed, *others]
    assert loaded == project
    assert path.read_bytes() == encode(project)


@pytest.mark.parametrize("name", ["../x", "C:/x", "x\\y", "AUX.xyz", "/x", "COM2", "x.", "a:b"])
def test_paths(tmp_path, name):
    with pytest.raises(ValueError):
        safe_path(tmp_path, name)


def test_symlink(tmp_path):
    try:
        (tmp_path / "alias").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("Windows requires permission to create symlinks")
    with pytest.raises(ValueError):
        safe_path(tmp_path, "alias/data")


def test_manifest_read_and_publish_are_serialized_only_for_one_active_project(tmp_path, monkeypatch):
    """Park a writer in the replace window. Do not rely on a timed racing loop."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from molweave import storage

    store = Store(tmp_path)
    pid, other = uid(), uid()
    for key in (pid, other):
        (tmp_path / key).mkdir()
        store.save({"id": key, "seq": 1})
    entered, attempted, release = Event(), Event(), Event()
    original = storage.os.replace
    lookup = store._manifest_lock
    guard = lookup(pid)

    def replace(a, b):
        if b == tmp_path / pid / "project.json":
            assert guard.locked()
            entered.set()
            assert release.wait(10)
        return original(a, b)

    def reader_lock(key):
        lock = lookup(key)
        if key == pid:
            assert lock is guard and lock.locked()
            attempted.set()
        return lock

    monkeypatch.setattr(storage.os, "replace", replace)
    with ThreadPoolExecutor(max_workers=3) as pool:
        write = pool.submit(store.save, {"id": pid, "seq": 2})
        try:
            assert entered.wait(5)
            monkeypatch.setattr(store, "_manifest_lock", reader_lock)
            read = pool.submit(store._manifest, pid)
            assert attempted.wait(5)
            pool.submit(store.save, {"id": other, "seq": 3}).result(5)
            assert store._manifest(other)["seq"] == 3
            assert not read.done()
        finally:
            release.set()
        write.result(5)
        assert read.result(5)["seq"] == 2


def test_manifest_rejects_corruption_and_non_regular_after_replace(tmp_path):
    store = Store(tmp_path)
    pid = uid()
    (tmp_path / pid).mkdir()
    path = tmp_path / pid / "project.json"
    store.save({"id": pid})
    assert store._manifest(pid)["id"] == pid
    path.write_bytes(b'{"id":')
    with pytest.raises(ValueError):
        store._manifest(pid)
    path.write_bytes(encode({"id": uid()}))
    with pytest.raises(ValueError, match="编号"):
        store._manifest(pid)
    path.unlink()
    path.mkdir()
    with pytest.raises(ValueError, match="普通输出文件"):
        store._manifest(pid)
