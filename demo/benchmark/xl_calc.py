"""모의 시험에서 Excel 대신 식을 셈하는 작은 계산기. 실제 시험의 채점에는 쓰지 않는다(그때는 Excel 이 다시 셈한다).

ponytail: 우리 각본과 채점 시험에 나오는 함수만 안다. 모르는 함수는 #NAME? 이 된다.
모델이 쓴 식을 이것으로 채점하면 안 된다. 기준 파일 여덟 단계는 실제 Excel 이 셈한 값과 모두 같았다(2026-12-30).
"""

import colorsys
import datetime as dt
import math
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from demo.benchmark.xl_recalc import Cells

EPOCH = dt.date(1899, 12, 30)
_TOKEN = re.compile(
    r"""\s*(?:(?P<text>"(?:[^"]|"")*")|(?P<err>\#(?:N/A|DIV/0!|REF!|VALUE!|NAME\?|NUM!))
    |(?P<ref>(?:(?:'(?:[^']|'')+'|[^\W\d][\w.]*)!)?(?:\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?|\$?[A-Z]{1,3}:\$?[A-Z]{1,3})(?![\w(.]))
    |(?P<gone>(?:'(?:[^']|'')+'|[^\W\d][\w.]*)!\#REF!)
    |(?P<num>\d+(?:\.\d+)?(?:E[-+]?\d+)?)|(?P<name>[^\W\d][\w.]*)|(?P<op><>|<=|>=|[-+*/^&=<>%(),]))""",
    re.X | re.I,
)
_REF = re.compile(r"(?:('(?:[^']|'')+'|[^\W\d][\w.]*)!)?(.+)")
_CELL = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)", re.I)


class Err(Exception):  # noqa: N818 값으로도 쓴다
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Err) and other.code == self.code

    def __hash__(self) -> int:
        return hash(self.code)


class Grid(list):  # type: ignore[type-arg]
    """범위의 값. 줄의 목록이고, 셀 범위에서 왔으면 어디인지 안다."""


def col(letters: str) -> int:
    n = 0
    for c in letters.upper():
        n = n * 26 + ord(c) - 64
    return n


def serial(v: dt.date) -> float:
    return float((v if type(v) is dt.date else dt.date(v.year, v.month, v.day)).toordinal() - EPOCH.toordinal())


def day(v: float) -> dt.date:
    return EPOCH + dt.timedelta(days=int(v))


def flat(*args: Any) -> Iterator[Any]:
    for a in args:
        if isinstance(a, Grid):
            for row in a:
                yield from row
        else:
            yield a


def one(v: Any) -> Any:
    """범위가 한 값이어야 하는 자리에 왔을 때."""
    v = v[0][0] if isinstance(v, Grid) else v
    if isinstance(v, Err):
        raise v
    return v


def num(v: Any) -> float:
    v = one(v)
    if v is None or v == "":
        if v == "":
            raise Err("#VALUE!")
        return 0.0
    if isinstance(v, bool | int | float):
        return float(v)
    if isinstance(v, dt.date):
        return serial(v)
    text = v.replace(",", "").strip()
    try:
        return float(text[:-1]) / 100 if text.endswith("%") else float(text)
    except ValueError:
        try:
            return serial(dt.date.fromisoformat(text))
        except ValueError:
            raise Err("#VALUE!") from None


def text(v: Any) -> str:
    v = one(v)
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, dt.date):
        v = serial(v)
    return f"{v:.15g}" if isinstance(v, int | float) else str(v)


def numbers(*args: Any) -> list[float]:
    """SUM 처럼 범위 안의 글과 빈칸은 건너뛴다. 오류는 옮는다."""
    out = []
    for v in flat(*args):
        if isinstance(v, Err):
            raise v
        if isinstance(v, dt.date):
            v = serial(v)
        if isinstance(v, int | float) and not isinstance(v, bool):
            out.append(float(v))
    return out


def rank_of(v: Any) -> tuple[int, Any]:
    """크기를 견줄 때의 차례. 수, 글, 참거짓 순서다."""
    if isinstance(v, bool):
        return 2, v
    if isinstance(v, dt.date):
        return 0, serial(v)
    if isinstance(v, int | float):
        return 0, float(v)
    return (0, 0.0) if v is None else (1, str(v).lower())


def equal(a: Any, b: Any) -> bool:
    if a is None or b is None:
        other = b if a is None else a
        return other is None or other == "" or other == 0
    return rank_of(a) == rank_of(b)


def test_for(want: Any) -> Callable[[Any], bool]:
    """SUMIFS 의 조건. ">=10", "<>취소", "서울*" 같은 글도 받는다."""
    want = one(want)
    if not isinstance(want, str):
        return lambda v: v is not None and not isinstance(v, Err) and rank_of(v) == rank_of(want)
    m = re.match(r"(<>|<=|>=|<|>|=)?(.*)", want, re.S)
    assert m
    op, rest = m[1] or "=", m[2]
    try:
        goal: Any = num(rest) if rest else ""
    except Err:
        goal = rest
    if isinstance(goal, float):
        checks = {"=": lambda x: x == goal, "<>": lambda x: x != goal, "<": lambda x: x < goal,
                  ">": lambda x: x > goal, "<=": lambda x: x <= goal, ">=": lambda x: x >= goal}  # fmt: skip

        def numeric(v: Any) -> bool:
            if isinstance(v, str) and op in ("=", "<>"):  # 글로 적힌 수도 같다고 본다
                try:
                    v = num(v)
                except Err:
                    return op == "<>"
            if v is None or isinstance(v, Err | str | bool):
                return op == "<>"
            return checks[op](rank_of(v)[1])

        return numeric
    if goal == "":
        return lambda v: (v is None or (v == "" and not want)) if op == "=" else v is not None
    pattern = re.compile(re.escape(goal).replace(r"\*", ".*").replace(r"\?", "."), re.I | re.S)
    return lambda v: (isinstance(v, str) and bool(pattern.fullmatch(v))) == (op == "=")


def picked(pairs: tuple[Any, ...]) -> list[int]:
    """조건을 모두 채우는 자리의 번호."""
    lines = [list(flat(p)) for p in pairs[::2]]
    checks = [test_for(p) for p in pairs[1::2]]
    if len({len(x) for x in lines}) > 1:
        raise Err("#VALUE!")
    return [i for i in range(len(lines[0])) if all(t(x[i]) for x, t in zip(lines, checks, strict=True))]


def sumifs(total: Any, *pairs: Any) -> float:
    cells = list(flat(total))
    return math.fsum(numbers(*[cells[i] for i in picked(pairs)]))


def rounded(v: Any, places: Any = 0.0) -> float:
    n, k = num(v), 10 ** num(places)
    return math.copysign(math.floor(abs(n) * k + 0.5 + 1e-9), n) / k


def lookup(want: Any, where: Any, found: Any, missing: Any = None) -> Any:
    want = one(want)
    out = list(flat(found))
    for i, v in enumerate(flat(where)):
        if not isinstance(v, Err) and v is not None and rank_of(v) == rank_of(want):
            return out[i]
    if missing is None:
        raise Err("#N/A")
    return missing


def match(want: Any, where: Any, kind: Any = 1.0) -> float:
    want, cells = rank_of(one(want)), list(flat(where))
    if num(kind) == 0:
        for i, v in enumerate(cells):
            if v is not None and not isinstance(v, Err) and rank_of(v) == want:
                return i + 1.0
        raise Err("#N/A")
    below = [i for i, v in enumerate(cells) if v is not None and rank_of(v) <= want]
    if not below:
        raise Err("#N/A")
    return below[-1] + 1.0


def index(area: Any, row: Any, column: Any = None) -> Any:
    r = int(num(row))
    c = int(num(column)) if column is not None else 1
    if column is None and len(area) == 1:
        r, c = 1, r
    try:
        return area[r - 1][c - 1]
    except IndexError:
        raise Err("#REF!") from None


def kept(area: Any, keep: Any, empty: Any = None) -> Any:
    """FILTER. 세로로 놓인 것만 안다."""
    rows = [row for row, (yes, *_) in zip(area, keep, strict=True) if truth(yes)]
    if not rows and empty is None:
        raise Err("#CALC!")
    return Grid(rows) if rows else empty


def rank(v: Any, where: Any, order: Any = 0.0) -> float:
    n, cells = num(v), numbers(where)
    if n not in cells:
        raise Err("#N/A")
    return 1.0 + sum(x < n if num(order) else x > n for x in cells)


def average(*args: Any) -> float:
    cells = numbers(*args)
    if not cells:
        raise Err("#DIV/0!")
    return math.fsum(cells) / len(cells)


def product(*args: Any) -> float:
    lists = [list(flat(a)) for a in args]
    for v in flat(*args):
        if isinstance(v, Err):
            raise v
    return math.fsum(
        math.prod(float(v) if isinstance(v, int | float) and not isinstance(v, bool) else 0.0 for v in row)
        for row in zip(*lists, strict=True)
    )


def shaped(v: Any, form: Any) -> str:
    """TEXT 의 표시 형식 가운데 날짜와 천 단위만."""
    n, f = num(v), text(form)
    if re.search(r"[ymd]", f, re.I):
        d = day(n)
        parts = {"yyyy": f"{d:%Y}", "mm": f"{d:%m}", "dd": f"{d:%d}", "m": str(d.month), "d": str(d.day)}
        return re.sub(r"yyyy|mm|dd|m|d", lambda m: parts[m[0].lower()], f, flags=re.I)
    places = len(f.partition(".")[2].rstrip("%"))
    body = f"{n * (100 if '%' in f else 1):{',' if ',' in f else ''}.{places}f}"
    return body + ("%" if "%" in f else "")


def valued(v: Any) -> float:
    return num(v)


def dated(y: Any, m: Any, d: Any) -> float:
    months = int(num(y)) * 12 + int(num(m)) - 1
    return serial(dt.date(months // 12, months % 12 + 1, 1)) + num(d) - 1


def is_a(kind: Callable[[Any], bool]) -> Callable[[Any], bool]:
    return lambda v: kind(v[0][0] if isinstance(v, Grid) else v)


def truth(v: Any) -> bool:
    return bool(num(v))


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "SUM": lambda *a: math.fsum(numbers(*a)),
    "SUMIFS": sumifs,
    "SUMIF": lambda where, want, total=None: sumifs(where if total is None else total, where, want),
    "COUNTIFS": lambda *a: float(len(picked(a))),
    "COUNTIF": lambda *a: float(len(picked(a))),
    "SUMPRODUCT": product,
    "AVERAGE": average,
    "MAX": lambda *a: max(numbers(*a), default=0.0),
    "MIN": lambda *a: min(numbers(*a), default=0.0),
    "COUNT": lambda *a: float(sum(isinstance(v, int | float | dt.date) and not isinstance(v, bool) for v in flat(*a))),
    "COUNTA": lambda *a: float(sum(v is not None for v in flat(*a))),
    "COUNTBLANK": lambda *a: float(sum(v is None or v == "" for v in flat(*a))),
    "ROUND": rounded,
    "ABS": lambda v: abs(num(v)),
    "INT": lambda v: float(math.floor(num(v))),
    "XLOOKUP": lookup,
    "FILTER": kept,
    "MATCH": match,
    "INDEX": index,
    "RANK.EQ": rank,
    "RANK": rank,
    "AND": lambda *a: all(truth(v) for v in flat(*a) if v is not None),
    "OR": lambda *a: any(truth(v) for v in flat(*a) if v is not None),
    "NOT": lambda v: not truth(v),
    "ISNUMBER": is_a(lambda v: isinstance(v, int | float | dt.date) and not isinstance(v, bool)),
    "ISTEXT": is_a(lambda v: isinstance(v, str)),
    "ISBLANK": is_a(lambda v: v is None),
    "ISERROR": is_a(lambda v: isinstance(v, Err)),
    "ISNA": is_a(lambda v: v == Err("#N/A")),
    "TRIM": lambda v: " ".join(text(v).split()),
    "LEN": lambda v: float(len(text(v))),
    "LEFT": lambda v, n=1.0: text(v)[: int(num(n))],
    "RIGHT": lambda v, n=1.0: text(v)[-int(num(n)) :],
    "MID": lambda v, at, n: text(v)[int(num(at)) - 1 :][: int(num(n))],
    "VALUE": valued,
    "DATEVALUE": valued,
    "TEXT": shaped,
    "YEAR": lambda v: float(day(num(v)).year),
    "MONTH": lambda v: float(day(num(v)).month),
    "DAY": lambda v: float(day(num(v)).day),
    "DATE": dated,
    "CONCAT": lambda *a: "".join(text(v) for v in flat(*a)),
    "NA": lambda: _raise("#N/A"),
}  # fmt: skip


def _raise(code: str) -> Any:
    raise Err(code)


def _math(op: str, a: Any, b: Any) -> Any:
    if op == "&":
        return text(a) + text(b)
    if op in ("=", "<>"):
        return equal(one(a), one(b)) == (op == "=")
    if op in ("<", ">", "<=", ">="):
        x, y = rank_of(one(a)), rank_of(one(b))
        return {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
    x, y = num(a), num(b)
    if op == "/" and y == 0:
        raise Err("#DIV/0!")
    return {"+": lambda: x + y, "-": lambda: x - y, "*": lambda: x * y, "/": lambda: x / y, "^": lambda: x**y}[op]()


def _each(f: Callable[[Any, Any], Any], a: Any, b: Any) -> Any:
    """SUMPRODUCT 안의 (범위=값)*(범위) 처럼 범위끼리의 셈은 칸마다 한다."""
    if not isinstance(a, Grid) and not isinstance(b, Grid):
        return f(a, b)
    rows = len(a) if isinstance(a, Grid) else len(b)
    width = len(a[0]) if isinstance(a, Grid) else len(b[0])
    pick = lambda v, r, c: v[r][c] if isinstance(v, Grid) else v  # noqa: E731

    def cell(r: int, c: int) -> Any:
        try:
            return f(pick(a, r, c), pick(b, r, c))
        except Err as e:
            return e

    return Grid([[cell(r, c) for c in range(width)] for r in range(rows)])


_LEVEL = {"=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 6}


class Book:
    """시트 이름 → {(줄, 열): 값이나 '=식'}. 값은 물을 때 셈해 두고 다시 쓴다."""

    def __init__(self, sheets: dict[str, dict[tuple[int, int], Any]]) -> None:
        self.sheets = sheets
        self._done: dict[tuple[str, int, int], Any] = {}
        self._parsed: dict[str, list[tuple[str, str]]] = {}

    def value(self, sheet: str, r: int, c: int) -> Any:
        key = (sheet, r, c)
        if key in self._done:
            return self._done[key]
        raw = self.sheets[sheet].get((r, c))
        if isinstance(raw, str) and raw.startswith("="):
            self._done[key] = Err("#NUM!")  # 돌고 도는 식
            raw = self.calculate(raw, sheet)
        self._done[key] = raw
        return raw

    def calculate(self, formula: str, sheet: str) -> Any:
        if formula not in self._parsed:
            self._parsed[formula] = self._tokens(formula[1:])
        self._at: Any
        try:
            out, end = self._expression(self._parsed[formula], 0, sheet, 0)
            if end != len(self._parsed[formula]):
                raise Err("#NAME?")
            out = one(out)
        except Err as e:
            return e
        except (IndexError, ValueError, TypeError, OverflowError):
            return Err("#VALUE!")
        return 0.0 if out is None else out

    @staticmethod
    def _tokens(source: str) -> list[tuple[str, str]]:
        out, at = [], 0
        while at < len(source.rstrip()):
            m = _TOKEN.match(source, at)
            if not m or m.end() == at:
                raise Err("#NAME?")
            out.append((str(m.lastgroup), m[str(m.lastgroup)]))
            at = m.end()
        return out

    def _range(self, ref: str, sheet: str) -> Grid:
        m = _REF.fullmatch(ref)
        assert m
        name = m[1].strip("'").replace("''", "'") if m[1] else sheet
        name = next((s for s in self.sheets if s.lower() == name.lower()), "")
        if not name:
            raise Err("#REF!")
        a, _, b = m[2].partition(":")
        first, last = _CELL.fullmatch(a), _CELL.fullmatch(b or a)
        if first and last:
            top, bottom = sorted((int(first[2]), int(last[2])))
            left, right = sorted((col(first[1]), col(last[1])))
        else:  # A:C
            left, right = sorted((col(a.strip("$")), col(b.strip("$"))))
            top, bottom = 1, max((r for r, _ in self.sheets[name]), default=1)
        return Grid([[self.value(name, r, c) for c in range(left, right + 1)] for r in range(top, bottom + 1)])

    def _expression(self, t: list[tuple[str, str]], at: int, sheet: str, level: int) -> tuple[Any, int]:
        left, at = self._term(t, at, sheet)
        while at < len(t) and t[at][0] == "op" and _LEVEL.get(t[at][1], 0) > level:
            op = t[at][1]
            right, at = self._expression(t, at + 1, sheet, _LEVEL[op])
            left = _each(lambda a, b, op=op: _math(op, a, b), left, right)  # type: ignore[misc]
        return left, at

    def _term(self, t: list[tuple[str, str]], at: int, sheet: str) -> tuple[Any, int]:
        kind, word = t[at]
        at += 1
        out: Any
        if kind == "num":
            out = float(word)
        elif kind == "text":
            out = word[1:-1].replace('""', '"')
        elif kind in ("err", "gone"):
            raise Err("#REF!" if kind == "gone" else word.upper())
        elif kind == "ref":
            out = self._range(word, sheet)
        elif kind == "op" and word in "+-":
            out, at = self._expression(t, at, sheet, 6)
            out = _each(lambda a, _: -num(a) if word == "-" else num(a), out, 0)
        elif kind == "op" and word == "(":
            out, at = self._expression(t, at, sheet, 0)
            at += 1
        elif kind == "name" and at < len(t) and t[at][1] == "(":
            out, at = self._call(word.upper().removeprefix("_XLFN.").removeprefix("_XLWS."), t, at + 1, sheet)
        elif kind == "name" and word.upper() in ("TRUE", "FALSE"):
            out = word.upper() == "TRUE"
        else:
            raise Err("#NAME?")
        while at < len(t) and t[at] == ("op", "%"):
            out, at = num(out) / 100, at + 1
        return out, at

    def _call(self, name: str, t: list[tuple[str, str]], at: int, sheet: str) -> tuple[Any, int]:
        args: list[tuple[int, int]] = []
        depth, start = 0, at
        while True:  # 인자마다 어디서 어디까지인지 먼저 본다. IF 와 IFERROR 는 고른 쪽만 셈한다
            word = t[at][1] if t[at][0] == "op" else ""
            if depth == 0 and word in (",", ")"):
                if at > start or word == ",":
                    args.append((start, at))
                start = at + 1
                if word == ")":
                    break
            depth += (word == "(") - (word == ")")
            at += 1
        end = at + 1

        def get(i: int) -> Any:
            a, b = args[i]
            return self._expression(t, a, sheet, 0)[0] if b > a else None

        if name == "IF":
            yes = truth(get(0))
            if not yes and len(args) < 3:
                return False, end
            return get(1 if yes else 2), end
        if name in ("IFERROR", "IFNA"):
            try:
                return one(get(0)), end
            except Err as e:
                if name == "IFNA" and e.code != "#N/A":
                    raise
                return get(1), end
        if name in ("ISERROR", "ISNA", "ISNUMBER", "ISTEXT"):
            try:
                v = get(0)
            except Err as e:
                v = e
            return FUNCTIONS[name](v), end
        if name not in FUNCTIONS:
            raise Err("#NAME?")
        return FUNCTIONS[name](*(get(i) for i in range(len(args)))), end


# ── 화면에 보이는 색 ───────────────────────────────────────────


def _theme(book: Any) -> list[str]:
    """테마 색 열두 개. 파일에 적힌 차례는 어두운 글, 밝은 바탕이고 번호는 그 반대라 앞의 두 쌍을 바꾼다."""
    found = re.search(r"<a:clrScheme.*?</a:clrScheme>", (book.loaded_theme or b"").decode("utf-8", "replace"), re.S)
    c = re.findall(r'(?:lastClr|srgbClr val)="([0-9A-Fa-f]{6})"', found[0]) if found else []
    return [c[1], c[0], c[3], c[2], *c[4:]] if len(c) > 3 else []


def _colour(c: Any, theme: list[str]) -> str:
    from openpyxl.styles.colors import COLOR_INDEX

    if c is None:
        return ""
    if c.type == "indexed":
        base = COLOR_INDEX[c.indexed][-6:] if c.indexed < len(COLOR_INDEX) else ""  # 64, 65 는 정하지 않은 색이다
    elif c.type == "theme":
        base = theme[c.theme] if c.theme < len(theme) else ""
    else:
        base = str(c.rgb)[-6:]
    if base and c.tint:
        h, light, s = colorsys.rgb_to_hls(*(int(base[i : i + 2], 16) / 255 for i in (0, 2, 4)))
        light = light * (1 + c.tint) if c.tint < 0 else light * (1 - c.tint) + c.tint
        base = "".join(f"{round(x * 255):02X}" for x in colorsys.hls_to_rgb(h, light, s))
    return f"#{base.upper()}" if base else ""


def _holds(rule: Any, calc: Book, sheet: str, cell: str, first: str) -> bool:
    """조건부 서식의 조건이 이 칸에서 참인지.

    ponytail: 값 견주기와 식만 안다. 색조, 상위 몇 개 따위는 칠하지 않은 것으로 본다. 진짜 채점은 Excel 에게 묻는다.
    """
    from openpyxl.formula.translate import Translator

    parts = [Translator(f"={f}", origin=first).translate_formula(cell)[1:] for f in rule.formula]
    signs = {
        "lessThan": "<", "lessThanOrEqual": "<=", "greaterThan": ">", "greaterThanOrEqual": ">=",
        "equal": "=", "notEqual": "<>",
    }  # fmt: skip
    if rule.type == "expression":
        said = f"=IF({parts[0]},1,0)=1"
    elif rule.type == "cellIs" and rule.operator in signs:
        said = f"={cell}{signs[rule.operator]}({parts[0]})"
    elif rule.type == "cellIs" and rule.operator in ("between", "notBetween"):
        said = f"=AND({cell}>=({parts[0]}),{cell}<=({parts[1]}))={'TRUE' if rule.operator == 'between' else 'FALSE'}"
    else:
        return False
    return calc.calculate(said, sheet) is True


def _shades(book: Any, calc: Book, sheet: str, at: str) -> dict[tuple[int, int], tuple[str, str]]:
    s, theme, out = book[sheet], _theme(book), {}
    rules = sorted(((x, a.sqref) for a in s.conditional_formatting for x in a.rules), key=lambda x: x[0].priority)
    for row in s[at]:
        for c in row:
            fill = _colour(c.fill.fgColor, theme) if c.fill.fill_type else ""
            font = _colour(c.font.color, theme) or "#000000"
            mine = [(x, min(a.ranges, key=lambda m: m.bounds).coord) for x, a in rules if x.dxf and c.coordinate in a]
            seen = [x.dxf for x, first in mine if _holds(x, calc, sheet, c.coordinate, first.split(":")[0])]
            fills = [f for d in seen if d.fill and (f := _colour(d.fill.bgColor, theme))]
            fonts = [f for d in seen if d.font and (f := _colour(d.font.color, theme))]
            out[c.row, c.column] = (fills[0] if fills else fill, fonts[0] if fonts else font)
    return out


def recalc(path: Path, edits: list[tuple[str, str, Any]], look: list[tuple[str, str]] | None = None) -> Cells:
    """저장된 파일을 읽어 다시 셈한 값. xl_recalc.recalc 과 같은 모양이고 모의 시험에서만 쓴다."""
    import openpyxl

    book = openpyxl.load_workbook(path)
    for sheet, at, v in edits:
        book[sheet][at] = v
    filled = ((s.title, c) for s in book.worksheets for row in s.iter_rows() for c in row if c.value is not None)
    sheets: dict[str, dict[tuple[int, int], Any]] = {s.title: {} for s in book.worksheets}
    for name, c in filled:
        v = getattr(c.value, "text", c.value)  # FILTER 처럼 배열을 내는 식은 식의 글이 개체 안에 있다
        sheets[name][c.row, c.column] = f"={v.lstrip('=')}" if v is not c.value else v
    calc = Book(sheets)

    def value(sheet: str, r: int, c: int) -> Any:
        v = calc.value(sheet, r, c)
        return v.code if isinstance(v, Err) else v

    out = Cells({name: {at: value(name, *at) for at in cells} for name, cells in sheets.items()})
    for name, at in look or []:
        out.shades.setdefault(name, {}).update(_shades(book, calc, name, at))
    return out
