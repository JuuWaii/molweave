"""MolWeave local compute API. Importing the package never starts an engine."""

from types import MappingProxyType

from ._alpb import run_xtb_alpb, verify_xtb_alpb, write_alpb_inputs
from ._conformer import conformer_pbe0_input, run_conformer_pbe0, verify_conformer_pbe0
from ._difference import verify_density_difference
from ._distance import verify_xtb_distance
from ._frequencies import run_xtb_frequencies, verify_xtb_frequencies
from ._g09_exchange import (
    check_gaussian_conformers,
    gaussian_conformer_inputs,
    verify_gaussian_conformers,
)
from ._gaussian import parse_gaussian_log
from ._harmonic import MASS
from ._li_pbe0 import li_cp_input, li_pbe0_input, verify_li_pbe0
from ._optimize import run_xtb_relaxation, verify_xtb_relaxation
from ._process import capabilities
from ._run import run_calculation, run_xtb_batch, verify_xtb_frames, write_xtb_inputs, xtb_input
from ._torsion import torsion_frames, torsion_options
from ._torsion_point import run_torsion_point, verify_torsion_point

XTB_MASSES_AMU = MappingProxyType(MASS)

__all__ = [
    "XTB_MASSES_AMU",
    "capabilities",
    "check_gaussian_conformers",
    "conformer_pbe0_input",
    "gaussian_conformer_inputs",
    "li_cp_input",
    "li_pbe0_input",
    "parse_gaussian_log",
    "run_calculation",
    "run_conformer_pbe0",
    "run_torsion_point",
    "run_xtb_alpb",
    "run_xtb_batch",
    "run_xtb_frequencies",
    "run_xtb_relaxation",
    "torsion_frames",
    "torsion_options",
    "verify_conformer_pbe0",
    "verify_density_difference",
    "verify_gaussian_conformers",
    "verify_li_pbe0",
    "verify_torsion_point",
    "verify_xtb_alpb",
    "verify_xtb_distance",
    "verify_xtb_frames",
    "verify_xtb_frequencies",
    "verify_xtb_relaxation",
    "write_alpb_inputs",
    "write_xtb_inputs",
    "xtb_input",
]
