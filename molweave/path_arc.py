"""Proper rotations and bond-length interpolation for a single confirmed bridge."""

import math
from itertools import product

import numpy as np

from .assembly_geometry import _rotation
from .compute._torsion import _angle, _side

MAX_NEIGHBORS = {"H": 1, "C": 4, "N": 3, "O": 2, "F": 1}


def axes(neighbors, elements, a, b):
    """One well-conditioned suggestion per direction. The user must check bond order."""
    result = []
    for j, adjacent in neighbors.items():
        for k in sorted(adjacent):
            # Exclude terminal, cyclic and potentially multiple central bonds.
            if min(len(adjacent), len(neighbors[k])) < 2 or all(
                len(neighbors[n]) < MAX_NEIGHBORS[elements[n - 1]] for n in (j, k)
            ):
                continue
            moving = _side(neighbors, k, j)
            if j in moving:
                continue
            for i, l in product(sorted(adjacent - {k}), sorted(neighbors[k] - {j})):
                atoms = [i, j, k, l]
                if all(_angle(x, atoms) is not None for x in (a, b)):
                    result.append({"axis": [j, k], "atoms": atoms, "moving": moving})
                    break
    return result


def _basis(coords, i, j, k):
    z = coords[k] - coords[j]
    z /= np.linalg.norm(z)
    y = np.cross(z, coords[i] - coords[j])
    y /= np.linalg.norm(y)
    return np.column_stack((np.cross(y, z), y, z))


def _transport(a, b):
    """Interpolate the relative proper rotation of two local basis frames."""
    q = a.T @ b
    sin_axis = np.array([q[2, 1] - q[1, 2], q[0, 2] - q[2, 0], q[1, 0] - q[0, 1]]) / 2
    sine = np.linalg.norm(sin_axis)
    theta = math.atan2(sine, (np.trace(q) - 1) / 2)
    if sine > 1e-10:
        axis = sin_axis / sine
    elif theta < 1e-9:
        return lambda t: a
    else:
        # At pi either sense is valid for the *frame*, not the internal torsion.
        axis = np.linalg.eigh(q + q.T)[1][:, -1]
        if axis[np.argmax(abs(axis))] < 0:
            axis = -axis
    return lambda t: a @ _rotation(axis, math.sin(t * theta), math.cos(t * theta))


def _twist(coords, group, angle):
    c, s = math.cos(angle), math.sin(angle)
    coords[group, :2] = coords[group, :2] @ [[c, s], [-s, c]]


def _lengths(points, targets, pivots):
    """Restore the interpolated edge lengths, never moving either end of the axis."""
    for _ in range(160):
        worst = 0
        for a, b, target in targets:
            if a in pivots and b in pivots:
                continue
            v = points[b] - points[a]
            d = np.linalg.norm(v)
            if d < 1e-7:
                raise ValueError("两端除所选扭转外差异过大，键向量坍缩。请核对编号或分段准备。")
            delta = d - target
            worst = max(worst, abs(delta))
            shift = v * (delta / (d * ((a not in pivots) + (b not in pivots))))
            if a not in pivots:
                points[a] += shift
            if b not in pivots:
                points[b] -= shift
        if worst < 1e-10:
            return
    raise ValueError("单轴转动无法保持两端间的键长，请核对同号原子或选更接近的构型。")


def arc(a, b, atoms, moving, bonds, direction, count):
    """Interpolate only the residual deformation in the untwisted local frames."""
    i, j, k, l = (n - 1 for n in atoms)
    alpha, beta = _angle(a, atoms), _angle(b, atoms)
    if alpha is None or beta is None:
        raise ValueError("端点接近共线，二面角不可靠。请改选轴两端的参照原子。")
    turn = (beta - alpha) % 360
    if min(turn, 360 - turn) < 1e-6:
        raise ValueError("所选二面角相同或近乎相同。请核对编号，改用其他轴或直线。")
    if direction == "negative":
        turn -= 360
    twist = math.radians(turn)
    fixed = [n for n in range(len(a)) if n + 1 not in moving]
    mobile = [n - 1 for n in moving]
    base_a, base_b = (_basis(x, i, j, k) for x in (a, b))
    frame = _transport(base_a, base_b)
    left, right = (a - a[j]) @ base_a, (b - b[j]) @ base_b
    _twist(right, mobile, -twist)
    if np.linalg.norm(right - left, axis=1).max() > 0.8:
        raise ValueError("消除指定扭转后还有原子偏离超过 0.8 Å。请复核同元素编号或另选单轴。")
    lengths = [
        (x - 1, y - 1, math.dist(a[x - 1], a[y - 1]), math.dist(b[x - 1], b[y - 1])) for x, y in bonds
    ]
    images = [a]
    for n in range(1, count - 1):
        t = n / (count - 1)
        points = (1 - t) * left + t * right
        targets = [(x, y, u + t * (v - u)) for x, y, u, v in lengths]
        _lengths(points, targets, {j, k})
        # Rephase each whole side about the common z axis. Bond lengths are invariant.
        for g, arm, phase in ((fixed, i, 0), (mobile, l, math.radians(alpha) + t * twist)):
            _twist(points, g, phase - math.atan2(points[arm, 1], points[arm, 0]))
        coords = points @ frame(t).T + (1 - t) * a[j] + t * b[j]
        phi = _angle(coords, atoms)
        if (
            phi is None
            or abs(math.remainder(phi - alpha - t * turn, 360)) > 1e-7
            or any(abs(math.dist(coords[x], coords[y]) - d) > 1e-8 for x, y, d in targets)
        ):
            raise ValueError("中间帧二面角或键长不可靠，请核对编号和转轴。")
        images.append(coords)
    return [*images, b], turn
