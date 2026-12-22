"""Runtime-only subset of the audited CPython 3.11 wheels, without installers."""

import base64
import csv
import io
import re
import stat
from hashlib import sha256
from pathlib import PurePosixPath

# The application uses Chem, distance geometry, descriptors, MMFF, alignment
# and Telex. Keep the union of their PE/ELF/Mach-O dependency closures.
RDKIT_FILES = {
    "rdkit/__init__.py",
    "rdkit/RDConfig.py",
    "rdkit/RDPaths.py",
    "rdkit/RDLogger.py",
    "rdkit/Chem/__init__.py",
    "rdkit/Chem/inchi.py",
    "rdkit/ForceField/__init__.py",
    "rdkit/DataStructs/__init__.py",
    "rdkit/Geometry/__init__.py",
    "rdkit/license.txt",
    "rdkit/Data/Fonts/Telex-Regular.ttf",
    "rdkit/Data/Fonts/telex_font_license.txt",
}
EXTENSIONS = {
    "rdBase",
    "cDataStructs",
    "rdchem",
    "rdGeometry",
    "rdinchi",
    "rdCIPLabeler",
    "rdmolfiles",
    "rdmolops",
    "rdMolInterchange",
    "rdCoordGen",
    "rdMolDescriptors",
    "rdDistGeom",
    "rdForceField",
    "rdForceFieldHelpers",
    "rdMolTransforms",
}
LIBRARIES = {
    "Alignment",
    "CIPLabeler",
    "Catalogs",
    "ChemDraw",
    "ChemReactions",
    "ChemTransforms",
    "DataStructs",
    "Depictor",
    "Descriptors",
    "DistGeomHelpers",
    "DistGeometry",
    "EigenSolvers",
    "FileParsers",
    "FilterCatalog",
    "Fingerprints",
    "ForceField",
    "ForceFieldHelpers",
    "GenericGroups",
    "GraphMol",
    "Inchi",
    "MarvinParser",
    "MolAlign",
    "MolInterchange",
    "MolTransforms",
    "Optimizer",
    "PartialCharges",
    "RDBoost",
    "RDChemDrawLib",
    "RDGeneral",
    "RDGeometryLib",
    "RDInchiLib",
    "RingDecomposerLib",
    "SmilesParse",
    "Subgraphs",
    "SubstructMatch",
    "Trajectory",
    "boost_iostreams",
    "boost_numpy311",
    "boost_python311",
    "boost_random",
    "boost_regex",
    "boost_serialization",
    "boost_wserialization",
    "coordgen",
    "maeparser",
}
# The two Windows wheels use delvewheel aliases of the same system runtime.
# These are exact imports of the pinned wheels. Do not distribute VC binaries.
ALIASES = {
    "rdkit": b"msvcp140-19e7201c25bff372ad918022fb62814a.dll",
    "numpy": b"msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll",
}


def rdkit_file(name):
    if name in RDKIT_FILES or name.partition("/")[0].endswith(".dist-info"):
        return True
    p = PurePosixPath(name)
    if p.parent.as_posix() in {"rdkit.libs", "rdkit/.dylibs"}:
        base = re.split(r"-[0-9a-f]{8,}|\.", p.name)[0]
        return base.removeprefix("lib").removeprefix("RDKit") in LIBRARIES
    return name.startswith("rdkit/") and p.suffix in {".pyd", ".so"} and p.stem in EXTENSIONS


def microsoft_runtime(name):
    return PurePosixPath(name).name.lower().startswith(("msvcp", "vcruntime", "concrt", "vcomp"))


def system_runtime(name, data, dist):
    """Restore the original system import on inspected, unsigned Windows extensions."""
    alias = ALIASES[dist] + b"\0"
    if alias not in data:
        return data
    pe = int.from_bytes(data[60:64], "little")
    optional = pe + 24
    security = optional + 112 + 4 * 8
    if (
        data[:2] != b"MZ"
        or data[pe : pe + 6] != b"PE\0\0\x64\x86"
        or data[optional : optional + 2] != b"\x0b\x02"
        or data[security : security + 8] != bytes(8)
        or data.count(alias) != 1
    ):
        raise ValueError(f"请复核 Windows 动态库依赖 {name}")
    # Preserve section sizes and offsets. A DLL checksum is optional and
    # the wheel's previous checksum would no longer describe this file.
    updated = data.replace(alias, b"msvcp140.dll".ljust(len(alias), b"\0"))
    return updated[: optional + 64] + bytes(4) + updated[optional + 68 :]


def components(archive, wheel, windows):
    dist = wheel.split("-")[0]
    rewrite = dist == "rdkit" or (windows and dist == "numpy")
    record = "-".join(wheel.split("-")[:2]) + ".dist-info/RECORD"
    rows = io.StringIO()
    writer = csv.writer(rows, lineterminator="\n")
    for entry in archive.infolist():
        name = entry.filename
        if entry.is_dir():
            continue
        if (
            stat.S_ISLNK(entry.external_attr >> 16)
            or ".data/" in name
            or name.endswith((".pth", ".pyc"))
        ):
            raise ValueError(f"需另行审查 wheel 安装布局 {name}")
        if (dist == "rdkit" and not rdkit_file(name)) or (windows and microsoft_runtime(name)):
            continue
        if rewrite and name == record:
            continue
        data = archive.read(entry)
        if rewrite:
            if windows and name.endswith((".dll", ".pyd")):
                data = system_runtime(name, data, dist)
            digest = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
            writer.writerow([name, "sha256=" + digest, len(data)])
        yield name, data
    if rewrite:
        writer.writerow([record, "", ""])
        yield record, rows.getvalue().encode()
