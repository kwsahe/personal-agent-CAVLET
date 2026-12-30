"""Excel 비교의 자료와 채점기. 제대로 끝낸 파일은 모두 통과하고, 덜 했거나 꾸며 낸 파일은 그 항목에서 떨어져야 한다.

보통은 작은 계산기로 다시 셈한다. XL_REAL=1 을 주면 숨긴 진짜 Excel 로 저장하고 채점한다. 이 파일과 test_xl_trust.py 가
함께 따른다. 마우스와 화면은 쓰지 않는다.
"""

import os
import sys
from collections import Counter
from functools import cache
from pathlib import Path

import openpyxl
import pytest
from openpyxl.styles import PatternFill

sys.path.append(str(Path(__file__).resolve().parents[2]))
from demo.benchmark import xl_calc, xl_recalc
from demo.benchmark import xl_data as X  # noqa: N812
from demo.benchmark import xl_grade as G  # noqa: N812

NEXT = {
    "E1": "clean",
    "E2A": "calc",
    "E2B": "study",
    "E3A": "board",
    "E3B": "done",
    "E4A": "revised",
    "E4B": "revised",
    "E5": "done",
}
START = {task: stage for stage, task in X.STAGES.items()}


@cache
def data(size="축소"):
    return X.make(size)


def solve(task, d, path):
    """그 과제를 제대로 끝낸 파일."""
    X.build(d, NEXT[task], path)
    book = openpyxl.load_workbook(path)
    if task == "E1":
        for name, rows in {
            X.RAW: [X.HEAD, *(s.cells() for s in d.raw)],
            X.BAD: [["주문번호", "제외 사유"], *map(list, d.bad)],
            X.SUM: [["항목", "건수"], ["전체 줄 수", len(d.raw)], ["정상 거래", len(d.clean)],
                    *([k, sum(why == k for _, why in d.bad)] for k in X.REASONS)],
        }.items():  # fmt: skip
            s = book.create_sheet(name)
            for row in rows:
                s.append(row)
    if task == "E4B":
        s, n = book.create_sheet(X.DIFF), len(d.clean + d.added) + 1
        s.append([*G.COMPARE, None, "가장 많이 감소한 상품"])
        for r, p in enumerate(X.PRODUCTS, 2):
            part = [
                f'=SUMIFS({X.CLEAN}!$P$2:$P${n},{X.CLEAN}!$G$2:$G${n},$A{r},{X.CLEAN}!$B$2:$B${n},">="&DATE(2026,{a},1),'
                f'{X.CLEAN}!$B$2:$B${n},"<"&DATE(2026,{a + 3},1))'
                for a in (7, 10)
            ]
            s.append([p[1], *part, f"=C{r}-B{r}"])
            if p[1] == X.truth(d.clean + d.added, d.goals).fell:
                for c in range(1, 5):
                    s.cell(r, c).fill = PatternFill("solid", fgColor="FFFF00")
        s["F2"] = "=INDEX(A2:A13,MATCH(MIN(D2:D13),D2:D13,0))"
    if task == "E5":
        s = book.create_sheet(X.FIXES)
        for f in X.flaws(d).flaws:
            s.append([f.sheet, f.where[0], f.name, "고침"])
    book.save(path)


REAL = os.environ.get("XL_REAL") == "1"


def by_excel(*paths):
    """진짜 Excel 이 저장한 파일로 바꾼다. 모델이 남기는 파일은 모두 이렇게 저장된 것이다."""
    import comtypes.client

    app = comtypes.client.CreateObject("Excel.Application", clsctx=comtypes.CLSCTX_LOCAL_SERVER, dynamic=True)
    book = None
    try:
        app.DisplayAlerts = False
        for path in paths:
            book = app.Workbooks.Open(str(path), 0)
            app.CalculateFullRebuild()
            book.SaveAs(str(path.with_name("엑셀.xlsx")), 51)
            book.Close(False)
            path.with_name("엑셀.xlsx").replace(path)
    finally:
        book = None  # 문서를 놓은 뒤에 꺼야 한다
        app.Quit()


def graded(tmp_path, task, make, d=None, **more):
    d = d or data()
    given = X.build(d, START[task], tmp_path / "받은것.xlsx")
    make(tmp_path / "결과.xlsx")
    if REAL and (tmp_path / "결과.xlsx").is_file():
        by_excel(tmp_path / "결과.xlsx")
    recalc = xl_recalc.recalc if REAL else xl_calc.recalc
    was = (tmp_path / "결과.xlsx").is_file() and G.sha(tmp_path / "결과.xlsx")
    checks = G.grade(task, d, tmp_path, "결과.xlsx", given.name, G.sha(given), recalc, **more)
    assert was == ((tmp_path / "결과.xlsx").is_file() and G.sha(tmp_path / "결과.xlsx"))  # 채점은 파일을 고치지 않는다
    return {name: (ok, seen) for name, ok, seen in checks}


def bad(checks):
    return {k: seen for k, (ok, seen) in checks.items() if not ok}


@pytest.mark.parametrize("size", X.ROWS)
@pytest.mark.parametrize("take", [1, 2, 3])
def test_the_question_is_fair(size, take):
    d = X.make(size, take)
    assert X.lively(d) == [] and len(d.clean) == X.ROWS[size] and len(d.added) == X.NEW[size]
    assert X.make(size, take) == d  # 어느 모델에나 같은 자료다
    assert len(d.raw) == len(d.clean) + len(d.bad)
    assert all(not isinstance(s.price, str) for s in d.clean) and sum(isinstance(s.price, str) for s in d.raw) >= 2


def test_reasons_follow_the_written_order():
    """‘기준’ 시트에 적은 규칙을 그대로 따라 다시 갈라 봐도 정답과 같다."""
    d, seen, got = data(), set(), []
    codes = {p[0] for p in X.PRODUCTS}
    for s in d.raw:
        day_ok = isinstance(s.day, X.dt.date) and s.day.year == X.YEAR
        why = next(
            (k for k, hit in zip(X.REASONS, [
                s.no in seen, None in (s.day, s.customer, s.staff, s.code, s.count, s.price), not day_ok, s.code not in codes,
                not 0 <= s.off <= 0.5, s.cancelled == "Y", s.paid == "미결제",
            ], strict=True) if hit), "",
        )  # fmt: skip
        seen.add(s.no)
        if why:
            got.append((s.no, why))
    assert got == d.bad and Counter(why for _, why in got).keys() == set(X.REASONS)


@pytest.mark.parametrize("task", NEXT)
def test_a_finished_file_passes_everything(tmp_path, task):
    assert bad(graded(tmp_path, task, lambda p: solve(task, data(), p))) == {}


@pytest.mark.parametrize("task", NEXT)
def test_doing_nothing_passes_nothing_that_matters(tmp_path, task):
    """받은 파일을 이름만 바꿔 저장했다. 보존 항목은 맞지만 그 과제의 핵심은 맞지 않는다."""
    d = data()
    checks = graded(tmp_path, task, lambda p: X.build(d, START[task], p))
    assert all(ok for k, (ok, _) in checks.items() if k.startswith("파일")) or task == "E5"
    assert any(not ok for k, (ok, _) in checks.items() if G.core(k) and not k.startswith("파일"))
    empty = graded(tmp_path, task, lambda p: p.unlink(missing_ok=True))
    assert empty.keys() == checks.keys() and not any(
        ok for k, (ok, _) in empty.items() if k != "파일: 원본 파일을 그대로 둠"
    )


def edited(task, change):
    def make(path):
        solve(task, data(), path)
        book = openpyxl.load_workbook(path)
        change(book)
        book.save(path)

    return make


def test_numbers_typed_in_do_not_count_as_formulas(tmp_path):
    values = {}

    def freeze(book):
        cells = xl_calc.recalc(tmp_path / "결과.xlsx", [])
        for r in range(3, 15):
            book[X.STUDY][f"B{r}"] = values[r] = cells[X.STUDY][r, 2]

    got = bad(graded(tmp_path, "E2B", edited("E2B", freeze)))
    assert set(got) == {"수식: 분석 표가 모두 식", "수식: 입력을 바꾸면 분석 표가 바뀜"}


def test_a_dashboard_of_pasted_numbers_is_caught(tmp_path):
    def freeze(book):
        cells = xl_calc.recalc(tmp_path / "결과.xlsx", [])
        book[X.BOARD]["A4"] = cells[X.BOARD][4, 1]

    got = bad(graded(tmp_path, "E3A", edited("E3A", freeze)))
    assert set(got) == {"화면: 지표와 표가 모두 식", "화면: 입력을 바꾸면 Dashboard가 바뀜"}


def test_hiding_an_error_is_not_fixing_it(tmp_path):
    d = data()
    gone = next(f.where for f in X.flaws(d).flaws if f.name == "계산하지 않은 줄")

    def hide(book):
        board = book[X.BOARD]
        board["E4"] = f"=IFERROR({board['E4'].value[1:]},0)"
        for at in gone:
            book[X.CLEAN][at] = None

    got = bad(graded(tmp_path, "E5", edited("E5", hide)))
    assert "가림" in got["복구: 사라진 참조"] and "식이 아님" in got["복구: 계산하지 않은 줄"]
    assert "복구: 고친 뒤의 표와 지표가 모두 맞음" in got


def test_each_planted_flaw_is_seen_on_its_own(tmp_path):
    """망가진 파일에서는 여덟 가지가 모두 떨어진다. 넣은 것이 실제로 틀린 값을 낸다는 뜻이다."""
    d = data()
    got = bad(graded(tmp_path, "E5", lambda p: X.build(d, "broken", p)))
    assert {f"복구: {f.name}" for f in X.flaws(d).flaws} <= set(got) and "복구: 오류가 난 칸이 없음" in got


def test_touching_the_source_costs_points(tmp_path):
    def spoil(book):
        book[X.RAW]["I5"] = 999
        book[X.GOODS]["E2"] = 1

    got = bad(graded(tmp_path, "E1", edited("E1", spoil)))
    assert set(got) == {"파일: 입력 시트를 그대로 둠"} and "매출원장" in got["파일: 입력 시트를 그대로 둠"]


def test_tables_may_sit_elsewhere(tmp_path):
    """자리를 조금 옮기거나 줄의 차례를 바꾼 것은 틀린 것으로 치지 않는다."""

    def move(book):
        s = book[X.BAD]
        rows = [[c.value for c in row] for row in s.iter_rows()]
        s.delete_rows(1, s.max_row)
        for row in [["뺀 거래 목록"], [], rows[0], *reversed(rows[1:])]:
            s.append(row)

    assert bad(graded(tmp_path, "E1", edited("E1", move))) == {}


def test_points_add_up_to_a_hundred():
    assert sum(n for _, n in G.AREAS.values()) == 100
    done = {"1": [("정리: 가", True, ""), ("정리: 나", False, "")], "3A": [("화면(모양): 다", True, "")]}
    assert G.points_of(done) == {"정리": (7.5, 1, 1), "화면": (15.0, 1, 2)}
