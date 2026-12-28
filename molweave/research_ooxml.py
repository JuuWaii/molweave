"""A small WordprocessingML writer. Content can only enter plain w:t nodes."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_P = "http://schemas.openxmlformats.org/package/2006"
_TYPES = {
    "document": "document.main",
    "styles": "styles",
    "numbering": "numbering",
    "footer": "footer",
}
_WIDTH = 9360


@dataclass
class Section:
    heading: str
    paragraphs: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    rows: list[tuple[str, ...]] = field(default_factory=list)
    widths: tuple[int, ...] = ()
    credit: bool = False

    def outline(self):
        lines = [*self.paragraphs, *self.steps]
        lines.extend(" · ".join(row) for row in self.rows)
        return {"heading": self.heading, "paragraphs": lines}


def _w(node, tag, **attrs):
    return ET.SubElement(node, "w:" + tag, {"w:" + k: str(v) for k, v in attrs.items()})


def _fonts(parent, size=24, bold=False):
    r = _w(parent, "rPr")
    font = "Times New Roman"
    _w(r, "rFonts", ascii=font, hAnsi=font, eastAsia="黑体" if bold else "宋体", cs=font)
    if bold:
        _w(r, "b")
    _w(r, "color", val="000000")
    _w(r, "sz", val=size)
    _w(r, "szCs", val=size)
    _w(r, "lang", val="en-US", eastAsia="zh-CN")


def _styles():
    styles = ET.Element("w:styles", {"xmlns:w": _W})
    for key, name, size in (
        ("Normal", "Normal", 24),
        ("Title", "Title", 36),
        ("Heading1", "heading 1", 30),
        ("HeaderCell", "表头", 24),
        ("Cell", "表内正文", 24),
        ("Credit", "软件署名", 21),
        ("Footer", "footer", 20),
    ):
        heading = key in ("Title", "Heading1")
        style = _w(styles, "style", type="paragraph", styleId=key)
        if key == "Normal":
            style.set("w:default", "1")
        _w(style, "name", val=name)
        if key != "Normal":
            _w(style, "basedOn", val="Normal")
        _w(style, "next", val="Normal")
        _w(style, "qFormat")
        props = _w(style, "pPr")
        if heading or key == "HeaderCell":
            _w(props, "keepNext")
            _w(props, "keepLines")
        _w(props, "widowControl", val=int(not key.endswith("Cell")))
        # Permit a long DOI to wrap without modifying its text or inserting a soft hyphen.
        _w(props, "wordWrap", val=1)
        _w(props, "snapToGrid", val=0)
        _w(
            props,
            "spacing",
            before=220 if key == "Heading1" else 0,
            after=0 if key.endswith("Cell") or key in ("Footer", "Credit") else 120,
            line=240 if key == "Credit" else 264,
            lineRule="auto",
        )
        if key == "Footer":
            _w(props, "jc", val="right")
        if key == "Heading1":
            _w(props, "outlineLvl", val=0)
        _fonts(style, size, heading or key == "HeaderCell")
    return styles


def _numbering():
    root = ET.Element("w:numbering", {"xmlns:w": _W})
    abstract = _w(root, "abstractNum", abstractNumId=0)
    _w(abstract, "multiLevelType", val="singleLevel")
    level = _w(abstract, "lvl", ilvl=0)
    _w(level, "start", val=1)
    _w(level, "numFmt", val="decimal")
    _w(level, "lvlText", val="%1.")
    _w(level, "lvlJc", val="left")
    props = _w(level, "pPr")
    _w(_w(props, "tabs"), "tab", val="num", pos=480)
    _w(props, "ind", left=480, hanging=480)
    _fonts(level)
    _w(_w(root, "num", numId=1), "abstractNumId", val=0)
    return root


def _text(p, text):
    if any((ord(c) < 32 and c not in "\r\n\t") or c in "\ufffe\uffff" for c in text):
        raise ValueError("文字中含无效的 XML 字符")
    run = _w(p, "r")
    t = _w(run, "t")
    t.set("xml:space", "preserve")
    t.text = text


def _paragraph(parent, text, style="Normal", *, numbered=False, keep=False):
    p = _w(parent, "p")
    props = _w(p, "pPr")
    _w(props, "pStyle", val=style)
    if keep:
        _w(props, "keepNext")
    if style == "Credit":
        _w(props, "keepLines")
    if numbered:
        numbering = _w(props, "numPr")
        _w(numbering, "ilvl", val=0)
        _w(numbering, "numId", val=1)
    _text(p, text)
    return p


def _footer():
    # This fixed PAGE field is the only instruction in the entire document.
    footer = ET.Element("w:ftr", {"xmlns:w": _W})
    p = _paragraph(footer, "MolWeave 机理谱　　研究方案　　", "Footer")
    _w(_w(p, "r"), "fldChar", fldCharType="begin")
    _w(_w(p, "r"), "instrText").text = "PAGE"
    _w(_w(p, "r"), "fldChar", fldCharType="separate")
    _text(p, "1")
    _w(_w(p, "r"), "fldChar", fldCharType="end")
    return footer


def _table(body, section):
    if sum(section.widths) != _WIDTH:
        raise ValueError
    table = _w(body, "tbl")
    props = _w(table, "tblPr")
    _w(props, "tblW", w=_WIDTH, type="dxa")
    edges = _w(props, "tblBorders")
    for edge in ("top", "bottom", "insideH"):
        _w(edges, edge, val="single", color="B3B3B3", sz=4)
    _w(props, "tblLayout", type="fixed")
    margins = _w(props, "tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        _w(margins, side, w=90, type="dxa")
    columns = _w(table, "tblGrid")
    for width in section.widths:
        _w(columns, "gridCol", w=width)
    for i, cells in enumerate(section.rows):
        row = _w(table, "tr")
        pr = _w(row, "trPr")
        if not i:
            _w(pr, "cantSplit")
            _w(pr, "tblHeader")
        elif sum(map(len, cells)) < 260:
            _w(pr, "cantSplit")
        for text, width in zip(cells, section.widths, strict=True):
            cell = _w(row, "tc")
            cell_props = _w(cell, "tcPr")
            _w(cell_props, "tcW", w=width, type="dxa")
            if i == 0:
                _w(cell_props, "shd", val="clear", fill="F2F2F2")
            _paragraph(cell, text, "Cell" if i else "HeaderCell")


def _document(title, sections):
    root = ET.Element("w:document", {"xmlns:w": _W, "xmlns:r": _R})
    body = _w(root, "body")
    _paragraph(body, title, "Title")
    for i, section in enumerate(sections):
        if section.credit:
            for j, line in enumerate(section.paragraphs):
                _paragraph(body, line, "Credit", keep=j < len(section.paragraphs) - 1)
            continue
        _paragraph(body, section.heading, "Heading1")
        before_credit = i + 1 < len(sections) and sections[i + 1].credit
        for j, line in enumerate(section.paragraphs):
            # Keep the attribution together, with some text from the preceding section.
            _paragraph(body, line, keep=before_credit and j >= len(section.paragraphs) - 2)
        for line in section.steps:
            _paragraph(body, line, numbered=True)
        if section.rows:
            _table(body, section)
    page = _w(body, "sectPr")
    _w(page, "footerReference", type="default").set("r:id", "footer")
    _w(page, "pgSz", w=12240, h=15840)
    _w(page, "pgMar", top=1440, bottom=1440, left=1440, right=1440, header=720, footer=720, gutter=0)
    return root


def _rels(names):
    root = ET.Element("Relationships", xmlns=_P + "/relationships")
    for key in names:
        kind = "officeDocument" if key == "document" else key
        path = ("word/" if key == "document" else "") + key + ".xml"
        ET.SubElement(root, "Relationship", Id=key, Type=_R + "/" + kind, Target=path)
    return root


def _types():
    root = ET.Element("Types", xmlns=_P + "/content-types")
    ET.SubElement(
        root,
        "Default",
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    ET.SubElement(root, "Default", Extension="xml", ContentType="application/xml")
    for key, kind in _TYPES.items():
        ET.SubElement(
            root,
            "Override",
            PartName=f"/word/{key}.xml",
            ContentType=f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml",
        )
    return root


def document(title, sections):
    parts = {
        "[Content_Types].xml": _types(),
        "_rels/.rels": _rels(("document",)),
        "word/_rels/document.xml.rels": _rels(("styles", "numbering", "footer")),
        "word/document.xml": _document(title, sections),
        "word/numbering.xml": _numbering(),
        "word/styles.xml": _styles(),
        "word/footer.xml": _footer(),
    }
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, node in parts.items():
            data = ET.tostring(node, encoding="utf-8", xml_declaration=True)
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return buf.getvalue()
