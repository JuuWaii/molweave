"""Run only via the authorized isolated interpreter. No paths or commands in job data."""

from __future__ import annotations

import json
import sys
from pathlib import Path

WIDTH, HEIGHT = 2400, 1800


def build_model(cmd, job):
    from chempy import Atom, Bond
    from chempy.models import Indexed
    from pymol.cgo import CYLINDER

    model = Indexed()
    for i, (symbol, xyz) in enumerate(job["atoms"], 1):
        atom = Atom()
        atom.symbol = symbol
        atom.name = f"{symbol}{i}"
        atom.id = i
        atom.coord = xyz
        atom.resn = "MOL"
        atom.resi = "1"
        atom.hetatm = 1
        model.atom.append(atom)
    for i, j in job["edges"]:
        bond = Bond()
        bond.index = [i - 1, j - 1]
        bond.order = 1
        model.bond.append(bond)
    cmd.load_model(model, "mwmodel", zoom=0)
    if cmd.count_atoms("mwmodel") != len(model.atom):
        raise ValueError("atom count")
    cmd.hide("everything", "mwmodel")
    cmd.show("sticks", "mwmodel")
    cmd.show("spheres", "mwmodel")
    cmd.set("sphere_scale", 0.205, "mwmodel")
    cmd.set("stick_radius", 0.085, "mwmodel")
    for symbol, rgb in job["palette"].items():
        cmd.set_color("mw" + symbol, rgb)
        cmd.color("mw" + symbol, "mwmodel and elem " + symbol)
    if job["cell"]:
        lines = []
        for a, b in job["cell"]:
            lines.extend([CYLINDER, *a, *b, 0.02, *([0.37, 0.45, 0.56] * 2)])
        cmd.load_cgo(lines, "mwcell", zoom=0)


def add_map(cmd, kind, info):
    import numpy as np
    from chempy.brick import Brick

    array = np.load(kind + ".npy", allow_pickle=False)
    origin = np.array(info["origin"])
    step = np.array(info["step"])
    # Avoid plugin-specific half-voxel padding and implicit normalisation.
    brick = Brick.from_numpy(array, step, origin=origin)
    cmd.load_brick(brick, "mwgrid", zoom=0)
    extent = cmd.get_extent("mwgrid")
    expected = [origin, origin + step * (np.array(array.shape) - 1)]
    loaded = cmd.get_volume_field("mwgrid")
    if (
        not np.allclose(extent, expected, atol=1e-5)
        or loaded.shape != array.shape
        or not np.array_equal(loaded, array.astype(np.float32))
    ):
        raise ValueError("unverified map")
    cmd.disable("mwgrid")
    for level in info["levels"]:
        name = "mwplus" if level > 0 else "mwminus"
        rgb = info["positive"] if level > 0 else info["negative"]
        cmd.set_color(name + "color", rgb)
        cmd.isosurface(name, "mwgrid", level=level, side=1)
        cmd.color(name + "color", name)
        cmd.set("transparency", 0.36 if kind == "orbital" else 0.55, name)


def render(cmd, job, kind):
    # Keep both projections in a common right-handed Cartesian frame.
    for index, cam in enumerate(job["views"][kind]):
        cmd.reset()
        cmd.zoom("mwmodel", buffer=job["buffers"][kind], complete=1)
        view = list(cmd.get_view())
        view[:9] = [cam[row][col] for col in range(3) for row in range(3)]
        cmd.set_view(view)
        path = f"{kind}-{index}.png"
        cmd.png(path, width=WIDTH, height=HEIGHT, dpi=300, ray=1, quiet=1)
        if not Path(path).is_file():
            raise RuntimeError("no png")


def main():
    stage = "import"
    try:
        from pymol import cmd

        cmd.reinitialize()
        stage = "configure"
        version = str(cmd.get_version()[0])
        job = json.loads(Path("job.json").read_text(encoding="ascii"))
        cmd.bg_color("white")
        for option, value in {
            "max_threads": 2,
            "orthoscopic": 1,
            "ray_opaque_background": 1,
            "two_sided_lighting": 1,
            "ray_shadows": 0,
            "antialias": 1,
            "specular": 0.23,
            "ambient": 0.45,
            "reflect": 0.55,
            "depth_cue": 0,
            "ray_trace_fog": 0,
            "auto_zoom": 0,
            "ray_transparency_shadows": 0,
            "ray_trace_mode": 0,
            "valence": 0,
        }.items():
            cmd.set(option, value)
        stage = "model"
        build_model(cmd, job)
        stage = "structure"
        render(cmd, job, "structure")
        for kind in ("orbital", "density"):
            if kind not in job["fields"]:
                continue
            stage = "map"
            add_map(cmd, kind, job["fields"][kind])
            stage = kind
            render(cmd, job, kind)
            for name in ("mwplus", "mwminus", "mwgrid"):
                if name in cmd.get_names("objects"):
                    cmd.delete(name)
        Path("state.json").write_text(
            json.dumps({"stage": "done", "version": version}), encoding="ascii"
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - isolate native PyMOL errors at process boundary
        # Never forward tracebacks, environment variables, paths or user text.
        Path("state.json").write_text(
            json.dumps({"stage": stage, "exception": type(exc).__name__}), encoding="ascii"
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
