"""Shared geometric guards for interpolated and iterated conformational images."""

import math

import numpy as np


def _handedness(points, neighbors):
    """Signed volumes about four-coordinate centers, in fixed atom order."""
    result = {}
    for center, group in neighbors.items():
        if len(group) == 4:
            v = points[np.array(sorted(group)) - 1] - points[center - 1]
            v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
            result[center] = float(np.linalg.det(v[:3] - v[3]))
    return result


def _closest(data):
    if data:
        distance, i, j = min(data)
        return {"i": i + 1, "j": j + 1, "distance": distance}
    return None


_SHORT, _LONG, _COVALENT = 0.8, 1.2, 0.70


def _contact_limit(r, vdw):
    return max(0.50 * vdw, _LONG * r)


class PairClearance:
    """Conservative shortcut for repeated all-pairs tests on large bands.

    The linearly interpolated reference lies between its endpoint lengths.
    Test the stricter bounds for the *whole* interval, including closest
    approaches along the segments. Anything near a limit goes through the
    point-by-point tests below, including the original rounding at equality.
    """

    def __init__(self, pairs):
        low, high = [], []
        self.i = [i for i, *_ in pairs]
        self.j = [j for _, j, *_ in pairs]
        for _, _, r, vdw, expected in pairs:
            if expected:
                low.append(max(_COVALENT * r, _SHORT * max(expected)))
                high.append(_LONG * min(r, *expected))
            else:
                low.append(_contact_limit(r, vdw))
                high.append(math.inf)
        self.minimum = np.array(low) + 1e-9
        self.maximum = np.array(high) - 1e-9

    def clear(self, images):
        delta = images[:, self.i] - images[:, self.j]
        distances = np.linalg.norm(delta, axis=2)
        if not ((distances > self.minimum) & (distances < self.maximum)).all():
            return False
        u, v = delta[:-1], np.diff(delta, axis=0)
        t = -np.sum(u * v, axis=2) / np.maximum(np.sum(v * v, axis=2), 1e-20)
        closest = u + np.clip(t, 0, 1)[:, :, None] * v
        return bool((np.linalg.norm(closest, axis=2) > self.minimum).all())


def orientation_risks(points, before, neighbors):
    risks = []
    if np.abs(points).max() > 10000:
        risks.append("对齐后坐标超出 ±10000 Å，请将两端移近原点再核对。")
    for i, volume in _handedness(points, neighbors).items():
        if abs(volume) < 0.1 or volume * before[i] < 0:
            risks.append(f"原子 {i} 的四邻取向反转或退化")
    return risks


def _check(points, prev, pairs, t, before, neighbors):
    distances, contacts, risks, warnings = [], [], [], []
    for i, j, r, vdw, expected in pairs:
        distance = math.dist(points[i], points[j])
        distances.append((distance, i, j))
        label = f"{i + 1}–{j + 1}"
        if expected:
            ratio = distance / (expected[0] * (1 - t) + expected[1] * t)
            floor = max(_COVALENT * r, _SHORT * min(expected))
            if ratio < _SHORT or distance < _COVALENT * r:
                risks.append(f"{label} 键长坍缩至 {distance:.4f} Å")
            elif ratio > _LONG or distance > _LONG * r:
                risks.append(f"{label} 键长拉伸至 {distance:.4f} Å")
            elif abs(ratio - 1) > 0.08:
                warnings.append(f"{label} 键长偏离超过 8%（{distance:.4f} Å）")
        else:
            contacts.append((distance, i, j))
            floor = _contact_limit(r, vdw)
            if distance <= floor:
                risks.append(f"{label} 非邻接过近（{distance:.4f} Å）")
            elif distance <= max(1.45 * r, 0.65 * vdw):
                warnings.append(f"{label} 非邻接接触（{distance:.4f} Å）")
        if prev is not None:
            # Exact minimum of |u+s*v| on the straight segment between two images.
            u = prev[i] - prev[j]
            v = points[i] - points[j] - u
            s = -float(u @ v) / max(float(v @ v), 1e-20)
            if 0 < s < 1 and np.linalg.norm(u + s * v) < floor:
                risks.append(f"与上一帧之间 {label} 直线过近（{np.linalg.norm(u + s * v):.4f} Å）")
    risks.extend(orientation_risks(points, before, neighbors))
    return _closest(distances), _closest(contacts), risks, warnings


class DescentGuard:
    """Check every proposed segment from the last accepted geometry, even on backtrack."""

    def __init__(self, job):
        self.pairs = job["pairs"]
        self.neighbors = {i: set(v) for i, v in enumerate(job["neighbors"], 1)}
        self.initial = np.asarray(job["positions_angstrom"])
        self.orientation = _handedness(self.initial, self.neighbors)
        self.fraction = (job["peak_index"] - 1) / (job["source_neb_config"]["images"] - 1)
        self.clearance = PairClearance(self.pairs)

    def __call__(self, prev, x):
        if self.clearance.clear(np.stack((prev, x))):
            return not orientation_risks(x, self.orientation, self.neighbors)
        return not _check(x, prev, self.pairs, self.fraction, self.orientation, self.neighbors)[2]
