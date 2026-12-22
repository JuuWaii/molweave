"""The same attribution accompanies the workbench, reports and their exported files."""

from pathlib import Path

SOURCE = "https://github.com/JuuWaii/molweave"
LICENSE = "LicenseRef-MolWeave-NC-Attribution-1.0"
CREDIT = "Copyright (c) 2026 MolWeave contributors"
NAME = "MolWeave 机理谱"
TERMS = "公开源码，非商业免费，商用须事先另获书面许可。下载、使用、修改和分发均须保留来源。"
ATTRIBUTION = {"name": NAME, "copyright": CREDIT, "source": SOURCE, "license": LICENSE, "terms": TERMS}
ROOT = Path(__file__).resolve().parent.parent


def notices():
    return {name: (ROOT / name).read_bytes() for name in ("NOTICE", "LICENSE")}
