import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from molweave import workflow
from molweave.models import NewProject
from molweave.report import make_archive
from molweave.storage import Store


def check_archive(z):
    names = set(z.namelist())
    assert len(names) == len(z.namelist())
    assert set(json.loads(z.read("manifest.json"))["files"]) == names
    for line in z.read("SHA256SUMS").decode().splitlines():
        value, name = line.split("  ")
        assert hashlib.sha256(z.read(name)).hexdigest() == value
        assert not Path(name).is_absolute() and ".." not in Path(name).parts
        names.remove(name)
    assert names == {"SHA256SUMS"}


def test_planning_archive(tmp_path, monkeypatch):
    plan = {
        "id": "x",
        "title": "结构建模",
        "ready": False,
        "summary": "缺坐标",
        "method": "测试",
        "basis": "待选",
        "cost": "未知",
        "rationale": "先补坐标",
        "tradeoffs": [],
        "warnings": [],
        "steps": ["核对结构"],
    }
    monkeypatch.setattr(workflow.chemistry, "propose_plans", lambda p: [plan], raising=False)
    store = Store(tmp_path)
    p = workflow.create(store, NewProject(name="<script>alert()</script>", direction="构象"))
    p["selected_plan_id"] = "x"
    p["rankings"]["cas"] = [{"private": "unrelated record"}]
    p["literature"] = [{"id": "unselected paper"}]
    key = make_archive(store, p)
    with ZipFile(store.exports(p["id"]) / (key + ".zip")) as z:
        check_archive(z)
        assert "<script>" not in z.read("report.html").decode()
        assert "仅供规划" in z.read("report.md").decode()
        assert {i for i in z.namelist() if i.endswith((".enw", ".ris"))} == {
            "software/MolWeave.ris",
            "software/MolWeave.enw",
        }
        assert "unselected paper" not in z.read("metadata/project.json").decode()
        assert "unrelated record" not in z.read("metadata/project.json").decode()
