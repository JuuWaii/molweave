"""Run the platform checks against a newly unpacked native ZIP."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS / "release"))
sys.path.insert(0, str(TESTS / "platform"))
import native
import smoke

if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        native.install(Path(sys.argv[1]), root, native.native_target(), sys.argv[2])
        smoke.main(root / "MolWeave")
