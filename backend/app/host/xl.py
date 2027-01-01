"""돌고 있는 Excel 에 붙어 열려 있는 통합 문서를 읽는다. 아무것도 고치지 않는다(docs/adr/0020).

Excel 의 자동화 개체는 여기서만 만진다. 값을 넣거나 메서드로 무엇을 시키는 코드를 두지 않는다. 그런 일은 excel.py 가
실제 키보드와 마우스로 한다. 시험(test_excel.py)이 이 파일에 쓰는 코드가 없는지 본다.
"""

import ctypes
import datetime as dt
import hashlib
from decimal import Decimal
from typing import Any

import comtypes
from comtypes.automation import VARIANT, IDispatch
from comtypes.client import dynamic

from app.host import win32
from app.host.cells import Area

COMError = comtypes.COMError  # type: ignore[attr-defined]
NATIVE = 0xFFFFFFF0  # 창이 가진 자동화 개체(OBJID_NATIVEOM)
GRID = "EXCEL7"  # 칸이 그려진 안쪽 창
ERRORS = {
    -2146826288: "#NULL!", -2146826281: "#DIV/0!", -2146826273: "#VALUE!", -2146826265: "#REF!", -2146826259: "#NAME?",
    -2146826252: "#NUM!", -2146826246: "#N/A", -2146826245: "#GETTING_DATA", -2146826243: "#SPILL!",
    -2146826238: "#CALC!",
}  # fmt: skip
SHAPES = {
    4: "line", 65: "line", 51: "column", 52: "column", 57: "bar", 58: "bar", 5: "pie", 69: "pie", -4120: "doughnut",
}  # fmt: skip
CM = 72 / 2.54  # 1cm 의 포인트
ALIGN = {-4131: "left", -4108: "center", -4152: "right"}
Value = str | int | float | bool | dt.date | None  # 시각이 있으면 datetime 이다


def attach(hwnd: int) -> Any:
    """이 창이 보여 주는 통합 문서의 창 개체. 칸을 고치는 중이거나 제한된 보기이면 None."""
    grid = next((h for h in win32.children(hwnd) if win32.class_name(h) == GRID), 0)
    if not grid:
        return None
    found = ctypes.POINTER(IDispatch)()
    get = ctypes.oledll.oleacc.AccessibleObjectFromWindow
    try:
        get(ctypes.c_void_p(grid), ctypes.c_ulong(NATIVE), ctypes.byref(IDispatch._iid_), ctypes.byref(found))
        win = dynamic.Dispatch(found)  # type: ignore[no-untyped-call]
        return win if win.Parent.Name else None
    except (OSError, COMError, AttributeError):
        return None


def _plain(v: Any) -> Value:
    """칸의 값을 다루기 좋은 모양으로. 오류는 #N/A 처럼 화면에 보이는 대로."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, dt.datetime):
        return v.date() if v.time() == dt.time() else v
    if isinstance(v, VARIANT):  # 한 칸만 읽은 오류
        return ERRORS.get(v._.VT_I4, "#오류")
    n = float(v) if isinstance(v, Decimal) else v
    return int(n) if n == int(n) and abs(n) < 1e15 else round(n, 10)


def _grid(found: Any, area: Area) -> list[list[Any]]:
    if area.size == 1:
        return [[found]]
    return [list(row) for row in found]


class Book:
    """열려 있는 통합 문서 하나. excel.py 가 이것으로만 읽는다."""

    def __init__(self, win: Any) -> None:
        self.win = win

    # ── 문서 ─────────────────────────────────────────────────

    @property
    def path(self) -> str:
        book = self.win.Parent
        return str(book.FullName) if book.Path else ""

    @property
    def saved(self) -> bool:
        return bool(self.win.Parent.Saved)

    def sheets(self) -> list[str]:
        """보이는 시트의 이름. 탭에 보이는 차례다."""
        every = self.win.Parent.Sheets
        found = [every.Item(i) for i in range(1, every.Count + 1)]
        return [str(s.Name) for s in found if s.Visible == -1]

    @property
    def active(self) -> str:
        return str(self.win.ActiveSheet.Name)

    def _sheet(self, name: str) -> Any:
        return self.win.Parent.Worksheets.Item(name)

    def used(self, sheet: str) -> Area:
        return Area.parse(self._sheet(sheet).UsedRange.Address(False, False))

    def digest(self) -> str:
        """저장해도 되는지 물을 때 쓰는 지문. 승인을 기다리는 동안 내용이 바뀌었는지 본다."""
        h = hashlib.sha256()
        for name in self.sheets():
            area = self.used(name)
            h.update(repr((name, area.address, self.formulas(name, area))).encode("utf-8", "replace"))
        return h.hexdigest()[:24]

    # ── 칸 ───────────────────────────────────────────────────

    def _range(self, sheet: str, area: Area) -> Any:
        return self._sheet(sheet).Range(area.address)

    def values(self, sheet: str, area: Area) -> list[list[Value]]:
        r = self._range(sheet, area)
        if area.size == 1:
            return [[_plain(r.Value())]]
        # 여러 칸을 함께 읽으면 comtypes 가 한 줄의 오류에 같은 개체를 되쓴다. 열어 보면 엉뚱한 메모리를 읽어
        # 프로세스가 죽을 수 있어, 오류 칸만 하나씩 다시 묻는다
        return [
            [_plain(r.Item(i, j).Value() if isinstance(v, VARIANT) else v) for j, v in enumerate(row, 1)]
            for i, row in enumerate(r.Value(), 1)
        ]

    def formulas(self, sheet: str, area: Area) -> list[list[str]]:
        """칸에 적힌 것 그대로. 식은 = 로 시작한다."""
        return [["" if v is None else str(v) for v in row] for row in _grid(self._range(sheet, area).Formula2, area)]

    def texts(self, sheet: str, area: Area) -> list[list[str]]:
        """화면에 보이는 글. 열이 좁으면 ##### 이다. 한 칸씩 물어야 해서 느리다."""
        r = self._range(sheet, area)
        return [[str(r.Item(i, j).Text) for j in range(1, area.columns + 1)] for i in range(1, area.rows + 1)]

    def selection(self) -> str:
        """지금 고른 자리. 떨어진 여러 자리면 쉼표로 이어진다."""
        return str(self.win.RangeSelection.Address(False, False))

    def cell(self) -> str:
        """글자가 들어갈 칸."""
        return str(self.win.ActiveCell.Address(False, False))

    def look(self, sheet: str, area: Area) -> dict[str, Any]:
        """칸의 모양. 한 자리 안에서 서로 다르면 None 이다."""
        r = self._range(sheet, area)
        f = r.Font
        none = r.Interior.ColorIndex == -4142
        return {
            "number": r.NumberFormat, "bold": f.Bold, "size": f.Size, "color": _rgb(f.Color),
            "fill": "" if none else _rgb(r.Interior.Color), "align": ALIGN.get(r.HorizontalAlignment, ""),
            "wrap": r.WrapText, "merge": r.MergeCells, "width": r.ColumnWidth, "height": r.RowHeight,
            "border": r.Borders.LineStyle, "rules": r.FormatConditions.Count,
        }  # fmt: skip

    def shown(self, sheet: str, area: Area) -> int:
        """거르기를 한 뒤에 보이는 줄 수."""
        r = self._range(sheet, area)
        return sum(1 for i in range(1, area.rows + 1) if not r.Rows.Item(i).EntireRow.Hidden)

    def filtered(self, sheet: str) -> bool:
        """머리글에 거르기 단추가 있는지."""
        return bool(self._sheet(sheet).AutoFilterMode)

    def frozen(self) -> bool:
        """지금 보이는 시트의 틀이 고정되어 있는지."""
        return bool(self.win.FreezePanes)

    # ── 차트 ──────────────────────────────────────────────

    def charts(self) -> list[dict[str, Any]]:
        out = []
        for name in self.sheets():
            found = self._sheet(name).ChartObjects()
            for i in range(1, found.Count + 1):
                o = found.Item(i)
                c = o.Chart
                parts = c.SeriesCollection()
                out.append(
                    {
                        "sheet": name,
                        "name": str(o.Name),
                        "type": SHAPES.get(c.ChartType, str(c.ChartType)),
                        "title": str(c.ChartTitle.Text) if c.HasTitle else "",
                        "at": f"{o.TopLeftCell.Address(False, False)}:{o.BottomRightCell.Address(False, False)}",
                        "size_cm": [round(o.Width / CM, 1), round(o.Height / CM, 1)],
                        "series": [str(parts.Item(k).Formula) for k in range(1, parts.Count + 1)],
                    }
                )
        return out

    def chart_picked(self) -> bool:
        return bool(self.win.ActiveChart)

    def spot(self, sheet: str, chart: str, part: str) -> tuple[int, int]:
        """차트의 바탕(area)이나 제목(title)을 누를 화면의 자리. 그 차트가 보이게 넘긴 뒤에 부른다."""
        o = self._sheet(sheet).ChartObjects(chart)
        x, y = float(o.Left), float(o.Top)
        if part == "title":
            t = o.Chart.ChartTitle
            x, y = x + t.Left + t.Width / 2, y + t.Top + t.Height / 2
        else:  # 구석의 빈 곳. 가운데를 누르면 막대나 축이 골라진다
            x, y = x + 6, y + 6
        pane = self.win.ActivePane
        return int(pane.PointsToScreenPixelsX(x)), int(pane.PointsToScreenPixelsY(y))


def _rgb(color: Any) -> str:
    """Excel 은 파랑, 초록, 빨강 차례로 적는다."""
    if color is None:
        return ""
    n = int(color)
    return f"#{n & 255:02X}{n >> 8 & 255:02X}{n >> 16 & 255:02X}"
