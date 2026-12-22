"""Offline software attribution, independent of projects and journal references."""

from molweave import __version__
from molweave.attribution import AUTHOR, CREDIT, LICENSE_URL, NAME, SOURCE


def credit_lines() -> dict[str, str]:
    """Short credits for the running version, usable in methods or acknowledgements."""
    return {
        "zh": f"本工作使用 {NAME} {__version__}（{AUTHOR}，{SOURCE}）。",
        "en": f"This work used {NAME} version {__version__} by {AUTHOR} ({SOURCE}).",
    }


def citation_files() -> dict[str, bytes]:
    """Return one software record per format. A copyright year is not a release date."""
    # EndNote's trailing comma preserves the contributors as one corporate author.
    # Retain the version in notes too, as edition mappings vary by import filter.
    note = f"Software version {__version__}. {CREDIT}. License terms at {LICENSE_URL}"
    ris = "\r\n".join(
        (
            "TY  - COMP",
            f"AU  - {AUTHOR},",
            f"TI  - {NAME}",
            f"ET  - {__version__}",
            f"UR  - {SOURCE}",
            f"N1  - {note}",
            "ER  - ",
            "",
        )
    )
    enw = "\r\n".join(
        (
            "%0 Computer Program",
            f"%A {AUTHOR},",
            f"%T {NAME}",
            f"%7 {__version__}",
            f"%U {SOURCE}",
            f"%Z {note}",
            "",
            "",
        )
    )
    # Same work type as GitHub's CFF software rendering. Double braces protect
    # the collective name and case-sensitive title in bibliography styles.
    key = "MolWeave_" + __version__.replace(".", "_")
    bib = (
        f"@software{{{key},\n"
        f"  author = {{{{{AUTHOR}}}}},\n"
        f"  title = {{{{{NAME}}}}},\n"
        f"  version = {{{__version__}}},\n"
        f"  url = {{{SOURCE}}},\n"
        f"  note = {{{note}}}\n"
        "}\n"
    )
    return {
        "MolWeave.ris": ris.encode("utf-8"),
        "MolWeave.enw": enw.encode("utf-8"),
        "MolWeave.bib": bib.encode("utf-8"),
    }
