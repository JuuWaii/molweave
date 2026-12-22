"""Run the bundled local app in isolated mode, without per-user Python paths."""

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def verify_files():
    import hashlib
    import json

    files = json.loads((ROOT / "MANIFEST.json").read_bytes())
    for name, expected in files.items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise SystemExit(f"缺少包内文件 {name}，请重新完整解压。")
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise SystemExit(f"包内文件校验失败 {name}，请核对 ZIP。")
    print(f"SHA-256 OK ({len(files)} files)")


def check():
    from io import BytesIO

    import fastapi
    import numpy as np
    import uvicorn
    from PIL import Image
    from rdkit import Chem

    import molweave
    from molweave import (
        assistant,
        bibliography,
        chemistry,
        cnjournals,
        compute,
        curation,
        ensemble,
        literature,
        solid,
        visual,
    )

    functions = (
        assistant.preview,
        assistant.advise,
        bibliography.parse,
        curation.compare,
        curation.make_record,
        curation.reuse_record,
        cnjournals.preview,
        cnjournals.search,
        cnjournals.catalog,
        chemistry.propose_plans,
        chemistry.xtb_ready,
        chemistry.batch_xtb_plan,
        chemistry.relax_xtb_plan,
        chemistry.xtb_relax_example,
        chemistry.xtb_batch_example,
        ensemble.prepare_xtb_frames,
        ensemble.compare_xtb,
        ensemble.prepare_relaxation,
        ensemble.summarize_relaxation,
        compute.run_xtb_batch,
        compute.run_xtb_relaxation,
        cnjournals.preview_crossref,
        literature.preview_dois,
        literature.lookup_dois,
        compute.write_xtb_inputs,
        literature.preview_search,
        compute.capabilities,
        ensemble.analyze_trajectory,
        ensemble.run_calculation,
        literature.review_reference,
        literature.search_literature,
        solid.capabilities,
        visual.run_pymol,
    )
    if not all(map(callable, functions)) or not (ROOT / "web/index.html").is_file():
        raise RuntimeError("Missing application files")
    buffer = BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    if Chem.MolFromSmiles("O").GetNumAtoms() != 1 or np.dot([1, 2], [3, 4]) != 11:
        raise RuntimeError("RDKit or NumPy check failed")
    print(f"MolWeave {molweave.__version__} / Python {sys.version.split()[0]}")
    print(f"FastAPI {fastapi.__version__} / Uvicorn {uvicorn.__version__}")
    print("OK - local modules, RDKit, NumPy, Pillow. No server or simulator started.")


def launch():
    if sys.argv[1:] == ["--check"]:
        verify_files()
        check()
    else:
        if (ROOT / "runtime").is_dir() and (ROOT / ".molweave-xtb/state.json").is_file():
            from xtb_setup import activate

            activate()
        if not sys.argv[1:]:
            # The server owns the listener and opens the actual bound URL. Do not
            # pre-select a port here, or race a second instance for the same port.
            sys.argv.extend(["--port", "0"])
            desktop = (
                sys.platform in {"win32", "darwin"}
                and not os.environ.get("SSH_CONNECTION")
                or os.environ.get("DISPLAY")
                or os.environ.get("WAYLAND_DISPLAY")
            )
            if desktop:
                sys.argv.append("--open")
                print("正在打开默认浏览器。若未打开，请访问下方本机地址。", flush=True)
            else:
                print("未检测到图形桌面，请在本机浏览器访问下方地址。", flush=True)
            print("保持窗口开启，按 Ctrl+C 停止工作台。", flush=True)
        runpy.run_module("molweave", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    launch()
