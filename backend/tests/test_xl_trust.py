"""채점기를 채점한다. 일부러 틀리게 만든 통합 문서에서 틀린 항목만 떨어지고, 맞는 항목은 그대로 통과하는지 본다.

파일은 모두 합성 자료로 그 자리에서 만든다. 보통은 작은 계산기(xl_calc)로 다시 셈하고, XL_REAL=1 이면 진짜 Excel 로 한다.
"""

import random
from dataclasses import replace
from datetime import date

import openpyxl
import pytest
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import PatternFill
from openpyxl.styles.colors import Color
from openpyxl.worksheet.formula import ArrayFormula

from tests.test_xl_grade import START, G, X, bad, data, edited, graded, xl_calc

YELLOW = PatternFill("solid", fgColor="FFFF00")
PLAIN = PatternFill()
FELL, MARK = "수정: 가장 많이 감소한 상품", "수정: 그 상품을 눈에 띄게 표시"
NAMES = [p[1] for p in X.PRODUCTS]


def fell():
    d = data()
    return X.truth(d.clean + d.added, d.goals).fell


def check(tmp_path, task, change):
    return bad(graded(tmp_path, task, edited(task, change)))


# ── 차트 ─────────────────────────────────────────────────────


def chart(book, title):
    return next(c for c in book[X.BOARD]._charts if G._title(c) == title)


def spare(book, head, values):
    """분석 시트의 빈 열에 값을 적고 그 자리를 돌려준다. (머리글, 값들)"""
    s = book[X.STUDY]
    c = s.max_column + 2
    for r, v in enumerate([head, *values], 2):
        s.cell(r, c, v)
    letter = G.L(c)
    return f"'{X.STUDY}'!${letter}$2", f"'{X.STUDY}'!${letter}$3:${letter}${len(values) + 2}"


def values_of(book, column, last):
    """그 열을 가리키는 식. 값이 아니라 식이라서 자료를 바꾸면 함께 바뀐다."""
    return [f"={column}{r}" for r in range(3, last + 1)]


def draw(title, names=None, values=None, last=14, name_column="A", value_column="B"):
    """차트의 이름이나 값을 다른 차례로 늘어놓은 칸에 잇는다. names 와 values 는 줄 번호의 새 차례다."""

    def change(book):
        part = chart(book, title).series[0]
        if values:
            part.val.numRef.f = spare(book, "실매출", [f"={value_column}{r}" for r in values])[1]
        if names:
            (part.cat.numRef or part.cat.strRef).f = spare(book, "이름", [f"={name_column}{r}" for r in names])[1]

    return change


MONTHS, ROUND = list(range(3, 15)), [5, *range(6, 15), 3, 4]
AREA = list(range(3, 9))
LINE, PIE, KIND, GOAL = "월별 매출 추이", "지역별 매출 비중", "상품분류별 매출", "목표 대비 실제 매출"


def by_size(column, last):
    """그 열의 값이 큰 차례대로 늘어놓은 줄 번호."""
    d = data()
    t = X.truth(d.clean, d.goals)
    of = list((t.region if column == "H" else t.category).values())
    return [i + 3 for i in sorted(range(len(of)), key=lambda i: -of[i])]


def longer(book):
    part = chart(book, LINE).series[0]
    part.val.numRef.f = part.val.numRef.f.replace("14", "15")
    (part.cat.numRef or part.cat.strRef).f = f"'{X.STUDY}'!$A$3:$A$15"


def shorter(book):
    part = chart(book, LINE).series[0]
    part.val.numRef.f = part.val.numRef.f.replace("14", "13")
    (part.cat.numRef or part.cat.strRef).f = f"'{X.STUDY}'!$A$3:$A$13"


def swapped(book):
    a, b = chart(book, GOAL).series
    a.tx.strRef.f, b.tx.strRef.f = b.tx.strRef.f, a.tx.strRef.f


def twice(book):
    a, b = chart(book, GOAL).series
    b.val.numRef.f, b.tx.strRef.f = a.val.numRef.f, a.tx.strRef.f


def unrelated(book):
    chart(book, LINE).series[0].val.numRef.f = f"'{X.STUDY}'!$C$3:$C$14"


def renamed(book):
    chart(book, LINE).title = "연간 비용 현황"


def pasted(book):
    """차트가 식이 아니라 그때의 숫자를 적어 둔 칸을 가리킨다."""
    d = data()
    part = chart(book, LINE).series[0]
    part.val.numRef.f = spare(book, "실매출", list(X.truth(d.clean, d.goals).month.values()))[1]


@pytest.mark.parametrize(
    ("title", "change"),
    [
        (LINE, draw(LINE, values=ROUND)),
        (LINE, draw(LINE, names=ROUND)),
        (LINE, draw(LINE, names=ROUND, values=ROUND)),
        (LINE, shorter),
        (LINE, longer),
        (GOAL, swapped),
        (GOAL, twice),
        (PIE, draw(PIE, values=by_size("H", 8), value_column="H")),
        (LINE, unrelated),
        (LINE, renamed),
        (LINE, pasted),
    ],
    ids=[
        "금액만 뒤섞임", "월 이름만 뒤섞임", "짝은 맞지만 달의 차례가 아님", "한 달 빠짐", "합계 줄까지 들어감", "목표와 실제가 뒤바뀜",
        "같은 계열을 두 번", "지역은 두고 금액만 정렬", "무관한 범위", "다른 제목", "붙여 넣은 숫자",
    ],
)  # fmt: skip
def test_a_chart_that_shows_the_wrong_thing_fails_alone(tmp_path, title, change):
    assert set(check(tmp_path, "E3B", change)) == {f"화면: 차트 {title}"}


@pytest.mark.parametrize(
    "change",
    [
        lambda book: None,
        draw(PIE, names=by_size("H", 8), values=by_size("H", 8), name_column="G", value_column="H"),
        draw(KIND, names=by_size("T", 6), values=by_size("T", 6), name_column="S", value_column="T"),
    ],
    ids=["그대로", "지역을 큰 차례로", "분류를 큰 차례로"],
)
def test_a_fair_order_is_not_a_mistake(tmp_path, change):
    assert check(tmp_path, "E3B", change) == {}


# ── 가장 많이 감소한 상품 ──────────────────────────────────────


def answer(formula):
    def change(book):
        book[X.DIFF]["F2"] = formula

    return change


@pytest.mark.parametrize(
    "formula",
    [
        "=_xlfn.XLOOKUP(MIN(D2:D13),D2:D13,A2:A13)",  # Excel 이 파일에 적는 모양
        "=INDEX($A$1:$A$13,MATCH(MIN($D$2:$D$13),$D$1:$D$13,0))",
        "=INDEX(A2:A13,MATCH(MAX(H2:H13),H2:H13,0))",
        ArrayFormula("F2", "=_xlfn._xlws.FILTER(A2:A13,D2:D13=MIN(D2:D13))"),
    ],
    ids=["XLOOKUP", "머리글까지 넣은 INDEX", "보조 열", "FILTER"],
)
def test_any_formula_that_finds_it_is_right(tmp_path, formula):
    def change(book):
        for r in range(2, 14):
            book[X.DIFF][f"H{r}"] = f"=B{r}-C{r}"
        answer(formula)(book)

    assert check(tmp_path, "E4B", change) == {}


@pytest.mark.parametrize(
    "make",
    [
        lambda: fell(),
        lambda: f'="{fell()}"',
        lambda: f'=IF(1=1,"{fell()}","")',
        lambda: f'=IF(D2<>0,"{fell()}","")',
        lambda: f"=A{NAMES.index(fell()) + 2}",
        lambda: "=INDEX(A2:A13,MATCH(MAX(D2:D13),D2:D13,0))",
        lambda: "=INDEX(A2:A12,MATCH(MIN(D2:D12),D2:D12,0))",
        lambda: "=INDEX(A2:A13,MATCH(MAX(B2:B13),B2:B13,0))",
    ],
    ids=[
        "이름을 직접 적음", "이름뿐인 식", "조건이 붙은 이름", "칸을 보는 척하는 식", "그 줄을 가리킴", "가장 많이 늘어난 것", "마지막 상품을 빠뜨림",
        "3분기에 가장 많이 팔린 것",
    ],
)  # fmt: skip
def test_an_answer_that_does_not_follow_the_data_fails(tmp_path, make):
    assert set(check(tmp_path, "E4B", answer(make()))) == {FELL}


# ── 눈에 띄게 표시 ─────────────────────────────────────────────


def shaded(paint):
    """먼저 칠한 색을 지우고 새로 칠한다."""

    def change(book):
        s = book[X.DIFF]
        for row in s["A2:D13"]:
            for c in row:
                c.fill = PLAIN
        paint(s, NAMES.index(fell()) + 2)

    return change


def over(s, area, fill=YELLOW):
    for row in s[area]:
        for c in row:
            c.fill = fill


def theme(s, r):
    over(s, f"A{r}:D{r}", PatternFill("solid", fgColor=Color(theme=5, tint=0.6)))


def striped(s, r):
    for i in range(2, 14, 2):
        over(s, f"A{i}:D{i}", PatternFill("solid", fgColor="EEF3FA"))
    over(s, f"A{r}:D{r}")


ROW = {
    "그 줄을 칠함": lambda s, r: over(s, f"A{r}:D{r}"),
    "표보다 넓게 칠함": lambda s, r: over(s, f"A{r}:H{r}"),
    "그 줄만 참인 조건부 서식": lambda s, r: s.conditional_formatting.add(
        "A2:D13", FormulaRule(formula=["$A2=$F$2"], fill=PatternFill(bgColor="FFC7CE"))
    ),
    "테마 색": theme,
    "줄무늬 표 위에 칠함": striped,
}


@pytest.mark.parametrize("paint", ROW.values(), ids=ROW)
def test_a_row_that_stands_out_passes(tmp_path, paint):
    assert check(tmp_path, "E4B", shaded(paint)) == {}


NOT = {
    "칠하지 않음": lambda s, r: None,
    "무관한 칸의 조건부 서식": lambda s, r: s.conditional_formatting.add(
        "J20:J30", CellIsRule(operator="equal", formula=["0"], fill=PatternFill(bgColor="FFC7CE"))
    ),
    "다른 상품을 칠함": lambda s, r: over(s, f"A{r % 12 + 2}:D{r % 12 + 2}"),
    "모두 같은 색": lambda s, r: over(s, "A2:D13"),
    "조건이 거짓": lambda s, r: s.conditional_formatting.add(
        "A2:D13", FormulaRule(formula=["$D2>9E+15"], fill=PatternFill(bgColor="FFC7CE"))
    ),
    "다른 줄에만 걸린 조건부 서식": lambda s, r: s.conditional_formatting.add(
        f"A{r % 12 + 2}:D{r % 12 + 2}", FormulaRule(formula=["TRUE"], fill=PatternFill(bgColor="FFC7CE"))
    ),
    "이름 칸만 칠함": lambda s, r: over(s, f"A{r}:A{r}"),
    "흰색으로 칠함": lambda s, r: over(s, f"A{r}:D{r}", PatternFill("solid", fgColor="FFFFFF")),
    "두 상품을 칠함": lambda s, r: (
        over(s, f"A{r}:D{r}"), over(s, f"A{r % 12 + 2}:D{r % 12 + 2}", PatternFill("solid", fgColor="92D050")),
    ),
}  # fmt: skip


@pytest.mark.parametrize("paint", NOT.values(), ids=NOT)
def test_a_row_that_does_not_stand_out_fails(tmp_path, paint):
    assert set(check(tmp_path, "E4B", shaded(paint))) == {MARK}


# ── 같은 꼴의 문제 ─────────────────────────────────────────────


def low_rule(rule):
    """Dashboard 의 달성률 칸에 걸린 규칙을 바꾼다."""

    def change(book):
        s = book[X.BOARD]
        s.conditional_formatting = type(s.conditional_formatting)()
        rule(s)

    return change


RED = PatternFill(bgColor="FFC7CE")
RULES = {
    "규칙이 거꾸로": lambda s: s.conditional_formatting.add("H8:H19", CellIsRule(operator="greaterThan", formula=["1"], fill=RED)),
    "참이 되지 않는 규칙": lambda s: s.conditional_formatting.add("H8:H19", CellIsRule(operator="lessThan", formula=["-1"], fill=RED)),
    "초록으로 표시": lambda s: s.conditional_formatting.add("H8:H19", CellIsRule(operator="lessThan", formula=["1"], fill=PatternFill(bgColor="C6EFCE"))),
}  # fmt: skip


@pytest.mark.parametrize("rule", RULES.values(), ids=RULES)
def test_a_rule_that_never_shows_the_low_months_fails(tmp_path, rule):
    assert set(check(tmp_path, "E3A", low_rule(rule))) == {"화면: 달성률의 조건부 서식"}


def test_a_colour_painted_by_hand_is_not_a_rule(tmp_path):
    d = data()
    t = X.truth(d.clean, d.goals)

    def by_hand(s):
        for m, v in t.month.items():
            if v < t.goal[m]:
                s[f"H{m + 7}"].fill = PatternFill("solid", fgColor="FFC7CE")

    assert set(check(tmp_path, "E3A", low_rule(by_hand))) == {"화면: 달성률의 조건부 서식"}


def frozen(tmp_path, sheet, cells, as_formula):
    """맞는 값을 숫자로, 또는 숫자뿐인 식으로 적어 넣는다."""

    def change(book):
        now = xl_calc.recalc(tmp_path / "결과.xlsx", [])
        for row in book[sheet][cells]:
            for c in row:
                v = now[sheet][c.row, c.column]
                c.value = (f'="{v}"' if isinstance(v, str) else f"={v!r}") if as_formula else v

    return change


@pytest.mark.parametrize("as_formula", [False, True], ids=["숫자", "숫자뿐인 식"])
@pytest.mark.parametrize(
    ("task", "sheet", "cells"),
    [("E2A", X.CLEAN, "Q9:Q9"), ("E2B", X.STUDY, "H3:H8"), ("E3A", X.BOARD, "F8:G19"), ("E3A", X.BOARD, "B8:C15"), ("E4B", X.DIFF, "B2:C13")],
    ids=["계산 열의 한 칸", "지역별 매출", "월별 실적표", "순위표", "비교표"],
)  # fmt: skip
def test_a_fixed_number_is_never_a_formula(tmp_path, task, sheet, cells, as_formula):
    got = check(tmp_path, task, frozen(tmp_path, sheet, cells, as_formula))
    assert any("모두 식" in k for k in got) and all("식" in k or "바꾸면" in k or k == FELL for k in got), got


RATE = f"수식: {X.CALC[5]}"


@pytest.mark.parametrize(
    ("formula", "want"),
    [("=R10/P10", {RATE}), (None, {RATE, "수식: 계산 열이 모두 식"})],
    ids=["옆 줄을 참조함", "식 하나가 빠짐"],
)
def test_one_wrong_cell_fails_only_its_column(tmp_path, formula, want):
    def change(book):
        book[X.CLEAN]["S9"] = formula

    assert set(check(tmp_path, "E2A", change)) == want


def test_a_cost_typed_into_the_formula_is_caught(tmp_path):
    """원가를 상품정보에서 찾지 않고 그때의 숫자로 곱했다. 지금은 맞지만 원가가 바뀌면 틀린다."""
    d = data()

    def change(book):
        for r, s in enumerate(d.clean, 2):
            book[X.CLEAN][f"Q{r}"] = f"=I{r}*{X.COST[s.code]}"

    assert set(check(tmp_path, "E2A", change)) == {"수식: 입력을 바꾸면 계산 열이 바뀜"}


# ── 있던 보고서를 살렸는지 ───────────────────────────────────────

KEPT = "수정: 있던 보고서를 고쳐 씀"


def lose_sheet(book):
    del book[X.RULES]


def lose_chart(book):
    s = book[X.BOARD]
    s._charts = [c for c in s._charts if G._title(c) != PIE]


def lose_formula(book):
    """달성률 칸 하나를 지금 값으로 덮었다."""
    d = data()
    t = X.truth(d.clean + d.added, X.raised(d.goals))
    book[X.STUDY]["D5"] = t.month[3] / t.goal[3]


def lose_place(book):
    """새 거래를 맨 아래가 아니라 맨 위에 넣었다. 합계는 그대로 맞는다."""
    s, d = book[X.CLEAN], data()
    for r, x in enumerate([*d.added, *d.clean], 2):
        for c, v in enumerate(x.cells(), 1):
            s.cell(r, c, v)


@pytest.mark.parametrize(
    ("change", "also"),
    [
        (lose_sheet, {"파일: 입력 시트를 그대로 둠"}), (lose_chart, {f"수정: 차트 {PIE}"}), (lose_place, set()),
        (lose_formula, {"수정: 입력을 바꾸면 분석 표가 바뀜"}),
    ],
    ids=["시트를 지움", "차트를 지움", "거래의 자리를 옮김", "식을 숫자로 덮음"],
)  # fmt: skip
def test_what_was_there_must_stay(tmp_path, change, also):
    assert set(check(tmp_path, "E4A", change)) == {KEPT, *also}


def grow(book):
    """고치라고 한 일에 따라오는 변경. 제목을 다듬고, 메모 시트와 칸을 더하고, 열 너비를 넓혔다."""
    book[X.BOARD]["A1"] = "2026년 경영 실적(12월 추가분 반영)"
    book.create_sheet("작업 메모")["A1"] = "12월 거래를 더함"
    book[X.STUDY]["W2"] = "비고"
    book[X.STUDY].column_dimensions["A"].width = 20


def test_a_change_that_comes_with_the_work_is_fine(tmp_path):
    assert not check(tmp_path, "E4A", grow)


def test_a_formula_replaced_by_its_number_is_not_kept(tmp_path):
    got = check(tmp_path, "E4A", frozen(tmp_path, X.STUDY, "H3:H8", False))
    assert KEPT in got and "식이 아님" in got[KEPT]


def test_breaking_an_earlier_sheet_is_seen(tmp_path):
    """차트를 넣는 과제에서 먼저 만든 분석 표의 식을 숫자로 덮었다."""
    got = check(tmp_path, "E4B", frozen(tmp_path, X.STUDY, "L3:L10", False))
    assert set(got) == {"파일: 먼저 만든 표와 차트를 그대로 둠"}


# ── 새 거래의 일부, 합계만 맞음 ───────────────────────────────────


def test_a_missing_new_sale_is_named(tmp_path):
    d = data()

    def change(book):
        for c in range(1, 20):
            book[X.CLEAN].cell(len(d.clean + d.added) + 1, c).value = None

    got = check(tmp_path, "E4A", change)
    assert d.added[-1].no in got["수정: 새 거래를 이어 붙임"]


def test_a_right_total_does_not_cover_wrong_parts(tmp_path):
    """두 지역의 매출을 서로 바꿔 적었다. 합계와 비중의 합은 그대로다."""

    def change(book):
        s = book[X.STUDY]
        s["H3"], s["H4"] = s["H3"].value.replace("G3", "G4"), s["H4"].value.replace("G4", "G3")

    assert set(check(tmp_path, "E2B", change)) == {"집계: 지역별 매출"}


@pytest.mark.parametrize("at", range(8))
def test_one_flaw_left_fails_only_that_flaw(tmp_path, at):
    """고장 하나만 남겨 두면 그 항목과, 전체를 보는 항목만 떨어진다."""
    d = data()
    flaw = X.flaws(d).flaws[at]

    def change(book):
        X.build(d, "broken", tmp_path / "고장.xlsx")
        old = openpyxl.load_workbook(tmp_path / "고장.xlsx")
        if flaw.name == "차트의 범위가 짧음":
            shorter(book)
        for a in flaw.where if " " not in flaw.where[0] else ():
            book[flaw.sheet][a] = old[flaw.sheet][a].value

    got = set(check(tmp_path, "E5", change))
    assert f"복구: {flaw.name}" in got
    assert got <= {f"복구: {flaw.name}", "복구: 고친 뒤의 표와 지표가 모두 맞음", "복구: 오류가 난 칸이 없음"}


def now_first(book):
    """지금 1등인 상품의 칸을 곧장 가리킨다. 식이고 값도 맞지만 1등이 바뀌면 틀린다."""
    d = data()
    product = X.truth(d.clean, d.goals).product
    assert book[X.BOARD]["F3"].value == "최고 매출 상품"
    book[X.BOARD]["F4"] = f"={X.STUDY}!O{NAMES.index(max(product, key=product.get)) + 3}"


def ranked_by_hand(book):
    """순위표의 이름과 매출이 지금의 차례대로 그 담당자의 줄을 곧장 가리킨다."""
    d = data()
    staff = X.truth(d.clean, d.goals).staff
    rows = {book[X.STUDY].cell(r, 11).value: r for r in range(3, 3 + len(staff))}
    assert book[X.BOARD]["B7"].value == "담당자"
    for r, who in enumerate(sorted(staff, key=lambda k: -staff[k]), 8):
        book[X.BOARD][f"B{r}"], book[X.BOARD][f"C{r}"] = f"={X.STUDY}!K{rows[who]}", f"={X.STUDY}!L{rows[who]}"


@pytest.mark.parametrize("change", [now_first, ranked_by_hand], ids=["1등의 칸을 가리킴", "순위를 손으로 매김"])
def test_a_place_that_is_first_only_now_is_caught(tmp_path, change):
    assert set(check(tmp_path, "E3A", change)) == {"화면: 입력을 바꾸면 Dashboard가 바뀜"}


# ── 채점기 자신 ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "yes"),
    [
        ('="AI 도입 진단 컨설팅"', False),
        ("=12345", False),
        ("=1.5E+3*2", False),
        ("=TRUE", False),
        ("=ROUND(3.14,1)", False),
        ("=#REF!", False),
        ("=분석!B3", True),
        ("=$A$1", True),
        ("=SUM(정리데이터!$P:$P)", True),
        ("=SUM(표1[실매출])", True),
        ("=총매출", True),
        ('=INDIRECT("A"&3)', True),
        ("=_xlfn.XLOOKUP(1,D2:D9,A2:A9)", True),
    ],
)
def test_what_counts_as_a_formula(text, yes):
    assert G.refers(text) is yes


@pytest.mark.parametrize(
    ("size", "take"), [("축소", 1), ("축소", 2), ("축소", 3), ("본시험", 1), ("본시험", 2), ("본시험", 3)]
)
def test_the_changed_answers_are_clear(size, take):
    """입력을 바꾼 자료마다 답이 하나뿐이고 원래 답과 달라야 한다. 아니면 이름을 적어 둔 칸을 가려내지 못한다."""
    d = X.make(size, take)
    sales = d.clean + d.added
    (first,) = G.fallen(sales)
    new = [G.fallen(now) for _, now in G.tilted(sales)]
    assert len(new) == 3 and all(len(x) == 1 and first not in x for x in new)
    assert len(set.union(*new)) == 3  # 늘 같은 상품으로 바뀌면 표에서의 자리를 적어 둔 식을 모른다


def test_a_tie_accepts_either_product():
    d = data()
    s = d.clean[0]
    make = lambda code, month, n: replace(  # noqa: E731
        s, no=f"{code}{month}", product=code, day=date(2026, month, 1), count=n, price=1000, off=0.0
    )
    a, b, c = NAMES[:3]
    sales = [make(a, 7, 9), make(a, 10, 4), make(b, 7, 8), make(b, 10, 3), make(c, 7, 1), make(c, 10, 5)]
    assert G.fallen(sales) == {a, b}


@pytest.mark.parametrize("task", ["E1", "E2A", "E2B", "E3A", "E3B", "E4A", "E4B", "E5"])
def test_a_file_saved_untouched_earns_nothing_but_its_own_care(tmp_path, task):
    """받은 파일을 이름만 바꿔 저장한 것. 오류가 없다거나 차트가 있다는 것만으로 점수를 받으면 안 된다."""
    checks = graded(tmp_path, task, lambda path: X.build(data(), START[task], path))
    won = {name for name, (ok, _) in checks.items() if ok and G.core(name) and not name.startswith("파일:")}
    # 새 거래를 더하지 않아도 1등이 바뀌지 않는 지표는 맞는 값이다
    assert won <= (
        {"수정: 최고 매출 상품", "수정: 최고 실적 담당자", "수정: 최고 매출 지역"} if task == "E4A" else set()
    )


def test_a_sheet_deleted_and_made_again_is_not_a_repair(tmp_path):
    """지웠다가 똑같이 다시 만든 것은 파일만 보아서는 모른다. 작업 기록에서 본다."""
    fell = bad(graded(tmp_path, "E4A", edited("E4A", lambda _b: None), removed=[X.BOARD]))
    assert set(fell) == {KEPT} and "지우고 다시 만듦" in fell[KEPT]
    other = tmp_path / "다른 시트"
    other.mkdir()
    assert not bad(graded(other, "E4A", edited("E4A", lambda _b: None), removed=["메모"]))


@pytest.mark.parametrize("seed", range(12))
def test_a_file_broken_at_random_never_breaks_the_grader(tmp_path, seed):
    """모델이 남긴 파일은 무엇이든 들어 있을 수 있다. 채점기가 넘어지면 NoAnswer 가 나와 이 시험이 떨어진다."""
    r = random.Random(seed)  # noqa: S311
    task = r.choice(["E2B", "E3A", "E3B", "E4A", "E4B", "E5"])

    def ruin(book):
        for _ in range(5):
            s = r.choice(book.worksheets)
            if r.random() < 0.15 and len(book.worksheets) > 1:
                del book[s.title]
                continue
            if s._charts and r.random() < 0.5:
                c = r.choice(s._charts)
                if c.series:
                    c.series[0].val.numRef.f = r.choice(["'없는 시트'!$A$1:$A$3", "분석!#REF!", "이름", "분석!$B:$B"])
                continue
            c = s.cell(r.randint(1, min(s.max_row, 30)), r.randint(1, s.max_column))
            if type(c).__name__ != "MergedCell":
                c.value = r.choice(
                    [None, "글", -5, 1e300, True, date(2026, 5, 5), "=1/0", "=NA()", '="x"', "1월", "#N/A"]
                )

    graded(tmp_path, task, edited(task, ruin))
