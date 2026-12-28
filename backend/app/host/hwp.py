"""돌고 있는 한글에 붙어 열려 있는 문서를 읽는다. 공식 자동화 개체(HwpObject)를 쓰고, 아무것도 고치지 않는다."""

import ctypes
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from xml.etree import ElementTree as ET

import comtypes
from comtypes import COMMETHOD, GUID, IUnknown
from comtypes.automation import IDispatch
from comtypes.client import dynamic

ALIGN = {
    "Justify": "justify", "Left": "left", "Right": "right", "Center": "center", "Distribute": "distribute",
    "DistributeSpace": "divide",
}  # fmt: skip
ALIGN_NOW = ("justify", "left", "right", "center", "distribute", "divide")  # 커서가 있는 문단의 정렬 번호
_CHAR = {"TAB": "\t", "LINEBREAK": "\n", "NBSPACE": " ", "FWSPACE": " ", "HYPHEN": "-"}
_WIDE = 8  # 한글은 탭, 표, 문서 설정 하나를 글자 8칸으로 센다


# ── 읽은 문서 ────────────────────────────────────────────────


@dataclass
class Para:
    text: str = ""
    at: list[int] = field(default_factory=list)  # 글자마다 문단 안에서의 자리
    end: int = 0
    size: float = 10
    bold: bool = False
    align: str = "justify"
    table: "Table | None" = None

    def span(self, part: str) -> tuple[int, int] | None:
        """한 번만 나오는 글의 처음과 끝 자리. 없거나 여러 번 나오면 None."""
        if not part or self.text.count(part) != 1:
            return None
        i = self.text.index(part)
        j = i + len(part)
        return self.at[i], self.at[j] if j < len(self.at) else self.end


@dataclass
class Cell:
    order: int  # 표에 적힌 차례. Tab 으로 넘어가는 차례와 같다
    paras: list[Para]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paras)


@dataclass
class Table:
    rows: int
    columns: int
    cells: dict[tuple[int, int], Cell]

    def grid(self) -> list[list[str]]:
        return [
            [self.cells[r, c].text if (r, c) in self.cells else "" for c in range(self.columns)]
            for r in range(self.rows)
        ]


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def parse(xml: str) -> list[Para]:
    """GetTextFile("HWPML2X")의 글을 문단으로. 만든 사람 같은 문서 정보는 읽지 않는다."""
    root = ET.fromstring(xml)  # noqa: S314 이 PC 의 한글이 방금 만들어 준 글이다
    shapes = {
        c.get("Id"): (int(c.get("Height") or 1000) / 100, c.find("BOLD") is not None) for c in root.iter("CHARSHAPE")
    }
    aligns = {p.get("Id"): ALIGN.get(p.get("Align") or "", "justify") for p in root.iter("PARASHAPE")}

    def para(el: ET.Element) -> Para:
        p = Para(align=aligns.get(el.get("ParaShape"), "justify"))
        runs: list[tuple[int, float, bool]] = []

        def add(text: str | None, wide: bool = False) -> None:
            for c in text or "":
                p.text += c
                p.at.append(p.end)
                p.end += _WIDE if wide else _units(c)

        for run in el.findall("TEXT"):
            size, bold = shapes.get(run.get("CharShape"), (10.0, False))
            before = len(p.text)
            for x in run:
                if x.tag == "CHAR":
                    add(x.text)
                    for special in x:
                        add(_CHAR.get(special.tag), wide=special.tag == "TAB")
                        add(special.tail)
                    continue
                if x.tag == "TABLE":
                    p.table = table(x)
                p.end += _WIDE
            runs.append((len(p.text) - before, size, bold))
        shown = [r for r in runs if r[0]] or runs[:1] or [(0, 10.0, False)]
        p.size = max({s for _, s, _ in shown}, key=lambda s: sum(n for n, x, _ in shown if x == s))
        p.bold = all(b for *_, b in shown)
        return p

    def table(el: ET.Element) -> Table:
        cells = {}
        for i, c in enumerate(c for row in el.findall("ROW") for c in row.findall("CELL")):
            inside = [para(p) for p in c.findall("PARALIST/P")]
            cells[int(c.get("RowAddr") or 0), int(c.get("ColAddr") or 0)] = Cell(i, inside)
        return Table(int(el.get("RowCount") or 0), int(el.get("ColCount") or 0), cells)

    return [para(p) for p in root.findall("BODY/SECTION/P")]


def outline(paras: list[Para], limit: int = 2000) -> list[dict[str, Any]]:
    """모델에 보여 줄 문서. 문단은 p1, 표는 t1 부터 센다."""
    out: list[dict[str, Any]] = []
    tables = 0
    for i, p in enumerate(paras, 1):
        d: dict[str, Any] = {"id": f"p{i}"}
        if p.table:
            tables += 1
            # 줄마다 번호를 붙인다. 번호 없이 주면 모델이 머리글 줄을 빼고 세어 엉뚱한 줄을 고쳤다
            rows = {f"t{tables}r{r}": row for r, row in enumerate(p.table.grid(), 1)}
            d |= {"table": f"t{tables}", "cells": rows}
        if p.text or not p.table:
            d["text"] = p.text[:limit]
        if p.text:
            d |= {"size": int(p.size) if p.size == int(p.size) else p.size, "bold": p.bold, "align": p.align}
        if len(p.text) > limit:
            d["text_length"] = len(p.text)
        out.append(d)
    return out


def length(paras: list[Para]) -> int:
    """본문과 표의 글자 수."""
    cells = [c for p in paras if p.table for c in p.table.cells.values()]
    return sum(len(p.text) for p in paras) + sum(len(c.text) for c in cells)


def digest(paras: list[Para]) -> str:
    return hashlib.sha256(repr(paras).encode("utf-8", "replace")).hexdigest()[:24]


# ── 돌고 있는 한글 찾기 ──────────────────────────────────────


class _Moniker(IUnknown):
    _iid_ = GUID("{0000000F-0000-0000-C000-000000000046}")  # type: ignore[no-untyped-call]


class _Monikers(IUnknown):
    _iid_ = GUID("{00000102-0000-0000-C000-000000000046}")  # type: ignore[no-untyped-call]
    _methods_ = [
        COMMETHOD(
            [], ctypes.HRESULT, "Next",
            (["in"], ctypes.c_ulong), (["in"], ctypes.POINTER(ctypes.POINTER(_Moniker))),
            (["in"], ctypes.POINTER(ctypes.c_ulong)),
        )
    ]  # fmt: skip


class _Running(IUnknown):
    """돌고 있는 개체의 목록(IRunningObjectTable). 쓰는 것은 GetObject 와 EnumRunning 뿐이다."""

    _iid_ = GUID("{00000010-0000-0000-C000-000000000046}")  # type: ignore[no-untyped-call]
    _methods_ = [
        COMMETHOD([], ctypes.HRESULT, "Register"),
        COMMETHOD([], ctypes.HRESULT, "Revoke"),
        COMMETHOD([], ctypes.HRESULT, "IsRunning"),
        COMMETHOD(
            [], ctypes.HRESULT, "GetObject",
            (["in"], ctypes.POINTER(_Moniker)), (["out"], ctypes.POINTER(ctypes.POINTER(IUnknown))),
        ),
        COMMETHOD([], ctypes.HRESULT, "NoteChangeTime"),
        COMMETHOD([], ctypes.HRESULT, "GetTimeOfLastChange"),
        COMMETHOD([], ctypes.HRESULT, "EnumRunning", (["out"], ctypes.POINTER(ctypes.POINTER(_Monikers)))),
    ]  # fmt: skip


def _running() -> Iterator[Any]:
    """자동화 개체를 내놓은 한글들."""
    ole = ctypes.OleDLL("ole32")
    ole.CoTaskMemFree.argtypes, ole.CoTaskMemFree.restype = (ctypes.c_void_p,), None
    table, context = ctypes.POINTER(_Running)(), ctypes.POINTER(IUnknown)()
    ole.GetRunningObjectTable(0, ctypes.byref(table))
    ole.CreateBindCtx(0, ctypes.byref(context))
    named = ctypes.WINFUNCTYPE(
        ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    )
    each = table.EnumRunning()  # type: ignore[attr-defined]
    while True:
        m, got = ctypes.POINTER(_Moniker)(), ctypes.c_ulong()
        each.Next(1, ctypes.byref(m), ctypes.byref(got))
        if not got.value:
            return
        calls = ctypes.cast(ctypes.cast(m, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        name = ctypes.c_void_p()
        named(calls[20])(ctypes.cast(m, ctypes.c_void_p), ctypes.cast(context, ctypes.c_void_p), None, name)
        said = ctypes.wstring_at(name.value) if name.value else ""
        ole.CoTaskMemFree(name)
        if said.startswith("!HwpObject"):
            found = table.GetObject(m).QueryInterface(IDispatch)  # type: ignore[attr-defined]
            yield dynamic.Dispatch(found)  # type: ignore[no-untyped-call]


def attach(hwnd: int) -> Any:
    """이 창이 지금 쓰는 창인 한글의 자동화 개체. 없으면 None. 다른 창의 문서는 읽지 않는다."""
    for app in _running():
        try:
            if int(app.XHwpWindows.Active_XHwpWindow.WindowHandle) == hwnd:
                return app
        except (comtypes.COMError, AttributeError):  # type: ignore[attr-defined]
            continue
    return None


def read(app: Any) -> list[Para]:
    return parse(str(app.GetTextFile("HWPML2X", "")))


def position(app: Any) -> tuple[int, int, int]:
    """커서가 있는 (목록, 문단, 자리). 목록 0 은 본문이고 표의 칸은 저마다 하나씩이다."""
    p = app.GetPosBySet()
    return int(p.Item("List")), int(p.Item("Para")), int(p.Item("Pos"))


def heading(app: Any) -> int:
    """커서가 있는 문단의 자동 번호나 글머리표. 0 은 없음."""
    return int(app.ParaShape.Item("HeadingType"))


def shape(app: Any) -> tuple[float, bool, str]:
    """커서 자리의 글자 크기, 굵기, 문단 정렬."""
    c = app.CharShape
    return int(c.Item("Height")) / 100, bool(c.Item("Bold")), ALIGN_NOW[int(app.ParaShape.Item("AlignType"))]
