"""Resource envelope for the path workers only. Also loaded in isolated Python."""

IMAGES = (5, 7, 9)
STEPS = 420
TIMEOUT = 600
PEAK_TIMEOUT = 300
LOG_LIMIT = 16 * 1024 * 1024


def evaluations(images):
    # Fixed endpoints once, then all internal points at step zero and every update.
    return 2 + (images - 2) * (STEPS + 1)


def orbitals(numbers):
    if not 4 <= len(numbers) <= 32 or any(
        type(z) is not int or z not in (1, 6, 7, 8, 9) for z in numbers
    ):
        raise ValueError("本机路径只支持 4–32 个 H、C、N、O、F 原子。")
    return sum(1 if z == 1 else 4 for z in numbers)


def point_bytes(n, orbitals):
    # Compact ASCII JSON Lines. Per point: 3N coordinates + 3N gradients + N
    # charges + M occupations + E. Allow 26 bytes per finite binary64 including
    # separator, 4N nested brackets and 320 bytes for keys, indices and CRLF.
    return 26 * (7 * n + orbitals + 1) + 4 * n + 320


def log_bytes(n, orbitals, images):
    return 2048 + 256 * (STEPS + 1) + point_bytes(n, orbitals) * evaluations(images)


def peak_bytes(n, orbitals, count):
    # Plus dipole vector, point digest, displacement record and start/end records.
    return 2048 + count * (point_bytes(n, orbitals) + 512)


def allowed(n, orbitals, images):
    # Bound the number of all-pairs geometry checks as the molecule grows.
    return (
        type(n) is int
        and 4 <= n <= 32
        and type(orbitals) is int
        and n <= orbitals <= 4 * n
        and type(images) is int
        and images in IMAGES
        and images <= (9 if n <= 16 else 7 if n <= 24 else 5)
        and log_bytes(n, orbitals, images) <= LOG_LIMIT
        and peak_bytes(n, orbitals, 12 * n + 1) <= LOG_LIMIT
    )


def estimate(numbers):
    n = len(numbers)
    m = orbitals(numbers)
    sizes = [i for i in IMAGES if allowed(n, m, i)]
    options = []
    for i in IMAGES:
        reason = ""
        if i not in sizes:
            alternative = " 或 ".join(map(str, sizes))
            reason = f"{n} 个原子、{i} 帧超出本机路径预算。请改用 {alternative} 帧后重新预览，也可只导出几何初值。"
        options.append(
            {
                "images": i,
                "max_steps": STEPS,
                "max_evaluations": evaluations(i),
                "timeout_s": TIMEOUT,
                "log_bytes": log_bytes(n, m, i),
                "allowed": i in sizes,
                "reason": reason,
            }
        )
    return {
        "atoms_count": n,
        "spatial_orbitals": m,
        "threads": 1,
        "allowed_images": sizes,
        "options": options,
        "log_limit_bytes": LOG_LIMIT,
        "curvature": {
            "timeout_s": PEAK_TIMEOUT,
            "max_evaluations": 12 * n + 3,
            "log_bytes": peak_bytes(n, m, 12 * n + 1) + peak_bytes(n, m, 2),
        },
    }
