"""Offline browser assertion helper. Read every project file and replay one complete day view."""

import hashlib
import json
import os
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path


def snapshot(root, pid, day):
    from molweave.storage import Store, public_project

    store = Store(root)
    folder = store.project_dir(pid)
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("Unexpected link in the test project")
        if path.is_file():
            with path.open("rb") as handle:
                files[path.relative_to(folder).as_posix()] = hashlib.file_digest(
                    handle, "sha256"
                ).hexdigest()
    if "project.json" not in files:
        raise ValueError("Missing original project")
    return {
        "files": files,
        "project": public_project(store.load(pid), as_of=day),
        "local_day": date.today().isoformat(),
    }


def checkpoint(root, action):
    """Require unchanged project bytes and both full public views across CLI restarts."""

    def capture(operation):
        started = date.today()
        response = operation()
        observed = {started, date.today()}
        day = started
        if response["literature"]:
            window = response["reference_window"]
            day = date.fromisoformat(window["as_of"])
            assert day in observed
            first = date(day.year - 2, day.month, 28 if (day.month, day.day) == (2, 29) else day.day)
            assert window == {"window_start": first.isoformat(), "as_of": day.isoformat()}
        expected = snapshot(root, response["id"], day)
        assert response == expected["project"]
        return response, expected["files"], day

    before, original, first_day = capture(action)

    def verify(read):
        actual, files, day = capture(read)
        assert actual["id"] == before["id"]
        assert files == original
        if day == first_day:
            assert actual == before

    return deepcopy(before), verify


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    _, project_id, iso_day = sys.argv
    data = snapshot(os.environ["MOLWEAVE_HOME"], project_id, date.fromisoformat(iso_day))
    print(json.dumps(data, ensure_ascii=True, allow_nan=False))
