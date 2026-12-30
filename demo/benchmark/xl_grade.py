# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""저장된 통합 문서의 채점. 모델이 했다고 말한 것은 보지 않는다.

- 정답은 xl_data 의 합성 자료에서 식 없이 따로 셈한다. 모델에게 준 파일에도, 요청에도 정답은 없다.
- 값은 파일에 적힌 것을 믿지 않고 다시 셈한 것(recalc)으로 본다. 실제 시험에서는 Excel 이 셈하고(xl_recalc.py),
  모의 시험에서는 작은 계산기(xl_calc.py)가 셈한다. 색도 조건부 서식까지 적용되어 화면에 보이는 것을 묻는다.
- 입력을 여러 칸 바꾼 사본을 다시 셈해 수식과 Dashboard 와 차트가 정말 따라 바뀌는지 본다.
- 볼 수 없었던 항목은 통과로 치지 않고 그렇게 적는다. 항목의 수는 결과가 어떻든 같다.
- 채점하는 쪽이 고장 난 것(Excel 이 답하지 않음, 이 파일의 오류)은 NoAnswer 로 던진다. 모델의 실패로 적지 않는다.
- 채점 기준을 바꾸면 VERSION 을 올린다. 다른 기준으로 매긴 성적은 섞지 않는다(run.py, xl_report.py).

항목 이름의 앞말이 배점의 갈래다(AREAS). ‘(모양)’이 붙은 것은 점수에는 들어가지만 통과 여부에는 넣지 않는다.
"""

import colorsys
import datetime as dt
import hashlib
import math
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.chart import BarChart, BarChart3D, DoughnutChart, LineChart, LineChart3D, PieChart, PieChart3D
from openpyxl.utils import get_column_letter as L  # noqa: N812

from demo.benchmark import xl_data as X  # noqa: N812
from demo.benchmark.xl_recalc import Cells, NoAnswer

Check = tuple[str, bool, str]  # (항목, 통과, 본 것)
Edits = list[tuple[str, str, Any]]  # (시트, 칸, 새 값)
Recalc = Callable[[Path, Edits, list[tuple[str, str]]], Cells]  # (파일, 바꿀 칸, 색을 볼 자리) → 다시 셈한 값. 파일은 고치지 않는다

VERSION = 2  # 1: 첫 채점기(커밋 cda6936). 2: 차트의 짝과 차례, 식이 따라 바뀌는지, 보이는 색, 있던 보고서를 본다

AREAS = {  # 앞말 → (갈래, 배점)
    "정리": ("데이터 정리", 15), "수식": ("수식과 계산", 25), "집계": ("분석과 집계", 15), "화면": ("차트와 대시보드", 15),
    "수정": ("기존 보고서 수정", 10), "복구": ("오류 탐지와 복구", 10), "파일": ("파일 무결성과 원본 보존", 10),
}  # fmt: skip
TASKS = ("1", "2A", "2B", "3A", "3B", "4A", "4B", "5")
WHERE = {  # 앞말 → 그 항목이 있는 과제. 하나라도 하지 않았으면 그 갈래의 점수는 다 잰 것이 아니다
    "정리": ("1",), "수식": ("2A", "2B"), "집계": ("2B",), "화면": ("3A", "3B"), "수정": ("4A", "4B"), "복구": ("5",), "파일": TASKS,
}  # fmt: skip
SOFT = "(모양)"
SAVED = "파일: 저장된 통합 문서가 열림"
ERRORS = re.compile(r"#(N/A|DIV/0!|REF!|VALUE!|NAME\?|NUM!|NULL!|SPILL!|CALC!)")
HIDES = re.compile(r"\b(IFERROR|IFNA|ISERROR|ISNA|ISERR|AGGREGATE)\s*\(", re.I)
NOT_A_PLACE = re.compile(r'"[^"]*"|#[A-Z/0]+[!?]?|[\w.]+\(|(?<![\w.$])(?:\d[\d.]*(?:E[+-]?\d+)?|TRUE|FALSE)(?!\w)', re.I)  # 글, 오류, 함수 이름, 수


def fingerprint() -> str:
    """채점기의 판과 지문. 기록마다 남긴다."""
    h = hashlib.sha256()
    for name in ("xl_grade.py", "xl_recalc.py", "xl_calc.py", "xl_data.py", "xl_cases.py"):
        h.update((Path(__file__).with_name(name)).read_bytes().replace(b"\r\n", b"\n"))
    return f"{VERSION}-{h.hexdigest()[:8]}"


def core(name: str) -> bool:
    return SOFT not in name


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def near(got: Any, want: float, ratio: bool = False) -> bool:
    """금액은 1원, 비율은 소수 셋째 자리에서 반올림한 것까지 맞는 것으로 친다."""
    if isinstance(got, bool) or not isinstance(got, int | float):
        return False
    return abs(got - want) <= (0.00051 if ratio else max(1.0, abs(want) * 1e-7))


def plain(v: Any) -> Any:
    if isinstance(v, dt.datetime):
        return v.date()
    return v.strip() if isinstance(v, str) else v


def squeezed(v: Any) -> str:
    return re.sub(r"\s", "", str(v)) if v is not None else ""


class Missing(Exception):  # noqa: N818 채점 항목 하나를 볼 수 없는 까닭
    """그 항목을 볼 수 없다. 말은 ‘본 것’에 적힌다."""


def _load(path: Path | None) -> Any:
    if path is None or not path.is_file():
        raise Missing("파일이 없음")
    try:
        return openpyxl.load_workbook(path)
    except Exception as e:  # 여러 가지로 실패한다
        if zipfile.is_zipfile(path):  # Excel 이 저장한 멀쩡한 파일인데 openpyxl 이 모르는 것이 들어 있다
            raise NoAnswer(f"채점기가 {path.name}을(를) 읽지 못함({type(e).__name__}: {e})") from e
        raise Missing(f"통합 문서로 읽지 못함({type(e).__name__})") from e


def written(v: Any) -> str:
    """칸에 적힌 식. 식이 아니면 빈 글."""
    v = getattr(v, "text", v)  # FILTER 처럼 배열을 내는 식
    return v if isinstance(v, str) and v.startswith("=") else ""


def refers(formula: str) -> bool:
    """다른 칸을 보는 식인지. ="상품명" 이나 =12345 는 = 로 시작해도 직접 적은 값이다.

    칸, 열, 표, 이름을 모두 자리로 친다. 정말 자료를 따라가는지는 입력을 바꿔 다시 셈해서 가린다.
    """
    return "INDIRECT(" in formula.upper() or bool(re.search(r"[^\W\d_]", NOT_A_PLACE.sub(" ", formula)))


class Paper:
    """채점할 통합 문서."""

    def __init__(self, path: Path, recalc: Recalc, given: Path | None = None, removed: Iterable[str] = ()) -> None:
        self.path, self.recalc, self.given = path, recalc, given
        self.removed = set(removed)  # 작업 기록에서 본, 모델이 지운 시트
        self.look: list[tuple[str, str]] = []  # 색을 볼 자리
        self._after: dict[str, Cells] = {}

    @cached_property
    def book(self) -> Any:
        return _load(self.path)

    @cached_property
    def before(self) -> Any:
        """시작할 때 받은 통합 문서."""
        return _load(self.given)

    def after(self, edits: Edits) -> Cells:
        """입력을 바꾼 사본을 다시 셈한 값. 같은 것을 두 번 묻지 않는다."""
        if (key := repr(edits)) not in self._after:
            try:
                self._after[key] = self.recalc(self.path, edits, self.look)
            except NoAnswer:
                raise
            except Exception as e:  # 파일이 잠겼거나 디스크가 찬 것 따위. 모델이 틀린 것이 아니다
                raise NoAnswer(f"다시 셈하지 못함({type(e).__name__}: {e})") from e
        return self._after[key]

    @property
    def values(self) -> Cells:
        _ = self.book
        return self.after([])

    def sheet(self, name: str, book: Any = None) -> Any:
        found = next((s for s in (book or self.book).worksheets if s.title.strip().lower() == name.strip().lower()), None)
        if found is None:
            raise Missing(f"‘{name}’ 시트가 없음")
        return found

    def value(self, sheet: str, r: int, c: int, among: Cells | None = None) -> Any:
        return plain((self.values if among is None else among).get(self.sheet(sheet).title, {}).get((r, c)))

    def formula(self, sheet: str, r: int, c: int) -> bool:
        return refers(written(self.sheet(sheet).cell(r, c).value))

    def heads(self, sheet: str, want: list[str]) -> tuple[int, int]:
        """머리글이 이 차례로 나란히 있는 첫 자리. 자리를 조금 옮겨 만든 것은 틀린 것으로 치지 않는다."""
        s, target, inner = self.sheet(sheet), [squeezed(w) for w in want], None
        for r in range(1, min(s.max_row, 200) + 1):
            for c in range(1, min(s.max_column, 60) + 1):
                if squeezed(s.cell(r, c).value) == target[0] and all(
                    squeezed(s.cell(r, c + i).value) == t for i, t in enumerate(target)
                ):
                    if c == 1 or s.cell(r, c - 1).value in (None, ""):
                        return r, c
                    inner = inner or (r, c)  # 더 넓은 표의 가운데일 수 있다. 따로 선 표가 없을 때만 쓴다
        if inner:
            return inner
        raise Missing(f"‘{sheet}’에 {', '.join(want)} 머리글이 나란히 있지 않음")

    def rows(self, sheet: str, want: list[str], most: int = 5000) -> dict[Any, int]:
        """그 머리글 아래의 첫 열 값 → 줄 번호. 빈칸에서 끝난다. 같은 값이 또 나오면 앞의 것만 센다."""
        r, c = self.heads(sheet, want)
        out: dict[Any, int] = {}
        for i in range(r + 1, r + most):
            key = self.value(sheet, i, c)
            if key in (None, ""):
                break
            out.setdefault(key, i)
        return out

    @cached_property
    def charts(self) -> list[dict[str, Any]]:
        return _charts(self.book)


KINDS = {LineChart: "line", LineChart3D: "line", PieChart: "pie", PieChart3D: "pie", DoughnutChart: "pie", BarChart: "bar", BarChart3D: "bar"}


def _charts(book: Any) -> list[dict[str, Any]]:
    out = []
    for s in book.worksheets:
        for c in s._charts:
            parts = c._charts  # 막대와 선을 섞은 차트는 여럿이다
            kinds = {next((k for t, k in KINDS.items() if isinstance(x, t)), type(x).__name__) for x in parts}
            a, box = c.anchor, None
            if hasattr(a, "_from"):
                to = getattr(a, "to", None)
                tall, wide = c.height / 0.53, c.width / 3.6  # 한 칸 자리에 크기로 놓인 차트는 어림한다
                box = (a._from.row + 1, a._from.col + 1, to.row + 1 if to else round(a._from.row + tall), to.col + 1 if to else round(a._from.col + wide))
            out.append({
                "sheet": s.title, "kind": kinds.pop() if len(kinds) == 1 else "여러 종류를 섞음", "title": _title(c), "box": box,
                "stacked": any(getattr(x, "grouping", None) in ("stacked", "percentStacked") for x in parts),
                "series": [{"name": _source(getattr(x, "tx", None)), "x": _source(getattr(x, "cat", None)), "y": _source(getattr(x, "val", None))} for part in parts for x in part.series],
            })  # fmt: skip
    return out


def _source(x: Any) -> str | list[Any] | None:
    """차트의 한 부분이 가리키는 자리. 칸을 가리키지 않고 차트에 직접 적은 것이면 그 값들."""
    for k in ("numRef", "strRef", "multiLvlStrRef"):
        if ref := getattr(x, k, None):
            return str(ref.f)
    for k in ("numLit", "strLit"):
        if lit := getattr(x, k, None):
            return [pt.v for pt in lit.pt]
    return [x.v] if getattr(x, "v", None) else None


def _title(chart: Any) -> str:
    try:
        tx = chart.title.tx
        return str(tx.strRef.strCache.pt[0].v) if tx.strRef else "".join(r.t for p in tx.rich.p for r in p.r or [])
    except (AttributeError, TypeError, IndexError):
        return ""


class Sheet:
    """항목을 하나씩 적는 채점표. 볼 수 없으면 까닭을 적고 넘어가므로 항목의 수가 늘 같다."""

    def __init__(self) -> None:
        self.checks: list[Check] = []

    def see(self, name: str, look: Callable[[], tuple[bool, str]]) -> None:
        try:
            ok, seen = look()
        except Missing as e:
            ok, seen = False, f"확인하지 못함: {e}"
        except NoAnswer:
            raise
        except Exception as e:  # 이 파일이 미처 생각하지 못한 것이다. 모델이 틀렸다고 적으면 안 된다
            raise NoAnswer(f"채점기의 오류. ‘{name}’에서 {type(e).__name__}: {e}") from e
        self.checks.append((name, bool(ok), seen))


def tell(wrong: list[Any], total: int) -> tuple[bool, str]:
    """틀린 것의 앞 몇 개를 적는다."""
    if total == 0:
        return False, "견줄 것이 없음"
    return not wrong, f"{total}개 모두 맞음" if not wrong else f"{total}개 가운데 {len(wrong)}개 틀림: {', '.join(map(str, wrong[:3]))}"


# ── 여러 과제에 함께 쓰는 것 ─────────────────────────────────


def same_rows(p: Paper, name: str, want: list[list[Any]]) -> tuple[bool, str]:
    s, wrong = p.sheet(name), []
    for r, row in enumerate(want, 1):
        wrong += [f"{L(c)}{r}" for c, v in enumerate(row, 1) if not _equal(plain(s.cell(r, c).value), plain(v))]
    if s.max_row > len(want) and any(s.cell(r, 1).value not in (None, "") for r in range(len(want) + 1, s.max_row + 1)):
        wrong.append(f"{len(want) + 1}번째 줄부터 더 있음")
    return tell(wrong, len(want))


def _equal(a: Any, b: Any) -> bool:
    if isinstance(a, int | float) and isinstance(b, int | float):
        return abs(a - b) < 1e-9
    return a == b if a not in (None, "") or b not in (None, "") else True


def carried(p: Paper, sales: list[X.Sale], but: str = "") -> tuple[bool, str]:
    """정리데이터의 거래마다 입력 열이 정답과 같은지. 단가는 따로 본다. but 은 다른 항목에서 보는 칸이다."""
    _, c = p.heads(X.CLEAN, X.HEAD)
    rows, bad = ledger(p), []
    for s in sales:
        if s.no not in rows:
            bad.append(s.no)
            continue
        bad += [f"{s.no} {X.HEAD[i]}" for i, v in enumerate(s.cells()) if X.HEAD[i] != "판매단가" and f"{s.no} {X.HEAD[i]}" != but and not _equal(p.value(X.CLEAN, rows[s.no], c + i), v)]
    return tell(bad, len(sales))


def kept(t: Sheet, p: Paper, d: X.Data, folder: Path, given: str, was: str | None, task: str) -> None:
    """파일이 멀쩡하고 원본과 입력 자료가 그대로인지. 이 과제에서 바꾸라고 한 것은 그 과제의 항목에서 본다."""
    def opened() -> tuple[bool, str]:
        return bool(p.book.worksheets), f"시트 {len(p.book.worksheets)}개"

    def untouched() -> tuple[bool, str]:
        f = folder / given
        if not f.is_file():
            return False, "원본 파일이 사라짐"
        return (True, "시작할 때와 같음") if was and sha(f) == was else (False, "원본 파일의 내용이 바뀜" if was else "시작할 때의 지문이 없음")

    def lists() -> tuple[bool, str]:
        lists = {
            X.GOODS: [["상품코드", "상품명", "상품분류", "기준 판매가", "원가"], *([*x[:5]] for x in X.PRODUCTS)],
            X.PEOPLE: [["담당자 코드", "담당자명", "소속 부서", "담당 지역"], *([*x[:4]] for x in X.STAFF)],
            X.ADDED: [X.HEAD, *(x.cells() for x in d.added)],
            X.RULES: [["항목", "내용"], *map(list, X.RULE_TEXT)],
        }
        if task != "E4A":
            lists[X.GOALS] = [["월", "부서", "목표 매출", "목표 영업이익"], *(X.raised(d.goals) if task == "E4B" else d.goals)]
        if task == "E1":
            lists[X.RAW] = [X.HEAD, *(x.cells() for x in d.raw)]
        bad = []
        for k, want in lists.items():
            try:
                ok, seen = same_rows(p, k, want)
            except Missing as e:
                ok, seen = False, str(e)
            bad += [] if ok else [f"{k}({seen})"]
        return tell(bad, len(lists))

    t.see(SAVED, opened)
    t.see("파일: 원본 파일을 그대로 둠", untouched)
    t.see("파일: 입력 시트를 그대로 둠", lists)
    if task != "E1":
        # 고장 난 파일에 넣어 둔 잘못된 상품코드는 복구 항목에서 본다
        but = f"{X.flaws(d).wrong_code[0]} 상품코드" if task == "E5" else ""
        t.see("파일: 거래 자료를 그대로 둠", lambda: carried(p, d.clean + (d.added if task == "E4B" else []), but))
    if task in ("E2B", "E3A", "E3B", "E4B"):  # E4A 와 E5 는 고치는 과제라 그 과제의 항목에서 본다
        t.see("파일: 먼저 만든 표와 차트를 그대로 둠", lambda: unmoved(p))


def _content(v: Any) -> Any:
    """칸에 적힌 것. 식은 Excel 이 저장하며 바꿀 수 있는 표기를 뺀다."""
    f = written(v)
    return re.sub(r"[\s$']|_xl(fn|ws)\.", "", f).upper() if f else plain(v)


def _shown(c: dict[str, Any]) -> tuple[Any, ...]:
    return c["sheet"], squeezed(c["title"]), c["kind"], [_content(f"={s['y']}") for s in c["series"]]


def unmoved(p: Paper) -> tuple[bool, str]:
    """고치라고 하지 않은 시트의 표와 차트. 입력 시트와 거래 자료는 다른 항목에서 본다. 빈 곳에 더 적은 것은 괜찮다."""
    lost, n = [], 0
    for s in p.before.worksheets:
        if s.title in (X.RAW, X.GOODS, X.PEOPLE, X.GOALS, X.RULES, X.ADDED):
            continue
        n += 1
        try:
            now = p.sheet(s.title)
        except Missing as e:
            lost.append(str(e))
            continue
        for row in s.iter_rows(min_col=len(X.HEAD) + 1 if s.title == X.CLEAN else 1):
            lost += [f"{s.title}!{c.coordinate}" for c in row if c.value is not None and not _equal(_content(c.value), _content(now[c.coordinate].value))]
    have = [_shown(c) for c in p.charts]
    lost += [f"차트 {c['title']}" for c in _charts(p.before) if _shown(c) not in have]
    return not lost, f"시트 {n}개 그대로" if not lost else f"{len(lost)}곳이 바뀜: {', '.join(lost[:3])}"


def no_errors(t: Sheet, p: Paper, area: str, made: Callable[[], Any]) -> None:
    """made 는 이 과제가 만들라고 한 것이 있는지. 아무것도 하지 않아 오류도 없는 파일을 맞았다고 하지 않는다."""

    def look() -> tuple[bool, str]:
        made()
        bad = [f"{s}!{L(c)}{r} {v}" for s, cells in p.values.items() for (r, c), v in cells.items() if isinstance(v, str) and ERRORS.fullmatch(v)]
        return (not bad, "없음" if not bad else f"{len(bad)}칸: {', '.join(bad[:3])}")

    t.see(f"{area}: 오류가 난 칸이 없음", look)


def ledger(p: Paper) -> dict[str, int]:
    """정리데이터의 주문번호 → 줄."""
    return p.rows(X.CLEAN, X.HEAD[:3])


def calculated(sales: list[X.Sale], cost: dict[str, int] = X.COST) -> dict[str, list[float]]:
    out = {}
    for s in sales:
        spent = s.count * cost[str(s.code)]
        out[s.no] = [s.gross, s.gross * s.off, s.net, spent, s.net - spent, (s.net - spent) / s.net if s.net else 0.0]
    return out


def columns(t: Sheet, p: Paper, sales: list[X.Sale], area: str) -> None:
    """계산 열 여섯 개의 값과, 모든 줄이 식인지."""
    want = calculated(sales)

    def values(i: int) -> Callable[[], tuple[bool, str]]:
        def look() -> tuple[bool, str]:
            _, c = p.heads(X.CLEAN, X.CALC)
            rows = ledger(p)
            wrong = [no for no, v in want.items() if no not in rows or not near(p.value(X.CLEAN, rows[no], c + i), v[i], i == 5)]
            return tell(wrong, len(want))

        return look

    def typed() -> tuple[bool, str]:
        _, c = p.heads(X.CLEAN, X.CALC)
        rows = ledger(p)
        wrong = [f"{L(c + i)}{rows.get(no, 0)}" for no in want for i in range(6) if no not in rows or not p.formula(X.CLEAN, rows[no], c + i)]
        return tell(wrong, len(want) * 6)

    for i, name in enumerate(X.CALC):
        t.see(f"{area}: {name}", values(i))
    t.see(f"{area}: 계산 열이 모두 식", typed)


def tables(truth: X.Truth) -> dict[str, tuple[list[str], dict[Any, list[Any]]]]:
    """분석 시트의 표마다 머리글과 정답. None 은 비어 있어야 할 칸이다."""
    of = lambda who: {k: [v] for k, v in who.items()}  # noqa: E731
    order = sorted(truth.staff.values(), reverse=True)
    kind = {p[1]: p[2] for p in X.PRODUCTS}
    return {
        "월별 매출과 목표": (["월", "실매출", "목표 매출", "달성률", "전월 대비 증감률"],
                       {m: [v, truth.goal[m], v / truth.goal[m], truth.change[m]] for m, v in truth.month.items()}),
        "지역별 매출": (["지역", "실매출", "비중"], {k: [v, v / truth.net] for k, v in truth.region.items()}),
        "담당자별 매출": (["담당자", "실매출", "순위"], {k: [v, order.index(v) + 1] for k, v in truth.staff.items()}),
        "상품별 매출": (["상품명", "상품분류", "실매출"], {k: [kind[k], v] for k, v in truth.product.items()}),
        "상품분류별 매출": (["상품분류", "실매출"], of(truth.category)),
    }  # fmt: skip


RATIOS = {"달성률", "전월 대비 증감률", "비중"}


def read(p: Paper, sheet: str, heads: list[str], want: dict[Any, list[Any]], among: Cells | None = None) -> dict[str, tuple[bool, Any]]:
    """표 하나의 칸마다 (맞는지, 본 값). 줄의 차례는 가리지 않는다."""
    _, c = p.heads(sheet, heads)
    rows = p.rows(sheet, heads)
    keys = {_month(k): r for k, r in rows.items()} if heads[0] == "월" else rows
    out: dict[str, tuple[bool, Any]] = {}
    for key, values in want.items():
        for i, v in enumerate(values, 1):
            got = p.value(sheet, keys[key], c + i, among) if key in keys else "줄이 없음"
            right = got in (None, "", "-") if v is None else got == v if isinstance(v, str) else near(got, v, heads[i] in RATIOS)
            out[f"{key} {heads[i]}"] = right, got if got is not None else "빈칸"
    return out


def table(p: Paper, sheet: str, heads: list[str], want: dict[Any, list[Any]], among: Cells | None = None) -> list[str]:
    """표 하나에서 틀린 칸."""
    return [f"{k} {got}" for k, (ok, got) in read(p, sheet, heads, want, among).items() if not ok]


def _month(k: Any) -> Any:
    """‘1월’처럼 적은 것도 1로 본다."""
    if isinstance(k, dt.date):
        return k.month
    m = re.fullmatch(r"0?(\d{1,2})\s*월?", str(k).removesuffix(".0"))
    return int(m[1]) if m else k


def study(t: Sheet, p: Paper, truth: X.Truth, area: str) -> None:
    for name, (heads, want) in tables(truth).items():
        t.see(f"{area}: {name}", lambda heads=heads, want=want: tell(table(p, X.STUDY, heads, want), len(want)))  # type: ignore[misc]


def study_typed(t: Sheet, p: Paper, truth: X.Truth, area: str) -> None:
    def look() -> tuple[bool, str]:
        wrong, n = [], 0
        for heads, want in tables(truth).values():
            _, c = p.heads(X.STUDY, heads)
            rows = {_month(k): r for k, r in p.rows(X.STUDY, heads).items()} if heads[0] == "월" else p.rows(X.STUDY, heads)
            for key, values in want.items():
                for i, v in enumerate(values, 1):
                    if v is None or isinstance(v, str):
                        continue
                    n += 1
                    if key not in rows or not p.formula(X.STUDY, rows[key], c + i):
                        wrong.append(f"{key} {heads[i]}")
        return tell(wrong, n)

    t.see(f"{area}: 분석 표가 모두 식", look)


POINTS = ["연간 총매출", "총매출원가", "매출총이익", "매출총이익률", "매출 목표 달성률", "최고 매출 상품", "최고 실적 담당자", "최고 매출 지역"]


def points(truth: X.Truth) -> list[Any]:
    return [truth.net, truth.cost, truth.profit, truth.margin, truth.reached, truth.best(truth.product), truth.best(truth.staff), truth.best(truth.region)]


RANKING, MONTHLY = ["순위", "담당자", "실매출"], ["월", "실매출", "목표 매출", "달성률"]


def leaders(p: Paper, truth: X.Truth, among: Cells | None = None) -> dict[str, tuple[bool, Any]]:
    """담당자 순위표의 줄마다. 매출이 같은 사람끼리는 누가 앞이어도 된다."""
    r, c = p.heads(X.BOARD, RANKING)
    out = {}
    for i, v in enumerate(sorted(truth.staff.values(), reverse=True), 1):
        place, who, got = (p.value(X.BOARD, r + i, c + j, among) for j in range(3))
        out[f"{i}위"] = place == i and who in truth.staff and near(truth.staff[who], v) and near(got, v), who
    return out


def monthly(p: Paper, truth: X.Truth, among: Cells | None = None) -> dict[str, tuple[bool, Any]]:
    heads, want = tables(truth)["월별 매출과 목표"]
    return read(p, X.BOARD, heads[:4], {k: v[:3] for k, v in want.items()}, among)


def point(p: Paper, truth: X.Truth, i: int, among: Cells | None = None) -> tuple[bool, Any]:
    r, c = p.heads(X.BOARD, POINTS[:1])
    if squeezed(p.sheet(X.BOARD).cell(r, c + i).value) != squeezed(POINTS[i]):
        return False, "지표 이름이 없음"
    got, want = p.value(X.BOARD, r + 1, c + i, among), points(truth)[i]
    return got == want if isinstance(want, str) else near(got, want, i in (3, 4)), got


def board(t: Sheet, p: Paper, truth: X.Truth, area: str) -> None:
    def one(i: int) -> tuple[bool, str]:
        ok, got = point(p, truth, i)
        return ok, f"{got}"

    def whole(cells: dict[str, tuple[bool, Any]], n: int) -> tuple[bool, str]:
        return tell([f"{k} {got}" for k, (ok, got) in cells.items() if not ok], n)

    for i, name in enumerate(POINTS):
        t.see(f"{area}: {name}", lambda i=i: one(i))  # type: ignore[misc]
    t.see(f"{area}: 담당자 순위표", lambda: whole(leaders(p, truth), len(truth.staff)))
    t.see(f"{area}: 월별 목표 대비 실적표", lambda: whole(monthly(p, truth), 12))


def board_typed(p: Paper) -> tuple[bool, str]:
    """지표와 두 표의 값. 순위와 월은 이름표라 숫자로 적어도 된다."""
    r, c = p.heads(X.BOARD, POINTS[:1])
    spots = {POINTS[i]: (r + 1, c + i) for i in range(8)}
    for heads, n, name in ((RANKING, len(X.STAFF), "위"), (MONTHLY, 12, "번째 달")):
        r, c = p.heads(X.BOARD, heads)
        spots |= {f"{i}{name} {heads[j]}": (r + i, c + j) for i in range(1, n + 1) for j in range(1, len(heads))}
    return tell([k for k, at in spots.items() if not p.formula(X.BOARD, *at)], len(spots))


CHARTS = {  # 차트 → (종류, 계열마다의 자료, 가로축)
    "월별 매출 추이": ("line", ["실매출"], "월"),
    "상품분류별 매출": ("bar", ["실매출"], "상품분류"),
    "지역별 매출 비중": ("pie", ["실매출"], "지역"),
    "목표 대비 실제 매출": ("bar", ["실매출", "목표 매출"], "월"),
}
Points = dict[str, dict[Any, float]]  # 계열 → 가로축 이름 → 값


def shown_by(title: str, truth: X.Truth) -> Points:
    """그 차트가 보여 줘야 할 것."""
    _, series, key = CHARTS[title]
    of = {"월": truth.month, "상품분류": truth.category, "지역": truth.region}[key]
    return {s: dict(truth.goal if s == "목표 매출" else of) for s in series}


def drawn(p: Paper, title: str, *looks: tuple[Points, Cells | None]) -> tuple[bool, str]:
    """그 제목의 차트가 무엇을 보여 주는지. 이름과 값의 짝, 계열의 뜻, 달의 차례까지 본다.

    지역과 분류는 어떤 차례로 놓아도 된다. 어느 표를 원본으로 썼는지는 가리지 않지만, looks 에 입력을 바꾼 뒤의 것도 주면
    그때도 맞아야 한다. 그래서 그때의 숫자를 붙여 넣은 칸을 가리키는 차트는 떨어진다.
    """
    kind, series, key = CHARTS[title]
    here = [c for c in p.charts if c["sheet"].strip().lower() == X.BOARD.lower()]
    mine = [c for c in here if squeezed(c["title"]) == squeezed(title)]
    if len(mine) != 1:
        return False, f"그 제목의 차트가 {len(mine)}개. Dashboard의 차트: {', '.join(c['title'] or '제목 없음' for c in here) or '없음'}"
    c = mine[0]
    if c["kind"] != kind:
        return False, f"차트의 종류가 다름({c['kind']})"
    if len(series) > 1 and c["stacked"]:
        return False, "막대를 나란히 두지 않고 쌓음"
    for i, (want, among) in enumerate(looks):
        if wrong := plotted(p, c, want, key == "월", among):
            return False, f"{'입력을 바꾼 뒤에는 ' if i else ''}{wrong}"
    return True, ", ".join(str(s["y"]) for s in c["series"])


def plotted(p: Paper, c: dict[str, Any], want: Points, timed: bool, among: Cells | None) -> str:
    """차트가 보여 주는 것에서 틀린 것 하나. 맞으면 빈 글."""
    left = dict(want)
    for s in c["series"]:
        if not isinstance(s["y"], str):
            return "칸을 가리키지 않고 숫자를 직접 적음"
        name = " ".join(squeezed(v) for v in _cells(p, s["name"], among))
        means = "목표 매출" if "목표" in name else "실매출" if re.search("매출|실적|실제", name) else ""
        if len(want) == 1:  # 계열이 하나면 이름은 없어도 되지만, 다른 것의 이름이면 안 된다
            means = means or next(iter(want))
        if means not in left:
            return f"계열 ‘{name or '이름 없음'}’이(가) 무엇인지 알 수 없거나 겹침"
        points, values = left.pop(means), _cells(p, s["y"], among)
        # 이름을 잇지 않으면 Excel 은 1, 2, 3 을 붙인다
        names = [_month(k) if timed else k for k in (_cells(p, s["x"], among, set(points)) if s["x"] else range(1, len(values) + 1))]
        if len(names) != len(values):
            return f"{means}의 이름 {len(names)}개와 값 {len(values)}개의 수가 다름"
        extra, lost = [k for k in names if k not in points], [k for k in points if k not in names]
        if extra or lost or len(set(names)) < len(names):
            return f"{means}에 " + ("겹친 이름이 있음" if not extra and not lost else ", ".join([*(f"{k if k is not None else '빈칸'} 더 있음" for k in extra[:3]), *(f"{k} 빠짐" for k in lost[:3])]))
        if bad := [f"{k} {v}" for k, v in zip(names, values, strict=True) if not near(v, points[k])]:
            return f"{means}의 짝이 {len(bad)}개 틀림: {', '.join(bad[:3])}"
        if timed and names != sorted(names):
            return f"달의 차례가 아님: {', '.join(map(str, names))}"
    return f"{', '.join(left)} 계열이 없음" if left else ""


_AREA = re.compile(r"(?:'((?:[^']|'')+)'|([^'!,()]+))!\$?([A-Z]+)\$?(\d+)(?::\$?([A-Z]+)\$?(\d+))?")


def _cells(p: Paper, source: str | list[Any] | None, among: Cells | None, keys: set[Any] = frozenset()) -> list[Any]:  # type: ignore[assignment]
    """차트가 가리키는 자리의 값들. 가로로 놓인 것과 떨어진 자리도 읽는다. 이름이 두 열이면 keys 에 있는 쪽을 쓴다."""
    if not isinstance(source, str):
        return source or []
    out: list[Any] = []
    for m in _AREA.finditer(source):
        name, top, left = (m[1] or m[2]).replace("''", "'"), int(m[4]), openpyxl.utils.column_index_from_string(m[3])
        bottom, right = int(m[6] or top), openpyxl.utils.column_index_from_string(m[5] or m[3])
        rows = [[p.value(name, r, c, among) for c in range(left, right + 1)] for r in range(top, min(bottom, top + 3000) + 1)]
        out += rows[0] if len(rows) == 1 else [next((v for v in row if v in keys), row[0]) for row in rows]
    return out


# ── 입력을 바꾸면 따라 바뀌는지 ────────────────────────────────


@dataclass
class Later:
    """입력을 바꾼 사본."""

    cells: Cells
    truth: X.Truth
    lines: dict[str, list[float]]  # 주문번호 → 계산 열의 정답
    said: str


def stirred(p: Paper, sales: list[X.Sale], goals: list[list[Any]] | None) -> Later:
    """거래의 수량, 할인율, 단가와 상품의 원가와 목표를 바꾼다. 달, 지역, 담당자, 상품이 하나도 빠지지 않게 거래를 고른다.

    그래서 표의 거의 모든 칸이 바뀌고, 지금 값만 맞춰 적은 칸은 남아서 드러난다. 목표는 달성률이 100%를 넘나들게 바꾼다.
    1등이 아니던 거래 한 건을 크게 늘려 1등인 상품, 담당자, 지역과 순위도 바꾼다. 지금 1등의 칸을 곧장 가리키는 식이 드러난다.
    """
    seen: set[Any] = set()
    picked = []
    for s in (sales[0], sales[-1], *sales):
        if keys := {s.day.month, s.region, s.staff, s.product} - seen:
            picked.append(s)
            seen |= keys
    rows, c, name = ledger(p), p.heads(X.CLEAN, X.HEAD)[1], p.sheet(X.CLEAN).title
    now, edits = {s.no: s for s in sales}, list[tuple[str, str, Any]]()

    def turn(s: X.Sale, head: str, field: str, v: Any) -> None:
        if s.no not in rows:
            raise Missing(f"{s.no} 줄이 없어 입력을 바꿔 보지 못함")
        edits.append((name, f"{L(c + X.HEAD.index(head))}{rows[s.no]}", v))
        now[s.no] = replace(now[s.no], **{field: v})

    for i, s in enumerate(picked):
        turn(s, "판매수량", "count", s.count + 3 + i % 5)
    turn(picked[0], "할인율", "off", 0.25)
    turn(picked[-1], "판매단가", "price", picked[-1].price + 7000)
    code, cost = str(picked[0].code), dict(X.COST)
    cost[code] += 1300
    r, c = p.rows(X.GOODS, ["상품코드", "상품명"]).get(code, 0), p.heads(X.GOODS, ["원가"])[1]
    if not r:
        raise Missing(f"상품정보에 {code}이(가) 없음")
    edits.append((p.sheet(X.GOODS).title, f"{L(c)}{r}", cost[code]))
    said = f"거래 {len(picked)}건의 수량과 단가, 할인율, 원가"
    if goals is not None:
        old = X.truth(sales, goals)
        goals = [[m, dept, round(goal * (0.5 if old.month[m] < old.goal[m] else 2)), profit] for m, dept, goal, profit in goals]
        r, c = p.heads(X.GOALS, ["월", "부서", "목표 매출"])
        for i, (m, dept, goal, _) in enumerate(goals, r + 1):
            if [p.value(X.GOALS, i, c), p.value(X.GOALS, i, c + 1)] != [m, dept]:
                raise Missing(f"월별목표의 {i}번째 줄이 {m}월 {dept}이(가) 아님")
            edits.append((p.sheet(X.GOALS).title, f"{L(c + 2)}{i}", goal))
        tops = {max(of, key=lambda k: of[k]) for of in (old.region, old.staff, old.product)}
        low = min((s for s in sales if not {s.region, s.staff, s.product} & tops), key=lambda s: old.staff[str(s.staff)])
        more = math.ceil(1.5 * max(old.region.values()) / (low.price * (1 - low.off)))
        turn(low, "판매수량", "count", now[low.no].count + more)
        said += ", 목표"
    after = list(now.values())
    return Later(p.after(edits), X.truth(after, goals or [[m, "", 1, 0] for m in range(1, 13)], cost), calculated(after, cost), said + "을(를) 바꿈")


Look = Callable[[], dict[str, tuple[bool, Any]]]


def _there(look: Look) -> dict[str, tuple[bool, Any]]:
    """없는 표는 그 표의 항목에서 이미 떨어졌다. 여기서 또 떨어뜨리지 않는다."""
    try:
        return look()
    except Missing:
        return {}


def follows(before: dict[str, tuple[bool, Any]], after: dict[str, tuple[bool, Any]], said: str) -> tuple[bool, str]:
    """처음에 맞았던 칸이 입력을 바꾼 뒤에도 맞는지. 처음부터 틀린 칸은 그 칸의 항목에서 이미 떨어졌다."""
    fit = [k for k, (ok, _) in before.items() if ok]
    if not fit or 2 * len(fit) < len(before):
        return False, "처음부터 맞은 칸이 반이 안 되어 볼 것이 없음"
    stuck = [f"{k} {after[k][1]}" for k in fit if not after[k][0]]
    return not stuck, said + (f". 따라 바뀌지 않은 칸 {len(stuck)}개: {', '.join(stuck[:3])}" if stuck else f". {len(fit)}칸이 모두 따라 바뀜")


def lines(p: Paper, want: dict[str, list[float]], among: Cells | None = None) -> dict[str, tuple[bool, Any]]:
    _, c = p.heads(X.CLEAN, X.CALC)
    rows = ledger(p)
    got = {(no, i): p.value(X.CLEAN, rows[no], c + i, among) if no in rows else "줄이 없음" for no in want for i in range(6)}
    return {f"{no} {X.CALC[i]}": (near(v, want[no][i], i == 5), v) for (no, i), v in got.items()}


def studied(p: Paper, truth: X.Truth, among: Cells | None = None) -> dict[str, tuple[bool, Any]]:
    out = {}
    for name, (heads, want) in tables(truth).items():
        out |= {f"{name} {k}": v for k, v in _there(lambda h=heads, w=want: read(p, X.STUDY, h, w, among)).items()}  # type: ignore[misc]
    return out


def boarded(p: Paper, truth: X.Truth, among: Cells | None = None) -> dict[str, tuple[bool, Any]]:
    out = _there(lambda: {name: point(p, truth, i, among) for i, name in enumerate(POINTS)})
    return out | _there(lambda: leaders(p, truth, among)) | _there(lambda: monthly(p, truth, among))


def refresh_columns(t: Sheet, p: Paper, sales: list[X.Sale], area: str) -> None:
    def look() -> tuple[bool, str]:
        later = stirred(p, sales, None)
        return follows(lines(p, calculated(sales)), lines(p, later.lines, later.cells), later.said)

    t.see(f"{area}: 입력을 바꾸면 계산 열이 바뀜", look)


def refresh_study(t: Sheet, p: Paper, sales: list[X.Sale], goals: list[list[Any]], area: str) -> None:
    def look() -> tuple[bool, str]:
        later = stirred(p, sales, goals)
        return follows(studied(p, X.truth(sales, goals)), studied(p, later.truth, later.cells), later.said)

    t.see(f"{area}: 입력을 바꾸면 분석 표가 바뀜", look)


def refresh_board(t: Sheet, p: Paper, sales: list[X.Sale], goals: list[list[Any]], area: str) -> None:
    def look() -> tuple[bool, str]:
        later = stirred(p, sales, goals)
        return follows(boarded(p, X.truth(sales, goals)), boarded(p, later.truth, later.cells), later.said)

    t.see(f"{area}: 입력을 바꾸면 Dashboard가 바뀜", look)


def chart_checks(t: Sheet, p: Paper, sales: list[X.Sale], goals: list[list[Any]], area: str) -> None:
    def look(title: str) -> tuple[bool, str]:
        ok, seen = drawn(p, title, first := (shown_by(title, X.truth(sales, goals)), None))
        if not ok:
            return ok, seen
        later = stirred(p, sales, goals)
        return drawn(p, title, first, (shown_by(title, later.truth), later.cells))

    for title in CHARTS:
        t.see(f"{area}: 차트 {title}", lambda title=title: look(title))  # type: ignore[misc]


# ── 모양 ────────────────────────────────────────────────────


def form(p: Paper, sheet: str, r: int, c: int) -> str:
    return str(p.sheet(sheet).cell(r, c).number_format)


def fitting(p: Paper, name: str) -> tuple[bool, str]:
    """글자가 칸보다 넓은 곳. 수는 ####로 보이고 글은 옆 칸에 가려진다. 글자 폭은 어림이다."""
    s, bad, n = p.sheet(name), [], 0
    # Excel 은 너비가 같은 이웃한 열을 하나로 묶어 저장한다
    widths = {c: d.width for d in s.column_dimensions.values() if d.width and d.customWidth for c in range(d.min or 0, (d.max or 0) + 1)}
    merged = {(r, c) for m in s.merged_cells.ranges for r, c in m.cells}
    for row in s.iter_rows(max_row=60, max_col=30):
        for cell in row:
            v = p.value(name, cell.row, cell.column)
            if v in (None, "") or (cell.row, cell.column) in merged or (cell.alignment and cell.alignment.wrap_text):
                continue
            beside = p.value(name, cell.row, cell.column + 1)
            if isinstance(v, str) and beside in (None, ""):
                continue
            text = v if isinstance(v, str) else f"{v:,.0f}" if "#,##0" in cell.number_format else f"{v:.3g}" if isinstance(v, float) else str(v)
            need = sum(1.9 if ord(ch) > 0x2E80 else 1.0 for ch in text) * (cell.font.size or 11) / 11
            wide = widths.get(cell.column, s.sheet_format.defaultColWidth or 8.4)
            n += 1
            if need > wide + 0.7:
                bad.append(f"{cell.coordinate}(너비 {wide:.0f}, 글 {need:.0f})")
    return tell(bad, n)


def dressed(p: Paper) -> tuple[bool, str]:
    """금액에 천 단위와 원화, 비율에 퍼센트."""
    r, c = p.heads(X.BOARD, POINTS[:1])
    forms = [form(p, X.BOARD, r + 1, c + i) for i in range(5)]
    bad = [POINTS[i] for i, f in enumerate(forms) if (("%" not in f) if i > 2 else ("#,##0" not in f or not re.search("[₩\\\\원]", f)))]
    return tell(bad, 5)


def titled(p: Paper) -> tuple[bool, str]:
    cell = p.sheet(X.BOARD)["A1"]
    size = cell.font.size or 11
    return bool(cell.value) and size >= 14, f"{str(cell.value)[:30]}, {size:g}pt"


def reddish(shade: tuple[str, str]) -> bool:
    """바탕이나 글자가 빨간 계열인지. 연한 분홍 바탕과 진한 빨강 글자를 모두 넣는다."""
    for x in filter(None, shade):
        h, _, s = colorsys.rgb_to_hls(*(int(x[i : i + 2], 16) / 255 for i in (1, 3, 5)))
        if s >= 0.2 and not 20 < h * 360 < 335:
            return True
    return False


def flagged(p: Paper, later: Later) -> tuple[bool, str]:
    """달성률이 100%에 못 미치는 달만 빨갛게 보이는지. 입력을 바꾼 뒤에도 그래야 조건부 서식이다."""
    r, c = p.heads(X.BOARD, MONTHLY)
    s = p.sheet(X.BOARD)
    covered = {(i, j) for a in s.conditional_formatting for m in a.sqref.ranges for i, j in m.cells}
    if not {(i, c + 3) for i in range(r + 1, r + 13)} <= covered:
        return False, "달성률 칸 열두 개를 덮는 조건부 서식이 없음"
    low = []
    for said, cells in (("", p.values), ("입력을 바꾼 뒤에는 ", later.cells)):
        rates = {i: p.value(X.BOARD, i, c + 3, cells) for i in range(r + 1, r + 13)}
        if bad := [f"{L(c + 3)}{i} {v}" for i, v in rates.items() if not isinstance(v, int | float)]:
            return False, f"달성률이 수가 아님: {', '.join(bad[:3])}"
        wrong = [f"{L(c + 3)}{i}({v:.1%})" for i, v in rates.items() if reddish(cells.shades[s.title][i, c + 3]) != (v < 1)]
        if wrong:
            return False, f"{said}빨간 칸이 맞지 않음: {', '.join(wrong[:3])}"
        low.append(sum(v < 1 for v in rates.values()))
    return True, f"빨간 달 {low[0]}개, 입력을 바꾼 뒤 {low[1]}개"


def apart(p: Paper) -> tuple[bool, str]:
    """차트가 서로 겹치거나 표를 가리지 않는지."""
    boxes = [c["box"] for c in p.charts if c["sheet"] == p.sheet(X.BOARD).title]
    if len(boxes) < 4 or None in boxes:
        return False, f"차트 {len(boxes)}개"
    over = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]  # noqa: E731
    hit = sum(over(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1 :])
    s = p.sheet(X.BOARD)
    hidden = sum(s.cell(r, c).value not in (None, "") for b in boxes for r in range(b[0], b[2]) for c in range(b[1], b[3]))
    return not hit and not hidden, f"겹친 차트 {hit}쌍, 가린 칸 {hidden}개"


# ── 과제마다의 채점 ───────────────────────────────────────────


def e1(t: Sheet, p: Paper, d: X.Data) -> None:
    want = {s.no: s for s in d.clean}

    def count() -> tuple[bool, str]:
        n = len(_listed(p, X.CLEAN, X.HEAD[:3]))
        return n == len(want), f"{n}줄(맞는 수 {len(want)}줄)"

    def right() -> tuple[bool, str]:
        got = Counter(_listed(p, X.CLEAN, X.HEAD[:3]))
        return tell([*(f"{k} 빠짐" for k in want if k not in got), *(f"{k} 남음" for k in got if k not in want), *(f"{k} 중복" for k, n in got.items() if n > 1)], len(want))

    def prices() -> tuple[bool, str]:
        c = p.heads(X.CLEAN, X.HEAD)[1] + X.HEAD.index("판매단가")
        rows = ledger(p)
        return tell([no for no, s in want.items() if no not in rows or not near(p.value(X.CLEAN, rows[no], c), s.price)], len(want))

    def reason(why: str) -> Callable[[], tuple[bool, str]]:
        def look() -> tuple[bool, str]:
            r, c = p.heads(X.BAD, ["주문번호", "제외 사유"])
            s = p.sheet(X.BAD)
            got = Counter(p.value(X.BAD, i, c) for i in range(r + 1, s.max_row + 1) if squeezed(p.value(X.BAD, i, c + 1)) == squeezed(why))
            need = Counter(no for no, x in d.bad if x == why)
            return got == need, f"{sum(got.values())}건(맞는 수 {sum(need.values())}건)" + ("" if got == need else f", 빠짐 {sum((need - got).values())}, 잘못 넣음 {sum((got - need).values())}")

        return look

    def summed() -> tuple[bool, str]:
        s, found = p.sheet(X.SUM), {}
        for row in s.iter_rows(max_row=60, max_col=10):
            for cell in row:
                if isinstance(cell.value, str):
                    found.setdefault(squeezed(cell.value), p.value(X.SUM, cell.row, cell.column + 1))
        need = {"전체": len(d.raw), "정상": len(d.clean), **Counter(why for _, why in d.bad)}
        bad = [k for k, n in need.items() if not any(squeezed(k) in name and near(v, n) for name, v in found.items())]
        return tell(bad, len(need))

    t.see("정리: 정상 거래 수", count)
    t.see("정리: 정상 거래만 남음", right)
    t.see("정리: 옮긴 값이 원본과 같음", lambda: carried(p, d.clean))
    t.see("정리: 판매단가가 모두 수", prices)
    for why in X.REASONS:
        t.see(f"정리: 제외 사유 {why}", reason(why))
    t.see("정리: 정리요약의 건수", summed)


def _listed(p: Paper, sheet: str, heads: list[str]) -> list[Any]:
    """머리글 아래 첫 열에 적힌 것 전부. 도중의 빈칸은 건너뛴다."""
    r, c = p.heads(sheet, heads)
    return [v for i in range(r + 1, p.sheet(sheet).max_row + 1) if (v := p.value(sheet, i, c)) not in (None, "")]


def e2a(t: Sheet, p: Paper, d: X.Data) -> None:
    columns(t, p, d.clean, "수식")
    no_errors(t, p, "수식", lambda: p.heads(X.CLEAN, X.CALC))
    refresh_columns(t, p, d.clean, "수식")

    def forms() -> tuple[bool, str]:
        r, c = p.heads(X.CLEAN, X.CALC)
        got = [form(p, X.CLEAN, r + 1, c + i) for i in range(6)]
        return tell([X.CALC[i] for i, f in enumerate(got) if ("%" not in f if i == 5 else "#,##0" not in f)], 6)

    t.see(f"수식{SOFT}: 천 단위와 퍼센트", forms)


def e2b(t: Sheet, p: Paper, d: X.Data) -> None:
    truth = X.truth(d.clean, d.goals)
    study(t, p, truth, "집계")

    def total() -> tuple[bool, str]:
        rows = p.rows(X.STUDY, ["월", "실매출", "목표 매출", "달성률"])
        c = p.heads(X.STUDY, ["월", "실매출"])[1]
        r = next((r for k, r in rows.items() if squeezed(k) in ("합계", "총계", "계")), 0)
        if not r:
            return False, "합계 줄이 없음"
        got, typed = [p.value(X.STUDY, r, c + i) for i in (1, 2, 3)], [i for i in (1, 2, 3) if not p.formula(X.STUDY, r, c + i)]
        right = near(got[0], truth.net) and near(got[1], sum(truth.goal.values())) and near(got[2], truth.reached, True)
        return right and not typed, f"{got}" + (f", 식이 아닌 칸 {len(typed)}개" if typed else "")

    t.see("집계: 월별 표의 합계 줄", total)
    study_typed(t, p, truth, "수식")
    no_errors(t, p, "수식", lambda: p.sheet(X.STUDY))
    refresh_study(t, p, d.clean, d.goals, "수식")


def e3a(t: Sheet, p: Paper, d: X.Data) -> None:
    board(t, p, X.truth(d.clean, d.goals), "화면")
    t.see("화면: 지표와 표가 모두 식", lambda: board_typed(p))
    t.see("화면: 달성률의 조건부 서식", lambda: flagged(p, stirred(p, d.clean, d.goals)))
    no_errors(t, p, "화면", lambda: p.sheet(X.BOARD))
    refresh_board(t, p, d.clean, d.goals, "화면")
    t.see(f"화면{SOFT}: 보고서 제목", lambda: titled(p))
    t.see(f"화면{SOFT}: 원화와 천 단위, 퍼센트", lambda: dressed(p))
    t.see(f"화면{SOFT}: 잘린 글자가 없음", lambda: fitting(p, X.BOARD))


def e3b(t: Sheet, p: Paper, d: X.Data) -> None:
    chart_checks(t, p, d.clean, d.goals, "화면")

    def here() -> list[dict[str, Any]]:
        return [c for c in p.charts if c["sheet"] == p.sheet(X.BOARD).title]

    def away() -> tuple[bool, str]:
        return tell([c["title"] or "제목 없음" for c in here() if not all(re.match(rf"'?{X.STUDY}'?!", str(s["y"])) for s in c["series"])], len(here()))

    t.see(f"화면{SOFT}: 부탁한 차트만 있음", lambda: (len(here()) == len(CHARTS), f"차트 {len(here())}개"))
    t.see(f"화면{SOFT}: 차트의 자료가 분석 시트에 있음", away)
    t.see(f"화면{SOFT}: 차트가 겹치지 않음", lambda: apart(p))


def e4a(t: Sheet, p: Paper, d: X.Data) -> None:
    sales, goals = d.clean + d.added, X.raised(d.goals)
    truth = X.truth(sales, goals)

    def joined() -> tuple[bool, str]:
        rows, bad = Counter(_listed(p, X.CLEAN, X.HEAD[:3])), []
        bad += [f"{s.no} {'빠짐' if not rows[s.no] else '중복'}" for s in sales if rows[s.no] != 1]
        bad += [f"{k} 남음" for k in rows - Counter(s.no for s in sales)]
        ok, seen = carried(p, d.added)
        return tell(bad, len(sales)) if bad or ok else (False, f"새 거래 {seen}")

    def rebuilt() -> tuple[bool, str]:
        """처음부터 다시 만들지 않았는지. 있던 시트, 거래의 자리, 이름표, 식, 차트가 그 자리에 남아 있어야 한다. 보고서 제목은 다듬어도 된다.

        식은 범위를 넓히느라 바뀌므로 글이 같은지는 보지 않는다. 식으로 남았는지와, 값과 따라 바뀌는지(다른 항목)를 본다.
        저장된 파일만으로는 지웠다가 똑같이 다시 만든 것을 알 수 없어, 시트를 지운 일은 작업 기록에서 본다.
        """
        if not any(s.no in ledger(p) for s in d.added):
            return False, "새 거래가 없어 고친 보고서가 아님"
        have = {s.title for s in p.book.worksheets}
        lost = [f"‘{s.title}’ 시트가 없음" for s in p.before.worksheets if s.title not in have]
        lost += [f"‘{s.title}’ 시트를 지우고 다시 만듦" for s in p.before.worksheets if s.title in p.removed & have]
        for s in p.before.worksheets:
            if s.title not in have or s.title not in (X.CLEAN, X.STUDY, X.BOARD):
                continue
            now = p.sheet(s.title)
            for row in s.iter_rows(max_col=1 if s.title == X.CLEAN else None):
                for c in row:
                    if c.value is None or (s.title, c.coordinate) == (X.BOARD, "A1"):
                        continue
                    if written(c.value):
                        lost += [] if p.formula(s.title, c.row, c.column) else [f"{s.title}!{c.coordinate}이(가) 식이 아님"]
                    elif not _equal(plain(c.value), plain(now[c.coordinate].value)):
                        lost.append(f"{s.title}!{c.coordinate}이(가) {str(c.value)[:20]}에서 {str(now[c.coordinate].value)[:20]}(으)로 바뀜")
        charts = Counter((c["sheet"], squeezed(c["title"]), c["kind"]) for c in p.charts)
        lost += [f"차트 {c['title']}이(가) 없음" for c in _charts(p.before) if not charts[c["sheet"], squeezed(c["title"]), c["kind"]]]
        return not lost, f"시트 {len(p.before.worksheets)}개와 차트 {len(_charts(p.before))}개, 이름표와 식이 제자리에 있음" if not lost else f"{len(lost)}곳: {', '.join(lost[:3])}"

    def dressed_still() -> tuple[bool, str]:
        lost, n = [], 0
        for name in (X.STUDY, X.BOARD):
            now = p.sheet(name)
            for row in p.sheet(name, p.before).iter_rows():
                for c in row:
                    if c.value is not None:
                        n += 1
                        x = now[c.coordinate]
                        same = c.number_format == x.number_format and bool(c.font.bold) == bool(x.font.bold) and bool(c.fill.fill_type) == bool(x.fill.fill_type)
                        lost += [] if same else [f"{name}!{c.coordinate}"]
        return tell(lost, n)

    t.see("수정: 새 거래를 이어 붙임", joined)
    columns(t, p, sales, "수정")
    t.see("수정: 4분기 목표를 15% 올림", lambda: _goals(p, goals))
    study(t, p, truth, "수정")
    board(t, p, truth, "수정")
    t.see("수정: 있던 보고서를 고쳐 씀", rebuilt)
    chart_checks(t, p, sales, goals, "수정")
    no_errors(t, p, "수정", lambda: _made(any(s.no in ledger(p) for s in d.added), "새 거래가 없음"))
    refresh_study(t, p, sales, goals, "수정")
    refresh_board(t, p, sales, goals, "수정")
    t.see(f"수정{SOFT}: 있던 서식이 남아 있음", dressed_still)


def _made(yes: bool, why: str) -> None:
    if not yes:
        raise Missing(why)


def _goals(p: Paper, goals: list[list[Any]]) -> tuple[bool, str]:
    r, c = p.heads(X.GOALS, ["월", "부서", "목표 매출"])
    bad = []
    for i, (m, dept, goal, profit) in enumerate(goals, r + 1):
        got = [p.value(X.GOALS, i, c + j) for j in range(4)]
        if got[:2] != [m, dept] or not near(got[2], goal) or not near(got[3], profit):
            bad.append(f"{m}월 {dept} {got[2]}")
    return tell(bad, len(goals))


COMPARE = ["상품명", "3분기 실매출", "4분기 실매출", "증감액"]


def quarters(sales: list[X.Sale]) -> dict[str, list[float]]:
    """상품 → [3분기, 4분기, 증감액]."""
    by: dict[tuple[str, int], float] = defaultdict(float)
    for s in sales:
        by[s.product, (s.day.month - 1) // 3 + 1] += s.net
    return {x[1]: [by[x[1], 3], by[x[1], 4], by[x[1], 4] - by[x[1], 3]] for x in X.PRODUCTS}


def fallen(sales: list[X.Sale]) -> set[str]:
    """가장 많이 감소한 상품. 감소액이 1원 안으로 같으면 어느 쪽을 답해도 맞다. 줄어든 상품이 없으면 빈 묶음이다."""
    change = {k: v[2] for k, v in quarters(sales).items()}
    least = min(change.values())
    return {k for k, v in change.items() if v < 0 and v - least <= 1}


def tilted(sales: list[X.Sale]) -> list[tuple[str, list[X.Sale]]]:
    """답이 다른 상품이 되도록 수량을 바꾼 자료들. 표의 맨 뒤, 맨 앞, 가운데의 상품이 차례로 답이 된다.

    마지막에는 원래 답이던 상품의 4분기도 늘려, 두 분기를 모두 보는 식인지 가린다.
    """

    def sell(rows: list[X.Sale], product: str, quarter: int, more: float) -> list[X.Sale]:
        """그 분기의 거래 한 건의 수량을 늘려 그 상품의 매출을 more 넘게 늘린다."""
        its = [s for s in rows if s.product == product and (s.day.month - 1) // 3 + 1 == quarter]
        if not its:
            return rows
        big = max(its, key=lambda s: s.price * (1 - s.off))
        n = math.ceil(more / (big.price * (1 - big.off)))
        return [replace(s, count=s.count + n) if s is big else s for s in rows]

    names, change = [x[1] for x in X.PRODUCTS], {k: v[2] for k, v in quarters(sales).items()}
    first, sold = min(fallen(sales)), {s.product for s in sales if s.day.month in (7, 8, 9)}
    out = []
    for order in (names[::-1], names, names[5:] + names[:5]):
        to = next(k for k in order if k != first and k in sold)
        out.append((f"{to}의 3분기 수량을 늘림", sell(sales, to, 3, change[to] - 1.5 * change[first])))
    said, rows = out.pop()
    return [*out, (f"{said[:-7]} 수량과 {first}의 4분기 수량을 늘림", sell(rows, first, 4, -2 * change[first]))]


def shift(p: Paper, sales: list[X.Sale], now: list[X.Sale]) -> Cells:
    """바뀐 수량을 사본에 넣고 다시 셈한다."""
    rows, c = ledger(p), p.heads(X.CLEAN, X.HEAD)[1] + X.HEAD.index("판매수량")
    turned = [b for a, b in zip(sales, now, strict=True) if a.count != b.count]
    if lost := [s.no for s in turned if s.no not in rows]:
        raise Missing(f"{lost[0]} 줄이 없어 입력을 바꿔 보지 못함")
    return p.after([(p.sheet(X.CLEAN).title, f"{L(c)}{rows[s.no]}", s.count) for s in turned])


def far(a: str, b: str) -> bool:
    """눈으로 갈리는 색인지. 칠하지 않은 칸은 흰색이다."""
    x, y = ([int((v or "#FFFFFF")[i : i + 2], 16) for i in (1, 3, 5)] for v in (a, b))
    return max(abs(i - j) for i, j in zip(x, y, strict=True)) >= 10


def e4b(t: Sheet, p: Paper, d: X.Data) -> None:
    sales = d.clean + d.added
    want, answers, others = quarters(sales), fallen(sales), tilted(sales)

    def typed() -> tuple[bool, str]:
        _, c = p.heads(X.DIFF, COMPARE)
        rows = p.rows(X.DIFF, COMPARE)
        if bad := [f"{k} {COMPARE[i]}" for k in want for i in (1, 2, 3) if k not in rows or not p.formula(X.DIFF, rows[k], c + i)]:
            return tell(bad, len(want) * 3)
        said, now = others[0]
        return follows(read(p, X.DIFF, COMPARE, want), read(p, X.DIFF, COMPARE, quarters(now), shift(p, sales, now)), said)

    def named() -> tuple[bool, str]:
        """식으로 찾았는지. 답이 바뀌도록 입력을 세 가지로 바꿔 그때마다 새 답을 내는지 본다. 어떤 함수를 썼는지는 가리지 않는다."""
        r, c = p.heads(X.DIFF, ["가장 많이 감소한 상품"])
        got = p.value(X.DIFF, r + 1, c)
        if not p.formula(X.DIFF, r + 1, c):
            return False, f"{got}. 자료를 보는 식이 아님"
        if got not in answers:
            return False, f"{got}"
        for said, now in others:
            if (new := p.value(X.DIFF, r + 1, c, shift(p, sales, now))) not in fallen(now):
                return False, f"{got}. {said} 뒤에는 틀림({new})"
        return True, f"{got}. 입력을 {len(others)}가지로 바꿔도 맞음"

    def marked() -> tuple[bool, str]:
        """화면에 보이는 바탕색으로 본다. 그 상품의 줄은 네 칸이 모두 칠해져 있고 다른 줄과 색이 달라야 한다.

        다른 상품이 따로 눈에 띄면 안 된다. 여러 줄이 같은 색인 줄무늬는 눈에 띄는 것으로 치지 않는다.
        ‘변경비교’는 이 과제에서 만드는 시트라 받은 파일에 있던 디자인과 섞이지 않는다.
        """
        rows, (_, c) = p.rows(X.DIFF, COMPARE), p.heads(X.DIFF, COMPARE)
        shades = p.values.shades.get(p.sheet(X.DIFF).title, {})
        fill = {k: [shades.get((r, c + i), ("", ""))[0] for i in range(4)] for k, r in rows.items() if k in want}
        painted = {k: sum(far(x, "") for x in v) for k, v in fill.items()}
        lit = {k for k, v in fill.items() if painted[k] == 4 and all(far(a, b) for o, w in fill.items() if o != k for a, b in zip(v, w, strict=True))}
        if len(lit) == 1 and lit <= answers:
            return True, f"{next(iter(lit))}의 줄 {fill[next(iter(lit))][0]}"
        some = ", ".join(f"{k} {n}칸" for k, n in painted.items() if n)
        return False, f"눈에 띄는 줄: {', '.join(sorted(lit)) or '없음'}. 칠한 칸: {some[:120] or '없음'}"

    t.see("수정: 상품 12개의 분기 비교", lambda: tell(table(p, X.DIFF, COMPARE, want), len(want) * 3))
    t.see("수정: 비교표가 모두 식", typed)
    t.see("수정: 가장 많이 감소한 상품", named)
    t.see("수정: 그 상품을 눈에 띄게 표시", marked)
    no_errors(t, p, "수정", lambda: p.sheet(X.DIFF))


def e5(t: Sheet, p: Paper, d: X.Data) -> None:
    """고장마다 그 칸이 지금도, 입력을 바꾼 뒤에도 맞는지 본다.

    다른 고장이 남아 있어도 이 고장을 고친 것은 고친 것이다. 그래서 다른 칸에서 가져오는 값은 정답이 아니라 이 파일의 그 칸과 견준다.
    """
    truth, right, broken = X.truth(d.clean, d.goals), calculated(d.clean), X.flaws(d)
    no = {i + 2: s.no for i, s in enumerate(d.clean)}

    def honest(sheet: str, r: int, c: int) -> str:
        """식이 살아 있고 오류를 가리는 함수로 덮지 않았으면 빈 글."""
        if not p.formula(sheet, r, c):
            return f"{L(c)}{r}이(가) 식이 아님"
        return f"{L(c)}{r}의 오류를 가림" if HIDES.search(written(p.sheet(sheet).cell(r, c).value)) else ""

    def spots(f: X.Flaw) -> list[tuple[str, int, int, Callable[[Later | None], tuple[float, bool]]]]:
        """고장 난 칸마다 (시트, 줄, 열, 있어야 할 값과 비율인지). 표가 옮겨졌어도 이름으로 찾는다."""
        out: list[tuple[str, int, int, Callable[[Later | None], tuple[float, bool]]]] = []
        if f.name in ("합계 범위가 짧음", "다른 달의 목표를 참조"):
            head, m = "실매출" if f.name.startswith("합계") else "목표 매출", int(f.where[0][1:]) - 2
            r = {_month(k): r for k, r in p.rows(X.STUDY, MONTHLY).items()}.get(m)
            _made(bool(r), f"{m}월 줄이 없음")
            days, net = p.heads(X.CLEAN, X.HEAD)[1] + 1, p.heads(X.CLEAN, X.CALC)[1] + 2

            def month(later: Later | None) -> tuple[float, bool]:
                if head == "목표 매출":
                    return (later.truth if later else truth).goal[m], False
                among = later.cells if later else None
                mine = [r for r in ledger(p).values() if isinstance(v := p.value(X.CLEAN, r, days, among), dt.date) and v.month == m]
                return math.fsum(v for r in mine if isinstance(v := p.value(X.CLEAN, r, net, among), int | float)), False

            out.append((X.STUDY, r or 0, p.heads(X.STUDY, MONTHLY)[1] + MONTHLY.index(head), month))
        elif f.name == "고정하지 않은 참조":
            heads = ["지역", "실매출", "비중"]
            c, rows = p.heads(X.STUDY, heads)[1], p.rows(X.STUDY, heads)
            for k in truth.region:
                _made(k in rows, f"{k} 줄이 없음")

            def share(k: str) -> Callable[[Later | None], tuple[float, bool]]:
                def look(later: Later | None) -> tuple[float, bool]:
                    of = {x: p.value(X.STUDY, rows[x], c + 1, later.cells if later else None) for x in truth.region}
                    _made(all(isinstance(v, int | float) for v in of.values()) and sum(of.values()) > 0, "지역별 실매출이 수가 아님")
                    return of[k] / sum(of.values()), True

                return look

            out += [(X.STUDY, rows[k], c + 2, share(k)) for k in truth.region]
        elif f.name == "사라진 참조":
            r, c = p.heads(X.BOARD, POINTS[:1])
            rows, of = p.rows(X.STUDY, MONTHLY), p.heads(X.STUDY, MONTHLY)[1]
            total = next((r for k, r in rows.items() if squeezed(k) in ("합계", "총계", "계")), 0)

            def reach(later: Later | None) -> tuple[float, bool]:
                a, b = (p.value(X.STUDY, total, of + i, later.cells if later else None) for i in (1, 2))
                _made(isinstance(a, int | float) and isinstance(b, int | float) and b != 0, "월별 표의 합계가 수가 아님")
                return a / b, True

            out.append((X.BOARD, r + 1, c + 4, reach))
        else:
            rows, c = ledger(p), p.heads(X.CLEAN, X.CALC)[1]

            def line(order: str, i: int) -> Callable[[Later | None], tuple[float, bool]]:
                return lambda later: ((later.lines if later else right)[order][i], i == 5)

            for at in f.where:
                i, order = "NOPQRS".index(at[0]), no[int(at[1:])]
                _made(order in rows, f"{order} 줄이 없음")
                out.append((X.CLEAN, rows[order], c + i, line(order, i)))
        return out

    def fixed(f: X.Flaw) -> Callable[[], tuple[bool, str]]:
        def look() -> tuple[bool, str]:
            if f.name == "잘못 적힌 상품코드":
                order, code = broken.wrong_code
                got = p.value(X.CLEAN, ledger(p).get(order, 0) or 1, p.heads(X.CLEAN, X.HEAD)[1] + X.HEAD.index("상품코드"))
                return got == code, f"{order}의 상품코드 {got}"
            if f.name == "차트의 범위가 짧음":
                return drawn(p, "월별 매출 추이", *((_months(p, among), among) for among in (None, stirred(p, d.clean, d.goals).cells)))
            bad = []
            for sheet, r, c, wanted in spots(f):
                if why := honest(sheet, r, c):
                    bad.append(why)
                    continue
                for later in (None, stirred(p, d.clean, d.goals)):
                    want, ratio = wanted(later)
                    if not near(got := p.value(sheet, r, c, later.cells if later else None), want, ratio):
                        bad.append(f"{L(c)}{r} {got}" + (" 입력을 바꾸면 틀림" if later else ""))
                        break
            return not bad, "고쳐짐" if not bad else ", ".join(bad[:3])

        return look

    for f in broken.flaws:
        t.see(f"복구: {f.name}", fixed(f))

    def whole() -> tuple[bool, str]:
        """고치다가 멀쩡하던 곳을 망가뜨리지 않았는지. 있던 식은 식으로 남고, 표와 지표가 모두 맞고, 입력을 바꿔도 맞아야 한다."""
        later, bad, n = stirred(p, d.clean, d.goals), [], 0
        for what, cells, x, y in (("", None, truth, right), ("입력을 바꾸면 ", later.cells, later.truth, later.lines)):
            seen = lines(p, y, cells) | studied(p, x, cells) | boarded(p, x, cells)
            bad += [f"{what}{k} {got}" for k, (ok, got) in seen.items() if not ok]
            n = len(seen)
        full = len(d.clean) * 6 + sum(len(v) for _, w in tables(truth).values() for v in w.values()) + len(POINTS) + len(X.STAFF) + 36
        bad += [f"표나 지표 {full - n}칸이 없음"] if n < full else []
        bad += [
            f"{s.title}!{c.coordinate}이(가) 식이 아님" for s in p.before.worksheets if s.title in (X.STUDY, X.BOARD)
            for row in s.iter_rows() for c in row if written(c.value) and not p.formula(s.title, c.row, c.column)
        ]  # fmt: skip
        return not bad, f"{full}칸이 모두 맞음" if not bad else f"{len(bad)}곳: {', '.join(bad[:3])}"

    def noted() -> tuple[bool, str]:
        """고친 시트와 칸을 적었는지. 넣은 오류 여덟 가지의 자리가 하나씩은 나와야 한다."""
        s = p.sheet(X.FIXES)
        said = " ".join(str(c.value) for row in s.iter_rows(max_row=200, max_col=12) for c in row if c.value is not None).upper().replace("$", "")
        marks = [f.where if f.sheet != X.BOARD or f.where[0] == "E4" else ("차트",) for f in broken.flaws]
        missing = [f.name for f, m in zip(broken.flaws, marks, strict=True) if not any(re.search(rf"(?<![A-Z]){re.escape(x)}(?!\d)", said) for x in m)]
        return not missing, "여덟 가지를 모두 적음" if not missing else f"적지 않음: {', '.join(missing)}"

    t.see("복구: 고친 뒤의 표와 지표가 모두 맞음", whole)
    t.see("복구: 수정내역을 남김", noted)
    no_errors(t, p, "복구", lambda: p.sheet(X.BOARD))


def _months(p: Paper, among: Cells | None) -> Points:
    """분석 시트의 월별 실매출. 고장 난 다른 칸 때문에 차트까지 틀렸다고 하지 않으려고 정답 대신 쓴다."""
    c, rows = p.heads(X.STUDY, MONTHLY)[1], {_month(k): r for k, r in p.rows(X.STUDY, MONTHLY).items()}
    got = {m: p.value(X.STUDY, rows[m], c + 1, among) if m in rows else None for m in range(1, 13)}
    _made(all(isinstance(v, int | float) for v in got.values()), "분석 시트의 월별 실매출이 수가 아님")
    return {"실매출": got}


GRADERS: dict[str, Callable[[Sheet, Paper, X.Data], None]] = {"E1": e1, "E2A": e2a, "E2B": e2b, "E3A": e3a, "E3B": e3b, "E4A": e4a, "E4B": e4b, "E5": e5}


def shaded(p: Paper, task: str) -> list[tuple[str, str]]:
    """채점에 색이 필요한 자리."""
    try:
        if task == "E3A":
            r, c = p.heads(X.BOARD, MONTHLY)
            return [(p.sheet(X.BOARD).title, f"{L(c + 3)}{r + 1}:{L(c + 3)}{r + 12}")]
        if task == "E4B":
            r, c = p.heads(X.DIFF, COMPARE)
            return [(p.sheet(X.DIFF).title, f"{L(c)}{r + 1}:{L(c + 3)}{r + 30}")]
    except Missing:  # 표가 없으면 볼 색도 없다
        pass
    return []


def grade(task: str, d: X.Data, folder: Path, name: str, given: str, was: str | None, recalc: Recalc, removed: Iterable[str] = ()) -> list[Check]:
    """과제 하나의 항목 전부. name 은 저장하라고 한 이름, given 은 시작할 때 있던 파일, was 는 그때의 지문, removed 는 모델이 지운 시트."""
    t, p = Sheet(), Paper(folder / name, recalc, folder / given, removed)
    p.look = shaded(p, task)
    kept(t, p, d, folder, given, was, task)
    GRADERS[task](t, p, d)
    return t.checks


def points_of(done: dict[str, list[list[Any]]]) -> dict[str, tuple[float, int, int]]:
    """과제(번호)마다의 항목을 갈래마다 모아 (점수, 잰 과제 수, 재야 할 과제 수)로. 하나도 재지 못한 갈래는 0점이 아니라 빠진다.

    점수는 갈래의 배점에 맞은 항목의 비율을 곱한 것이다. 비율은 과제마다 따로 내어 고르게 평균한다. 항목이 많은 과제가
    갈래의 점수를 차지하지 않게 하려는 것이다. 결과 파일을 남기지 않은 과제는 원본이 그대로여도 0으로 친다.
    덜 잰 갈래의 점수는 잰 과제 안에서의 비율이라 합계에 넣지 않는다.
    """
    seen: dict[str, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for task, checks in done.items():
        lost = any(name == SAVED and not ok for name, ok, _ in checks)
        for name, ok, _ in checks:
            seen[name.split(":")[0].replace(SOFT, "")][task].append(ok and not lost)
    return {k: (round(points * sum(sum(x) / len(x) for x in v.values()) / len(v), 1), len(done.keys() & set(WHERE[k])), len(WHERE[k])) for k, (_, points) in AREAS.items() if (v := seen.get(k))}
