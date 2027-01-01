"""모의 시험에서 Excel 을 대신하는 계산기가 Excel 의 규칙대로 셈하는지."""

import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[2]))
from demo.benchmark import xl_calc
from demo.benchmark.xl_calc import Err

DATA = [
    ["번호", "날짜", "지역", "수량", "단가", "할인"],
    ["A1", dt.date(2026, 1, 5), "서울", 2, 1000, 0.1],
    ["A2", dt.date(2026, 2, 7), "부산", 3, 2000, None],
    ["A3", dt.date(2026, 2, 9), "서울", "4", 500, 0.5],
    ["A4", None, "대전", 1, "300", 0],
]


def book(*formulas):
    cells = {(r, c): v for r, row in enumerate(DATA, 1) for c, v in enumerate(row, 1) if v is not None}
    return xl_calc.Book({"자료": cells, "셈": {(i, 1): f for i, f in enumerate(formulas, 1)}})


@pytest.mark.parametrize(
    ("formula", "want"),
    [
        ("=1+2*3^2", 19),
        ("=-2^2", 4),  # Excel 은 빼기 부호를 먼저 붙인다
        ("=50%*8", 4),
        ('="가"&1+1', "가2"),
        ("=SUM(자료!D2:D5)", 6),  # 글로 적힌 4 는 빠진다
        ("=자료!D4*2", 8),  # 바로 곱하면 수가 된다
        ('=SUMIFS(자료!E:E,자료!C:C,"서울")', 1500),
        ('=SUMIFS(자료!D2:D5,자료!B2:B5,">="&DATE(2026,2,1),자료!B2:B5,"<"&DATE(2026,3,1))', 3),
        ('=COUNTIFS(자료!C2:C5,"<>서울")', 2),
        ('=COUNTIF(자료!A2:A5,"A*")', 4),
        ('=SUMPRODUCT((자료!C2:C5="서울")*자료!E2:E5)', 1500),
        ("=SUMPRODUCT(자료!D2:D3,자료!E2:E3)", 8000),
        ('=XLOOKUP("A2",자료!A2:A5,자료!E2:E5)', 2000),
        ('=XLOOKUP("없음",자료!A2:A5,자료!E2:E5,"?")', "?"),
        ('=INDEX(자료!E2:E5,MATCH("A3",자료!A2:A5,0))', 500),
        ("=ROUND(2.345,2)", 2.35),
        ("=ROUND(-1.5,0)", -2),
        ("=RANK.EQ(1000,자료!E2:E4)", 2),
        ("=MONTH(자료!B3)", 2),
        ('=TEXT(자료!B2,"yyyy-mm")', "2026-01"),
        ('=IF(자료!B5="","빈칸","있음")', "빈칸"),
        ("=IFERROR(1/0,0)", 0),
        ("=ISNUMBER(자료!E5)", False),
        ("=AND(1=1,2>1)", True),
        ('=TRIM("  가  나 ")', "가 나"),
        ("=MAX(자료!E2:E5)-MIN(자료!E2:E5)", 1500),
        ("=1/0", Err("#DIV/0!")),
        ('=MATCH("없음",자료!A2:A5,0)', Err("#N/A")),
        ("=자료!#REF!+1", Err("#REF!")),
        ("=없는함수(1)", Err("#NAME?")),
        ('=1+"가"', Err("#VALUE!")),
        ("=A1", Err("#NUM!")),  # 자기를 부르는 식
    ],
)
def test_sums_like_excel(formula, want):
    got = book(formula).value("셈", 1, 1)
    assert got == (pytest.approx(want) if isinstance(want, float) else want)


def test_an_error_travels_along():
    b = book("=1/0", "=A1+1", "=SUM(A1:A2)", "=IFERROR(A3,7)")
    assert [b.value("셈", i, 1) for i in (2, 3, 4)] == [Err("#DIV/0!"), Err("#DIV/0!"), 7]
