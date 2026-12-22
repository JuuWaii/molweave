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
