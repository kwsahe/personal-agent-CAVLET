"""칸 주소. A1, A1:C10, A:C(열 전체), 5:7(줄 전체). Windows 함수를 부르지 않아 도구와 제어 프로세스가 함께 쓴다."""

import re
from dataclasses import dataclass

ROWS, COLUMNS = 1_048_576, 16_384
_CELL = re.compile(r"\$?([A-Za-z]{1,3})\$?([1-9]\d{0,6})")
_COL, _ROW = re.compile(r"\$?([A-Za-z]{1,3})"), re.compile(r"\$?([1-9]\d{0,6})")
BAD_SHEET = re.compile(r"[\\/?*\[\]:]")


def number(letters: str) -> int:
    """A → 1, AA → 27."""
    n = 0
    for c in letters.upper():
        n = n * 26 + ord(c) - 64
    return n


def letters(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


@dataclass(frozen=True)
class Area:
    top: int
    left: int
    bottom: int
    right: int

    @classmethod
    def parse(cls, text: str) -> "Area":
        """주소가 아니면 ValueError."""
        a, _, b = text.strip().partition(":")
        b = b or a
        if (m := _CELL.fullmatch(a)) and (n := _CELL.fullmatch(b)):
            box = (int(m[2]), number(m[1]), int(n[2]), number(n[1]))
        elif ":" in text and (m := _COL.fullmatch(a)) and (n := _COL.fullmatch(b)):
            box = (1, number(m[1]), ROWS, number(n[1]))
        elif ":" in text and (m := _ROW.fullmatch(a)) and (n := _ROW.fullmatch(b)):
            box = (int(m[1]), 1, int(n[1]), COLUMNS)
        else:
            raise ValueError(f"칸 주소가 아닙니다: {text}")
        top, bottom = sorted((box[0], box[2]))
        left, right = sorted((box[1], box[3]))
        if bottom > ROWS or right > COLUMNS:
            raise ValueError(f"시트에 없는 칸입니다: {text}")
        return cls(top, left, bottom, right)

    @property
    def rows(self) -> int:
        return self.bottom - self.top + 1

    @property
    def columns(self) -> int:
        return self.right - self.left + 1

    @property
    def size(self) -> int:
        return self.rows * self.columns

    @property
    def address(self) -> str:
        if self.rows == ROWS:
            return f"{letters(self.left)}:{letters(self.right)}"
        if self.columns == COLUMNS:
            return f"{self.top}:{self.bottom}"
        first = f"{letters(self.left)}{self.top}"
        return first if self.size == 1 else f"{first}:{letters(self.right)}{self.bottom}"

    @property
    def first(self) -> "Area":
        return Area(self.top, self.left, self.top, self.left)

    def holds(self, other: "Area") -> bool:
        return (
            self.top <= other.top
            and self.left <= other.left
            and self.bottom >= other.bottom
            and self.right >= other.right
        )

    def grown(self, rows: int, columns: int) -> "Area":
        """왼쪽 위를 그대로 두고 크기만 바꾼 자리."""
        return Area(self.top, self.left, self.top + rows - 1, self.left + columns - 1)


def areas(text: str) -> list[Area]:
    """쉼표로 나눈 여러 자리. 차트의 자료처럼 떨어진 열을 함께 고를 때 쓴다."""
    return [Area.parse(x) for x in text.split(",")]


def quoted(sheet: str) -> str:
    """식에 적는 시트 이름."""
    return "'" + sheet.replace("'", "''") + "'"
