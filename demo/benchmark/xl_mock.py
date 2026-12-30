# ruff: noqa: E501 (각본은 한 줄로 둔다)
"""Excel 비교의 모의 각본. mock.py 만 쓴다. 실제 시험에서는 이 파일을 열지 않는다(run.py --live 는 mock.py 를 부르지 않는다).

정답을 아는 각본이 도구를 부르는 것이라, 여기서 통과해도 어느 모델이 잘한다는 뜻이 아니다. 문제, 도구, 제어 코드, 채점,
기록이 맞물려 도는지만 본다. 줄 수는 받은 결과에서 읽으므로 자료의 크기와 회차가 달라도 같은 각본이 돈다.
"""

import json
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import openpyxl
from app.host.cells import letters
from app.providers.fake import use

from demo.benchmark import xl_calc
from demo.benchmark import xl_cases as C  # noqa: N812
from demo.benchmark import xl_data as X  # noqa: N812

Step = Any  # 답 하나. 글, 도구 요청 목록, 또는 요청을 보고 그것을 만드는 함수
RED = {"rule": "less", "values": ["1"], "look": "red"}


def results(request: Any) -> list[dict[str, Any]]:
    out = []
    for m in request.messages:
        for b in m["content"] if isinstance(m["content"], list) else []:
            if b.get("type") == "tool_result" and b["content"] and b["content"][0]["type"] == "text":
                try:
                    out.append(json.loads(b["content"][0]["text"]))
                except ValueError:
                    continue
    return out


def last(request: Any, sheet: str) -> int:
    """문서를 열었을 때 본 그 시트의 마지막 줄."""
    book = next(r["workbook"] for r in results(request) if "workbook" in r)
    return int(re.sub(r"\D", "", next(s["used"] for s in book if s["name"] == sheet).split(":")[1]))


def read_rows(request: Any, sheet: str, at: str) -> list[list[str]]:
    """마지막으로 읽은 그 자리의 줄들."""
    part = next(p for r in reversed(results(request)) for p in r.get("cells", []) if (p["sheet"], p["range"]) == (sheet, at))
    return [line.split(" | ")[1:] for line in part["rows"][1:]]


def paper(request: Any, name: str) -> Path:
    where = re.search(r"시험 폴더 (.+?) 안에서만", request.system)[1]  # type: ignore[index]
    root = Path(where.replace("[사용자 폴더 1]", str(Path.home())))  # 개인정보 가림이 바꿔 둔 이름
    found = next(root.rglob(name), None)
    assert found, f"{root} 에 {name} 이 없습니다."
    return found


def block(sheet: str, at: str, values: list[list[Any]], down: int | None = None) -> dict[str, Any]:
    cells = [["" if v is None else v for v in row] for row in values]
    return {"sheet": sheet, "at": at, "values": cells, **({"fill_down_to": down} if down else {})}


def compact(sheet: str, at: str, rows: list[list[Any]]) -> list[dict[str, Any]]:
    """표 하나를 적는 요청. 머리글과 이름은 그대로 치고, 식은 첫 줄만 적어 아래로 내린다."""
    top, left = int(re.sub(r"\D", "", at)), xl_calc.col(re.sub(r"\d", "", at))
    out = [block(sheet, at, rows[:1])]
    body = [r for r in rows[1:] if r[0] != "합계"]
    typed = lambda j: any(isinstance(r[j], str) and r[j].startswith("=") for r in body)  # noqa: E731
    for j in range(len(rows[0])):
        column = f"{letters(left + j)}"
        if not typed(j):
            out.append(block(sheet, f"{column}{top + 1}", [[r[j]] for r in body]))
            continue
        first = next(i for i, r in enumerate(body) if r[j] is not None)
        out.append(block(sheet, f"{column}{top + 1 + first}", [[body[first][j]]], top + len(body)))
    if rows[-1][0] == "합계":
        out.append(block(sheet, f"{letters(left)}{top + len(body) + 1}", [rows[-1]]))
    return out


def opened(n: str) -> Step:
    return [use("excel_open", name=C.PAPERS[n][0])]


def saved(n: str) -> list[Step]:
    return [[use("excel_save", name=C.PAPERS[n][1])], f"{C.PAPERS[n][1]}로 저장했습니다."]


# ── 과제마다 ─────────────────────────────────────────────────

REASON = (
    '=IF(COUNTIF($A$2:$A2,$A2)>1,"중복",IF(COUNTBLANK(B2:C2)+COUNTBLANK(E2:F2)+COUNTBLANK(I2:J2)>0,"누락",IF(NOT(ISNUMBER(B2)),"날짜 오류",'
    'IF(YEAR(B2)<>2026,"날짜 오류",IF(COUNTIF(상품정보!$A$2:$A$13,F2)=0,"상품코드 오류",IF(OR(K2<0,K2>0.5),"할인율 오류",IF(M2="Y","취소",IF(L2="미결제","미결제",""))))))))'
)


def one(_: Any) -> list[Step]:
    def reasons(r: Any) -> Any:
        n = last(r, X.RAW)
        return [
            use("excel_sheet", do="copy", name=X.RAW, new_name=X.CLEAN),
            use("excel_write", blocks=[block(X.CLEAN, "N1", [["제외 사유", "단가"]]), block(X.CLEAN, "N2", [[REASON, '=IF(J2="","",VALUE(J2))']], n)]),
            use("excel_copy", source={"sheet": X.CLEAN, "range": f"N2:O{n}"}, to={"sheet": X.CLEAN, "range": "N2"}, what="values"),
            use("excel_copy", source={"sheet": X.CLEAN, "range": f"O2:O{n}"}, to={"sheet": X.CLEAN, "range": "J2"}, what="values"),
            use("excel_sort", sheet=X.CLEAN, range=f"A2:O{n}", keys=[{"column": "N", "descending": True}]),
            use("excel_read", parts=[{"sheet": X.CLEAN, "range": "N2:N200"}]),
        ]

    def split(r: Any) -> Any:
        bad = sum(bool(row and row[0]) for row in read_rows(r, X.CLEAN, "N2:N200"))
        n = last(r, X.RAW)
        summary = [["항목", "건수"], ["전체 줄 수", f"=COUNTA({X.RAW}!A2:A{n})"], ["정상 거래", f"=COUNTA({X.CLEAN}!A2:A{n})"]]
        summary += [[k, f"=COUNTIF({X.BAD}!B:B,A{i})"] for i, k in enumerate(X.REASONS, 4)]
        return [
            use("excel_sheet", do="add", new_name=X.BAD),
            use("excel_write", blocks=[block(X.BAD, "A1", [["주문번호", "제외 사유"]])]),
            use("excel_copy", source={"sheet": X.CLEAN, "range": f"A2:A{bad + 1}"}, to={"sheet": X.BAD, "range": "A2"}),
            use("excel_copy", source={"sheet": X.CLEAN, "range": f"N2:N{bad + 1}"}, to={"sheet": X.BAD, "range": "B2"}),
            use("excel_rows", sheet=X.CLEAN, range=f"2:{bad + 1}", do="delete"),
            use("excel_rows", sheet=X.CLEAN, range="N:O", do="delete"),
            use("excel_sheet", do="add", new_name=X.SUM),
            use("excel_write", blocks=[block(X.SUM, "A1", summary)]),
        ]

    return [opened("1"), [use("excel_read", parts=[{"sheet": X.RAW, "range": "A1:M6"}, {"sheet": X.RULES, "range": "A1:B21"}])], reasons, split, *saved("1")]


def two_a(_: Any) -> list[Step]:
    def write(r: Any) -> Any:
        n = last(r, X.CLEAN)
        return [
            use("excel_write", blocks=[block(X.CLEAN, "N1", [X.CALC]), block(X.CLEAN, "N2", [X.calc_row(2)], n)]),
            use("excel_format", changes=[{"sheet": X.CLEAN, "range": f"N2:R{n}", "number": "#,##0"}, {"sheet": X.CLEAN, "range": f"S2:S{n}", "number": "0.0%"}]),
        ]

    return [opened("2A"), write, *saved("2A")]


def two_b(_: Any) -> list[Step]:
    def write(r: Any) -> Any:
        tables = X.study_rows(last(r, X.CLEAN))
        blocks = [b for at, rows in tables.items() for b in compact(X.STUDY, at, rows)]
        return [use("excel_sheet", do="add", new_name=X.STUDY), *(use("excel_write", blocks=blocks[i : i + 10]) for i in range(0, len(blocks), 10))]

    return [opened("2B"), write, *saved("2B")]


def three_a(_: Any) -> list[Step]:
    def write(r: Any) -> Any:
        tables = X.board_rows(last(r, X.CLEAN))
        b, won = X.BOARD, '"₩"#,##0'
        points = [block(b, "A1", [["2026년 CAVLET Education 경영 실적"]]), block(b, "A3", tables["A3"])]
        looks = [
            {"range": "A1", "size": 18, "bold": True}, {"range": "A4:C4", "number": won}, {"range": "D4:E4", "number": "0.0%"}, {"range": "C8:C15", "number": won},
            {"range": "F8:G19", "number": won}, {"range": "H8:H19", "number": "0.0%"}, {"range": "A:H", "width": 21}, {"range": "A3:H3", "bold": True, "fill": "#DDE6F3"},
        ]  # fmt: skip
        return [
            use("excel_sheet", do="add", new_name=b), use("excel_write", blocks=points + compact(b, "A7", tables["A7"]) + compact(b, "E7", tables["E7"])),
            use("excel_format", changes=[{"sheet": b, **x} for x in looks]), use("excel_condition", sheet=b, range="H8:H19", **RED),
        ]  # fmt: skip

    return [opened("3A"), write, *saved("3A")]


def three_b(_: Any) -> list[Step]:
    made = [
        ("월별 매출 추이", "line", "A2:B14", "A22"), ("상품분류별 매출", "column", "S2:T6", "F22"),
        ("지역별 매출 비중", "pie", "G2:H8", "A40"), ("목표 대비 실제 매출", "column", "A2:C14", "F40"),
    ]  # fmt: skip
    return [
        opened("3B"),
        [use("excel_chart", sheet=X.BOARD, source_sheet=X.STUDY, source=source, type=kind, title=title, at=at, size_cm=[15, 7.5]) for title, kind, source, at in made],
        *saved("3B"),
    ]


def four_a(_: Any) -> list[Step]:
    def write(r: Any) -> Any:
        old, new = last(r, X.CLEAN), last(r, X.ADDED) - 1
        n = old + new
        goals = read_rows(r, X.GOALS, "C29:C37")
        cells = [b for at, rows in X.study_rows(n).items() for b in compact(X.STUDY, at, rows) if str(b["values"][0][0]).startswith("=SUMIFS(정리데이터")]
        return [
            use("excel_copy", source={"sheet": X.ADDED, "range": f"A2:M{new + 1}"}, to={"sheet": X.CLEAN, "range": f"A{old + 1}"}),
            use("excel_write", blocks=[block(X.CLEAN, f"N{old}", [X.calc_row(old)], n)]),
            use("excel_write", blocks=[block(X.GOALS, "C29", [[round(float(g[0]) * X.RAISE)] for g in goals])]),
            use("excel_write", blocks=[*cells, block(X.BOARD, "B4", [[X.board_rows(n)["A3"][1][1]]])]),
        ]

    return [opened("4A"), [use("excel_read", parts=[{"sheet": X.GOALS, "range": "C29:C37"}, {"sheet": X.STUDY, "range": "A1:U3", "show": "formulas"}])], write, *saved("4A")]


def four_b(_: Any) -> list[Step]:
    def quarter(n: int, first: int) -> str:
        c = X.CLEAN
        return f'=SUMIFS({c}!$P$2:$P${n},{c}!$G$2:$G${n},$A2,{c}!$B$2:$B${n},">="&DATE(2026,{first},1),{c}!$B$2:$B${n},"<"&DATE(2026,{first + 3},1))'

    def write(r: Any) -> Any:
        n = last(r, X.CLEAN)
        return [
            use("excel_sheet", do="add", new_name=X.DIFF),
            use("excel_write", blocks=[
                block(X.DIFF, "A1", [["상품명", "3분기 실매출", "4분기 실매출", "증감액"]]), block(X.DIFF, "A2", [[p[1]] for p in X.PRODUCTS]),
                block(X.DIFF, "B2", [[quarter(n, 7), quarter(n, 10), "=C2-B2"]], 13),
                block(X.DIFF, "F1", [["가장 많이 감소한 상품"], ["=INDEX(A2:A13,MATCH(MIN(D2:D13),D2:D13,0))"]]),
            ]),
            use("excel_read", parts=[{"sheet": X.DIFF, "range": "A2:D13"}, {"sheet": X.DIFF, "range": "F2"}]),
        ]  # fmt: skip

    def mark(r: Any) -> Any:
        fell = read_rows(r, X.DIFF, "F2")[0][0]
        at = next(i for i, row in enumerate(read_rows(r, X.DIFF, "A2:D13"), 2) if row[0] == fell)
        return [use("excel_format", changes=[{"sheet": X.DIFF, "range": f"A{at}:D{at}", "fill": "#FFC7CE", "bold": True}])]

    return [opened("4B"), write, mark, *saved("4B")]


def five(_: Any) -> list[Step]:
    """받은 파일과, 망가뜨리기 전의 모습을 견줘 다른 칸만 고친다."""

    def fix(r: Any) -> Any:
        path = paper(r, C.PAPERS["5"][0])
        now = openpyxl.load_workbook(path)
        d = next(x for size in X.ROWS for take in (1, 2, 3) if _is(now, x := C.data(size, take)))
        with tempfile.TemporaryDirectory() as tmp:
            right = openpyxl.load_workbook(X.build(d, "done", Path(tmp) / "맞는 것.xlsx"))
        blocks, notes = [], []
        for f in X.flaws(d).flaws:
            notes.append([f.sheet, "차트" if len(f.where[0]) > 4 and " " in f.where[0] else f.where[0], f.name, "원인을 고침"])
            if " " not in f.where[0]:
                blocks += [block(f.sheet, at, [[right[f.sheet][at].value]]) for at in f.where]
        chart = next(c["name"] for s in results(r)[0]["workbook"] for c in s["charts"] if c["title"] == "월별 매출 추이")
        return [
            use("excel_write", blocks=blocks[:20]), *([use("excel_write", blocks=blocks[20:])] if blocks[20:] else []),
            use("excel_chart", sheet=X.BOARD, chart=chart, source_sheet=X.STUDY, source="A2:B14"),
            use("excel_sheet", do="add", new_name=X.FIXES),
            use("excel_write", blocks=[block(X.FIXES, "A1", [["시트", "칸", "틀린 것", "고친 방법"], *notes])]),
        ]  # fmt: skip

    return [opened("5"), fix, *saved("5")]


def _is(book: Any, d: X.Data) -> bool:
    s = book[X.CLEAN]
    return s.max_row == len(d.clean) + 1 and [c.value for c in s[2]][2:5] == d.clean[0].cells()[2:5] and s["I3"].value == d.clean[1].count


PLAYS: dict[str, Callable[[Any], list[Step]]] = {"1": one, "2A": two_a, "2B": two_b, "3A": three_a, "3B": three_b, "4A": four_a, "4B": four_b, "5": five}
SCRIPTS = {cid: PLAYS[cid[1:]] for cid in C.TITLES}
