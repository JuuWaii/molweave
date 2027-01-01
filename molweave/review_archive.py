"""Shared envelope of read-only review packages. No user text or external command."""

import io
import re
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import __version__, attribution
from .assistant._protocol import decode
from .storage import encode


def build_commit():
    # A distribution supplies this identifier. A working copy need not have
    # Git installed, and we never launch a command or read a user's repository.
    path = attribution.ROOT / "BUILD.json"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
            return None
        build = decode(path.read_text(encoding="utf-8"))
        if (
            build["version"] == __version__
            and build["source"] == attribution.SOURCE
            and re.fullmatch("[0-9a-f]{40}", build["commit"])
        ):
            return build["commit"]
    except (KeyError, TypeError, ValueError, RecursionError, OSError):
        pass
    return None


def review_zip(files, kind, **extra):
    files.update(attribution.notices())
    files.update({f"software/{k}": v for k, v in attribution.software_files().items()})
    files["manifest.json"] = encode(
        {
            "kind": kind,
            "version": __version__,
            "software": attribution.ATTRIBUTION,
            **extra,
            "files": sorted([*files, "manifest.json", "SHA256SUMS"]),
        }
    )
    files["SHA256SUMS"] = "".join(
        f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items())
    ).encode()
    out = io.BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        if kind in (
            "path-descent",
            "path-minima",
            "path-exchange",
            "path-pbe0",
            "path-g09",
            "path-match",
        ):
            # The complete descent ZIP is itself hashed by the frequency
            # report. Even a single wall-clock timestamp changes that digest.
            for name, body in sorted(files.items()):
                entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                z.writestr(entry, body, compress_type=ZIP_DEFLATED)
        else:
            for k, v in files.items():
                z.writestr(k, v)
    return out.getvalue()
