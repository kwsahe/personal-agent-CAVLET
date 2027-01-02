"""Microsoft Excel 의 통합 문서를 읽고 쓴다(docs/adr/0020).

모델이 정한 값과 식과 모양을 실제 키보드와 마우스로 넣고, 넣은 뒤에 칸을 다시 읽어 확인한다. 자동화 개체는 읽는 데만
쓴다(xl.py). 값을 계산해 넣거나 과제를 대신 푸는 일은 하지 않는다. 계산은 모두 Excel 이 한다.

리본은 Alt 뒤에 뜨는 글자(키 팁)로 누른다. 한국어판과 영어판이 같고 단추의 자리와 상관없다. 창이 좁으면 리본이 접혀
글자가 달라지므로 창을 최대화해 두고 쓴다.
ponytail: 대화상자는 한국어 Excel 의 제목과 이름으로 찾는다. 다른 언어를 쓰게 되면 이름표를 따로 둔다.
"""

import datetime as dt
import re
import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from app.host import win32, xl
from app.host.cells import Area, areas, letters, quoted
from app.host.paper import Paper
from app.host.uia import Fail, Node
from app.host.xl import Book, COMError

CHUNK = 40  # 글자를 이만큼 칠 때마다 Excel 이 아직 앞에 있는지 본다
MENU = 0.15  # 리본의 다음 글자가 뜰 때까지(초)
SHOWN_ROWS = 6  # 쓴 뒤에 보여 줄 줄 수
# ‘차트 종류 변경’ 창에서 차례로 누를 이름
KINDS = {
    "column": ("세로 막대형",), "bar": ("가로 막대형",), "line": ("꺾은선형",), "pie": ("원형",),
    "doughnut": ("원형", "도넛형"),
}  # fmt: skip
SPOT = re.compile(r"\$[A-Z]+\$\d+(?::\$[A-Z]+\$\d+)?")  # 차트의 식에 적힌 자리. 이름, 가로축, 값의 차례다
ALIGN = {"left": "l", "center": "c", "right": "r"}
# 조건부 서식 차림표에서 누를 글자와 뜨는 창의 제목
RULES = {
    "greater": ("hg", "보다 큼"),
    "less": ("hl", "보다 작음"),
    "between": ("hb", "해당 범위"),
    "equal": ("he", "같음"),
    "contains": ("ht", "텍스트 포함"),
    "duplicate": ("hd", "중복 값"),
    "top": ("tt", "상위 10개 항목"),
    "bottom": ("tb", "하위 10개 항목"),
    "above_average": ("ta", "평균 초과"),
    "below_average": ("tv", "평균 미만"),
}
# 대화상자의 ‘적용할 서식’ 에서의 차례와 이름
LOOKS = {"red": (0, "진한 빨강"), "yellow": (1, "진한 노랑"), "green": (2, "진한 녹색")}
_NUMBER = re.compile(r"[-+]?[\d,]+(\.\d+)?%?")
_DATE = re.compile(r"\d{2,4}[-./]\d{1,2}([-./]\d{1,2})?( \d{1,2}:\d{2}(:\d{2})?)?")


def say(v: xl.Value) -> str:
    """칸 하나를 모델에게 보일 글로. 수나 날짜처럼 보이는 글은 따옴표로 묶어 진짜 수와 가른다."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, dt.date):
        return v.isoformat(" ", "minutes") if isinstance(v, dt.datetime) else v.isoformat()
    if not isinstance(v, str):
        return f"{v:.10g}" if isinstance(v, float) else str(v)
    looks = v != v.strip() or _NUMBER.fullmatch(v) or _DATE.fullmatch(v)
    text = v.replace("\n", "⏎")[:200]
    return f'"{text}"' if looks else text


def table(rows: list[list[str]], area: Area) -> list[str]:
    """줄 번호와 열 글자를 붙인 표."""
    head = " | ".join(["", *(letters(area.left + i) for i in range(area.columns))]).strip()
    return [head, *(" | ".join([str(area.top + i), *row]) for i, row in enumerate(rows))]


def same(typed: str, formula: str, value: xl.Value) -> bool:
    """친 것이 그대로 들어갔는지. Excel 은 식을 대문자로 고치고 날짜와 퍼센트를 수로 바꾼다."""
    typed = typed.removeprefix("'")
    if typed == formula or typed == value:
        return True
    if typed.startswith("="):  # 식의 모양은 Excel 이 고칠 수 있다. 글로 들어간 것만 잘못이다
        return formula.startswith("=") and value != formula
    if isinstance(value, bool):
        return typed.upper() == say(value)
    if isinstance(value, int | float) and _NUMBER.fullmatch(typed):
        wanted = float(typed.replace(",", "").rstrip("%")) / (100 if typed.endswith("%") else 1)
        return abs(wanted - value) <= 1e-9 * max(1, abs(wanted))
    if isinstance(value, dt.date) and _DATE.fullmatch(typed):
        return [int(x) for x in re.split(r"\D", typed)][:3] == [value.year, value.month, value.day]
    return False


class Key(str):
    """대화상자에서 누를 키. 칸에 쓸 글(표시 형식 ‘@’ 같은)과 섞이지 않게 형을 나눈다."""


class Excel(Paper):
    app, name, read_tool, save_title = "excel", "Excel", "excel_read", "다른 이름으로 저장"
    save_kind = "Excel 통합 문서"

    def _wait(self, ready: Callable[[], Any], seconds: float) -> Any:
        """Excel 은 칸을 고치거나 대화상자가 떠 있으면 읽기를 거절한다. 그동안은 아직 안 된 것으로 본다."""

        def calm() -> Any:
            try:
                return ready()
            except COMError:
                return None

        return super()._wait(calm, seconds)

    # ── 창과 문서 ────────────────────────────────────────────

    def about(self, hwnd: int) -> dict[str, Any]:
        """창 목록에 붙일 문서의 요약. 시험 폴더 밖의 문서면 아무것도 읽지 않는다."""
        try:
            win = xl.attach(hwnd)
            if win is None:
                return {}
            book = Book(win)
            if not self._inside(book.path):
                return {"title": "시험 폴더 밖의 문서", "note": "시험 폴더 밖이라 읽지 않습니다."}
            name = Path(book.path).name if book.path else "새 통합 문서"
            return {
                "file": Path(book.path).name if book.path else "",
                "title": f"{'' if book.saved else '*'}{name} - Excel",  # 저장하지 않은 것이 있으면 별표
                "sheet": book.active,
                "sheets": book.sheets(),
                "document": book.digest(),
            }
        except COMError:  # 여닫거나 칸을 고치는 중이다
            return {}

    def _book(self) -> tuple[int, Book]:
        """지금 쓸 Excel 창과 문서. 답해야 할 창이 떠 있거나 시험 폴더 밖의 문서면 멈춘다."""
        if blocking := self.ui.blocking(self.ui.windows()):
            raise Fail("BLOCKED_BY_DIALOG", f"먼저 답해야 하는 창이 있습니다: {win32.title(blocking)}")
        hwnd = next(iter(self._mine()), 0)
        if not hwnd:
            raise Fail(
                "NO_DOCUMENT",
                "열어 둔 통합 문서가 없습니다. 새 문서는 desktop_launch_application 의 excel 로, "
                "있던 문서는 excel_open 으로 여세요.",
            )
        if not self.ui.on_top(hwnd):
            raise Fail("NOT_IN_FRONT", "Excel 창을 앞으로 가져오지 못했습니다.")
        win = self._wait(lambda: xl.attach(hwnd), 2)
        if win is None:  # 칸을 고치다 멈췄을 수 있다. 고치던 것을 버린다
            self._keys(hwnd, "escape")
            win = self._wait(lambda: xl.attach(hwnd), 3)
        if win is None:
            raise Fail("NOT_READABLE", "통합 문서를 읽지 못했습니다. 읽기 전용 보기이거나 다른 창이 떠 있습니다.")
        book = Book(win)
        if not self._inside(book.path):
            raise Fail("OUTSIDE_WORK_FOLDER", "시험 폴더 밖의 문서가 열려 있어 읽거나 고치지 않습니다.")
        return hwnd, book

    def _alone(self) -> None:
        """비서가 켜지 않은 Excel 이 떠 있으면 사용자의 문서와 섞일 수 있어 시작하지 않는다."""
        if any(win32.class_name(h) == "XLMAIN" and not self.ui.belongs(h) for h in win32.windows()):
            raise Fail(
                "EXCEL_OPEN",
                "이미 열려 있는 Excel이 있습니다. 쓰시던 문서와 섞이지 않게, 저장하고 Excel을 닫아 주세요.",
            )

    def new(self, open_app: Callable[[str, list[str]], int]) -> None:
        """새 빈 통합 문서를 앞에 둔다.

        시작 화면에는 사용자의 최근 문서와 계정이 보인다. 화면이나 녹화에 나오지 않게 그 화면 없이(/e) 켜고 새 문서를
        만든다.
        """

        def blank(h: int) -> bool:
            win = xl.attach(h)
            if win is None or (book := Book(win)).path:
                return False
            return book.saved and [book.used(s).address for s in book.sheets()] == ["A1"]

        if mine := self._mine():
            self.ui.on_top(mine[0])
            if self._wait(lambda: blank(mine[0]), 0.5):
                return
            before = set(win32.windows())
            self._keys(mine[0], "escape", "ctrl+n")
            fresh = lambda: [h for h in win32.windows() if h not in before and win32.class_name(h) == "XLMAIN"]  # noqa: E731
            opened = next(iter(self._wait(fresh, 8) or []), 0)
        else:
            self._alone()
            opened = open_app("excel", ["/e"])
        if not opened:
            raise Fail("NO_NEW_WINDOW", "Excel의 새 창이 뜨지 않았습니다.")
        self.ui.mine[opened] = "excel"
        try:
            self.ui.on_top(opened)
            if not self._wait(lambda: blank(opened), 0.5):
                self._keys(opened, "ctrl+n")
            if not self._wait(lambda: blank(opened), 10):
                raise Fail(
                    "NOT_BLANK", "Excel이 빈 통합 문서로 열리지 않았습니다. 로그인이나 정품 인증 창이 있는지 봐 주세요."
                )
        except Fail:
            self.ui.mine.pop(opened, None)
            win32.show(opened, "minimize")
            raise
        win32.show(opened, "maximize")

    def open(self, turn: int, path: str, open_app: Callable[[str, list[str]], int]) -> dict[str, Any]:
        """시험 폴더의 문서를 연다. 이미 열어 둔 문서면 그 창을 앞으로 가져온다."""
        file = Path(path)

        def there(hwnd: int) -> bool:
            win = xl.attach(hwnd)
            return win is not None and Path(Book(win).path) == file

        opened = 0
        for hwnd in self._mine():
            if self._wait(partial(there, hwnd), 0.3):
                opened = hwnd
        already = bool(opened)
        if not opened:
            if not self._mine():
                self._alone()
            opened = open_app("excel", [path])
            if not opened:
                raise Fail("NOT_OPENED", f"{file.name}을(를) 열지 못했습니다.")
            self.ui.mine[opened] = "excel"
            if not self._wait(partial(there, opened), 15):
                self.ui.mine.pop(opened)
                raise Fail("NOT_OPENED", f"열린 문서가 {file.name}인지 확인하지 못했습니다.")
            win32.show(opened, "maximize")
        self.ui.on_top(opened)
        return {"opened": file.name, "already_open": already, **self.read(turn, [])}

    # ── 읽기 ─────────────────────────────────────────────────

    def _sheet(self, book: Book, name: str | None) -> str:
        """시트 이름을 확인한다. 비우면 지금 보이는 시트다."""
        there = book.sheets()
        if name is None:
            return book.active
        found = next((s for s in there if s.lower() == name.lower()), None)
        if found is None:
            raise Fail("NO_SHEET", f"‘{name}’ 시트가 없습니다. 있는 시트: {', '.join(there)}")
        return found

    @staticmethod
    def _lines(book: Book, sheet: str, area: Area, show: str = "values") -> list[str]:
        if show == "formulas":
            return table(book.formulas(sheet, area), area)
        if show == "shown":
            return table(book.texts(sheet, area), area)
        return table([[say(v) for v in row] for row in book.values(sheet, area)], area)

    def read(self, turn: int, parts: list[dict[str, Any]]) -> dict[str, Any]:
        """비우면 시트와 차트의 목록. 적으면 그 자리의 칸."""
        _, book = self._book()
        if not parts:
            charts = book.charts()
            sheets = [
                {"name": s, "used": book.used(s).address, "charts": [c for c in charts if c["sheet"] == s]}
                for s in book.sheets()
            ]
            return {"workbook": sheets}
        out = []
        for p in parts:
            sheet = self._sheet(book, p["sheet"])
            out.append(
                {
                    "sheet": sheet,
                    "range": p["range"],
                    "rows": self._lines(book, sheet, Area.parse(p["range"]), p["show"]),
                }
            )
        return {"cells": out}

    def status(self, _turn: int) -> dict[str, Any]:
        """저장해도 되는지 판정할 때 보는 것. 지금 문서가 어느 파일이고 내용이 무엇인지."""
        _, book = self._book()
        return {"file": Path(book.path).name if book.path else "", "document": book.digest(), "sheets": book.sheets()}

    # ── 손놀림 ───────────────────────────────────────────────

    def _menu(self, hwnd: int, tab: str, *keys: str) -> None:
        """리본. Alt+H 다음에 뜨는 글자를 차례로 누른다."""
        self._in_menu(hwnd, f"alt+{tab}", *keys)

    def _in_menu(self, hwnd: int, *keys: str) -> None:
        """펼친 메뉴에 누른다. 메뉴는 따로 된 창이다."""
        for k in keys:
            self._still(hwnd, menu=True)
            self.hand.press(k)
            time.sleep(MENU)

    def _dismiss(self, hwnd: int) -> str:
        """Excel 이 띄운 알림을 읽고 Esc 로 닫는다. 고치던 칸도 놓는다. 그대로 두면 다음 일을 할 수 없다."""
        said = ""
        for _ in range(3):
            top = self.ui.blocking(self.ui.windows())
            if not top:
                break
            root = self.ui.tree(top)
            words = [n.name for n in root.walk() if n.role == "label" and n.name] if root else []
            said = said or f" Excel의 알림: ‘{' '.join(words)[:200] or win32.title(top)}’"
            self._keys_to(top, "escape")
        for _ in range(3):
            if self._is_menu(win32.foreground()):
                self.hand.press("escape")
                time.sleep(MENU)
        if win32.foreground() == hwnd:
            self.hand.press("escape")
        return said

    def _until(self, hwnd: int, ready: Callable[[], Any], seconds: float, code: str, message: str) -> Any:
        """그렇게 될 때까지 기다린다. 안 되면 떠 있는 알림을 닫고, 알림의 말을 붙여 알린다."""
        if done := self._wait(ready, seconds):
            return done
        raise Fail(code, f"{message}{self._dismiss(hwnd)}")

    def _go(self, hwnd: int, book: Book, sheet: str, spots: list[Area], keep: bool = False) -> None:
        """‘이동’ 창에 주소를 적어 그 자리를 고른다. keep 이면 복사해 둔 것을 놓지 않는다."""
        if not keep:
            self._keys(hwnd, "escape")  # 고른 차트나 고치던 칸이 있으면 놓는다
        self._keys(hwnd, "ctrl+g")
        self._dialog(hwnd, "이동")
        self.hand.type(",".join(f"{quoted(sheet)}!{a.address}" for a in spots))
        self.hand.press("return")

        def there() -> bool:
            now = areas(book.selection()) if book.active == sheet else []
            return len(now) == len(spots) and all(n.holds(a) for n, a in zip(now, spots, strict=True))

        where = ", ".join(a.address for a in spots)
        self._until(hwnd, there, 5, "NOT_SELECTED", f"‘{sheet}’ 시트의 {where}을(를) 고르지 못했습니다.")

    def _ask(self, hwnd: int, title: str, *steps: str) -> None:
        """대화상자에 차례로 넣고 확인한다."""
        self._fill(hwnd, title, *steps)
        self.hand.press("return")

    def _fill(self, hwnd: int, title: str, *steps: str) -> int:
        """대화상자에 차례로 넣는다. Key 는 누를 키, 나머지는 칸에 쓸 글이다."""
        d = self._dialog(hwnd, title)
        for step in steps:
            if win32.foreground() != d:
                raise Fail("NO_DIALOG", f"‘{title}’ 창이 도중에 사라졌습니다.{self._dismiss(hwnd)}")
            if isinstance(step, Key):
                self.hand.press(step)
            else:
                self.hand.type(step)
            time.sleep(0.05)
        return d

    def _part(self, d: int, role: str, name: str = "", which: int = 0) -> Node:
        """대화상자 안의 요소. 없으면 창을 닫고 알린다. 판이 바뀌면 이름이 다를 수 있다."""
        root = self.ui.tree(d)
        found = [n for n in root.walk() if n.role == role and n.name.startswith(name) and n.box] if root else []
        if not found:
            title = win32.title(d)
            self._keys_to(d, "escape")
            raise Fail("NO_DIALOG", f"‘{title}’ 창에서 ‘{name or role}’을(를) 찾지 못했습니다.")
        return found[which]

    def _choose(self, d: int, which: int, steps: int, want: str) -> None:
        """목록 칸을 펼쳐 위에서 steps 만큼 내려간 것을 고른다. want 로 시작하는 것이 골라졌는지 본다."""
        box = self._part(d, "combo box", which=which)

        def chosen() -> bool:
            return str(self.ui.again(box).p["content"] or "").startswith(want)

        if chosen():
            return
        self.ui.press(box)
        time.sleep(0.3)
        for k in ("home", *["down"] * steps, "return"):
            self.hand.press(k)
            time.sleep(0.05)
        if not self._wait(chosen, 2):
            title = win32.title(d)
            self._keys_to(d, "escape")
            raise Fail("NO_DIALOG", f"‘{title}’ 창에서 ‘{want}’을(를) 고르지 못했습니다.")

    # ── 쓰기 ─────────────────────────────────────────────────

    def _type(self, hwnd: int, text: str, menu: bool = False) -> None:
        for n, line in enumerate(text.split("\n")):
            if n:
                self._keys(hwnd, "alt+return")
            for i in range(0, len(line), CHUNK):
                self._still(hwnd, menu)
                self.hand.type(line[i : i + CHUNK])

    def _fill_in(self, hwnd: int, book: Book, area: Area, values: list[list[str]]) -> None:
        """골라 둔 자리에 왼쪽에서 오른쪽으로 쓴다. Tab 은 고른 자리 안에서만 돈다."""
        for r, row in enumerate(values):
            for c, text in enumerate(row):
                here = Area(area.top + r, area.left + c, area.top + r, area.left + c)
                try:
                    if text:
                        self._type(hwnd, text)
                        if not text.startswith("="):  # 위 칸을 보고 저절로 채운 글을 지운다. 수를 쳐도 채운다
                            self.hand.press("delete")
                    self._keys(hwnd, "tab")
                    if text.startswith("="):  # 식이 틀리면 알림이 뜬다. 다음 글자가 알림을 누르지 않게 확인하고 간다
                        left_it = partial(self._left, book, None if area.size == 1 else here)
                        if not self._wait(left_it, 3):
                            raise Fail("BLOCKED_BY_DIALOG", "")
                except Fail as e:
                    if e.code != "BLOCKED_BY_DIALOG":
                        raise
                    why = f"{here.address}에 적은 ‘{text[:80]}’을(를) Excel이 받지 않았습니다.{self._dismiss(hwnd)}"
                    left = f" {here.address} 앞까지만 썼습니다." if (r, c) != (0, 0) else ""
                    raise Fail("NOT_ACCEPTED", why + left) from e

    @staticmethod
    def _left(book: Book, here: Area | None) -> bool:
        """칸을 다 고치고 다음 칸으로 갔는지. 고치는 중이거나 알림이 떠 있으면 읽기가 거절된다."""
        now = Area.parse(book.cell())
        return here is None or now != here

    def write(self, turn: int, blocks: list[dict[str, Any]]) -> dict[str, Any]:
        hwnd, book = self._book()
        out = []
        for b in blocks:
            sheet, values = self._sheet(book, b["sheet"]), b["values"]
            area = Area.parse(b["at"]).grown(len(values), len(values[0]))
            old = any(v is not None for row in book.values(sheet, area) for v in row)
            self._go(hwnd, book, sheet, [area])
            if old:
                self._keys(hwnd, "delete")
            self._fill_in(hwnd, book, area, values)
            done = area
            if b["fill_down_to"]:
                done = area.grown(b["fill_down_to"] - area.top + 1, area.columns)
                self._fill_down(hwnd, book, sheet, area, done)
            self._check(hwnd, book, sheet, area, values)
            out.append({"sheet": sheet, "range": done.address, "rows": self._sample(book, sheet, done)})
        return {"written": out}

    def _fill_down(self, hwnd: int, book: Book, sheet: str, area: Area, done: Area) -> None:
        """마지막에 쓴 줄을 아래로 끝까지 자동으로 채운다."""
        last = Area(area.bottom, area.left, done.bottom, area.right)
        self._go(hwnd, book, sheet, [last])
        self._keys(hwnd, "ctrl+d")
        end = Area(done.bottom, area.left, done.bottom, area.right)
        first = Area(area.bottom, area.left, area.bottom, area.right)
        blanks = [not v for v in book.formulas(sheet, first)[0]]
        filled = lambda: [not v for v in book.formulas(sheet, end)[0]] == blanks  # noqa: E731
        self._until(hwnd, filled, 20, "NOT_FILLED", f"{done.address}까지 자동으로 채우지 못했습니다.")

    def _check(self, hwnd: int, book: Book, sheet: str, area: Area, values: list[list[str]]) -> None:
        if not self._wait(lambda: bool(book.cell()), 3):
            raise Fail("NOT_ACCEPTED", f"마지막 칸을 넣지 못했습니다.{self._dismiss(hwnd)}")
        got, now = book.formulas(sheet, area), book.values(sheet, area)
        wrong = [
            f"{Area(area.top + r, area.left + c, area.top + r, area.left + c).address}: 쓴 것 ‘{text[:40]}’, "
            f"들어간 것 ‘{got[r][c][:40]}’"
            for r, row in enumerate(values)
            for c, text in enumerate(row)
            if text and not same(text, got[r][c], now[r][c])
        ]
        if wrong:
            hint = " 식이 글로 들어갔다면 칸의 서식이 텍스트입니다." if any("‘=" in w for w in wrong) else ""
            raise Fail("TEXT_MISMATCH", f"쓴 것과 다르게 들어간 칸이 있습니다. {' / '.join(wrong[:5])}{hint}")

    def _sample(self, book: Book, sheet: str, area: Area) -> list[str]:
        """방금 바꾼 자리의 앞부분과 마지막 줄. 결과를 보고 다음을 정할 수 있게 한다."""
        wide = area.grown(area.rows, min(area.columns, 15))
        if wide.rows <= SHOWN_ROWS:
            return self._lines(book, sheet, wide)
        top = self._lines(book, sheet, wide.grown(SHOWN_ROWS - 1, wide.columns))
        last = Area(wide.bottom, wide.left, wide.bottom, wide.right)
        return [*top, "…", *self._lines(book, sheet, last)[1:]]

    # ── 모양 ─────────────────────────────────────────────────

    def format(self, turn: int, changes: list[dict[str, Any]]) -> dict[str, Any]:
        hwnd, book = self._book()
        for c in changes:
            sheet = self._sheet(book, c["sheet"])
            area = Area.parse(c["range"])
            self._go(hwnd, book, sheet, [area])
            for key in (
                "number",
                "bold",
                "size",
                "color",
                "fill",
                "align",
                "wrap",
                "merge",
                "border",
                "width",
                "height",
            ):
                if c[key] is not None:
                    self._dress(hwnd, book, sheet, area, key, c[key])
            if c["freeze"]:
                self._freeze(hwnd, book)
        return {"formatted": len(changes)}

    def _freeze(self, hwnd: int, book: Book) -> None:
        """고른 칸의 위와 왼쪽을 고정한다. 이미 고정되어 있으면 풀고 다시 한다."""
        for _ in range(2 if book.frozen() else 1):
            was = book.frozen()

            def turned(was: bool = was) -> bool:
                return book.frozen() != was

            self._menu(hwnd, "w", "f", "f")
            self._until(hwnd, turned, 3, "STYLE_FAILED", "틀을 고정하지 못했습니다.")

    def _dress(self, hwnd: int, book: Book, sheet: str, area: Area, key: str, want: Any) -> None:
        """모양 하나를 맞춘다. 이미 맞으면 누르지 않는다."""
        before = book.look(sheet, area)[key]

        def right() -> bool:
            now = book.look(sheet, area)[key]
            if key == "number":  # Excel 이 표시 형식을 제 식으로 고쳐 적기도 한다
                return bool(now == want or (now is not None and now != before))
            if key in ("width", "height"):
                return want == "auto" or (now is not None and abs(now - want) < 0.5)
            if key == "border":
                return bool((now not in (None, -4142)) == want)
            return bool(now == want)

        if want != "auto" and right():
            return
        for _ in range(2):  # 굵게처럼 켜고 끄는 단추는 섞여 있으면 한 번에 맞지 않는다
            self._press_style(hwnd, key, want)
            if self._wait(right, 2):
                return
        now = book.look(sheet, area)[key]
        raise Fail(
            "STYLE_FAILED",
            f"{area.address}의 {key}을(를) 맞추지 못했습니다. 부탁한 것 {want}, 지금 {now}.{self._dismiss(hwnd)}",
        )

    def _press_style(self, hwnd: int, key: str, want: Any) -> None:
        if key == "number":
            self._keys(hwnd, "ctrl+1")
            d = self._dialog(hwnd, "셀 서식")
            root = self.ui.tree(d)
            tab = next((n for n in root.walk() if n.role == "tab" and n.name == "표시 형식"), None) if root else None
            if tab and not tab.p["selected"]:
                self.ui.press(tab)
            self._ask(
                hwnd, "셀 서식", Key("alt+c"), Key("end"), Key("alt+t"), Key("ctrl+a"), want
            )  # 범주의 맨 끝이 ‘사용자 지정’
        elif key == "bold":
            self._keys(hwnd, "ctrl+b")
        elif key == "size":
            self._menu(hwnd, "h", "f", "s")
            self._type(hwnd, f"{want:g}")
            self._keys(hwnd, "return")
        elif key in ("color", "fill"):
            self._color(hwnd, key, want)
        elif key == "align":
            self._menu(hwnd, "h", "a", ALIGN[want])
        elif key == "wrap":
            self._menu(hwnd, "h", "w")
        elif key == "merge":
            self._menu(hwnd, "h", "m", "c" if want else "u")
        elif key == "border":
            self._menu(hwnd, "h", "b", "a" if want else "n")
        elif want == "auto":
            self._menu(hwnd, "h", "o", "i" if key == "width" else "a")
        else:
            self._menu(hwnd, "h", "o", "w" if key == "width" else "h")
            self._ask(hwnd, "열 너비" if key == "width" else "행 높이", Key("ctrl+a"), f"{want:g}")

    def _color(self, hwnd: int, key: str, want: str) -> None:
        """‘다른 색’ 창에 빨강, 초록, 파랑을 적는다. 빈 글은 채우기 없음이다."""
        menu = ("h",) if key == "fill" else ("f", "c")
        if not want:
            self._menu(hwnd, "h", *menu, "n")
            return
        self._menu(hwnd, "h", *menu, "m")
        d = self._dialog(hwnd, "색")
        if not (tab := self._part(d, "tab", "사용자 지정")).p["selected"]:
            self.ui.press(tab)
            self._wait(lambda: self.ui.again(tab).p["selected"], 0.3)
        # Alt+R, Alt+G 로 칸을 옮기면 다른 프로그램의 전역 단축키가 가로챌 수 있어(Gemini 앱에서 겪음) 칸을 누른다
        self.ui.press(self._part(d, "text", "16진수"))
        self._ask(hwnd, "색", Key("ctrl+a"), want)

    # ── 시트, 줄과 열 ─────────────────────────────────────────

    def sheet(self, turn: int, act: str, name: str | None, new_name: str | None) -> dict[str, Any]:
        hwnd, book = self._book()
        before = book.sheets()
        if new_name and new_name.lower() in (s.lower() for s in before):
            raise Fail("NAME_TAKEN", f"‘{new_name}’ 시트가 이미 있습니다.")
        target = self._sheet(book, name)
        self._go(hwnd, book, target, [Area(1, 1, 1, 1)])
        if act == "add":
            self._keys(hwnd, "shift+f11")
        elif act == "copy":
            self._menu(hwnd, "h", "o", "m")
            self._ask(hwnd, "이동/복사", Key("end"), Key("alt+c"))  # 맨 끝에 사본을 둔다
        elif act == "delete":
            if len(before) == 1:
                raise Fail("LAST_SHEET", "하나 남은 시트는 지우지 않습니다.")
            self._menu(hwnd, "h", "d", "s")
            gone = lambda: target not in book.sheets()  # noqa: E731
            if not self._wait(gone, 1.5) and (asked := self.ui.blocking(self.ui.windows())):  # 내용이 있으면 되묻는다
                self._keys_to(asked, "return")
            self._until(hwnd, gone, 5, "NOT_DELETED", f"‘{target}’ 시트를 지우지 못했습니다.")
        if act in ("add", "copy"):
            count = len(before) + 1
            self._until(hwnd, lambda: len(book.sheets()) == count, 5, "NO_SHEET", "새 시트가 생기지 않았습니다.")
        if new_name:
            self._menu(hwnd, "h", "o", "r")
            self._type(hwnd, new_name)
            self._keys(hwnd, "return")
            self._until(hwnd, lambda: book.active == new_name, 3, "NOT_RENAMED", "시트 이름을 바꾸지 못했습니다.")
        return {"sheets": book.sheets(), "sheet": book.active}

    def lines(self, turn: int, sheet: str | None, where: str, act: str) -> dict[str, Any]:
        """줄이나 열을 통째로 넣거나 지운다."""
        hwnd, book = self._book()
        name, area = self._sheet(book, sheet), Area.parse(where)
        used = book.used(name)
        rows = area.columns > area.rows

        # 하나를 넣으면 그 자리의 것이 밀리고, 지우면 다음 것이 그 자리로 온다. 그것으로 됐는지 본다.
        # 식은 옮겨지면서 글과 값이 달라질 수 있어(지운 줄을 가리키면 #REF!) 식이 있던 자리인지만 본다
        def written(at: Area) -> list[list[str]]:
            return [["=" if f.startswith("=") else f for f in row] for row in book.formulas(name, at)]

        if rows:
            n = area.rows
            one = Area(area.top, 1, area.top, used.right)
            next_one = Area(area.top + n, 1, area.top + n, used.right)
        else:
            n = area.columns
            one = Area(1, area.left, min(used.bottom, 200), area.left)
            next_one = Area(1, area.left + n, min(used.bottom, 200), area.left + n)
        a, b = (one, next_one) if act == "insert" else (next_one, one)
        want = written(a)
        self._go(hwnd, book, name, [area])
        self._keys(hwnd, "ctrl+shift+equals" if act == "insert" else "ctrl+subtract")
        self._until(
            hwnd,
            lambda: written(b) == want,
            10,
            "NOT_MOVED",
            f"{area.address}에 {'넣지' if act == 'insert' else '지우지'} 못했습니다.",
        )
        return {"done": act, "sheet": name, "range": area.address, "used": book.used(name).address}

    # ── 복사, 정렬, 거르기 ────────────────────────────────────

    @staticmethod
    def _in_use(book: Book, name: str, area: Area) -> Area:
        """자료가 있는 줄까지로 줄인 자리. 열 전체를 줄마다 물으면 백만 번이라 끝나지 않는다."""
        return replace(area, bottom=max(area.top, min(area.bottom, book.used(name).bottom)))

    def copy(self, turn: int, source: dict[str, Any], to: dict[str, Any], what: str) -> dict[str, Any]:
        hwnd, book = self._book()
        there, here = self._sheet(book, source["sheet"]), self._sheet(book, to["sheet"])
        area, spot = Area.parse(source["range"]), Area.parse(to["range"])
        if spot.size == 1:
            spot = spot.grown(area.rows, area.columns)
        self._go(hwnd, book, there, [area])
        before = win32.copied()
        self._keys(hwnd, "ctrl+c")
        self._wait(lambda: win32.copied() != before, 0.3)
        self._go(hwnd, book, here, [spot], keep=True)
        if what == "formats":
            self._keys(hwnd, "ctrl+alt+v")
            self._ask(hwnd, "선택하여 붙여넣기", Key("t"))
        else:
            self._keys(hwnd, "ctrl+v" if what == "all" else "ctrl+shift+v")

        def first(name: str, a: Area) -> list[bool]:
            """첫 줄의 칸마다 무엇이 들어 있는지."""
            row = (book.values if what == "values" else book.formulas)(name, Area(a.top, a.left, a.top, a.right))[0]
            return [v is not None and v != "" for v in row]

        def pasted() -> bool:
            if what == "formats":
                return bool(book.look(here, spot.first)["number"] == book.look(there, area.first)["number"])
            return first(here, spot)[: area.columns] == first(there, area)

        self._until(hwnd, pasted, 10, "NOT_PASTED", f"{spot.address}에 붙여넣지 못했습니다.")
        self._keys(hwnd, "escape")  # 복사한 자리의 점선을 지운다
        return {"copied": area.address, "sheet": here, "range": spot.address, "rows": self._sample(book, here, spot)}

    def sort(self, turn: int, sheet: str | None, where: str, keys: list[dict[str, Any]]) -> dict[str, Any]:
        """머리글을 뺀 자리를 정렬한다. 기준이 여럿이면 뒤의 기준부터 한 번씩 한다(Excel 은 같은 값의 차례를 지킨다)."""
        hwnd, book = self._book()
        name = self._sheet(book, sheet)
        area = self._in_use(book, name, Area.parse(where))
        for k in reversed(keys):
            column = Area.parse(f"{k['column']}1").left
            self._go(hwnd, book, name, [area])
            # 리본의 오름차순·내림차순 단추는 첫 줄의 서식이 다르면 머리글로 짐작해 빼놓는다. 창에서 분명히 정한다
            self._menu(hwnd, "a", "s", "s")
            d = self._dialog(hwnd, "정렬")
            if (head := self._part(d, "check box", "내 데이터에 머리글")).p["checked"] == 1:
                self.ui.press(head)
                self._wait(partial(self._unticked, head), 0.3)
            self._choose(d, 0, column - area.left, f"열 {letters(column)}")
            self._choose(d, 2, int(k["descending"]), "내림차순" if k["descending"] else "오름차순")
            self.ui.press(self._part(d, "button", "확인"))
            line = Area(area.top, column, area.bottom, column)
            self._left_front(d)

            def done(line: Area = line, down: bool = k["descending"]) -> bool:
                return self._in_order(book.values(name, line), down)

            self._until(hwnd, done, 10, "NOT_SORTED", f"{k['column']}열로 정렬하지 못했습니다.")
        return {"sorted": area.address, "sheet": name, "rows": self._sample(book, name, area)}

    def _unticked(self, box: Node) -> bool:
        return bool(self.ui.again(box).p["checked"] != 1)

    @staticmethod
    def _in_order(column: list[list[xl.Value]], descending: bool) -> bool:
        """수와 날짜의 차례가 맞는지. 글의 차례는 Excel 의 규칙이 따로 있어 보지 않는다."""

        def alike(a: xl.Value, b: xl.Value) -> bool:
            return any(isinstance(a, k) and isinstance(b, k) for k in (dt.datetime, (int, float))) or (
                type(a) is type(b) is dt.date
            )

        cells: list[Any] = [row[0] for row in column]
        near = [(a, b) for a, b in zip(cells, cells[1:], strict=False) if alike(a, b)]
        return all(a >= b if descending else a <= b for a, b in near)

    def filter(self, turn: int, sheet: str | None, where: str, column: str, contains: str | None) -> dict[str, Any]:
        """머리글이 든 자리에 거르기 단추를 달고, 그 열에 글이 든 줄만 남긴다. contains 가 없으면 거르기를 없앤다."""
        hwnd, book = self._book()
        name = self._sheet(book, sheet)
        area = self._in_use(book, name, Area.parse(where))
        self._go(hwnd, book, name, [area])
        if book.filtered(name):  # 앞의 거르기를 걷는다
            self._keys(hwnd, "ctrl+shift+l")
            self._until(hwnd, lambda: not book.filtered(name), 3, "NOT_FILTERED", "앞의 거르기를 없애지 못했습니다.")
        body = Area(area.top + 1, area.left, area.bottom, area.right)
        if contains is None:
            return {"sheet": name, "shown_rows": book.shown(name, body), "all_rows": body.rows}
        self._keys(hwnd, "ctrl+shift+l")
        self._until(hwnd, lambda: book.filtered(name), 3, "NOT_FILTERED", "거르기 단추를 달지 못했습니다.")
        at = Area.parse(f"{column}1").left
        self._go(hwnd, book, name, [Area(area.top, at, area.top, at)])
        self._in_menu(hwnd, "alt+down")
        self._wait(lambda: self._is_menu(win32.foreground()), 0.4)
        self._in_menu(hwnd, "e")
        self._type(hwnd, contains, menu=True)
        time.sleep(0.5)  # 목록이 걸러질 때까지
        self._in_menu(hwnd, "return")
        line = Area(body.top, at, body.bottom, at)
        want = sum(contains.lower() in row[0].lower() for row in book.texts(name, line)) if body.rows <= 2000 else -1
        self._until(
            hwnd,
            lambda: book.shown(name, body) == want or want < 0,
            5,
            "NOT_FILTERED",
            "부탁한 대로 거르지 못했습니다.",
        )
        return {"sheet": name, "shown_rows": book.shown(name, body), "all_rows": body.rows}

    # ── 조건부 서식 ───────────────────────────────────────────

    def condition(
        self, turn: int, sheet: str | None, where: str, rule: str, values: list[str], look: str
    ) -> dict[str, Any]:
        hwnd, book = self._book()
        name, area = self._sheet(book, sheet), Area.parse(where)
        self._go(hwnd, book, name, [area])

        def count() -> int:
            return int(book.look(name, area)["rules"] or 0)

        before = count()
        if rule == "clear":
            self._menu(hwnd, "h", "l", "c", "s")
            self._until(hwnd, lambda: count() == 0, 3, "NO_RULE", "조건부 서식을 지우지 못했습니다.")
            return {"rules": 0, "sheet": name, "range": area.address}
        if rule in ("data_bar", "color_scale"):
            self._menu(hwnd, "h", "l", "d" if rule == "data_bar" else "s", "down", "return")
        else:
            keys, title = RULES[rule]
            self._menu(hwnd, "h", "l", *keys)
            typed = [x for v in values for x in (Key("ctrl+a"), v, Key("tab"))]
            d = self._fill(hwnd, title, *typed)
            self._choose(d, -1, *LOOKS[look])
            self.ui.press(self._part(d, "button", "확인"))
        self._until(hwnd, lambda: count() > before, 5, "NO_RULE", "조건부 서식이 들어가지 않았습니다.")
        return {"rules": count(), "sheet": name, "range": area.address}

    # ── 차트 ─────────────────────────────────────────────────

    def chart(self, turn: int, chart: str | None, want: dict[str, Any]) -> dict[str, Any]:
        """차트를 새로 만들거나(chart 없음) 있는 차트를 고친다. want 에서 None 인 것은 건드리지 않는다."""
        hwnd, book = self._book()
        source = self._sheet(book, want["source_sheet"]) if want["source"] else ""
        spots = areas(want["source"]) if want["source"] else []
        place = self._sheet(book, want["sheet"])
        if chart is None:
            sheet, name = self._new_chart(hwnd, book, source, spots, place, want["at"])
            self._name_points(hwnd, book, sheet, name, source, spots)
        else:
            found = next((c for c in book.charts() if c["name"] == chart and c["sheet"] == place), None)
            if found is None:
                there = ", ".join(f"{c['sheet']}의 {c['name']}" for c in book.charts()) or "없음"
                raise Fail("NO_CHART", f"‘{place}’ 시트에 ‘{chart}’이(가) 없습니다. 있는 차트: {there}")
            sheet, name = place, chart
            if want["title"] and not found["title"]:  # 없는 제목은 누를 자리가 없다. 다른 것을 고치기 전에 알린다
                why = "제목이 없는 차트에는 제목을 달지 못합니다. 제목이 있어야 하면 차트를 새로 만들어 주세요."
                raise Fail("NO_TITLE", why)
            self._pick_chart(hwnd, book, sheet, name)
            if want["delete"]:
                self._keys(hwnd, "delete")
                gone = lambda: all((c["sheet"], c["name"]) != (sheet, name) for c in book.charts())  # noqa: E731
                self._until(hwnd, gone, 3, "NOT_DELETED", "차트를 지우지 못했습니다.")
                return {"deleted": name, "charts": book.charts()}
            if spots:
                self._menu(hwnd, "j", "c", "e")
                # 자료를 적는 칸은 처음부터 통째로 골라져 있다. 이 칸은 Ctrl+A 를 모른다
                self._ask(hwnd, "데이터 원본 선택", self._where(source, spots))
                fits = lambda: self._draws(self._chart(book, sheet, name), source, spots)  # noqa: E731
                self._until(hwnd, fits, 5, "NOT_CHANGED", "차트의 데이터 범위를 바꾸지 못했습니다.")
                self._name_points(hwnd, book, sheet, name, source, spots)
        self._shape_chart(hwnd, book, sheet, name, want)
        self._keys(hwnd, "escape", "escape")
        return {"chart": self._chart(book, sheet, name)}

    def _name_points(self, hwnd: int, book: Book, sheet: str, name: str, source: str, spots: list[Area]) -> None:
        """첫 열이 수(달, 해)이면 Excel 은 그것도 값으로 그린다. 그 열을 빼고 다시 그린 다음 가로축에 잇는다."""
        s = spots[0]
        rest = [Area(s.top, s.left + 1, s.bottom, s.right)] if s.right > s.left else []
        rest += spots[1:]

        def parts() -> list[list[Area]]:
            return [[Area.parse(x) for x in SPOT.findall(f)] for f in self._chart(book, sheet, name)["series"]]

        def without() -> bool:
            return all(p[-1].left != s.left for p in parts())

        if not rest or without():
            return
        why = f"‘{name}’의 가로축에 첫 열을 잇지 못했습니다."
        self._menu(hwnd, "j", "c", "e")
        self._ask(hwnd, "데이터 원본 선택", self._where(source, rest))
        self._until(hwnd, without, 5, "NOT_CHANGED", why)
        drawn = [p[-1] for p in parts()]  # 창이 떠 있는 동안에는 읽지 못한다
        names = Area(min(a.top for a in drawn), s.left, max(a.bottom for a in drawn), s.left)
        self._menu(hwnd, "j", "c", "e")
        d = self._dialog(hwnd, "데이터 원본 선택")
        if drawn[0].right > drawn[0].left:  # 넓은 표는 줄마다 한 계열로 그린다
            self.ui.press(self._part(d, "button", "행/열 전환"))
        self.ui.press(self._part(d, "button", "범주 편집"))
        self._ask(hwnd, "축 레이블", self._where(source, [names]))
        self._wait(lambda: win32.foreground() == d, 0.3)
        self.ui.press(self._part(d, "button", "확인"))  # Enter 는 방금 누른 ‘범주 편집’을 다시 누른다
        tied = lambda: all(names in p[:-1] for p in parts())  # noqa: E731
        self._until(hwnd, tied, 5, "NOT_CHANGED", why)

    def _where(self, source: str, spots: list[Area]) -> str:
        return "=" + ",".join(f"{quoted(source)}!{self._fixed(a)}" for a in spots)

    @staticmethod
    def _fixed(a: Area) -> str:
        return re.sub(r"([A-Z]+)(\d+)", r"$\1$\2", a.address)

    @staticmethod
    def _chart(book: Book, sheet: str, name: str) -> dict[str, Any]:
        return next((c for c in book.charts() if (c["sheet"], c["name"]) == (sheet, name)), {})

    @staticmethod
    def _draws(chart: dict[str, Any], source: str, spots: list[Area]) -> bool:
        """차트의 계열이 모두 그 자리 안의 자료인지."""
        found = [Area.parse(x) for f in chart.get("series", []) for x in SPOT.findall(f)]
        ends = max((a.bottom for a in found), default=0) == max(a.bottom for a in spots)
        named = all(source in f.replace("''", "'") for f in chart.get("series", []))
        return bool(found) and named and ends and all(any(s.holds(a) for s in spots) for a in found)

    def _new_chart(self, hwnd: int, book: Book, source: str, spots: list[Area], place: str, at: str) -> tuple[str, str]:
        """자료를 고르고 Alt+F1 로 차트를 넣은 다음, 잘라내어 놓을 자리에 붙인다."""
        before = {(c["sheet"], c["name"]) for c in book.charts()}
        self._go(hwnd, book, source, spots)
        self._keys(hwnd, "alt+f1")

        def fresh() -> list[dict[str, Any]]:
            return [c for c in book.charts() if (c["sheet"], c["name"]) not in before]

        self._until(hwnd, fresh, 8, "CHART_FAILED", "차트가 만들어지지 않았습니다.")
        self._keys(hwnd, "ctrl+x")
        self._until(hwnd, lambda: not fresh(), 3, "CHART_FAILED", "차트를 옮기지 못했습니다.")
        spot = Area.parse(at).first
        self._go(hwnd, book, place, [spot], keep=True)
        self._keys(hwnd, "ctrl+v")
        made = self._until(hwnd, fresh, 8, "CHART_FAILED", "차트를 놓을 자리에 붙이지 못했습니다.")[0]
        if not self._wait(book.chart_picked, 1):
            self._pick_chart(hwnd, book, place, made["name"])
        return place, str(made["name"])

    def _click(self, hwnd: int, x: int, y: int) -> None:
        """차트처럼 접근성으로 누를 수 없는 것을 누른다. 그 자리에 Excel 이 있을 때만 누른다."""
        if win32.at_point(x, y) == self.ui.panel:
            self.ui.dodge(x, y)
        self.hand.move(x, y)
        if win32.at_point(x, y) != hwnd:
            raise Fail("COVERED", "차트가 있는 자리를 다른 창이 덮고 있습니다.")
        self.hand.click()

    def _pick_chart(self, hwnd: int, book: Book, sheet: str, name: str) -> None:
        self._go(hwnd, book, sheet, [Area.parse(self._chart(book, sheet, name)["at"]).first])
        self._click(hwnd, *book.spot(sheet, name, "area"))
        self._until(hwnd, book.chart_picked, 3, "CHART_FAILED", f"‘{name}’을(를) 고르지 못했습니다.")

    def _shape_chart(self, hwnd: int, book: Book, sheet: str, name: str, want: dict[str, Any]) -> None:
        """종류, 크기, 제목. 제목을 누르면 차트가 아니라 제목이 골라지므로 맨 나중에 한다."""

        def now() -> dict[str, Any]:
            return self._chart(book, sheet, name)

        kind = want["type"]
        if kind and now()["type"] != kind:
            self._menu(hwnd, "j", "c", "c")
            d = self._dialog(hwnd, "차트 종류 변경")
            for label in KINDS[kind]:  # 도넛형은 원형을 골라야 보인다
                self.ui.press(self._part(d, "row", label))
                time.sleep(0.3)
            self._keys_to(d, "return")
            self._until(hwnd, lambda: now()["type"] == kind, 5, "NOT_CHANGED", "차트 종류를 바꾸지 못했습니다.")
        for i, key in enumerate(("w", "h")):
            cm = (want["size_cm"] or [None, None])[i]
            if cm and abs(now()["size_cm"][i] - cm) > 0.2:
                self._menu(hwnd, "j", "a", key)
                self._type(hwnd, f"{cm:g}")
                self._keys(hwnd, "return")
                sized = lambda i=i, cm=cm: abs(now()["size_cm"][i] - cm) <= 0.2  # noqa: E731
                self._until(hwnd, sized, 3, "NOT_CHANGED", "차트 크기를 바꾸지 못했습니다.")
        if want["title"] and now()["title"] != want["title"]:
            self._click(hwnd, *book.spot(sheet, name, "title"))
            time.sleep(0.4)  # 바로 치면 두 번 누른 것으로 알 수 있다
            self._type(hwnd, want["title"])
            self._keys(hwnd, "return")
            titled = lambda: now()["title"] == want["title"]  # noqa: E731
            self._until(hwnd, titled, 3, "NOT_CHANGED", "차트 제목을 바꾸지 못했습니다.")

    # ── 저장 ─────────────────────────────────────────────────

    def save(self, turn: int, path: str, again: bool) -> dict[str, Any]:
        """새 이름으로 저장한다. again 이면 지금 문서의 파일에 그대로 저장한다."""
        file = Path(path)
        hwnd, book = self._book()
        self._keys(hwnd, "escape")
        if again:
            if Path(book.path) != file:
                raise Fail("OTHER_FILE", f"지금 문서는 {file.name}이(가) 아닙니다.")
            self._keys(hwnd, "ctrl+s")
        else:
            self._keys(hwnd, "f12")
            self._save_as(hwnd, path)
        saved = lambda: Path(book.path) == file and book.saved and file.is_file()  # noqa: E731
        self._until(hwnd, saved, 15, "NOT_SAVED", "저장을 확인하지 못했습니다.")
        return {"saved": file.name}
