"""Bounded reader for literal BibTeX values. No expansion, file access or TeX engine."""

from __future__ import annotations

import re
from collections import defaultdict

from ._tagged import label

_ENTRY = re.compile(r"@([a-zA-Z]+)\s*([{(])")
_KEY = re.compile(r"[a-zA-Z][a-zA-Z0-9_:-]*")
_SPECIAL = {
    "booktitle": "container",
    "school": "publisher",
    "institution": "publisher",
    "eid": "article",
}


class Reader:
    def __init__(self, text):
        self.text = text
        self.pos = 0

    def peek(self):
        return self.text[self.pos : self.pos + 1]

    def skip(self):
        while self.pos < len(self.text):
            if self.peek() == "%":
                end = self.text.find("\n", self.pos)
                self.pos = end if end != -1 else len(self.text)
            elif self.peek().isspace():
                self.pos += 1
            else:
                break
        return self.peek()

    def error(self):
        line = self.text.count("\n", 0, self.pos) + 1
        raise ValueError(f"BibTeX 第 {line} 行附近结构有误，仅支持花括号、引号和数字字面量。")

    def literal(self):
        opener = self.skip()
        if opener not in ("{", '"'):
            start = self.pos
            while self.peek().isdigit():
                self.pos += 1
            if start == self.pos:
                self.error()
            return self.text[start : self.pos]
        self.pos += 1
        depth = 0
        chars = []
        while self.pos < len(self.text):
            char = self.peek()
            self.pos += 1
            if char == "\\":
                escaped = self.peek()
                if escaped not in ("&", "%", "_", "#", "$", "{", "}"):
                    chars.append(char)
                chars.append(escaped)
                self.pos += 1
            elif char == "{":
                depth += 1
                if depth > 32:
                    raise ValueError("BibTeX 花括号嵌套超过 32 层。")
            elif char == "}" and depth:
                depth -= 1
            elif not depth and ((opener == '"' and char == '"') or (opener == "{" and char == "}")):
                return "".join(chars)
            else:
                chars.append(char)
        self.error()

    def blocks(self, *, locate=False):
        # Count each physical newline once, even for a large batch with comments.
        last_pos, line = 0, 1
        while self.skip():
            start_pos = self.pos
            start_line = line + self.text.count("\n", last_pos, start_pos)
            opening = _ENTRY.match(self.text, self.pos)
            if not opening:
                self.error()
            self.pos = opening.end()
            kind = opening[1].lower()
            if kind in ("string", "preamble", "comment"):
                raise ValueError("请仅保留独立的 BibTeX 题录，移除宏、前导定义及 @comment。")
            closing = "}" if opening[2] == "{" else ")"
            end = self.text.find(",", self.pos, self.pos + 256)
            if end < 0 or any(c in self.text[self.pos : end] for c in ("{", "}", "@", "\n")):
                self.error()
            fields = defaultdict(list)
            fields["type"].append(kind)
            fields["id"].append(self.text[self.pos : end].strip())
            self.pos = end + 1
            count = 0
            while self.skip() != closing:
                count += 1
                if count > 2048:
                    raise ValueError("单条 BibTeX 题录字段过多。")
                name = _KEY.match(self.text, self.pos)
                if not name:
                    self.error()
                key = name[0].lower()
                self.pos = name.end()
                if self.skip() != "=":
                    self.error()
                self.pos += 1
                value = self.literal()
                # Local comparison must not read the suffix of article-number
                # as the issue. Preserve the existing importer for saved previews.
                if locate and key in ("article-number", "article_number"):
                    dest = "article"
                else:
                    dest = _SPECIAL.get(key) or label(key)
                if dest and dest not in ("type", "id") and value.strip():
                    if len(value) > 16_384:
                        raise ValueError("BibTeX 题录字段过长。")
                    fields[dest].append(value.strip())
                if self.skip() == closing:
                    break
                if self.peek() != ",":
                    self.error()
                self.pos += 1
            self.pos += 1
            line = start_line + self.text.count("\n", start_pos, self.pos)
            last_pos = self.pos
            yield start_line, line, fields
