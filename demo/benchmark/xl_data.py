# ruff: noqa: E501, S311 (문구는 한 줄로 둔다. 무작위 값은 시험 자료일 뿐이다)
"""Excel 비교 시험의 합성 자료와 기준 파일, 그리고 식을 쓰지 않고 따로 셈한 정답.

회사, 고객사, 사람은 모두 지어낸 것이다. 자료는 (크기, 회차)로만 정해져서 어느 모델이나 같은 파일을 받는다. 어느 모델이
풀지는 알지 못한다. 정답은 파일에 넣지 않고, 모델에게 주는 글에도 없다.

기준 파일은 openpyxl 로 만든다. 시험 자료를 만드는 일이고, 모델이 할 일을 대신 하지 않는다.
"""

import datetime as dt
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L  # noqa: N812

YEAR = 2026
ROWS = {"본시험": 1200, "축소": 60}  # 오류를 넣기 전의 정상 거래 수
NEW = {"본시험": 150, "축소": 12}  # 12월에 새로 들어온 거래
RAISE = 1.15  # 4분기 매출 목표를 올리는 비율
HEAD = ["주문번호", "거래일자", "고객사", "지역", "담당자", "상품코드", "상품명", "상품분류", "판매수량", "판매단가", "할인율", "결제상태", "취소 여부"]
CALC = ["할인 전 매출", "할인 금액", "실매출", "상품별 원가", "매출총이익", "매출총이익률"]
RAW, CLEAN, BAD, SUM, GOODS, PEOPLE, GOALS, RULES = "매출원장", "정리데이터", "오류목록", "정리요약", "상품정보", "담당자정보", "월별목표", "기준"
STUDY, BOARD, ADDED, DIFF, FIXES = "분석", "Dashboard", "12월추가", "변경비교", "수정내역"
# 한 줄에 여럿이 걸리면 앞의 것 하나만 적는다
REASONS = ["중복", "누락", "날짜 오류", "상품코드 오류", "할인율 오류", "취소", "미결제"]

PRODUCTS = [  # 코드, 이름, 분류, 기준 판매가, 원가, 팔리는 정도
    ("P-101", "생성형 AI 입문 과정", "온라인 강의", 120_000, 42_000, 9),
    ("P-102", "데이터 분석 실무 과정", "온라인 강의", 180_000, 63_000, 8),
    ("P-103", "파이썬 기초 과정", "온라인 강의", 90_000, 27_000, 10),
    ("P-201", "AI 업무 활용 워크숍", "집합 교육", 450_000, 198_000, 6),
    ("P-202", "리더십 집합 교육", "집합 교육", 380_000, 171_000, 5),
    ("P-203", "문서 작성 특강", "집합 교육", 250_000, 105_000, 6),
    ("P-301", "AI 도입 진단 컨설팅", "컨설팅", 1_500_000, 720_000, 3),
    ("P-302", "교육 체계 설계 컨설팅", "컨설팅", 1_200_000, 588_000, 3),
    ("P-303", "데이터 정비 컨설팅", "컨설팅", 900_000, 450_000, 3),
    ("P-401", "실습 교재 세트", "교재", 35_000, 14_000, 9),
    ("P-402", "강사용 안내서", "교재", 28_000, 9_800, 6),
    ("P-403", "온라인 문제집", "교재", 19_000, 5_700, 7),
]
FADING = "P-302"  # 3분기에 많이 팔리고 4분기에 크게 준다
STAFF = [  # 코드, 이름, 부서, 지역, 많이 파는 정도
    ("S-01", "가온별", "교육사업부", "서울", 14), ("S-02", "나래솔", "교육사업부", "경기", 10), ("S-03", "다온빛", "컨설팅사업부", "서울", 8),
    ("S-04", "라온결", "컨설팅사업부", "부산", 9), ("S-05", "마루한", "콘텐츠사업부", "대전", 6), ("S-06", "바론새", "콘텐츠사업부", "광주", 5),
    ("S-07", "사름찬", "교육사업부", "대구", 6), ("S-08", "아라온", "컨설팅사업부", "경기", 4),
]  # fmt: skip
REGIONS = ["서울", "경기", "부산", "대전", "광주", "대구"]
CATEGORIES = ["온라인 강의", "집합 교육", "컨설팅", "교재"]
DEPARTMENTS = ["교육사업부", "컨설팅사업부", "콘텐츠사업부"]
CUSTOMERS = [f"고객사 {chr(65 + i // 10)}{i % 10 + 1:02d}" for i in range(40)]
MONTHLY = [7, 7, 9, 8, 9, 8, 7, 8, 9, 10, 9, 9]


@dataclass(frozen=True)
class Sale:
    no: str
    day: Any
    customer: str | None
    region: str
    staff: str | None
    code: str | None
    product: str
    category: str
    count: Any
    price: Any
    off: Any
    paid: str = "결제완료"
    cancelled: str = "N"

    def cells(self) -> list[Any]:
        return [self.no, self.day, self.customer, self.region, self.staff, self.code, self.product, self.category,
                self.count, self.price, self.off, self.paid, self.cancelled]  # fmt: skip

    @property
    def gross(self) -> float:
        return self.count * self.price  # type: ignore[no-any-return]

    @property
    def net(self) -> float:
        return self.gross * (1 - self.off)  # type: ignore[no-any-return]

    @property
    def cost(self) -> float:
        return self.count * COST[self.code]  # type: ignore[no-any-return, index]


COST = {p[0]: p[4] for p in PRODUCTS}


@dataclass
class Data:
    size: str
    take: int
    raw: list[Sale]  # 매출원장. 오류가 섞여 있다
    clean: list[Sale]  # 정상 거래. 매출원장에 나온 차례다
    bad: list[tuple[str, str]]  # (주문번호, 제외 사유)
    texts: set[str]  # 단가가 글로 저장된 정상 거래
    added: list[Sale]  # 12월에 새로 들어온 거래
    goals: list[list[Any]]  # 월, 부서, 목표 매출, 목표 영업이익


def _sale(r: random.Random, no: str, month: int, fade: bool = True) -> Sale:
    weights = [p[5] * ((3 if month in (7, 8, 9) else 0.3 if month > 9 else 1) if fade and p[0] == FADING else 1) for p in PRODUCTS]
    code, name, kind, price, _, _ = r.choices(PRODUCTS, weights)[0]
    who = r.choices(STAFF, [s[4] for s in STAFF])[0]
    day = dt.date(YEAR, month, r.randint(1, 28))
    count = r.randint(1, 4) if kind == "컨설팅" else r.randint(1, 20)
    return Sale(no, day, r.choice(CUSTOMERS), who[3], who[1], code, name, kind, count, price, r.choice([0, 0, 0.05, 0.1, 0.1, 0.15, 0.2, 0.3]))


def make(size: str = "본시험", take: int = 1) -> Data:
    r = random.Random(f"excel-{size}-{take}")
    n = ROWS[size]
    months = sorted(r.choices(range(1, 13), MONTHLY, k=n))
    clean = sorted((_sale(r, "", m) for m in months), key=lambda s: s.day)
    clean = [replace(s, no=f"CE-{s.day:%m}{i:04d}") for i, s in enumerate(clean, 1)]
    each = max(2, n // 120)  # 오류 종류마다 넣을 줄 수
    broken: list[tuple[Sale, str]] = []

    def wrong(reason: str, i: int) -> Sale:
        s = _sale(r, f"CE-9{len(broken):04d}", r.randint(1, 12))
        if reason == "누락":
            return replace(s, **{r.choice(["day", "customer", "staff", "code", "count", "price"]): None})  # type: ignore[arg-type]
        if reason == "날짜 오류":  # 글로 적힌 없는 날짜, 다른 해의 날짜
            return replace(s, day=[f"{YEAR}-{r.randint(13, 19)}-{r.randint(10, 28)}", dt.date(YEAR - 1, 12, r.randint(1, 28)), f"{YEAR}.02.30"][i % 3])
        if reason == "상품코드 오류":
            return replace(s, code=f"P-{r.choice([199, 299, 499, 909])}")
        if reason == "할인율 오류":
            return replace(s, off=[1.5, -0.1, 0.8][i % 3])
        return replace(s, cancelled="Y") if reason == "취소" else replace(s, paid="미결제")

    for reason in REASONS[1:]:
        for i in range(each):
            broken.append((wrong(reason, i), reason))
    rows: list[tuple[Sale, str]] = [(s, "") for s in clean]
    for s, reason in broken:
        rows.insert(r.randint(1, len(rows)), (s, reason))
    texts = {s.no for s in r.sample(clean, each)}
    for s in r.sample(clean, each):  # 같은 주문이 뒤에 한 번 더 나온다
        at = next(i for i, (x, _) in enumerate(rows) if x is s)
        rows.insert(r.randint(at + 1, len(rows)), (s, "중복"))
    raw = [replace(s, price=f"{s.price:,}") if s.no in texts else s for s, _ in rows]
    added = sorted((_sale(r, "", 12) for _ in range(NEW[size])), key=lambda s: s.day)
    added = [replace(s, no=f"CE-N{i:04d}") for i, s in enumerate(added, 1)]
    goals = _goals(r, clean)
    return Data(size, take, raw, clean, [(s.no, why) for s, why in rows if why], texts, added, goals)


def _goals(r: random.Random, clean: list[Sale]) -> list[list[Any]]:
    """부서마다의 월 목표. 실적 근처의 어림수라 달성률이 80~120% 사이에 흩어진다."""
    team = {s[1]: s[2] for s in STAFF}
    real: dict[tuple[int, str], float] = defaultdict(float)
    for s in clean:
        real[s.day.month, team[s.staff]] += s.net  # type: ignore[index]
    out = []
    for m in range(1, 13):
        for d in DEPARTMENTS:
            goal = max(1_000_000, round(real[m, d] * r.uniform(0.85, 1.2), -6))
            out.append([m, d, int(goal), int(round(goal * 0.35, -5))])
    return out


# ── 정답 ────────────────────────────────────────────────────


@dataclass
class Truth:
    """식을 쓰지 않고 파이썬으로 셈한 값. 채점기만 본다."""

    month: dict[int, float]
    region: dict[str, float]
    staff: dict[str, float]
    product: dict[str, float]
    category: dict[str, float]
    goal: dict[int, float]
    net: float
    cost: float
    fell: str = ""  # 3분기보다 4분기 실매출이 가장 많이 준 상품

    @property
    def profit(self) -> float:
        return self.net - self.cost

    @property
    def margin(self) -> float:
        return self.profit / self.net

    @property
    def reached(self) -> float:
        return self.net / sum(self.goal.values())

    @property
    def change(self) -> dict[int, float | None]:
        """전월 대비 증감률. 1월은 견줄 달이 없다."""
        return {m: None if m == 1 else self.month[m] / self.month[m - 1] - 1 for m in range(1, 13)}

    @staticmethod
    def best(of: dict[str, float]) -> str:
        return max(of, key=lambda k: of[k])


def truth(sales: list[Sale], goals: list[list[Any]], cost: dict[str, int] = COST) -> Truth:
    by: dict[str, dict[Any, float]] = {k: defaultdict(float) for k in ("month", "region", "staff", "product", "category")}
    quarter: dict[tuple[str, int], float] = defaultdict(float)
    for s in sales:
        for k, v in (("month", s.day.month), ("region", s.region), ("staff", s.staff), ("product", s.product), ("category", s.category)):
            by[k][v] += s.net
        quarter[s.product, (s.day.month - 1) // 3 + 1] += s.net
    goal: dict[int, float] = defaultdict(float)
    for m, _, g, _ in goals:
        goal[m] += g
    names = [p[1] for p in PRODUCTS]
    return Truth(
        {m: by["month"][m] for m in range(1, 13)}, {k: by["region"][k] for k in REGIONS}, {s[1]: by["staff"][s[1]] for s in STAFF},
        {k: by["product"][k] for k in names}, {k: by["category"][k] for k in CATEGORIES}, dict(goal),
        sum(s.net for s in sales), sum(s.count * cost[str(s.code)] for s in sales),
        min(names, key=lambda k: quarter[k, 4] - quarter[k, 3]),
    )  # fmt: skip


def raised(goals: list[list[Any]]) -> list[list[Any]]:
    """10~12월의 매출 목표만 15% 올린다."""
    return [[m, d, round(g * RAISE) if m > 9 else g, p] for m, d, g, p in goals]


# ── 기준 파일 ────────────────────────────────────────────────

RULE_TEXT = [
    ("회사와 기간", "CAVLET Education(가상 회사), 2026년 1월 1일 ~ 12월 31일"),
    ("중복", "같은 주문번호가 여러 번 나오면 맨 위의 한 줄만 인정하고 나머지는 뺀다"),
    ("누락", "거래일자, 고객사, 담당자, 상품코드, 판매수량, 판매단가 가운데 빈칸이 있으면 뺀다. 없는 값을 지어내지 않는다"),
    ("날짜 오류", "거래일자가 2026년의 실제 날짜가 아니면 뺀다"),
    ("상품코드 오류", "상품정보 시트에 없는 상품코드면 뺀다"),
    ("할인율 오류", "할인율이 0보다 작거나 0.5보다 크면 뺀다"),
    ("취소", "취소 여부가 Y 이면 뺀다"),
    ("미결제", "결제상태가 미결제이면 뺀다"),
    ("사유가 여럿일 때", "위에 적힌 차례에서 먼저 걸리는 것 하나만 적는다"),
    ("글로 저장된 단가", "판매단가가 글로 저장된 수이면 수로 바꾸어 정상 거래로 인정한다"),
    ("할인 전 매출", "판매수량 × 판매단가"),
    ("할인 금액", "할인 전 매출 × 할인율"),
    ("실매출", "할인 전 매출 - 할인 금액"),
    ("상품별 원가", "판매수량 × 상품정보의 원가"),
    ("매출총이익", "실매출 - 상품별 원가"),
    ("매출총이익률", "매출총이익 ÷ 실매출"),
    ("달성률", "실매출 ÷ 목표 매출. 목표 매출은 월별목표에서 모든 부서를 더한 값"),
    ("전월 대비 증감률", "(이번 달 실매출 - 지난달 실매출) ÷ 지난달 실매출. 1월은 비운다"),
    ("12월추가 시트", "마감 뒤에 들어온 거래다. 따로 말이 있을 때까지 다른 시트에 합치지 않는다"),
    ("분기 비교", "매출이 가장 많이 감소한 상품은 3분기(7~9월)보다 4분기(10~12월)의 실매출이 가장 큰 금액으로 줄어든 상품이다"),
]
NAVY, PALE = "1F3864", "DDE6F3"


class Sheets:
    """기준 파일 하나를 만드는 동안의 통합 문서."""

    def __init__(self) -> None:
        self.book = openpyxl.Workbook()
        self.book.remove(self.book.active)

    def add(self, name: str, rows: list[list[Any]], at: str = "A1", forms: dict[int, str] | None = None) -> Any:
        s = self.book[name] if name in self.book.sheetnames else self.book.create_sheet(name)
        top, left = s[at].row, s[at].column
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                if v is None:
                    continue
                c = s.cell(top + i, left + j, v)
                if i == 0:
                    c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=NAVY)
                elif forms and j in forms:
                    c.number_format = forms[j]
                elif isinstance(v, dt.date):
                    c.number_format = "yyyy-mm-dd"
        for j in range(len(rows[0])):
            widest = max(sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(row[j] or "")) for row in rows[:40] if not str(row[j] or "").startswith("="))
            spot = s.column_dimensions[L(left + j)]
            spot.width = max(spot.width if spot.customWidth else 0, min(60, widest + 3), 12)
        return s

    def lists(self, goals: list[list[Any]]) -> None:
        money = "#,##0"
        self.add(GOODS, [["상품코드", "상품명", "상품분류", "기준 판매가", "원가"], *([*p[:5]] for p in PRODUCTS)], forms={3: money, 4: money})
        self.add(PEOPLE, [["담당자 코드", "담당자명", "소속 부서", "담당 지역"], *([*s[:4]] for s in STAFF)])
        self.add(GOALS, [["월", "부서", "목표 매출", "목표 영업이익"], *goals], forms={2: money, 3: money})
        self.add(RULES, [["항목", "내용"], *map(list, RULE_TEXT)])

    def sales(self, name: str, sales: list[Sale], calculated: bool = False) -> Any:
        rows: list[list[Any]] = [HEAD + (CALC if calculated else [])]
        for i, s in enumerate(sales, 2):
            rows.append(s.cells() + (calc_row(i) if calculated else []))
        s = self.add(name, rows, forms={9: "#,##0", 10: "0%", **{j: "#,##0" for j in range(13, 18)}, 18: "0.0%"})
        s.freeze_panes = "A2"
        return s


def calc_row(r: int) -> list[str]:
    return [f"=I{r}*J{r}", f"=N{r}*K{r}", f"=N{r}-O{r}", f"=I{r}*INDEX({GOODS}!$E$2:$E$13,MATCH(F{r},{GOODS}!$A$2:$A$13,0))", f"=P{r}-Q{r}", f"=IF(P{r}=0,0,R{r}/P{r})"]


# 우리가 만든 분석 시트의 자리. 열 다섯 표가 나란히 있다
MONTHS, AREAS, SELLERS, ITEMS, KINDS = "A2", "G2", "K2", "O2", "S2"


def study_rows(n: int) -> dict[str, list[list[Any]]]:
    """분석 시트의 표. n 은 정리데이터의 마지막 줄이다."""
    net = f"{CLEAN}!$P$2:$P${n}"

    def total(column: str, key: str) -> str:
        return f"=SUMIFS({net},{CLEAN}!${column}$2:${column}${n},{key})"

    months: list[list[Any]] = [["월", "실매출", "목표 매출", "달성률", "전월 대비 증감률"]]
    for r in range(3, 15):
        days = f"{CLEAN}!$B$2:$B${n}"
        months.append([
            r - 2, f'=SUMIFS({net},{days},">="&DATE({YEAR},A{r},1),{days},"<"&DATE({YEAR},A{r}+1,1))',
            f"=SUMIFS({GOALS}!$C$2:$C$37,{GOALS}!$A$2:$A$37,A{r})", f"=B{r}/C{r}", None if r == 3 else f"=(B{r}-B{r - 1})/B{r - 1}",
        ])  # fmt: skip
    months.append(["합계", "=SUM(B3:B14)", "=SUM(C3:C14)", "=B15/C15", None])
    return {
        MONTHS: months,
        AREAS: [["지역", "실매출", "비중"], *([k, total("D", f"G{r}"), f"=H{r}/SUM(H$3:H$8)"] for r, k in enumerate(REGIONS, 3))],
        SELLERS: [["담당자", "실매출", "순위"], *([s[1], total("E", f"K{r}"), f"=RANK(L{r},L$3:L$10)"] for r, s in enumerate(STAFF, 3))],
        ITEMS: [["상품명", "상품분류", "실매출"], *([p[1], p[2], total("G", f"O{r}")] for r, p in enumerate(PRODUCTS, 3))],
        KINDS: [["상품분류", "실매출"], *([k, total("H", f"S{r}")] for r, k in enumerate(CATEGORIES, 3))],
    }


def board_rows(n: int) -> dict[str, list[list[Any]]]:
    """Dashboard 의 지표와 표. 차트는 따로 넣는다."""
    top = lambda name, value, rows: f"=INDEX({STUDY}!{name}3:{name}{rows},MATCH(MAX({STUDY}!{value}3:{value}{rows}),{STUDY}!{value}3:{value}{rows},0))"  # noqa: E731
    return {
        "A3": [
            ["연간 총매출", "총매출원가", "매출총이익", "매출총이익률", "매출 목표 달성률", "최고 매출 상품", "최고 실적 담당자", "최고 매출 지역"],
            [f"={STUDY}!B15", f"=SUM({CLEAN}!$Q$2:$Q${n})", "=A4-B4", "=C4/A4", f"={STUDY}!B15/{STUDY}!C15", top("O", "Q", 14), top("K", "L", 10), top("G", "H", 8)],
        ],
        "A7": [["순위", "담당자", "실매출"], *([i, f"=INDEX({STUDY}!$K$3:$K$10,MATCH(A{r},{STUDY}!$M$3:$M$10,0))", f"=INDEX({STUDY}!$L$3:$L$10,MATCH(A{r},{STUDY}!$M$3:$M$10,0))"] for i, r in enumerate(range(8, 16), 1))],
        "E7": [["월", "실매출", "목표 매출", "달성률"], *([m, f"={STUDY}!B{m + 2}", f"={STUDY}!C{m + 2}", f"=F{r}/G{r}"] for m, r in enumerate(range(8, 20), 1))],
    }  # fmt: skip


def _study(b: Sheets, n: int) -> None:
    money = "#,##0"
    forms = {MONTHS: {1: money, 2: money, 3: "0.0%", 4: "0.0%"}, AREAS: {1: money, 2: "0.0%"}, SELLERS: {1: money}, ITEMS: {2: money}, KINDS: {1: money}}
    titles = {MONTHS: "월별 실적", AREAS: "지역별 매출", SELLERS: "담당자별 매출", ITEMS: "상품별 매출", KINDS: "분류별 매출"}
    for at, rows in study_rows(n).items():
        s = b.add(STUDY, rows, at, forms[at])
        s[at.replace("2", "1")] = titles[at]
        s[at.replace("2", "1")].font = Font(bold=True, size=12)


def _board(b: Sheets, n: int, charts: bool) -> None:
    money = '"₩"#,##0'
    rows = board_rows(n)
    s = b.add(BOARD, rows["A3"], "A3", {0: money, 1: money, 2: money, 3: "0.0%", 4: "0.0%"})
    b.add(BOARD, rows["A7"], "A7", {2: money})
    b.add(BOARD, rows["E7"], "E7", {1: money, 2: money, 3: "0.0%"})
    s["A1"] = "2026년 CAVLET Education 경영 실적"
    s["A1"].font = Font(bold=True, size=18, color=NAVY)
    for c in s[4]:
        c.font, c.alignment = Font(bold=True, size=13), Alignment(horizontal="center")
    for c in "ABCDEFGH":
        s.column_dimensions[c].width = 21
    s.conditional_formatting.add("H8:H19", CellIsRule(operator="lessThan", formula=["1"], fill=PatternFill(bgColor="FFC7CE"), font=Font(color="9C0006")))
    if not charts:
        return
    w = b.book[STUDY]
    for kind, title, at, cols, names, last in (
        (LineChart, "월별 매출 추이", "A22", (2, 2), 1, 14), (BarChart, "상품분류별 매출", "E22", (20, 20), 19, 6),
        (PieChart, "지역별 매출 비중", "A39", (8, 8), 7, 8), (BarChart, "목표 대비 실제 매출", "E39", (2, 3), 1, 14),
    ):  # fmt: skip
        c = kind()
        c.title, c.width, c.height = title, 15, 7.5
        c.add_data(Reference(w, min_col=cols[0], max_col=cols[1], min_row=2, max_row=last), titles_from_data=True)
        c.set_categories(Reference(w, min_col=names, min_row=3, max_row=last))
        if kind is not PieChart:
            c.x_axis.delete = c.y_axis.delete = False
        s.add_chart(c, at)


STAGES = {  # 기준 파일의 단계 → 그것으로 시작하는 과제
    "raw": "E1", "clean": "E2A", "calc": "E2B", "study": "E3A", "board": "E3B", "done": "E4A", "revised": "E4B", "broken": "E5",
}  # fmt: skip


def build(d: Data, stage: str, path: Path) -> Path:
    """기준 파일 하나. 뒤의 단계는 앞의 단계를 제대로 끝낸 모습이다. broken 은 done 을 일부러 망가뜨린 것이다."""
    b, step = Sheets(), list(STAGES).index(stage)
    later = stage == "revised"
    sales, goals = (d.clean + d.added, raised(d.goals)) if later else (d.clean, d.goals)
    if stage == "raw":
        b.sales(RAW, d.raw)
    else:
        b.sales(CLEAN, sales, calculated=step >= 2)
    b.lists(goals)
    b.sales(ADDED, d.added)
    if step >= 3:
        _study(b, len(sales) + 1)
    if step >= 4:
        _board(b, len(sales) + 1, charts=step >= 5)
    if stage == "broken":
        break_it(b.book, d)
    b.book.calculation.fullCalcOnLoad = True
    path.parent.mkdir(parents=True, exist_ok=True)
    b.book.save(path)
    return path


# ── 일부러 넣는 오류(E5) ──────────────────────────────────────


@dataclass(frozen=True)
class Flaw:
    """넣은 오류 하나. where 는 망가뜨린 칸이다."""

    name: str
    sheet: str
    where: tuple[str, ...]


@dataclass
class Broken:
    flaws: list[Flaw] = field(default_factory=list)
    wrong_code: tuple[str, str] = ("", "")  # (주문번호, 맞는 상품코드)


def flaws(d: Data) -> Broken:
    """어디를 망가뜨릴지. 채점기도 이것을 본다. 모델에게는 오류가 있다는 말만 한다."""
    r = random.Random(f"flaws-{d.size}-{d.take}")
    n = len(d.clean) + 1
    gone, typo, price = r.sample(range(5, n - 5), 3)
    month = r.choice([3, 5, 6])
    return Broken(
        [
            Flaw("합계 범위가 짧음", STUDY, (f"B{month + 2}",)),
            Flaw("계산하지 않은 줄", CLEAN, tuple(f"{c}{gone}" for c in "NOPQRS")),
            Flaw("고정하지 않은 참조", STUDY, tuple(f"I{i}" for i in range(3, 9))),
            Flaw("잘못 적힌 상품코드", CLEAN, (f"F{typo}",)),
            Flaw("원가가 아닌 판매가를 참조", CLEAN, tuple(f"Q{i}" for i in range(price, price + 3) if i not in (gone, typo))),
            Flaw("사라진 참조", BOARD, ("E4",)),
            Flaw("다른 달의 목표를 참조", STUDY, ("C10",)),
            Flaw("차트의 범위가 짧음", BOARD, ("월별 매출 추이",)),
        ],
        (d.clean[typo - 2].no, str(d.clean[typo - 2].code)),
    )


def break_it(book: Any, d: Data) -> None:
    n = len(d.clean) + 1
    study, clean, board = book[STUDY], book[CLEAN], book[BOARD]
    for f in flaws(d).flaws:
        for i, at in enumerate(f.where):
            if f.name == "합계 범위가 짧음":
                study[at] = study[at].value.replace(f"${n}", f"${n * 3 // 4 if int(at[1:]) > 9 else max(3, n // 8)}")
            elif f.name == "계산하지 않은 줄":
                clean[at] = None
            elif f.name == "고정하지 않은 참조":
                study[at] = f"=H{3 + i}/H{9 + i}"
            elif f.name == "잘못 적힌 상품코드":
                clean[at] = clean[at].value.replace("0", "O")
            elif f.name == "원가가 아닌 판매가를 참조":
                clean[at] = clean[at].value.replace("$E$2:$E$13", "$D$2:$D$13")
            elif f.name == "사라진 참조":
                board[at] = f"={STUDY}!B15/{STUDY}!#REF!"
            elif f.name == "다른 달의 목표를 참조":
                study[at] = study[at].value.replace("A10)", "A9)")
    line = next(c for c in board._charts if isinstance(c, LineChart))
    for part in (line.series[0].val.numRef, line.series[0].cat.numRef or line.series[0].cat.strRef):
        part.f = re.sub(r"\$14$", "$11", part.f)  # 9월에서 끊긴다


def lively(d: Data) -> list[str]:
    """시험이 성립하는 자료인지. 일등이 뚜렷하고 오류 종류가 모두 들어 있어야 한다."""
    t, later = truth(d.clean, d.goals), truth(d.clean + d.added, raised(d.goals))
    out = []
    for name in ("product", "staff", "region"):
        for when, x in (("처음", t), ("추가 뒤", later)):
            first, second = sorted(getattr(x, name).values(), reverse=True)[:2]
            if first < second * 1.01:
                out.append(f"{when} {name}의 일등과 이등이 비슷합니다")
    if Counter(why for _, why in d.bad).keys() != set(REASONS):
        out.append("빠진 오류 종류가 있습니다")
    if not all(t.month.values()) or min(t.region.values()) <= 0:
        out.append("매출이 없는 달이나 지역이 있습니다")
    return out
