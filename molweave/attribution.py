"""The same attribution accompanies the workbench, reports and their exported files."""

from pathlib import Path

from . import __version__

SOURCE = "https://github.com/JuuWaii/molweave"
AUTHOR = "MolWeave contributors"
LICENSE_URL = SOURCE + "/blob/main/LICENSE"
LICENSE = "LicenseRef-MolWeave-NC-Attribution-1.0"
CREDIT = "Copyright (c) 2026 MolWeave contributors"
NAME = "MolWeave 机理谱"
TERMS = "公开源码，非商业免费，商用须事先另获书面许可。下载、使用、修改和分发均须保留来源。"
ATTRIBUTION = {"name": NAME, "copyright": CREDIT, "source": SOURCE, "license": LICENSE, "terms": TERMS}
ROOT = Path(__file__).resolve().parent.parent
DOWNLOADS = {
    "ris": "MolWeave.ris",
    "enw": "MolWeave.enw",
    "bib": "MolWeave.bib",
    "cff": "CITATION.cff",
}


def notices():
    return {name: (ROOT / name).read_bytes() for name in ("NOTICE", "LICENSE")}


def software_citation():
    """Cite the running software independently of any project, paper or model."""
    from .literature.software import credit_lines

    return {
        "version": __version__,
        **credit_lines(),
        "license_url": LICENSE_URL,
        "downloads": {ext: f"/api/software/{ext}" for ext in DOWNLOADS},
    }


def software_files():
    """Keep the downloads byte-identical to the corresponding report entries."""
    from .literature.software import citation_files

    lines = software_citation()
    note = "\n".join(
        (
            f"{NAME} {__version__}",
            CREDIT,
            SOURCE,
            "",
            "软件署名示例 / Software citation",
            lines["zh"],
            lines["en"],
            "",
            TERMS,
            LICENSE_URL,
            "请保留原项目的 LICENSE 和 NOTICE。软件引用与研究方案的论文、方法及分区证据分开。",
            "Retain LICENSE and NOTICE. This software citation is separate from the research references.",
            "",
        )
    )
    files = citation_files()
    return {
        "ATTRIBUTION.txt": note.encode("utf-8"),
        "CITATION.cff": (ROOT / "CITATION.cff").read_bytes(),
        **{name: files[name] for name in ("MolWeave.ris", "MolWeave.enw", "MolWeave.bib")},
    }
