"""Shared physical units and validation."""

import re

_SYMBOLS = (
    "X H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
    "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce "
    "Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn "
    "Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl "
    "Mc Lv Ts Og"
)
ELEMENTS = _SYMBOLS.split()
# Hartree in J (CODATA 2022) times exact Avogadro constant, converted to kJ/mol.
EH_KJ = 4.3597447222060e-18 * 6.02214076e23 / 1000
MAX_LOG = 16 * 1024 * 1024


def valid_id(sid):
    if not isinstance(sid, str) or not re.fullmatch(r"s[1-9][0-9]{0,3}", sid):
        raise ValueError("体系编号应为 s 加正整数。")
    return sid


def value(label, number, unit="Eh"):
    return {"label": label, "value": number, "unit": unit}
