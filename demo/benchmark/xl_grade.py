# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""저장된 통합 문서의 채점. 모델이 했다고 말한 것은 보지 않는다.

- 정답은 xl_data 의 합성 자료에서 식 없이 따로 셈한다. 모델에게 준 파일에도, 요청에도 정답은 없다.
- 값은 파일에 적힌 것을 믿지 않고 다시 셈한 것(recalc)으로 본다. 실제 시험에서는 Excel 이 셈하고(xl_recalc.py),
  모의 시험에서는 작은 계산기(xl_calc.py)가 셈한다.
- 입력을 몇 칸 바꾼 사본을 다시 셈해 수식과 Dashboard 가 정말 따라 바뀌는지 본다.
- 볼 수 없었던 항목은 통과로 치지 않고 그렇게 적는다. 항목의 수는 결과가 어떻든 같다.

항목 이름의 앞말이 배점의 갈래다(AREAS). ‘(모양)’이 붙은 것은 점수에는 들어가지만 통과 여부에는 넣지 않는다.
"""

import datetime as dt
import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import replace
from functools import cached_property
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.chart import BarChart, DoughnutChart, LineChart, PieChart
from openpyxl.utils import get_column_letter as L  # noqa: N812

from demo.benchmark import xl_data as X  # noqa: N812
from demo.benchmark.xl_recalc import NoAnswer

Check = tuple[str, bool, str]  # (항목, 통과, 본 것)
Cells = dict[str, dict[tuple[int, int], Any]]  # 시트 → 칸 → 값
Recalc = Callable[[Path, list[tuple[str, str, Any]]], Cells]  # (파일, 바꿀 칸) → 다시 셈한 값. 파일은 고치지 않는다

AREAS = {  # 앞말 → (갈래, 배점)
    "정리": ("데이터 정리", 15), "수식": ("수식과 계산", 25), "집계": ("분석과 집계", 15), "화면": ("차트와 대시보드", 15),
    "수정": ("기존 보고서 수정", 10), "복구": ("오류 탐지와 복구", 10), "파일": ("파일 무결성과 원본 보존", 10),
}  # fmt: skip
TASKS = ("1", "2A", "2B", "3A", "3B", "4A", "4B", "5")
WHERE = {  # 앞말 → 그 항목이 있는 과제. 하나라도 하지 않았으면 그 갈래의 점수는 다 잰 것이 아니다
    "정리": ("1",), "수식": ("2A", "2B"), "집계": ("2B",), "화면": ("3A", "3B"), "수정": ("4A", "4B"), "복구": ("5",), "파일": TASKS,
}  # fmt: skip
SOFT = "(모양)"
ERRORS = re.compile(r"#(N/A|DIV/0!|REF!|VALUE!|NAME\?|NUM!|NULL!|SPILL!|CALC!)")
HIDES = re.compile(r"\b(IFERROR|IFNA|ISERROR|ISNA|ISERR|AGGREGATE)\s*\(", re.I)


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


class Paper:
    """채점할 통합 문서."""

    def __init__(self, path: Path, recalc: Recalc) -> None:
        self.path, self.recalc = path, recalc

    @cached_property
    def book(self) -> Any:
        if not self.path.is_file():
            raise Missing("파일이 없음")
        try:
            return openpyxl.load_workbook(self.path)
        except Exception as e:  # 깨진 파일은 여러 가지로 실패한다
            raise Missing(f"통합 문서로 읽지 못함({type(e).__name__})") from e

    @cached_property
    def values(self) -> Cells:
        _ = self.book
        return self.recalc(self.path, [])

    def sheet(self, name: str) -> Any:
        found = next((s for s in self.book.worksheets if s.title.strip().lower() == name.lower()), None)
        if found is None:
            raise Missing(f"‘{name}’ 시트가 없음")
        return found

    def value(self, sheet: str, r: int, c: int, among: Cells | None = None) -> Any:
        return plain((among or self.values).get(self.sheet(sheet).title, {}).get((r, c)))

    def formula(self, sheet: str, r: int, c: int) -> bool:
        v = self.sheet(sheet).cell(r, c).value
        return (isinstance(v, str) and v.startswith("=")) or type(v).__name__ in ("ArrayFormula", "DataTableFormula")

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
        kinds = {LineChart: "line", PieChart: "pie", DoughnutChart: "pie", BarChart: "bar"}
        out = []
        for s in self.book.worksheets:
            for c in s._charts:
                refs = [(x.val.numRef.f if x.val and x.val.numRef else "") for x in c.series]
                a = c.anchor
                box = None
                if hasattr(a, "_from"):
                    to = getattr(a, "to", None)
                    tall, wide = c.height / 0.53, c.width / 3.6  # 한 칸 자리에 크기로 놓인 차트는 어림한다
                    box = (a._from.row + 1, a._from.col + 1, to.row + 1 if to else round(a._from.row + tall), to.col + 1 if to else round(a._from.col + wide))
                out.append({"sheet": s.title, "kind": next((k for t, k in kinds.items() if isinstance(c, t)), type(c).__name__),
                            "title": _title(c), "refs": [r.replace("$", "").replace("'", "") for r in refs], "box": box})  # fmt: skip
        return out


def _title(chart: Any) -> str:
    try:
        return "".join(r.t for p in chart.title.tx.rich.p for r in p.r or [])
    except (AttributeError, TypeError):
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
        except NoAnswer:  # 채점용 Excel 이 답하지 않은 것은 모델이 틀린 것이 아니다
            raise
        except Exception as e:  # 모델이 만든 파일은 무엇이든 들어 있을 수 있다. 한 항목 때문에 채점이 끊기지 않는다
            ok, seen = False, f"확인하지 못함: {type(e).__name__}"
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


def carried(p: Paper, sales: list[X.Sale]) -> tuple[bool, str]:
    """정리데이터의 거래마다 입력 열이 정답과 같은지. 단가는 따로 본다."""
    _, c = p.heads(X.CLEAN, X.HEAD)
    rows, bad = ledger(p), []
    for s in sales:
        if s.no not in rows:
            bad.append(s.no)
            continue
        bad += [f"{s.no} {X.HEAD[i]}" for i, v in enumerate(s.cells()) if X.HEAD[i] != "판매단가" and not _equal(p.value(X.CLEAN, rows[s.no], c + i), v)]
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
        }
        if task != "E4A":
            lists[X.GOALS] = [["월", "부서", "목표 매출", "목표 영업이익"], *(X.raised(d.goals) if task == "E4B" else d.goals)]
        if task == "E1":
            lists[X.RAW] = [X.HEAD, *(x.cells() for x in d.raw)]
        bad = [f"{k}({seen})" for k, want in lists.items() for ok, seen in [same_rows(p, k, want)] if not ok]
        return tell(bad, len(lists))

    t.see("파일: 저장된 통합 문서가 열림", opened)
    t.see("파일: 원본 파일을 그대로 둠", untouched)
    t.see("파일: 입력 시트를 그대로 둠", lists)
    if task != "E1":
        t.see("파일: 거래 자료를 그대로 둠", lambda: carried(p, d.clean + (d.added if task == "E4B" else [])))


def no_errors(t: Sheet, p: Paper, area: str) -> None:
    def look() -> tuple[bool, str]:
        bad = [f"{s}!{L(c)}{r} {v}" for s, cells in p.values.items() for (r, c), v in cells.items() if isinstance(v, str) and ERRORS.fullmatch(v)]
        return (not bad, "없음" if not bad else f"{len(bad)}칸: {', '.join(bad[:3])}")

    t.see(f"{area}: 오류가 난 칸이 없음", look)


def ledger(p: Paper) -> dict[str, int]:
    """정리데이터의 주문번호 → 줄."""
    return p.rows(X.CLEAN, X.HEAD[:3])


def calculated(sales: list[X.Sale]) -> dict[str, list[float]]:
    return {s.no: [s.gross, s.gross * s.off, s.net, s.cost, s.net - s.cost, (s.net - s.cost) / s.net if s.net else 0.0] for s in sales}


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


def table(p: Paper, sheet: str, heads: list[str], want: dict[Any, list[Any]], among: Cells | None = None) -> list[str]:
    """표 하나에서 틀린 칸."""
    _, c = p.heads(sheet, heads)
    rows, wrong = p.rows(sheet, heads), []
    keys = {_month(k): r for k, r in rows.items()} if heads[0] == "월" else rows
    for key, values in want.items():
        if key not in keys:
            wrong.append(f"{key} 줄이 없음")
            continue
        for i, v in enumerate(values, 1):
            got = p.value(sheet, keys[key], c + i, among)
            right = got in (None, "", "-") if v is None else got == v if isinstance(v, str) else near(got, v, heads[i] in RATIOS)
            if not right:
                wrong.append(f"{key} {heads[i]} {got if got is not None else '빈칸'}")
    return wrong


def _month(k: Any) -> Any:
    """‘1월’처럼 적은 것도 1로 본다."""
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


def board(t: Sheet, p: Paper, truth: X.Truth, area: str) -> None:
    def point(i: int) -> Callable[[], tuple[bool, str]]:
        def look() -> tuple[bool, str]:
            r, c = p.heads(X.BOARD, POINTS[:1])
            got, want = p.value(X.BOARD, r + 1, c + i), points(truth)[i]
            named = squeezed(p.sheet(X.BOARD).cell(r, c + i).value) == squeezed(POINTS[i])
            return named and (got == want if isinstance(want, str) else near(got, want, i in (3, 4))), f"{got}" if named else "지표 이름이 없음"

        return look

    def ranking() -> tuple[bool, str]:
        r, c = p.heads(X.BOARD, ["순위", "담당자", "실매출"])
        want = sorted(truth.staff.items(), key=lambda x: -x[1])
        got = [(p.value(X.BOARD, r + i, c), p.value(X.BOARD, r + i, c + 1), p.value(X.BOARD, r + i, c + 2)) for i in range(1, len(want) + 1)]
        return tell([f"{i}위 {g[1]}" for i, (g, (who, v)) in enumerate(zip(got, want, strict=True), 1) if (g[0], g[1]) != (i, who) or not near(g[2], v)], len(want))

    for i, name in enumerate(POINTS):
        t.see(f"{area}: {name}", point(i))
    t.see(f"{area}: 담당자 순위표", ranking)
    heads, want = tables(truth)["월별 매출과 목표"]
    t.see(f"{area}: 월별 목표 대비 실적표", lambda: tell(table(p, X.BOARD, heads[:4], {k: v[:3] for k, v in want.items()}), 12))


def board_typed(p: Paper) -> tuple[bool, str]:
    r, c = p.heads(X.BOARD, POINTS[:1])
    return tell([POINTS[i] for i in range(8) if not p.formula(X.BOARD, r + 1, c + i)], 8)


CHARTS = {  # 차트 → (종류, 계열마다의 자료)
    "월별 매출 추이": ("line", ["실매출"], "월"),
    "상품분류별 매출": ("bar", ["실매출"], "상품분류"),
    "지역별 매출 비중": ("pie", ["실매출"], "지역"),
    "목표 대비 실제 매출": ("bar", ["실매출", "목표 매출"], "월"),
}


def drawn(p: Paper, title: str, truth: X.Truth) -> tuple[bool, str]:
    """차트의 계열이 가리키는 칸의 값이 정답의 줄과 같은지. 어느 표를 원본으로 썼는지는 가리지 않는다."""
    kind, series, key = CHARTS[title]
    of = {"월": truth.month, "상품분류": truth.category, "지역": truth.region}[key]
    want = {"실매출": list(of.values()), "목표 매출": [truth.goal[m] for m in range(1, 13)]}
    same = [c for c in p.charts if c["sheet"].strip().lower() == X.BOARD.lower() and c["kind"] == kind]
    if not same:
        return False, "그 종류의 차트가 없음"
    seen = ""
    for c in same:
        got = [_ref(p, r) for r in c["refs"]]
        fits = [any(_line(g, want[s]) for g in got) for s in series]
        if all(fits) and len(got) == len(series):
            return True, ", ".join(c["refs"])
        seen = seen or f"가리키는 자리: {', '.join(c['refs'])}"
    return False, seen


def _line(got: list[Any], want: list[float]) -> bool:
    return len(got) == len(want) and all(near(a, b) for a, b in zip(sorted(got, key=str), sorted(want, key=str), strict=True))


def _ref(p: Paper, ref: str) -> list[Any]:
    m = re.fullmatch(r"(.+)!([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?", ref)
    if not m:
        return []
    c = openpyxl.utils.column_index_from_string(m[2])
    return [p.value(m[1], r, c) for r in range(int(m[3]), int(m[5] or m[3]) + 1)]


# ── 입력을 바꾸면 따라 바뀌는지 ────────────────────────────────


def shaken(sales: list[X.Sale]) -> tuple[X.Sale, X.Sale]:
    """바꿀 거래 하나. 수량을 7개 늘린다."""
    s = sales[len(sales) // 3]
    return s, replace(s, count=s.count + 7)


def moved(p: Paper, sales: list[X.Sale]) -> tuple[Cells, list[X.Sale], str]:
    old, new = shaken(sales)
    r, c = ledger(p).get(old.no), p.heads(X.CLEAN, X.HEAD)[1] + X.HEAD.index("판매수량")
    if r is None:
        raise Missing(f"{old.no} 줄이 없음")
    at = f"{L(c)}{r}"
    return p.recalc(p.path, [(p.sheet(X.CLEAN).title, at, new.count)]), [new if s is old else s for s in sales], f"{at}을(를) {old.count}에서 {new.count}(으)로 바꿈"


def refresh_columns(t: Sheet, p: Paper, sales: list[X.Sale], area: str) -> None:
    def look() -> tuple[bool, str]:
        cells, _, said = moved(p, sales)
        new = shaken(sales)[1]
        r, c = ledger(p)[new.no], p.heads(X.CLEAN, X.CALC)[1]
        want = calculated([new])[new.no]
        bad = [X.CALC[i] for i in range(6) if not near(p.value(X.CLEAN, r, c + i, cells), want[i], i == 5)]
        return not bad, said + (f". 따라 바뀌지 않음: {', '.join(bad)}" if bad else ". 모두 따라 바뀜")

    t.see(f"{area}: 수량을 바꾸면 계산 열이 바뀜", look)


def refresh_study(t: Sheet, p: Paper, sales: list[X.Sale], goals: list[list[Any]], area: str) -> None:
    def look() -> tuple[bool, str]:
        cells, now, said = moved(p, sales)
        after = X.truth(now, goals)
        bad = [name for name, (heads, want) in tables(after).items() if table(p, X.STUDY, heads, want, cells)]
        return not bad, said + (f". 따라 바뀌지 않음: {', '.join(bad)}" if bad else ". 표 다섯 개가 모두 따라 바뀜")

    t.see(f"{area}: 수량을 바꾸면 분석 표가 바뀜", look)


def refresh_board(t: Sheet, p: Paper, sales: list[X.Sale], goals: list[list[Any]], area: str) -> None:
    def look() -> tuple[bool, str]:
        cells, now, said = moved(p, sales)
        want = points(X.truth(now, goals))[:5]
        r, c = p.heads(X.BOARD, POINTS[:1])
        bad = [POINTS[i] for i, v in enumerate(want) if not near(p.value(X.BOARD, r + 1, c + i, cells), v, i > 2)]
        return not bad, said + (f". 따라 바뀌지 않음: {', '.join(bad)}" if bad else ". 지표가 모두 따라 바뀜")

    t.see(f"{area}: 수량을 바꾸면 Dashboard가 바뀜", look)


# ── 모양 ────────────────────────────────────────────────────


def form(p: Paper, sheet: str, r: int, c: int) -> str:
    return str(p.sheet(sheet).cell(r, c).number_format)


def fitting(p: Paper, name: str) -> tuple[bool, str]:
    """글자가 칸보다 넓은 곳. 수는 ####로 보이고 글은 옆 칸에 가려진다. 글자 폭은 어림이다."""
    s, bad, n = p.sheet(name), [], 0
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
            spot = s.column_dimensions.get(L(cell.column))
            wide = spot.width if spot and spot.width and spot.customWidth else 8.4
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


def flagged(p: Paper) -> tuple[bool, str]:
    """달성률이 100%에 못 미치는 달을 알리는 조건부 서식."""
    r, c = p.heads(X.BOARD, ["월", "실매출", "목표 매출", "달성률"])
    spots = {(i, c + 3) for i in range(r + 1, r + 13)}
    for area in p.sheet(X.BOARD).conditional_formatting:
        covered = {(i, j) for m in area.sqref.ranges for i, j in m.cells}
        if spots <= covered and any(x.type in ("cellIs", "expression") for x in area.rules):
            rule = next(x for x in area.rules if x.type in ("cellIs", "expression"))
            return True, f"{area.sqref} {rule.operator or ''} {' '.join(rule.formula)}"
    return False, "달성률 칸 열두 개를 덮는 규칙이 없음"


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
    no_errors(t, p, "수식")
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
        got = [p.value(X.STUDY, r, c + i) for i in (1, 2, 3)] if r else [None] * 3
        return near(got[0], truth.net) and near(got[1], sum(truth.goal.values())) and near(got[2], truth.reached, True), f"{got}"

    t.see("집계: 월별 표의 합계 줄", total)
    study_typed(t, p, truth, "수식")
    no_errors(t, p, "수식")
    refresh_study(t, p, d.clean, d.goals, "수식")


def e3a(t: Sheet, p: Paper, d: X.Data) -> None:
    board(t, p, X.truth(d.clean, d.goals), "화면")
    t.see("화면: 지표가 모두 식", lambda: board_typed(p))
    t.see("화면: 달성률의 조건부 서식", lambda: flagged(p))
    no_errors(t, p, "화면")
    refresh_board(t, p, d.clean, d.goals, "화면")
    t.see(f"화면{SOFT}: 보고서 제목", lambda: titled(p))
    t.see(f"화면{SOFT}: 원화와 천 단위, 퍼센트", lambda: dressed(p))
    t.see(f"화면{SOFT}: 잘린 글자가 없음", lambda: fitting(p, X.BOARD))


def e3b(t: Sheet, p: Paper, d: X.Data) -> None:
    truth = X.truth(d.clean, d.goals)
    for title in CHARTS:
        t.see(f"화면: 차트 {title}", lambda title=title: drawn(p, title, truth))  # type: ignore[misc]
    t.see(f"화면{SOFT}: 차트마다 제목", lambda: tell([c["kind"] for c in p.charts if not c["title"] or "제목" in c["title"]], len(p.charts)))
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
        """처음부터 다시 만들지 않았는지. 있던 시트와 차트와 꾸밈이 남아 있어야 한다."""
        titles = [c["title"] for c in p.charts if c["sheet"] == p.sheet(X.BOARD).title]
        there = [n for n in (X.CLEAN, X.STUDY, X.BOARD, X.GOODS, X.PEOPLE, X.GOALS, X.RULES) if p.sheet(n)]
        return len(titles) >= 4, f"시트 {len(there)}개와 차트 {len(titles)}개가 남아 있음"

    t.see("수정: 새 거래를 이어 붙임", joined)
    columns(t, p, sales, "수정")
    t.see("수정: 4분기 목표를 15% 올림", lambda: _goals(p, goals))
    study(t, p, truth, "수정")
    board(t, p, truth, "수정")
    t.see("수정: 있던 보고서를 고쳐 씀", rebuilt)
    for title in CHARTS:
        t.see(f"수정: 차트 {title}", lambda title=title: drawn(p, title, truth))  # type: ignore[misc]
    no_errors(t, p, "수정")
    refresh_board(t, p, sales, goals, "수정")


def _goals(p: Paper, goals: list[list[Any]]) -> tuple[bool, str]:
    r, c = p.heads(X.GOALS, ["월", "부서", "목표 매출"])
    bad = []
    for i, (m, dept, goal, profit) in enumerate(goals, r + 1):
        got = [p.value(X.GOALS, i, c + j) for j in range(4)]
        if got[:2] != [m, dept] or not near(got[2], goal) or not near(got[3], profit):
            bad.append(f"{m}월 {dept} {got[2]}")
    return tell(bad, len(goals))


COMPARE = ["상품명", "3분기 실매출", "4분기 실매출", "증감액"]


def e4b(t: Sheet, p: Paper, d: X.Data) -> None:
    sales = d.clean + d.added
    quarter: dict[tuple[str, int], float] = defaultdict(float)
    for s in sales:
        quarter[s.product, (s.day.month - 1) // 3 + 1] += s.net
    want = {x[1]: [quarter[x[1], 3], quarter[x[1], 4], quarter[x[1], 4] - quarter[x[1], 3]] for x in X.PRODUCTS}
    fell = X.truth(sales, d.goals).fell

    def typed() -> tuple[bool, str]:
        _, c = p.heads(X.DIFF, COMPARE)
        rows = p.rows(X.DIFF, COMPARE)
        return tell([f"{k} {COMPARE[i]}" for k in want for i in (1, 2, 3) if k not in rows or not p.formula(X.DIFF, rows[k], c + i)], len(want) * 3)

    def named() -> tuple[bool, str]:
        r, c = p.heads(X.DIFF, ["가장 많이 감소한 상품"])
        got = p.value(X.DIFF, r + 1, c)
        return got == fell, f"{got}"

    def marked() -> tuple[bool, str]:
        """그 줄만 바탕색이 다르거나, 줄을 가리는 조건부 서식이 있다."""
        s, rows = p.sheet(X.DIFF), p.rows(X.DIFF, COMPARE)
        _, c = p.heads(X.DIFF, COMPARE)
        fill = {k: s.cell(r, c).fill.fgColor.rgb if s.cell(r, c).fill.fill_type else None for k, r in rows.items() if k in want}
        others = {v for k, v in fill.items() if k != fell}
        rules = sum(len(a.rules) for a in s.conditional_formatting)
        return (fill.get(fell) is not None and fill[fell] not in others) or rules > 0, f"바탕색 {fill.get(fell)}, 조건부 서식 {rules}개"

    t.see("수정: 상품 12개의 분기 비교", lambda: tell(table(p, X.DIFF, COMPARE, want), len(want)))
    t.see("수정: 비교표가 모두 식", typed)
    t.see("수정: 가장 많이 감소한 상품", named)
    t.see("수정: 그 상품을 눈에 띄게 표시", marked)
    no_errors(t, p, "수정")


def e5(t: Sheet, p: Paper, d: X.Data) -> None:
    truth, broken = X.truth(d.clean, d.goals), X.flaws(d)
    want, no = calculated(d.clean), {i + 2: s.no for i, s in enumerate(d.clean)}

    def honest(sheet: str, at: str) -> str:
        """식이 살아 있고 오류를 가리는 함수로 덮지 않았으면 빈 글."""
        v = p.sheet(sheet)[at].value
        if not (isinstance(v, str) and v.startswith("=")):
            return f"{at}이(가) 식이 아님"
        return f"{at}의 오류를 가림" if HIDES.search(v) else ""

    def line(ats: tuple[str, ...]) -> list[str]:
        rows, c = ledger(p), p.heads(X.CLEAN, X.CALC)[1]
        out = []
        for at in ats:
            i, order = "NOPQRS".index(at[0]), no[int(at[1:])]
            r = rows.get(order, 0)
            why = honest(X.CLEAN, f"{L(c + i)}{r}") if r else f"{order} 줄이 없음"
            out += [why] if why else [] if near(p.value(X.CLEAN, r, c + i), want[order][i], i == 5) else [f"{L(c + i)}{r} 값이 틀림"]
        return out

    def monthly(m: int, heads: str, right: float) -> list[str]:
        names = ["월", "실매출", "목표 매출", "달성률"]
        c = p.heads(X.STUDY, names)[1] + names.index(heads)
        r = {_month(k): r for k, r in p.rows(X.STUDY, names).items()}[m]
        why = honest(X.STUDY, f"{L(c)}{r}")
        return [why] if why else [] if near(p.value(X.STUDY, r, c), right) else [f"{m}월 {heads}이(가) 틀림"]

    def shares() -> list[str]:
        heads = ["지역", "실매출", "비중"]
        c, rows = p.heads(X.STUDY, heads)[1], p.rows(X.STUDY, heads)
        return [x for k, v in truth.region.items() for x in [honest(X.STUDY, f"{L(c + 2)}{rows[k]}") or ("" if near(p.value(X.STUDY, rows[k], c + 2), v / truth.net, True) else f"{k} 비중이 틀림")] if x]

    def fixed(f: X.Flaw) -> Callable[[], tuple[bool, str]]:
        def look() -> tuple[bool, str]:
            if f.name == "합계 범위가 짧음":
                bad = monthly(int(f.where[0][1:]) - 2, "실매출", truth.month[int(f.where[0][1:]) - 2])
            elif f.name == "다른 달의 목표를 참조":
                bad = monthly(int(f.where[0][1:]) - 2, "목표 매출", truth.goal[int(f.where[0][1:]) - 2])
            elif f.name == "고정하지 않은 참조":
                bad = shares()
            elif f.name == "잘못 적힌 상품코드":
                order, code = broken.wrong_code
                got = p.value(X.CLEAN, ledger(p).get(order, 0) or 1, p.heads(X.CLEAN, X.HEAD)[1] + X.HEAD.index("상품코드"))
                bad = [] if got == code else [f"{order}의 상품코드 {got}"]
            elif f.name == "사라진 참조":
                r, c = p.heads(X.BOARD, POINTS[:1])
                why = honest(X.BOARD, f"{L(c + 4)}{r + 1}")
                bad = [why] if why else [] if near(p.value(X.BOARD, r + 1, c + 4), truth.reached, True) else ["달성률이 틀림"]
            elif f.name == "차트의 범위가 짧음":
                ok, seen = drawn(p, "월별 매출 추이", truth)
                bad = [] if ok else [seen]
            else:
                bad = line(f.where)
            return not bad, "고쳐짐" if not bad else ", ".join(bad[:3])

        return look

    for f in broken.flaws:
        t.see(f"복구: {f.name}", fixed(f))

    def whole() -> tuple[bool, str]:
        """고치다가 멀쩡하던 곳을 망가뜨리지 않았는지."""
        bad = [name for name, (heads, x) in tables(truth).items() if table(p, X.STUDY, heads, x)]
        r, c = p.heads(X.BOARD, POINTS[:1])
        bad += [POINTS[i] for i, v in enumerate(points(truth)) if not (p.value(X.BOARD, r + 1, c + i) == v if isinstance(v, str) else near(p.value(X.BOARD, r + 1, c + i), v, i in (3, 4)))]
        return tell(bad, 13)

    def noted() -> tuple[bool, str]:
        """고친 시트와 칸을 적었는지. 넣은 오류 여덟 가지의 자리가 하나씩은 나와야 한다."""
        s = p.sheet(X.FIXES)
        said = " ".join(str(c.value) for row in s.iter_rows(max_row=200, max_col=12) for c in row if c.value is not None).upper().replace("$", "")
        marks = [f.where if f.sheet != X.BOARD or f.where[0] == "E4" else ("차트",) for f in broken.flaws]
        missing = [f.name for f, m in zip(broken.flaws, marks, strict=True) if not any(re.search(rf"(?<![A-Z]){re.escape(x)}(?!\d)", said) for x in m)]
        return not missing, "여덟 가지를 모두 적음" if not missing else f"적지 않음: {', '.join(missing)}"

    t.see("복구: 고친 뒤의 표와 지표가 모두 맞음", whole)
    t.see("복구: 수정내역을 남김", noted)
    no_errors(t, p, "복구")


GRADERS: dict[str, Callable[[Sheet, Paper, X.Data], None]] = {"E1": e1, "E2A": e2a, "E2B": e2b, "E3A": e3a, "E3B": e3b, "E4A": e4a, "E4B": e4b, "E5": e5}


def grade(task: str, d: X.Data, folder: Path, name: str, given: str, was: str | None, recalc: Recalc) -> list[Check]:
    """과제 하나의 항목 전부. name 은 저장하라고 한 이름, given 은 시작할 때 있던 파일, was 는 그때의 지문."""
    t, p = Sheet(), Paper(folder / name, recalc)
    kept(t, p, d, folder, given, was, task)
    GRADERS[task](t, p, d)
    return t.checks


def points_of(done: dict[str, list[list[Any]]]) -> dict[str, tuple[float, int, int]]:
    """과제(번호)마다의 항목을 갈래마다 모아 (점수, 잰 과제 수, 재야 할 과제 수)로. 하나도 재지 못한 갈래는 0점이 아니라 빠진다.

    점수는 갈래의 배점에 맞은 항목의 비율을 곱한 것이다. 덜 잰 갈래의 점수는 잰 과제 안에서의 비율이라 합계에 넣지 않는다.
    """
    seen: dict[str, list[bool]] = defaultdict(list)
    for checks in done.values():
        for name, ok, _ in checks:
            seen[name.split(":")[0].replace(SOFT, "")].append(ok)
    return {k: (round(points * sum(v) / len(v), 1), len(done.keys() & set(WHERE[k])), len(WHERE[k])) for k, (_, points) in AREAS.items() if (v := seen.get(k))}
