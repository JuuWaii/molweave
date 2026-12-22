"""Validate local names and create artifacts exclusively under the supplied directory."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from .prepare import system_id


class Output:
    def __init__(self, folder):
        self.folder = Path(folder)
        if self.folder.is_symlink() or not self.folder.is_dir():
            raise ValueError("请提供已创建的独立输出目录，不能使用符号链接。")
        self.files, self.figures, self.warnings = [], [], []
        self.comparison_method = None

    def add(self, sid, name, label, data, kind=None):
        system_id(sid)
        if not re.fullmatch(r"s[0-9]+(?:-[a-zA-Z0-9_]+)*\.[a-zA-Z0-9]+", name):
            raise ValueError("输出文件名不合法。")
        try:
            with (self.folder / name).open("xb") as file:
                file.write(data.encode("utf-8") if isinstance(data, str) else data)
        except FileExistsError as exc:
            raise ValueError("输出文件已存在或为符号链接，请使用空目录。") from exc
        self.files.append(
            {"path": name, "label": label, "kind": kind or name.rsplit(".", 1)[1], "system_id": sid}
        )
        if self.comparison_method:
            self.files[-1]["comparison"] = True

    def table(self, sid, stem, label, fields, rows):
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)
        self.add(sid, stem + ".csv", label, stream.getvalue())

    def figure(self, sid, stem, title, caption, analysis, canvas, **metadata):
        if self.comparison_method:
            canvas.comparison_banner(self.comparison_method)
            metadata["comparison"] = True
        self.add(sid, stem + ".png", title + " · PNG", canvas.png())
        self.add(sid, stem + ".svg", title + " · SVG", canvas.svg())
        self.figures.append(
            dict(
                path=stem + ".png",
                title=title,
                caption=caption,
                analysis=analysis,
                system_id=sid,
                **metadata,
            )
        )

    def result(self):
        return {
            "files": self.files,
            "figures": self.figures,
            "warnings": list(dict.fromkeys(self.warnings)),
        }
