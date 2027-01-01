"""Offline paired frequency fixture. Synthetic forces and energies, no optional engine."""

import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from xtb_thermo_fixture import seed
else:
    from tests.compute.xtb_thermo_fixture import seed

from molweave.storage import Store


def examples(archive):
    return {
        "a": seed(archive),
        "b": seed(
            archive,
            xyz="3\nPRIVATE-B\nO .03 0 0\nH .99 .03 0\nH -.26 .935 0\n",
            energy=-4.999625,
            stiffness=0.089,
        ),
        "same": seed(archive, xyz="3\nPRIVATE-C\nH -.24 .927 0\nO 0 0 0\nH .957 0 0\n"),
        "low": seed(archive, "low"),
        "negative": seed(archive, "negative"),
        "other": seed(archive, xyz="2\nPRIVATE-N\nN 0 0 0\nN 1.12 0 0\n"),
    }


if __name__ == "__main__":
    print(json.dumps(examples(Store(os.environ["MOLWEAVE_HOME"]))))
