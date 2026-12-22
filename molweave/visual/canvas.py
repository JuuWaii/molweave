"""Paired vector and 300 dpi raster primitives, no browser, display or font discovery."""

from __future__ import annotations

import io
import math
from functools import lru_cache
from html import escape
from pathlib import Path
from textwrap import wrap

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo
from rdkit import RDConfig

INK = "#152E42"
MUTED = "#425F73"
GRID = "#DCE5E9"
TEAL = "#007873"
BLUE = "#1960A2"
ORANGE = "#B44B1A"
WIDTH, HEIGHT, R = 960, 560, 3


@lru_cache(maxsize=48)
def font(size):
    path = Path(RDConfig.RDDataDir) / "Fonts" / "Telex-Regular.ttf"
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size)


@lru_cache(maxsize=48)
def shaded(rgb, radius):
    n = 2 * radius + 1
    y, x = np.ogrid[-1 : 1 : complex(n), -1 : 1 : complex(n)]
    rr = x * x + y * y
    z = np.sqrt(np.maximum(0, 1 - rr))
    light = np.clip(0.80 * z - 0.36 * x - 0.46 * y, 0, 1)
    spec = np.exp(-((x + 0.31) ** 2 + (y + 0.38) ** 2) * 15)
    colors = np.array(rgb)[None, None, :] * (0.62 + 0.44 * light[..., None])
    colors += (255 - colors) * spec[..., None] * 0.65
    alpha = np.clip((1 - rr) * radius * 0.5, 0, 1)
    return Image.fromarray(np.clip(np.dstack((colors, alpha * 255)), 0, 255).astype(np.uint8))


def mix(color, towards, weight):
    return "#" + "".join(
        f"{round(x * (1 - weight) + weight * y):02x}"
        for x, y in zip(ImageColor.getrgb(color), ImageColor.getrgb(towards))
    )


class Canvas:
    @staticmethod
    def _svg_root(height):
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}">'
        )

    def __init__(self):
        self.image = Image.new("RGB", (WIDTH * R, HEIGHT * R), "white")
        self.draw = ImageDraw.Draw(self.image)
        self.png_info = None
        self.parts = [
            self._svg_root(HEIGHT),
            '<rect width="100%" height="100%" fill="white"/>',
        ]
        self.gradients = set()

    def text(self, x, y, value, size=16, color=INK, align="start"):
        label = str(value)
        f = font(round(size * R))
        anchor = {"start": "lm", "middle": "mm", "end": "rm"}[align]
        self.draw.text((x * R, y * R), label, font=f, anchor=anchor, fill=color)
        self.parts.append(
            f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{align}" dominant-baseline="central" font-size="{size}" font-family="Telex,Arial,sans-serif" fill="{color}">{escape(label)}</text>'
        )

    def line(self, p, q, color=GRID, width=1, dash=False):
        x, y = p
        a, b = q
        attr = ' stroke-dasharray="7 6"' if dash else ""
        self.parts.append(
            f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{a:.2f}" y2="{b:.2f}" stroke="{color}" stroke-width="{width:.2f}"{attr}/>'
        )
        d = math.hypot(x - a, y - b)
        intervals = range(0, math.ceil(d), 13) if dash else (0,)
        for i in intervals:
            u, v = (i / d, min(d, i + 7) / d) if dash else (0, 1)
            self.draw.line(
                (
                    (x + (a - x) * u) * R,
                    (y + (b - y) * u) * R,
                    (x + (a - x) * v) * R,
                    (y + (b - y) * v) * R,
                ),
                fill=color,
                width=max(1, round(width * R)),
            )

    def rect(self, x, y, w, h, color):
        self.draw.rectangle(
            (round(x * R), round(y * R), round((x + w) * R), round((y + h) * R)), fill=color
        )
        self.parts.append(
            f'<rect x="{x:.4f}" y="{y:.4f}" width="{w:.4f}" height="{h:.4f}" fill="{color}" shape-rendering="crispEdges"/>'
        )

    def dot(self, x, y, r, color, shade=False):
        fill = color
        if shade:
            key = "g" + color[1:]
            if key not in self.gradients:
                self.gradients.add(key)
                high, low = mix(color, "#ffffff", 0.65), mix(color, "#000000", 0.38)
                self.parts.append(
                    f'<defs><radialGradient id="{key}" cx="34%" cy="31%" r="72%"><stop offset="0" stop-color="{high}"/><stop offset=".36" stop-color="{color}"/><stop offset="1" stop-color="{low}"/></radialGradient></defs>'
                )
            fill = f"url(#{key})"
            radius = round(r * R)
            patch = shaded(ImageColor.getrgb(color), radius)
            self.image.paste(patch, (round(x * R) - radius, round(y * R) - radius), patch)
        else:
            self.draw.ellipse(((x - r) * R, (y - r) * R, (x + r) * R, (y + r) * R), fill=color)
        self.parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" fill="{fill}"/>')

    def header(self, left, right):
        self.text(34, 35, left, 22)
        self.text(926, 35, right, 16, TEAL, "end")
        self.line((34, 65), (926, 65))
        self.line((34, 494), (926, 494))

    def comparison_banner(self, method):
        """Keep the log provenance visible even when a plot is detached from its report."""
        title = "外部对照·非所选方案 · " + method
        self.png_info = PngInfo()
        self.png_info.add_itxt("Title", title)
        label = "Log   /   " + method
        lines = [label]
        if font(16 * R).getlength(label) > 410 * R:
            lines = wrap(label, width=48, break_on_hyphens=False)
            lines.insert(0, "")
        h = 48 + 24 * (len(lines) - 1)
        image = Image.new("RGB", (WIDTH * R, (HEIGHT + h) * R), "white")
        image.paste(self.image, (0, h * R))
        self.image, self.draw = image, ImageDraw.Draw(image)
        self.parts = [
            self._svg_root(HEIGHT + h),
            f"<title>{escape(title)}</title>",
            f'<g transform="translate(0 {h})">',
            *self.parts[1:],
            "</g>",
        ]
        self.rect(0, 0, WIDTH, h, INK)
        self.text(34, 24, "EXTERNAL COMPARISON   /   OUTSIDE SELECTED PLAN", 16, "#FFFFFF")
        for i, line in enumerate(lines):
            if line:
                self.text(926, 24 + i * 24, line, 16, "#BCEDE7", "end")

    def png(self):
        stream = io.BytesIO()
        self.image.save(stream, format="PNG", dpi=(300, 300), compress_level=4, pnginfo=self.png_info)
        return stream.getvalue()

    def svg(self):
        return "\n".join([*self.parts, "</svg>"]).encode("utf-8")
