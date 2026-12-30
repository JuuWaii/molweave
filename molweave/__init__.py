"""MolWeave • 机理谱"""

__version__ = "0.103.0"


def schema_versions(first_minor: int) -> tuple[str, ...]:
    """Supported 0.x.0 producers of a format retained unchanged through this release."""
    current = int(__version__.split(".")[1])
    return tuple(f"0.{minor}.0" for minor in range(first_minor, current + 1))
