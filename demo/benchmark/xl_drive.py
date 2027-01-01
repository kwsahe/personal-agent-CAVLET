# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""단계 A: 모델 없이 실제 Excel 을 움직여 본다(드라이버 검증). 사용법: .venv\\Scripts\\python.exe demo\\benchmark\\xl_drive.py [X03 X07 …]

**실제 마우스와 키보드가 움직인다. PC 앞의 사람이 허락했을 때만 돌린다.** 여기서 통과한 것은 "프로그램 제어 성공"이고
AI 가 스스로 해낸 것이 아니다. 여기에 쓰는 글과 수는 시험용 견본이며 비교 과제의 답이 아니다.

하나가 떨어져도 뒤의 것을 마저 한다. 무엇이 안 되는지 한 번에 알려는 시험이다. 떨어진 뒤에는 Esc 로 창을 닫고 이어 간다.
"""

import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "demo/youtube/hancom"), str(ROOT / "demo/windows"), str(ROOT / "backend"), str(ROOT)]
from app.tools.ui_driver import UiError  # noqa: E402

from demo.benchmark import report  # noqa: E402
from demo.benchmark import xl_data as X  # noqa: E402, N812

LOGS = report.LOGS / "excel-driver"
SMALL = [["품목", "지역", "수량", "단가"], ["연필", "서울", "12", "1500"], ["공책", "부산", "7", "3200"], ["지우개", "서울", "30", "800"], ["가위", "대전", "4", "5400"]]
LOOKS: dict[str, Any] = {
    "number": '"₩"#,##0', "bold": True, "size": 14.0, "color": "#1F3864", "fill": "#DDE6F3", "align": "center", "wrap": True,
    "border": True, "width": 18.0, "height": 30.0,
}  # fmt: skip
RULES = {
    "greater": ["10"], "less": ["5"], "between": ["5", "10"], "equal": ["7"], "contains": ["1"], "duplicate": [], "top": ["2"], "bottom": ["2"],
    "above_average": [], "below_average": [], "data_bar": [], "color_scale": [],
}  # fmt: skip


class Trouble(Exception):
    """기대와 다르다."""


def need(ok: object, why: str) -> None:
    if not ok:
        raise Trouble(why)


class Session:
    def __init__(self, host: Any, folder: Path) -> None:
        self.host, self.folder, self.turn = host, folder, 0
        stamp = datetime.now().strftime("%m%d_%H%M%S")
        self.first, self.given = f"드라이버_{stamp}.xlsx", f"기준_{stamp}.xlsx"

    async def do(self, what: str, /, **args: Any) -> dict[str, Any]:
        self.turn += 1
        return await self.host.excel(self.turn, what, **args)

    async def state(self) -> dict[str, Any]:
        self.turn += 1
        return await self.host.state(self.turn)

    async def write(self, sheet: str | None, at: str, values: list[list[str]], down: int | None = None) -> list[str]:
        out = await self.do("write", blocks=[{"sheet": sheet, "at": at, "values": values, "fill_down_to": down}])
        return out["written"][0]["rows"]

    async def cells(self, sheet: str | None, where: str, show: str = "values") -> list[list[str]]:
        out = await self.do("read", parts=[{"sheet": sheet, "range": where, "show": show}])
        return [line.split(" | ")[1:] for line in out["cells"][0]["rows"][1:]]

    async def look(self, where: str, sheet: str | None = None, **kw: Any) -> None:
        blank = dict.fromkeys([*LOOKS, "merge"])
        await self.do("format", changes=[{"sheet": sheet, "range": where, "freeze": False, **blank, **kw}])

    async def chart(self, chart: str | None = None, **kw: Any) -> dict[str, Any]:
        blank = dict.fromkeys(("sheet", "source_sheet", "source", "type", "title", "at", "size_cm"))
        return await self.do("chart", chart=chart, want={**blank, "delete": False, **kw})

    async def many(self, tries: dict[str, Any]) -> str:
        """비슷한 것 여러 개를 하나씩 해 보고 안 된 것을 모아 알린다."""
        bad, slow = [], []
        for name, run in tries.items():
            began = time.monotonic()
            try:
                await run()
            except (UiError, Trouble) as e:
                if getattr(e, "code", "") in ("USER_INPUT", "USER_BUSY", "EMERGENCY_STOP"):
                    raise
                bad.append(f"{name}({getattr(e, 'code', '')} {e})")
                await self.calm()
            slow.append(f"{name} {time.monotonic() - began:.1f}")
        need(not bad, f"{len(tries)}개 가운데 {len(bad)}개: {' / '.join(bad)}")
        return f"{len(tries)}개 모두 됨. 걸린 초: {', '.join(slow)}"

    async def calm(self) -> None:
        """남은 창을 Esc 로 닫는다."""
        for _ in range(3):
            s = await self.state()
            if not s["active_window"] or s["active_window"].get("kind", "frame") == "frame":
                return
            print(f"      남은 창: {s['active_window'].get('title')}", flush=True)
            await self.host.act(self.turn, "key", None, key="Escape", repeat=1, expect=s["signature"])
            await asyncio.sleep(0.5)

    # ── 시험 ─────────────────────────────────────────────────

    async def x01(self) -> str:
        """Excel 실행과 빈 통합 문서"""
        await self.host.launch("excel")
        s = await self.state()
        need(s["active_window"]["application"] == "Microsoft Excel", f"앞의 창이 Excel 이 아니다: {s['active_window']}")
        out = await self.do("read", parts=[])
        need([w["used"] for w in out["workbook"]] == ["A1"], f"빈 문서가 아니다: {out['workbook']}")
        return f"{s['active_window']['title']}, 시트 {[w['name'] for w in out['workbook']]}"

    async def x02(self) -> str:
        """시트 이름 바꾸기, 넣기, 복사, 지우기"""
        await self.do("sheet", act="rename", name=None, new_name="자료")
        out = await self.do("sheet", act="add", name=None, new_name="정리 결과")
        need(sorted(out["sheets"]) == ["자료", "정리 결과"], f"{out['sheets']}")
        await self.do("sheet", act="copy", name="자료", new_name="사본")
        out = await self.do("sheet", act="delete", name="사본", new_name=None)
        need(sorted(out["sheets"]) == ["자료", "정리 결과"], f"{out['sheets']}")
        return f"{out['sheets']}"

    async def x03(self) -> str:
        """글, 수, 날짜, 퍼센트, 식 쓰기"""
        await self.write("자료", "A1", SMALL)
        got = await self.write("자료", "F1", [["날짜", "비율", "여러 줄", "글로 된 수"], ["2026-03-05", "12.5%", "첫 줄\n둘째 줄", "'007"]])
        need("2026-03-05" in got[2] and '"2026-03-05"' not in got[2] and "0.125" in got[2] and '"007"' in got[2], f"{got}")
        got = await self.write("자료", "E1", [["금액"], ["=C2*D2"]], 5)
        need(got[-1].endswith("21600"), f"{got}")
        return " / ".join(got)

    async def x04(self) -> str:
        """위 칸을 보고 저절로 채우는 글을 막기"""
        await self.write("정리 결과", "H1", [["2026년 실적"], ["2"], ["서울특별시"], ["서울"]])
        got = await self.cells("정리 결과", "H1:H4")
        need([r[0] for r in got] == ["2026년 실적", "2", "서울특별시", "서울"], f"{got}")
        return f"{[r[0] for r in got]}"

    async def x05(self) -> str:
        """식 1,200줄 자동 채우기"""
        await self.write("정리 결과", "A1", [["번호", "두 배"], ["=MAX(A1)+1", "=A2*2"]], 1201)
        got = await self.cells("정리 결과", "A1201:B1201")
        need(got == [["1200", "2400"]], f"{got}")
        return f"마지막 줄 {got[0]}"

    async def x06(self) -> str:
        """틀린 식의 알림을 읽고 닫기"""
        try:
            await self.write("자료", "A20", [["=C2+"]])
        except UiError as e:
            need(e.code == "NOT_ACCEPTED", f"{e.code} {e}")
            await self.write("자료", "A21", [["괜찮음"]])
            return str(e)
        raise Trouble("틀린 식인데 받았다")

    async def x07(self) -> str:
        """서식 하나씩"""
        tries = {k: (lambda k=k, v=v: self.look("D2:D5", "자료", **{k: v})) for k, v in LOOKS.items()}
        tries |= {
            "fill 없앰": lambda: self.look("D2", "자료", fill=""), "color 다시": lambda: self.look("D2", "자료", color="#C00000"), "왼쪽": lambda: self.look("A1", "자료", align="left"),
            "merge": lambda: self.look("A10:C10", "자료", merge=True), "merge 풀기": lambda: self.look("A10:C10", "자료", merge=False),
            "width auto": lambda: self.look("A:H", "자료", width="auto"), "height auto": lambda: self.look("1:5", "자료", height="auto"), "퍼센트": lambda: self.look("G2", "자료", number="0.0%"),
            "텍스트(@)": lambda: self.look("G3", "자료", number="@"),
            "섞인 굵기": lambda: self.look("A1:D2", "자료", bold=True), "틀 고정": lambda: self.look("A2", "자료", freeze=True),
        }  # fmt: skip
        return await self.many(tries)

    async def x08(self) -> str:
        """줄과 열 넣고 지우기"""
        await self.do("lines", sheet="자료", where="3:4", act="insert")
        need((await self.cells("자료", "A5:A5"))[0][0] == "공책", "줄이 밀리지 않았다")
        await self.do("lines", sheet="자료", where="3:4", act="delete")
        await self.do("lines", sheet="자료", where="B:B", act="insert")
        await self.do("lines", sheet="자료", where="B:B", act="delete")
        # 위 줄을 가리키는 식이 있는 줄을 지운다. 식의 값이 바뀌어도 한 줄만 지우고 됐다고 해야 한다
        await self.write("정리 결과", "A1301", [["10"], ["20"], ["40"], ["80"]])
        await self.write("정리 결과", "B1302", [["=A1302-A1301"]], 1304)
        await self.do("lines", sheet="정리 결과", where="1302:1302", act="delete")
        left = await self.cells("정리 결과", "A1301:A1304")
        need([r[0] for r in left] == ["10", "40", "80", ""], f"{left}")
        await self.do("lines", sheet="정리 결과", where="1301:1304", act="delete")
        got = await self.cells("자료", "A3:E3")
        need(got[0][:2] == ["공책", "부산"] and got[0][4] == "22400", f"{got}")
        return f"{got[0]}"

    async def x09(self) -> str:
        """복사해 붙여넣기(모두, 값만, 서식만)"""
        spot = lambda s, r: {"sheet": s, "range": r}  # noqa: E731
        await self.do("copy", source=spot("자료", "A1:E5"), to=spot("정리 결과", "J1"), what="all")
        need((await self.cells("정리 결과", "N2:N2", "formulas"))[0][0].startswith("="), "식이 옮겨지지 않았다")
        await self.do("copy", source=spot("자료", "A1:E5"), to=spot("정리 결과", "J10"), what="values")
        got = await self.cells("정리 결과", "N11:N11", "formulas")
        need(got[0][0] == "18000", f"값만 붙지 않았다: {got}")
        await self.do("copy", source=spot("자료", "D2"), to=spot("정리 결과", "M11:M14"), what="formats")
        got = await self.cells("정리 결과", "M11:M11", "shown")
        need("₩" in got[0][0], f"서식이 붙지 않았다: {got}")
        return f"{got[0][0]}"

    async def x10(self) -> str:
        """정렬(기준 둘)"""
        await self.do("sort", sheet="자료", where="A2:E5", keys=[{"column": "B", "descending": False}, {"column": "C", "descending": True}])
        got = [r[:3] for r in await self.cells("자료", "A2:C5")]
        need([r[0] for r in got] == ["가위", "공책", "지우개", "연필"], f"{got}")
        return f"{got}"

    async def x11(self) -> str:
        """거르기와 해제"""
        got = await self.do("filter", sheet="자료", where="A1:E5", column="B", contains="서울")
        need((got["shown_rows"], got["all_rows"]) == (2, 4), f"{got}")
        got = await self.do("filter", sheet="자료", where="A1:E5", column="B", contains=None)
        need(got["shown_rows"] == 4, f"{got}")
        got = await self.do("filter", sheet="자료", where="A:E", column="B", contains="서울")
        need(got["shown_rows"] == 2 and got["all_rows"] < 100, f"열 전체: {got}")
        await self.do("filter", sheet="자료", where="A:E", column="B", contains=None)
        return "4줄 가운데 2줄만 보였다가 모두 보임"

    async def x12(self) -> str:
        """조건부 서식 하나씩"""

        async def one(rule: str, values: list[str], look: str) -> None:
            await self.do("condition", sheet="자료", where="C2:C5", rule=rule, values=values, look=look)

        tries = {k: (lambda k=k, v=v, c=c: one(k, v, c)) for (k, v), c in zip(RULES.items(), ["red", "yellow", "green"] * 4, strict=True)}
        return await self.many(tries | {"clear": lambda: one("clear", [], "red")})

    async def x13(self) -> str:
        """차트 종류마다 만들기"""
        made = lambda i, k, src: self.chart(sheet="정리 결과", source_sheet="자료", source=src, type=k, title=f"{k} 견본", at=f"D{20 + 18 * i}", size_cm=[12.0, 7.0])  # noqa: E731
        kinds = {"column": "A1:A5,C1:C5", "line": "A1:A5,C1:C5", "pie": "A1:A5,E1:E5", "bar": "A1:A5,C1:D5", "doughnut": "A1:A5,C1:C5"}
        tries: dict[str, Any] = {k: (lambda i=i, k=k, src=src: made(i, k, src)) for i, (k, src) in enumerate(kinds.items())}
        return await self.many(tries | {"수로 된 첫 열": self.months})

    async def months(self) -> None:
        """달처럼 수로 된 첫 열도 가로축의 이름이 되는지. 그냥 그리면 Excel 은 계열로 본다."""
        await self.write("자료", "H10", [["월", "실적", "계획"], ["4", "50", "40"], ["5", "70", "60"], ["6", "65", "60"]])
        out = await self.chart(sheet="정리 결과", source_sheet="자료", source="H10:J13", type="column", title="달마다", at="M2", size_cm=[12.0, 7.0])
        want = ["=SERIES(자료!$I$10,자료!$H$11:$H$13,자료!$I$11:$I$13,1)", "=SERIES(자료!$J$10,자료!$H$11:$H$13,자료!$J$11:$J$13,2)"]
        need(out["chart"]["series"] == want, f"{out['chart']['series']}")
        out = await self.chart(out["chart"]["name"], sheet="정리 결과", source_sheet="자료", source="H10:H12,J10:J12")
        need(out["chart"]["series"] == ["=SERIES(자료!$J$10,자료!$H$11:$H$12,자료!$J$11:$J$12,1)"], f"고친 뒤 {out['chart']['series']}")
        await self.write("자료", "L10", [["해", "가", "나", "다", "라"], ["2024", "5", "6", "7", "8"], ["2025", "6", "7", "8", "9"]])
        out = await self.chart(sheet="정리 결과", source_sheet="자료", source="L10:P12", type="column", title="해마다", at="M20", size_cm=[12.0, 7.0])
        want = [f"=SERIES(자료!${c}$10,자료!$L$11:$L$12,자료!${c}$11:${c}$12,{i})" for i, c in enumerate("MNOP", 1)]
        need(out["chart"]["series"] == want, f"넓은 표 {out['chart']['series']}")

    async def x14(self) -> str:
        """차트 고치기와 지우기"""
        found = [c for w in (await self.do("read", parts=[]))["workbook"] for c in w["charts"]]
        need(len(found) >= 2, f"차트가 {len(found)}개")
        first, last = found[0], found[-1]
        out = await self.chart(first["name"], sheet=first["sheet"], source_sheet="자료", source="A1:A4,C1:C4")
        out = await self.chart(first["name"], sheet=first["sheet"], title="고친 제목", type="bar", size_cm=[14.0, 8.0])
        need((out["chart"]["title"], out["chart"]["type"]) == ("고친 제목", "bar"), f"{out['chart']}")
        out = await self.chart(last["name"], sheet=last["sheet"], delete=True)
        need(len(out["charts"]) == len(found) - 1, "지워지지 않았다")
        return f"{next(c for c in out['charts'] if c['name'] == first['name'])}"

    async def x15(self) -> str:
        """새 이름으로 저장, 고쳐서 다시 저장"""
        path = self.folder / self.first
        await self.do("save", path=str(path), again=False)
        need(path.is_file(), "파일이 없다")
        await self.write("자료", "A30", [["다시 저장"]])
        await self.do("save", path=str(path), again=True)
        import openpyxl

        need(openpyxl.load_workbook(path)["자료"]["A30"].value == "다시 저장", "고친 것이 저장되지 않았다")
        return f"{path.stat().st_size:,}바이트"

    async def x16(self) -> str:
        """1,200건 보고서 열고 읽기"""
        X.build(X.make(), "done", self.folder / self.given)
        out = await self.do("open", path=str(self.folder / self.given))
        names = {w["name"]: (w["used"], len(w["charts"])) for w in out["workbook"]}
        need(names[X.CLEAN][0].endswith("1201") and names[X.BOARD][1] == 4, f"{names}")
        got = await self.cells(X.BOARD, "A4:H4", "shown")
        need("₩" in got[0][0], f"{got}")
        rows = await self.cells(X.CLEAN, "A1:S30")
        need(len(rows) == 30, f"{len(rows)}줄")
        kinds = sorted(c["type"] for w in out["workbook"] for c in w["charts"])
        return f"{got[0]}, 차트 {kinds}"

    async def x17(self) -> str:
        """채점용 재계산(숨긴 Excel, 사본)"""
        from demo.benchmark import xl_recalc

        path, truth = self.folder / self.given, X.truth(X.make().clean, X.make().goals)
        found = await asyncio.to_thread(xl_recalc.recalc, path, [])
        need(abs(found[X.BOARD][4, 1] - truth.net) < 1, f"{found[X.BOARD].get((4, 1))}과 {truth.net}")
        after = await asyncio.to_thread(xl_recalc.recalc, path, [(X.CLEAN, "I2", 1000)])
        need(after[X.BOARD][4, 1] != found[X.BOARD][4, 1], "입력을 바꿨는데 Dashboard 가 그대로다")
        return f"총매출 {found[X.BOARD][4, 1]:,} → 수량을 바꾸면 {after[X.BOARD][4, 1]:,}"

    async def x18(self) -> str:
        """저장하지 않고 닫기"""
        for _ in range(8):
            s = await self.state()
            if not s["windows"]:
                return "남은 창 없음"
            no = next((e for e in s["elements"] if e["name"].startswith("저장 안 함")), None)
            await self.host.act(self.turn + 1, "invoke" if no else "close", no["id"] if no else s["windows"][0]["id"])
            await asyncio.sleep(1.5)
        raise Trouble(f"창이 남았다: {[w['title'] for w in s['windows']]}")


EVERY = [f"x{i:02d}" for i in range(1, 19)]


async def play(s: Session, names: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for n in names:
        run, began = getattr(s, n), time.monotonic()
        row = {"id": n.upper(), "name": run.__doc__, "result": "성공"}
        try:
            row["detail"] = await run()
        except (Trouble, UiError, StopIteration, KeyError, RuntimeError) as e:
            row |= {"result": "실패", "detail": f"{type(e).__name__} {getattr(e, 'code', '')}: {e}"}
        row["seconds"] = round(time.monotonic() - began, 1)
        out.append(row)
        print(f"{row['id']} {row['result']} {row['seconds']}초  {row['name']}: {row['detail']}", flush=True)
        if row["result"] == "실패":
            if any(k in row["detail"] for k in ("USER_INPUT", "USER_BUSY", "EMERGENCY_STOP")):
                print("사용자가 PC를 쓰거나 비상 정지를 눌러 멈춥니다. 남은 시험은 돌리지 않았습니다.")
                break
            if n == "x01":
                print("Excel 을 켜지 못해 나머지는 미실행입니다.")
                break
            await s.calm()
    return out


async def real(names: list[str]) -> list[dict[str, Any]]:
    from app.host.client import HostClient
    from app.tools import excel, windows

    s = Session(HostClient(), excel.KIND.place(""))
    s.host.model = "없음(드라이버 시험)"
    s.host.begin(visible=True, folder=windows.folder())
    try:
        await s.host.ready()
        return await play(s, names)
    finally:
        await s.host.close()


def main(argv: list[str]) -> None:
    import drive
    import run as studio
    from app.host import win32

    @studio.only_one()
    def go() -> list[dict[str, Any]]:
        studio.prepare()
        win32.aware_of_dpi()
        return drive.allowed(real([a.lower() for a in argv] or EVERY))

    rows = go()
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / f"driver_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    print(f"{sum(r['result'] == '성공' for r in rows)}/{len(rows)} 성공, 기록 {path.name}")


if __name__ == "__main__":
    main(sys.argv[1:])
