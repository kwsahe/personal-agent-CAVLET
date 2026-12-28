"""저장된 한글 문서(.hwpx)를 한글 없이 읽는다. 읽기만 하고, 부족한 것을 채우거나 고치지 않는다.

HWPX 는 XML 을 묶은 zip 이다(KS X 6101). 여기서는 본문의 문단과 표, 그 글자 크기, 굵기, 정렬, 칸의 배경만 본다.
열려 있는 문서를 읽는 host/hwp.py 와 코드를 나누지 않는다. 같은 잘못을 두 번 믿지 않기 위해서다.
"""

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

MAX_PART = 30 * 1024 * 1024  # 풀었을 때 한 조각의 크기
MM = 7200 / 25.4  # 1mm 의 한글 단위(1/7200 인치)
_TEXT = {"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": " ", "hyphen": "-"}


class NotHwpx(ValueError):
    """한글 문서가 아니거나 깨졌다."""


@dataclass
class Paragraph:
    text: str
    size: float
    bold: bool
    align: str
    tables: "list[Table]" = field(default_factory=list)


@dataclass
class Cell:
    paragraphs: list[Paragraph]
    fill: str | None
    row_span: int
    column_span: int

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)


@dataclass
class Table:
    rows: int
    columns: int
    width_mm: float
    cells: dict[tuple[int, int], Cell]

    def grid(self) -> list[list[str]]:
        return [
            [self.cells[r, c].text if (r, c) in self.cells else "" for c in range(self.columns)]
            for r in range(self.rows)
        ]


@dataclass
class Document:
    paragraphs: list[Paragraph]
    width_mm: float
    height_mm: float
    text_width_mm: float
    creator: str  # 파일에 적힌 만든 사람. Windows 계정 이름일 수 있으니 모델과 공개 자료에 보내지 않는다

    @property
    def tables(self) -> list[Table]:
        return [t for p in self.paragraphs for t in p.tables]

    @property
    def text(self) -> str:
        """본문과 표의 글을 차례대로."""
        parts = []
        for p in self.paragraphs:
            parts += [p.text, *("\t".join(row) for t in p.tables for row in t.grid())]
        return "\n".join(parts)


def _name(el: ET.Element) -> str:
    return el.tag.rpartition("}")[2]


def _all(el: ET.Element, name: str) -> list[ET.Element]:
    return [x for x in el.iter() if _name(x) == name]


def _kids(el: ET.Element, name: str) -> list[ET.Element]:
    return [x for x in el if _name(x) == name]


def _num(el: ET.Element, name: str) -> int:
    return int(el.get(name) or 0)


def _part(z: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        info = z.getinfo(name)
    except KeyError as e:
        raise NotHwpx(f"본문을 이루는 {name}이(가) 없습니다.") from e
    if info.file_size > MAX_PART:
        raise NotHwpx(f"{name}이(가) 너무 큽니다.")
    data = z.read(info)
    if b"<!DOCTYPE" in data:  # 한글은 쓰지 않는다. 풀면 한없이 커지는 XML 을 막는다
        raise NotHwpx(f"{name}의 XML 을 읽을 수 없습니다.")
    try:
        return ET.fromstring(data)  # noqa: S314 위에서 DOCTYPE 을 막았다
    except ET.ParseError as e:
        raise NotHwpx(f"{name}의 XML 을 읽을 수 없습니다.") from e


class _Reader:
    def __init__(self, header: ET.Element) -> None:
        self.chars = {c.get("id"): (_num(c, "height") / 100, bool(_kids(c, "bold"))) for c in _all(header, "charPr")}
        self.aligns = {
            p.get("id"): next((a.get("horizontal", "") for a in _kids(p, "align")), "").lower()
            for p in _all(header, "paraPr")
        }
        self.fills = {}
        for b in _all(header, "borderFill"):
            colors = [w.get("faceColor", "none") for w in _all(b, "winBrush")]
            self.fills[b.get("id")] = next((c for c in colors if c.lower() not in ("none", "#ffffff")), None)

    def paragraph(self, p: ET.Element) -> Paragraph:
        text, weights, tables = "", [], []
        for run in _kids(p, "run"):
            size, bold = self.chars.get(run.get("charPrIDRef"), (0.0, False))
            said = ""
            for el in run:
                if _name(el) == "t":
                    said += el.text or ""
                    for x in el:
                        said += _TEXT.get(_name(x), "") + (x.tail or "")
                elif _name(el) == "tbl":
                    tables.append(self.table(el))
            text += said
            weights.append((len(said), size, bold))
        shown = [w for w in weights if w[0]] or weights[:1] or [(0, 0.0, False)]
        size = max({s for _, s, _ in shown}, key=lambda s: sum(n for n, x, _ in shown if x == s))
        return Paragraph(text, size, all(b for *_, b in shown), self.aligns.get(p.get("paraPrIDRef"), ""), tables)

    def table(self, t: ET.Element) -> Table:
        cells = {}
        for tc in (c for tr in _kids(t, "tr") for c in _kids(tr, "tc")):
            at, span = _kids(tc, "cellAddr")[0], _kids(tc, "cellSpan")
            inside = [self.paragraph(p) for s in _kids(tc, "subList") for p in _kids(s, "p")]
            cells[_num(at, "rowAddr"), _num(at, "colAddr")] = Cell(
                inside,
                self.fills.get(tc.get("borderFillIDRef")),
                _num(span[0], "rowSpan") if span else 1,
                _num(span[0], "colSpan") if span else 1,
            )
        width = _num(_kids(t, "sz")[0], "width") if _kids(t, "sz") else 0
        return Table(_num(t, "rowCnt"), _num(t, "colCnt"), round(width / MM), cells)


def read(path: Path) -> Document:
    """문서를 읽는다. 한글 문서가 아니거나 깨졌으면 NotHwpx."""
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "mimetype" not in names or z.read("mimetype").strip() != b"application/hwp+zip":
                raise NotHwpx("한글 문서(HWPX)가 아닙니다.")
            reader = _Reader(_part(z, "Contents/header.xml"))
            parts = sorted(n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n))
            sections = [_part(z, n) for n in parts or ["Contents/section0.xml"]]
            meta = _part(z, "Contents/content.hpf")
    except zipfile.BadZipFile as e:
        raise NotHwpx("한글 문서(HWPX)가 아닙니다.") from e
    page = next(iter(_all(sections[0], "pagePr")), ET.Element("pagePr"))
    margin = next(iter(_kids(page, "margin")), ET.Element("margin"))
    width = _num(page, "width")
    return Document(
        [reader.paragraph(p) for s in sections for p in _kids(s, "p")],
        round(width / MM),
        round(_num(page, "height") / MM),
        round((width - _num(margin, "left") - _num(margin, "right")) / MM),
        next((m.text or "" for m in _all(meta, "meta") if m.get("name") == "creator"), ""),
    )


def summary(path: Path) -> dict[str, Any]:
    """저장이 제대로 됐는지 모델과 완료 점검에 알려 줄 만큼만."""
    d = read(path)
    said = [p for p in d.paragraphs if p.text.strip()]
    big = max(said, key=lambda p: p.size, default=None)
    return {
        "paragraphs": len(said),
        "characters": sum(len(p.text) for p in said),
        "tables": [{"rows": t.rows, "columns": t.columns} for t in d.tables],
        "largest": {"text": big.text[:60], "size": big.size, "bold": big.bold, "align": big.align} if big else None,
    }
