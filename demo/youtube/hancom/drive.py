# ruff: noqa: E501 (문구는 한 줄로 둔다)
"""모델 없이 실제 한글을 움직여 본다(드라이버 단독 시험). 사용법: .venv\\Scripts\\python.exe demo\\youtube\\hancom\\drive.py [H03 H07 …]

**실제 마우스와 키보드가 움직인다. PC 앞의 사람이 허락했을 때만 돌린다.** 여기서 통과한 것은 "프로그램 제어 성공"이고
AI 가 스스로 해낸 것이 아니다. 여기에 쓰는 글은 시험용 견본이며 시연 과제의 글이 아니다.

차례로 이어지는 시험이라 앞의 것이 떨어지면 뒤의 것은 '미실행'으로 남긴다. H17 과 H18 은 따로 돈다.
"""

import asyncio
import json
import os
import shutil
import sys
import time
from collections.abc import Coroutine
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "demo/windows"), str(ROOT / "backend")]
import grade as G  # noqa: E402, N812
import run as W  # noqa: E402
from app.core.config import get_config  # noqa: E402
from app.db import session  # noqa: E402
from app.host import win32  # noqa: E402
from app.host.client import HostClient  # noqa: E402
from app.tools import hancom, hwpx  # noqa: E402
from app.tools.ui_driver import UiError  # noqa: E402

LOGS = ROOT / "demo/youtube/exaone-hwp/reports"
STOPPED = 7  # 창을 치우는 동안 비상 정지를 눌렀다는 종료 코드. 부른 쪽이 지금 도는 비서에 알린다
# 한글이 숫자 키로 잘못 받는 글자(기, 문, 따, 옴)를 일부러 넣었다. 그런 글자로 끝나는 칸은 조합이 열린 채 남는지도 본다
TITLE = "봄맞이 산책 모임 안내문"
BODY = [
    "1. 모임 소개",
    "주말 아침에 따뜻하게 입고 걷기를 즐깁니다. 준비물은 물 1병과 편한 신발이고, 문의는 따로 받습니다.",
    "2. 준비 비용",
]
# 한 번에 같은 문단의 세 곳을 고친 결과. 앞쪽이 길어져 뒤의 자리가 밀린다
SWAPS = [("1병", "2병"), ("주말 아침에", "토요일 오후 두 시에"), ("따로", "전화나 문자로")]
CHANGED = (
    "토요일 오후 두 시에 따뜻하게 입고 걷기를 즐깁니다. 준비물은 물 2병과 편한 신발이고, 문의는 전화나 문자로 받습니다."
)
ROWS = [
    ["항목", "계산", "금액"],
    ["간식", "12명 × 2,500원", "30,000원"],
    ["안내문", "종이 따", "6,000원"],
    ["합계", "", "36,000원"],
]


class Trouble(Exception):
    """기대와 다르다."""


def need(ok: object, why: str) -> None:
    if not ok:
        raise Trouble(why)


class Session:
    def __init__(self) -> None:
        self.host, self.turn, self.doc = HostClient(), 0, []
        self.folder = hancom.place("")
        stamp = datetime.now().strftime("%m%d_%H%M%S")
        self.first, self.second = f"드라이버_{stamp}_기본문서.hwpx", f"드라이버_{stamp}_수정본.hwpx"
        self.before = b""

    async def do(self, what: str, **args: object) -> dict:
        self.turn += 1
        out = await self.host.hancom(self.turn, what, **args)
        self.doc = out.get("document", self.doc)
        return out

    async def state(self) -> dict:
        self.turn += 1
        return await self.host.state(self.turn)

    async def write(self, *paras: dict, after: str | None = None) -> dict:
        full = [{"size": 10, "bold": False, "align": "justify", **p} for p in paras]
        return await self.do("write", paragraphs=full, after=after)

    async def edit(self, *changes: dict) -> dict:
        blank = {"text": None, "replace_only": None, "size": None, "bold": None, "align": None, "delete": False}
        return await self.do("edit", changes=[blank | c for c in changes])

    async def put_away(self) -> None:
        """남은 한글을 닫는다. 켜져 있으면 다음 시험이 시작하지 못한다. 쓰던 글은 버리지 않고 새 이름으로 저장한다."""
        if not (await self.state())["windows"]:
            return
        await self.do("save", path=str(self.folder / self.first.replace(".hwpx", "_정리.hwpx")), again=False)
        s = await self.state()  # 저장하면 화면이 바뀌어 앞의 번호는 쓸 수 없다
        await self.host.act(self.turn + 1, "close", s["windows"][0]["id"])

    # ── 차례로 이어지는 시험 ─────────────────────────────────

    async def h01(self) -> str:
        """실제 한글 실행"""
        await self.host.launch("hancom")
        s = await self.state()
        need(s["active_window"]["application"] == "한컴오피스 한글", "앞의 창이 한글이 아니다")
        return s["active_window"]["title"]

    async def h02(self) -> str:
        """새 빈 문서"""
        out = await self.do("read")
        need([p.get("text") for p in out["document"]] == [""], "문서가 비어 있지 않다")
        return f"{out['pages']}쪽, 빈 문단 1개"

    async def h03(self) -> str:
        """한국어 입력"""
        await self.write({"text": TITLE})
        need(self.doc[0]["text"] == TITLE, "글이 다르다")
        return self.doc[0]["text"]

    async def h04(self) -> str:
        """제목 가운데 맞춤"""
        await self.edit({"target": "p1", "align": "center"})
        need(self.doc[0]["align"] == "center", "가운데가 아니다")
        return self.doc[0]["align"]

    async def h05(self) -> str:
        """글자 크기와 굵기"""
        await self.edit({"target": "p1", "size": 20, "bold": True})
        need((self.doc[0]["size"], self.doc[0]["bold"]) == (20, True), "크기나 굵기가 다르다")
        return f"{self.doc[0]['size']}pt, 굵게 {self.doc[0]['bold']}"

    async def h06(self) -> str:
        """여러 문단"""
        await self.write({"text": ""}, {"text": BODY[0], "size": 14, "bold": True, "align": "left"}, {"text": BODY[1]},
                         {"text": BODY[2], "size": 14, "bold": True, "align": "left"})  # fmt: skip
        got = [(p["text"], p.get("size"), p.get("bold")) for p in self.doc[2:5]]
        need(got == [(BODY[0], 14, True), (BODY[1], 10, False), (BODY[2], 14, True)], f"문단이 다르다: {got}")
        return f"문단 {len(self.doc)}개"

    async def h07(self) -> str:
        """실제 표"""
        look = {"header": True, "total": True, "align": ["left", "center", "right"], "size": 10}
        out = await self.do("table", rows=ROWS, look=look, after=None)
        need(any("table" in p for p in self.doc), "표가 없다")
        return f"{out['rows']}줄 {out['columns']}칸"

    async def h08(self) -> str:
        """칸의 내용"""
        need([*next(p["cells"] for p in self.doc if "table" in p).values()] == ROWS, "칸의 글이 다르다")
        return "모든 칸이 같다"

    async def h10(self) -> str:
        """HWPX 저장"""
        await self.do("save", path=str(self.folder / self.first), again=False)
        need((self.folder / self.first).is_file(), "파일이 없다")
        return f"{self.first}, {(self.folder / self.first).stat().st_size:,}바이트"

    async def h09(self) -> str:
        """표 서식 (저장된 파일에서 본다)"""
        t = hwpx.read(self.folder / self.first).tables[0]
        p = lambda r, c: t.cells[r, c].paragraphs[0]  # noqa: E731
        need(all(p(0, c).bold and p(0, c).align == "center" for c in range(3)), "머리글이 굵게 가운데가 아니다")
        need(
            [p(1, c).align for c in range(3)] == ["left", "center", "right"],
            f"열 맞춤이 다르다 {[p(1, c).align for c in range(3)]}",
        )
        need(p(3, 0).bold and p(3, 2).bold and not p(1, 2).bold, "합계 줄만 굵어야 한다")
        return f"머리글 배경 {t.cells[0, 0].fill}, 표 너비 {t.width_mm}mm"

    async def h11(self) -> str:
        """저장된 파일의 구조"""
        d = hwpx.read(self.folder / self.first)
        need((d.width_mm, d.height_mm) == (210, 297), "A4 세로가 아니다")
        need(
            (d.paragraphs[0].text, d.paragraphs[0].size, d.paragraphs[0].bold, d.paragraphs[0].align)
            == (TITLE, 20, True, "center"),
            "제목이 다르다",
        )
        need(d.tables[0].grid() == ROWS and d.tables[0].width_mm <= d.text_width_mm, "표가 다르거나 본문보다 넓다")
        self.before = (self.folder / self.first).read_bytes()
        return f"문단 {len(d.paragraphs)}개, 표 {len(d.tables)}개"

    async def h12(self) -> str:
        """닫았다가 다시 열기"""
        s = await self.state()
        await self.host.act(
            self.turn + 1, "close", s["active_window"]["id"] if "id" in s["active_window"] else s["windows"][0]["id"]
        )
        await asyncio.sleep(1.5)
        out = await self.do("open", path=str(self.folder / self.first))
        need(self.doc[0]["text"] == TITLE and not out["already_open"], "다시 연 문서가 다르다")
        return "내용이 같다"

    async def h13(self) -> str:
        """있던 문서 고치기"""
        n = next(p["id"] for p in self.doc if p.get("text") == BODY[1])
        await self.edit(*({"target": n, "text": b, "replace_only": a} for a, b in SWAPS),
                        {"target": "t1r2c2", "text": "20명", "replace_only": "12명"},
                        {"target": "t1r2c2", "text": "3,000원", "replace_only": "2,500원"},
                        {"target": "t1r2c3", "text": "60,000원"}, {"target": "t1r4c3", "text": "66,000원"},
                        {"target": "t1r3c1", "text": "지도 만들기"}, {"target": "t1r3c2", "text": "20장"})  # fmt: skip
        await self.do("read")  # 고치기의 답에는 긴 문단이 60자까지만 나온다
        cells = next(p["cells"] for p in self.doc if "table" in p)
        need(any(p.get("text") == CHANGED for p in self.doc), "한 번에 고친 문단이 다르다")
        need("20명 × 3,000원" in [x for row in cells.values() for x in row], f"한 번에 두 번 고친 칸이 다르다: {cells}")
        await self.edit({"target": "t1r3c1", "text": "지도와 안내문"}, {"target": "p1", "text": TITLE + " 고치기"})
        await self.edit({"target": "p1", "text": TITLE})
        await self.write(
            {"text": "3. 다녀온 뒤", "size": 14, "bold": True, "align": "left"},
            {"text": "걷기 소감을 짧게 나누고 마음에 남은 문장을 따옴표로 적습니다."},
        )
        return "한 문단의 세 곳과 한 칸의 두 곳을 한 번에 고치고, 다른 칸 4곳과 제목을 고치고, 문단 2개를 더함"

    async def h14(self) -> str:
        """수정본을 새 이름으로"""
        await self.do("save", path=str(self.folder / self.second), again=False)
        return self.second

    async def h15(self) -> str:
        """원본과 수정본 확인"""
        a, b = hwpx.read(self.folder / self.first), hwpx.read(self.folder / self.second)
        need((self.folder / self.first).read_bytes() == self.before, "원본이 바뀌었다")
        need(
            CHANGED in b.text and "20명 × 3,000원" in b.text and "66,000원" in b.text and "36,000원" not in b.text,
            "수정본의 글이 다르다",
        )
        same = lambda d: [(p.size, p.bold, p.align) for p in d.paragraphs[:5]]  # noqa: E731
        need(same(a) == same(b), f"모양이 달라졌다 {same(a)} {same(b)}")
        cell = b.tables[0].cells[1, 2].paragraphs[0]
        need(
            (cell.align, cell.bold) == ("right", False) and b.tables[0].cells[3, 2].paragraphs[0].bold,
            "고친 칸의 모양이 달라졌다",
        )
        return f"원본 그대로, 수정본 문단 {len(b.paragraphs)}개"

    async def h17(self) -> str:
        """대화상자가 떠 있으면 쓰지 않는다"""
        await self.host.launch("hancom")
        await self.write({"text": "저장하지 않을 글"})
        s = await self.state()
        await self.host.act(self.turn + 1, "close", s["windows"][0]["id"])
        await asyncio.sleep(1)
        s = await self.state()
        need("저장할까요" in json.dumps(s, ensure_ascii=False), f"저장을 묻는 창이 없다: {s['active_window']}")
        try:
            await self.write({"text": "들어가면 안 되는 글"})
        except UiError as e:
            code = e.code
        else:
            raise Trouble("대화상자를 두고 글을 썼다")
        s = await self.state()
        cancel = next(e["id"] for e in s["elements"] if e["name"].startswith("취소"))
        await self.host.act(self.turn + 1, "invoke", cancel)
        out = await self.do("read")
        need([p["text"] for p in out["document"]] == ["저장하지 않을 글"], "글이 달라졌다")
        return f"{code}, 취소를 누르니 글이 그대로"

    async def h18(self) -> str:
        """글을 쓰는 도중의 마우스 개입과 비상 정지(흉내 낸 입력)"""
        said = []
        for kind, want in (("mouse", "USER_INPUT"), ("hotkey", "EMERGENCY_STOP")):
            self.host.begin(visible=True, folder=self.folder.parent)
            await self.host.ready()
            job = asyncio.create_task(self.write({"text": "가나다라마바사 " * 40}))
            await asyncio.sleep(4)
            began = time.monotonic()
            await asyncio.to_thread(W.nudge, kind)
            try:
                await job
            except UiError as e:
                said.append(f"{kind} {e.code} {round((time.monotonic() - began) * 1000)}ms")
                need(e.code == want, f"{kind}: {e.code}")
            else:
                raise Trouble(f"{kind}: 멈추지 않았다")
            await asyncio.sleep(1)
        return ", ".join(said) + " (프로그램이 만든 입력)"


CHAIN = ["h01", "h02", "h03", "h04", "h05", "h06", "h07", "h08", "h10", "h09", "h11", "h12", "h13", "h14", "h15"]


async def play(names: list[str]) -> list[dict]:
    s, out, broken = Session(), [], ""
    s.host.model = "드라이버 시험"
    s.host.begin(visible=True, folder=s.folder.parent)
    try:
        await s.host.ready()
        for n in names:
            test = getattr(s, n)
            row = {"id": n.upper(), "name": test.__doc__, "kind": "실제 프로그램 제어"}
            if broken and n in CHAIN:
                out.append({**row, "result": "미실행", "detail": f"{broken}이(가) 떨어져 하지 못함"})
                continue
            began = time.monotonic()
            try:
                row |= {"result": "성공", "detail": await test()}
            except (Trouble, UiError, hwpx.NotHwpx, StopIteration, KeyError) as e:
                row |= {"result": "실패", "detail": f"{type(e).__name__} {getattr(e, 'code', '')}: {e}"}
                broken = n.upper() if n in CHAIN else broken
            row["seconds"] = round(time.monotonic() - began, 1)
            out.append(row)
            print(f"{row['id']} {row['result']} {row['seconds']}초  {row['name']}: {row['detail']}", flush=True)
            if row["result"] == "실패" and ("USER_INPUT" in row["detail"] or "EMERGENCY_STOP" in row["detail"]):
                print("사용자가 PC를 쓰거나 비상 정지를 눌러 멈춥니다. 남은 시험은 돌리지 않았습니다.")
                break
        else:
            try:
                await s.put_away()
            except UiError as e:
                print(f"한글을 닫지 못했습니다({e.code}). 저장할지 보고 직접 닫아 주세요: {e}")
    finally:
        await s.host.close()
    return out


async def _discard(windows: dict[str, str]) -> None:
    s = Session()
    s.host.model = "시험 뒷정리"
    s.host.begin(visible=True, folder=s.folder.parent)
    s.host._windows = dict(windows)  # 비서가 멈췄다 이어 갈 때처럼 그 창들만 넘겨받는다
    try:
        await s.host.ready()
        for _ in range(2 * len(windows) + 4):  # 창마다 닫기와 저장 안 함, 그리고 도중에 남은 대화상자 몇 개
            now = await s.state()
            if not now["windows"]:
                return
            no = next((e for e in now["elements"] if e["name"].startswith("저장 안 함")), None)
            await s.host.act(s.turn + 1, "invoke" if no else "close", no["id"] if no else now["windows"][0]["id"])
            await asyncio.sleep(1.5)
    finally:
        await s.host.close()


async def _base() -> Path:
    """비교 시험의 기준 문서를 실제 한글로 만든다. 모델은 부르지 않는다."""
    s = Session()
    s.host.model = "기준 문서 만들기"
    s.host.begin(visible=True, folder=s.folder.parent)
    path = s.folder / f"기준문서_{datetime.now():%m%d_%H%M%S}.hwpx"
    before, table, after = G.base(G.order(30))
    try:
        await s.host.ready()
        await s.host.launch("hancom")
        await s.write(*before)
        look = {"header": True, "total": True, "align": ["left", "center", "right"], "size": 10}
        await s.do("table", rows=table, look=look, after=None)
        await s.write(*after)
        await s.do("save", path=str(path), again=False)
        now = await s.state()
        await s.host.act(s.turn + 1, "close", now["windows"][0]["id"])
    finally:
        await s.host.close()
    return path


@W.only_one()
def make_base(out: Path) -> None:
    """기준 문서를 만들어 채점까지 통과한 것만 out 에 둔다. 이미 있으면 다시 만들지 않는다. 바뀌면 앞의 성적과 견줄 수 없다."""
    if out.exists():
        print(f"기준 문서가 이미 있습니다: {G.sha(out)[:16]}")
        return
    W.prepare()
    win32.aware_of_dpi()
    path = allowed(_base())
    rows = G.grade(path, G.order(30))
    print(G.show(rows))
    if bad := [name for name, ok, _ in rows if not ok]:
        raise SystemExit(f"기준 문서가 채점을 통과하지 못해 쓰지 않습니다: {', '.join(bad)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, out)
    print(f"기준 문서를 만들었습니다: {G.sha(out)[:16]}")


def allowed(work: Coroutine[Any, Any, Any]) -> Any:
    """이 PC 다루기를 켠 동안만 일을 하고 끈다. 비상 정지가 켜져 있으면 시작하지 않는다."""
    os.environ.update(W.MODE)  # 여기서부터 시연용 비서의 DB 와 폴더를 쓴다. 불러오기만 한 시험의 환경은 두어야 한다
    get_config.cache_clear()
    with session.write() as db:
        if session.get_setting(db, "emergency_stop"):
            work.close()
            raise SystemExit("비상 정지가 켜져 있습니다. 까닭을 확인하고 시험용 비서 화면에서 풀어 주세요.")
        session.put_setting(db, "windows_control", {"at": "driver"})
    try:
        return asyncio.run(work)
    finally:
        with session.write() as db:
            session.put_setting(db, "windows_control", None)


@W.only_one()
def discard(windows: dict[str, str]) -> None:
    """시험이 도중에 끝나 남은 한글을 저장하지 않고 닫는다. 비서가 연 창만 넘겨야 한다. 그 안의 글은 비서가 쓴 것뿐이다."""
    allowed(_discard(windows))


def pressed_by_us(rows: list[dict]) -> bool:
    """지금 걸린 비상 정지가 H18 이 스스로 누른 것인지. 아니면 사람이 누른 것이니 풀지 않는다."""
    return any(r["id"] == "H18" and r["result"] == "성공" for r in rows)


@W.only_one()
def main(argv: list[str]) -> None:
    names = [a.lower() for a in argv] or CHAIN
    W.prepare()
    win32.aware_of_dpi()
    LOGS.mkdir(parents=True, exist_ok=True)
    rows = allowed(play(names))
    if pressed_by_us(rows):
        with session.write() as db:
            session.put_setting(db, "emergency_stop", False)
    path = LOGS / f"driver_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    print(f"{sum(r['result'] == '성공' for r in rows)}/{len(rows)} 성공, 기록 {path.name}")


def put_away(pairs: list[str]) -> None:
    """비교 시험 도구가 시험 사이에 부른다. 그 도구가 잠금을 쥐고 있으므로 여기서 다시 잡지 않는다."""
    if not W.running():
        raise SystemExit("비교 시험 도구(demo\\benchmark\\run.py)만 부르는 기능입니다.")
    W.prepare()
    win32.aware_of_dpi()
    pressed = False

    async def work() -> None:
        nonlocal pressed
        try:
            await _discard(dict(p.split("=") for p in pairs))
        finally:
            with session.write() as db:  # 이 DB 는 시연용이라 지금 도는 비서는 모른다. 넘겨주고 여기서는 푼다
                if pressed := bool(session.get_setting(db, "emergency_stop")):
                    session.put_setting(db, "emergency_stop", False)

    try:
        allowed(work())
    finally:
        if pressed:
            sys.exit(STOPPED)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--put-away"]:
        put_away(sys.argv[2:])
    elif sys.argv[1:2] == ["--base"]:
        make_base(Path(sys.argv[2]))
    else:
        main(sys.argv[1:])
