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


def _check(points, prev, pairs, t, before, neighbors):
    distances, contacts, risks, warnings = [], [], [], []
    for i, j, r, vdw, expected in pairs:
        distance = math.dist(points[i], points[j])
        distances.append((distance, i, j))
        label = f"{i + 1}–{j + 1}"
        if expected:
            ratio = distance / (expected[0] * (1 - t) + expected[1] * t)
            floor = max(0.70 * r, 0.80 * min(expected))
            if ratio < 0.8 or distance < 0.70 * r:
                risks.append(f"{label} 键长坍缩至 {distance:.4f} Å")
            elif ratio > 1.2 or distance > 1.2 * r:
                risks.append(f"{label} 键长拉伸至 {distance:.4f} Å")
            elif abs(ratio - 1) > 0.08:
                warnings.append(f"{label} 键长偏离超过 8%（{distance:.4f} Å）")
        else:
            contacts.append((distance, i, j))
            floor = max(0.50 * vdw, 1.20 * r)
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
    if np.abs(points).max() > 10000:
        risks.append("对齐后坐标超出 ±10000 Å，请将两端移近原点再核对。")
    for i, volume in _handedness(points, neighbors).items():
        if abs(volume) < 0.1 or volume * before[i] < 0:
            risks.append(f"原子 {i} 的四邻取向反转或退化")
    return _closest(distances), _closest(contacts), risks, warnings
