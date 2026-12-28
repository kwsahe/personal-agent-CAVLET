"""한컴오피스 한글의 문서를 쓰고 고친다(docs/adr/0016).

모델이 정한 글과 모양을 실제 키보드와 마우스로 넣고, 넣은 뒤에 문서를 다시 읽어 확인한다. 공식 자동화 개체는 문서를
읽고(hwp.py), 커서를 옮기고, 고칠 글을 고르는 데만 쓴다. 자동화로 글을 넣거나 파일을 열고 저장하지 않는다.

ponytail: 단추를 한국어 한글 2024 의 이름으로 찾는다. 다른 판이나 다른 언어를 쓰게 되면 이름표를 따로 둔다.
"""

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import comtypes

from app.host import hwp, win32
from app.host.hand import dubeolsik
from app.host.uia import Fail, Node, Uia

COMError = comtypes.COMError  # type: ignore[attr-defined]
EDIT = "HwpMainEditWnd"  # 글을 쓰는 자리의 창 종류
CHUNK = 30  # 글자를 이만큼 칠 때마다 한글이 아직 앞에 있는지 본다
ALIGN = {"justify": "양쪽 정렬", "left": "왼쪽 정렬", "center": "가운데 정렬", "right": "오른쪽 정렬"}
Shape = tuple[float, bool, str]  # 글자 크기, 굵기, 정렬
# 한글은 유니코드로 들어온 글자의 끝 두 자리가 30~39 이면 숫자 키를 누른 것으로 안다. ‘문’(U+BB38)은 8 이 된다.
# ponytail: 한글 음절만 돌려 친다. 같은 자리의 한자나 ㄱ~ㄹ 은 넣은 뒤의 대조(TEXT_MISMATCH)에 걸린다.
LIKE_DIGITS = re.compile(f"([{''.join(chr(c) for c in range(0xAC00, 0xD7A4) if 0x30 <= c & 0xFF <= 0x39)}]+)")


def label(node: Node) -> str:
    """한글은 이름 뒤에 단축키와 지금 값을 붙인다. ‘가운데 정렬 : ALT+3’, ‘줄 개수 : 2 ALT+R’"""
    return node.name.split(" : ")[0]


class Hancom:
    def __init__(self, ui: Uia) -> None:
        self.ui, self.hand = ui, ui.hand
        self.shown: list[tuple[int, str]] = []  # 모델이 본 문서 (차례, 지문)

    # ── 창과 문서 ────────────────────────────────────────────

    def _mine(self) -> list[int]:
        return [h for h, a in self.ui.windows() if a == "hancom" and h in self.ui.mine]

    def strangers(self) -> bool:
        """비서가 켜지 않은 한글이 떠 있는지. 있으면 사용자의 문서와 섞일 수 있어 시작하지 않는다."""
        return any(
            win32.class_name(h).startswith("HwndWrapper[Hwp.exe") and not self.ui.belongs(h) for h in win32.windows()
        )

    def _inside(self, path: str) -> bool:
        """새 문서이거나 시험 폴더 안의 문서인지."""
        return not path or (self.ui.folder is not None and self.ui.folder in Path(path).resolve().parents)

    @staticmethod
    def _path(app: Any) -> str:
        return str(app.XHwpDocuments.Active_XHwpDocument.FullName or "")

    def about(self, hwnd: int) -> dict[str, Any]:
        """창 목록에 붙일 문서의 요약. 시험 폴더 밖의 문서면 아무것도 읽지 않는다."""
        try:
            app = hwp.attach(hwnd)
            if app is None:
                return {}
            path = self._path(app)
            if not self._inside(path):
                return {"title": "시험 폴더 밖의 문서", "note": "시험 폴더 밖이라 읽지 않습니다."}
            paras = hwp.read(app)
            name = Path(path).name if path else "새 문서"
            return {
                "file": Path(path).name if path else "",
                "title": f"{'*' if app.IsModified else ''}{name} - 한글",  # 저장하지 않은 글이 있으면 별표
                "pages": int(app.PageCount),
                "paragraphs": len(paras),
                "tables": sum(p.table is not None for p in paras),
                "characters": hwp.length(paras),
                "document": hwp.digest(paras),
            }
        except COMError:  # 여닫는 중이다
            return {}

    def _paper(self) -> tuple[int, Any]:
        """지금 쓸 한글 창과 자동화 개체. 답해야 할 창이 떠 있거나 시험 폴더 밖의 문서면 멈춘다."""
        if blocking := self.ui.blocking(self.ui.windows()):
            raise Fail("BLOCKED_BY_DIALOG", f"먼저 답해야 하는 창이 있습니다: {win32.title(blocking)}")
        hwnd = next(iter(self._mine()), 0)
        if not hwnd:
            raise Fail(
                "NO_DOCUMENT",
                "열어 둔 한글 문서가 없습니다. 새 문서는 desktop_launch_application 의 hancom 으로, "
                "있던 문서는 hancom_open 으로 여세요.",
            )
        if not self.ui.on_top(hwnd):
            raise Fail("NOT_IN_FRONT", "한글 창을 앞으로 가져오지 못했습니다.")
        app = self._wait(lambda: hwp.attach(hwnd), 3)
        if app is None:
            raise Fail("NOT_READABLE", "한글 문서를 읽지 못했습니다. 잠시 뒤 다시 해 보세요.")
        if not self._inside(self._path(app)):
            raise Fail("OUTSIDE_WORK_FOLDER", "시험 폴더 밖의 문서가 열려 있어 읽거나 고치지 않습니다.")
        return hwnd, app

    def _wait(self, ready: Callable[[], Any], seconds: float) -> Any:
        end = time.monotonic() + seconds
        while True:
            self.hand.guard.gate()
            if found := ready():
                return found
            if time.monotonic() > end:
                return None
            time.sleep(0.1)

    def new(self, open_app: Callable[[str, list[str]], int]) -> None:
        """새 빈 문서를 앞에 둔다. 한글이 꺼져 있으면 켜고, 시작 화면에서 ‘새 문서’를 누른다."""

        def blank(h: int) -> bool:
            if " - " not in win32.title(h):  # 시작 화면의 제목은 ‘한글’뿐이다
                return False
            a = hwp.attach(h)
            return a is not None and not self._path(a) and bool(a.IsEmpty)

        if mine := self._mine():
            self.ui.on_top(mine[0])
            if self._wait(lambda: hwp.attach(mine[0]), 3) and blank(mine[0]):
                return
            before = set(win32.windows())
            self.hand.press("alt+n")
            fresh = lambda: [h for h in win32.windows() if h not in before and self.main_window(h)]  # noqa: E731
            opened = next(iter(self._wait(fresh, 8) or []), 0)
        else:
            self._alone()
            opened = open_app("hancom", [])
        if not opened:
            raise Fail("NO_NEW_WINDOW", "한글의 새 창이 뜨지 않았습니다.")
        self.ui.mine[opened] = "hancom"
        try:
            if not self._wait(lambda: blank(opened), 1.5):
                self._leave_start_screen(opened)
            if not self._wait(lambda: blank(opened), 8):
                raise Fail("NOT_BLANK", "한글이 빈 새 문서로 열리지 않았습니다. 복구할 문서가 있는지 봐 주세요.")
        except Fail:
            self.ui.mine.pop(opened, None)
            win32.show(opened, "minimize")
            raise

    @staticmethod
    def main_window(hwnd: int) -> bool:
        """문서를 여는 큰 창인지. 켜질 때 잠깐 뜨는 그림 창과 대화상자는 아니다."""
        ours = win32.class_name(hwnd).startswith("HwndWrapper[Hwp.exe")
        return ours and not win32.owner(hwnd) and bool(win32.title(hwnd))

    def _alone(self) -> None:
        if self.strangers():
            raise Fail(
                "HANCOM_OPEN", "이미 열려 있는 한글이 있습니다. 쓰시던 문서와 섞이지 않게, 저장하고 한글을 닫아 주세요."
            )

    def _leave_start_screen(self, hwnd: int) -> None:
        """시작 화면의 ‘새 문서’만 누른다. 옆에 보일 수 있는 최근 문서는 읽지도 누르지도 않는다."""

        def tile() -> Node | None:
            root = self.ui.tree(hwnd)
            nodes = root.walk() if root else iter(())
            return next((n for n in nodes if n.role == "row" and n.name == "새 문서" and n.box), None)

        if node := self._wait(tile, 6):
            self.ui.press(node, 2)

    def open(self, turn: int, path: str, open_app: Callable[[str, list[str]], int]) -> dict[str, Any]:
        """시험 폴더의 문서를 연다. 이미 열어 둔 문서면 그 창을 앞으로 가져온다."""
        name = Path(path).name
        for hwnd in self._mine():
            if win32.title(hwnd).startswith(name):
                self.ui.on_top(hwnd)
                return {"opened": name, "already_open": True, **self.read(turn)}
        if not self._mine():
            self._alone()
        opened = open_app("hancom", [path])
        if not opened or not self._wait(lambda: win32.title(opened).startswith(name), 15):
            raise Fail("NOT_OPENED", f"{name}을(를) 열지 못했습니다.")
        self.ui.mine[opened] = "hancom"
        self.ui.on_top(opened)
        if not self._wait(lambda: (a := hwp.attach(opened)) and Path(self._path(a)) == Path(path), 5):
            self.ui.mine.pop(opened)
            raise Fail("NOT_OPENED", f"열린 문서가 {name}인지 확인하지 못했습니다.")
        return {"opened": name, "already_open": False, **self.read(turn)}

    # ── 읽기 ─────────────────────────────────────────────────

    def _tell(self, turn: int, app: Any, limit: int = 60) -> dict[str, Any]:
        """지금 문서. 모델이 이 번호로 고칠 곳을 가리키므로 무엇을 보여 줬는지 기억한다."""
        paras = hwp.read(app)
        self.shown = [*self.shown[-5:], (turn, hwp.digest(paras))]
        return {"pages": int(app.PageCount), "document": hwp.outline(paras, limit)}

    def read(self, turn: int) -> dict[str, Any]:
        return self._tell(turn, self._paper()[1], 2000)

    def status(self, _turn: int) -> dict[str, Any]:
        """저장해도 되는지 판정할 때 보는 것. 지금 문서가 어느 파일이고 내용이 무엇인지."""
        app = self._paper()[1]
        paras, path = hwp.read(app), self._path(app)
        return {"file": Path(path).name if path else "", "document": hwp.digest(paras), "characters": hwp.length(paras)}

    def _known(self, turn: int, app: Any) -> list[hwp.Para]:
        """모델이 본 그대로인 문서. 그사이 바뀌었으면 번호가 다른 곳을 가리킬 수 있어 멈춘다."""
        paras = hwp.read(app)
        given = [sha for t, sha in self.shown if t < turn]
        if not given or given[-1] != hwp.digest(paras):
            raise Fail("STALE_DOCUMENT", "문서가 마지막으로 본 것과 다릅니다. hancom_read 로 번호를 다시 확인하세요.")
        return paras

    # ── 손놀림 ───────────────────────────────────────────────

    def _still(self, hwnd: int) -> None:
        """글자가 다른 창으로 들어가지 않게, 한글 문서가 아직 앞에 있는지 본다."""
        front = win32.foreground()
        if front == hwnd:
            return
        if self.ui.belongs(front):
            raise Fail("BLOCKED_BY_DIALOG", f"한글이 다른 창을 띄웠습니다: {win32.title(front)}")
        self.ui.on_top(hwnd)  # 남의 창이 앞에 있으면 여기서 멈춘다

    def _type(self, hwnd: int, app: Any, text: str) -> None:
        first = re.match(r"[^\s가-힣]{1,4} ", text)  # ‘1. ’, ‘- ’, ‘* ’를 치면 한글이 자동 번호로 바꿔 글에서 뺀다
        if first and not hwp.heading(app):
            self._letters(hwnd, app, first[0])
            if self._wait(lambda: hwp.heading(app), 0.2):
                self._keys(hwnd, "ctrl+z")
            text = text[first.end() :]
        self._letters(hwnd, app, text)
        if text and LIKE_DIGITS.fullmatch(text[-1]):
            self._keys(hwnd, "end")  # 조합을 끝낸다. 열어 두면 다음에 누른 키가 사라진다. 화살표는 칸을 벗어난다

    def _letters(self, hwnd: int, app: Any, text: str) -> None:
        for part in LIKE_DIGITS.split(text):
            if LIKE_DIGITS.fullmatch(part):
                self._spell(hwnd, app, part)
                continue
            for i in range(0, len(part), CHUNK):
                self._still(hwnd)
                self.hand.type(part[i : i + CHUNK])

    def _spell(self, hwnd: int, app: Any, syllables: str) -> None:
        """두벌식 자판으로 친다. 조합하는 글자는 커서를 움직이지 않는다. 키를 누른 만큼 갔으면 영문 상태다."""
        keys = [k for s in syllables for k in dubeolsik(s)]
        for _ in range(2):
            before = hwp.position(app)[2]
            self._keys(hwnd, *keys)
            moved = hwp.position(app)[2] - before
            if moved == len(syllables) - 1:
                return
            if moved != len(keys):
                break
            self._keys(hwnd, *["backspace"] * moved, "hangul")
        raise Fail("TEXT_MISMATCH", f"‘{syllables}’을(를) 쓰지 못했습니다. hancom_read 로 문서를 확인하세요.")

    def _keys(self, hwnd: int, *keys: str) -> None:
        for k in keys:
            self._still(hwnd)
            self.hand.press(k)
            time.sleep(0.05)

    def _find(self, hwnd: int, name: str, role: str = "") -> Node:
        root = self.ui.tree(hwnd)
        for n in root.walk() if root else ():
            if label(n) == name and role in ("", n.role) and n.box and not n.p["offscreen"]:
                return n
        raise Fail("NO_BUTTON", f"한글 화면에서 ‘{name}’을(를) 찾지 못했습니다. 창이 좁으면 최대화해 보세요.")

    def _start(self, hwnd: int) -> None:
        """글 쓰는 자리에서 일을 시작한다. 쓰다가 멈춘 일이 조합되다 만 글자를 남겼으면 끝맺는다."""
        self._into_text(hwnd)
        self._keys(hwnd, "end")

    def _into_text(self, hwnd: int) -> None:
        """글을 쓰는 자리에 초점을 둔다. 이미 있으면 누르지 않는다."""
        if win32.class_name(win32.focused(hwnd)) == EDIT:
            return
        root = self.ui.tree(hwnd)
        area = next((n for n in root.walk() if n.p["cls"] == EDIT), None) if root else None
        if area is None:
            raise Fail("NO_TEXT_AREA", "한글의 글 쓰는 자리를 찾지 못했습니다.")
        self.ui.press(area)
        if not self._wait(lambda: win32.class_name(win32.focused(hwnd)) == EDIT, 2):
            raise Fail("NO_TEXT_AREA", "한글의 글 쓰는 자리에 커서를 두지 못했습니다.")

    def _style(self, hwnd: int, app: Any, want: Shape) -> None:
        """커서 자리나 고른 글의 모양을 맞춘다. 이미 맞는 것은 누르지 않는다."""
        resized = False
        for _ in range(2):  # 한 번에 안 맞으면 한 번만 더 해 본다
            size, bold, align = hwp.shape(app)
            if align != want[2]:
                self.ui.press(self._find(hwnd, ALIGN[want[2]]))
            if bold != want[1]:
                self.ui.press(self._find(hwnd, "진하게"))
            if size != want[0]:
                self.ui.press(self._find(hwnd, "글자 크기", "combo box"))
                self.hand.press("ctrl+a")
                self.hand.type(f"{want[0]:g}")
                self.hand.press("return")
                resized = True
            self._into_text(hwnd)
            done = self._wait(lambda: hwp.shape(app) == want, 1.5)
            if done:
                break
        if resized:  # 크기 칸을 쓴 뒤에는 Esc 를 눌러야 글이 다시 들어간다. 고른 것이 풀리므로 맨 끝에 한다
            self._keys(hwnd, "escape")
        if done:
            return
        raise Fail("STYLE_FAILED", f"글자 모양을 맞추지 못했습니다. 부탁한 것 {want}, 지금 {hwp.shape(app)}")

    # ── 쓰기 ─────────────────────────────────────────────────

    def _new_line(self, hwnd: int, app: Any, after: int | None) -> int:
        """쓸 자리로 간다. 비어 있는 마지막 문단이면 그대로 쓰고, 아니면 새 문단을 연다. 쓸 문단의 순서를 돌려준다."""
        self._start(hwnd)
        app.Run("Cancel")
        paras = hwp.read(app)
        last = len(paras) - 1 if after is None else after
        app.SetPos(0, last, 0)
        app.Run("MoveParaEnd")
        if after is None and not paras[last].text and not paras[last].table:
            return last
        self._keys(hwnd, "return")
        if not self._wait(lambda: hwp.position(app)[:2] == (0, last + 1), 2):
            raise Fail("NOT_MOVED", "글을 쓸 자리로 가지 못했습니다.")
        return last + 1

    def _after(self, turn: int, app: Any, after: str | None) -> int | None:
        if after is None:
            return None
        paras, n = self._known(turn, app), int(after[1:])
        if not 1 <= n <= len(paras):
            raise Fail("NO_PARAGRAPH", f"{after} 문단이 없습니다. 지금 문단은 {len(paras)}개입니다.")
        return n - 1

    def write(self, turn: int, paragraphs: list[dict[str, Any]], after: str | None) -> dict[str, Any]:
        hwnd, app = self._paper()
        first = at = self._new_line(hwnd, app, self._after(turn, app, after))
        try:
            for i, p in enumerate(paragraphs):
                if i:
                    self._keys(hwnd, "return")
                    at += 1
                self._style(hwnd, app, (p["size"], p["bold"], p["align"]))
                self._type(hwnd, app, p["text"])
        except Fail as e:
            left = f"문단 {len(paragraphs)}개 가운데 {at - first}개까지 썼습니다. hancom_read 로 보고 남은 것만 쓰세요."
            raise Fail(e.code, f"{e.message} {left}") from e
        self._wait(lambda: len(hwp.read(app)) > at, 2)
        now = hwp.read(app)[first : at + 1]
        wrong = [
            f"p{first + i + 1}: 부탁한 글 ‘{p['text'][:40]}’, 들어간 글 ‘{got.text[:40]}’"
            for i, (p, got) in enumerate(zip(paragraphs, now, strict=False))
            if got.text != p["text"]
        ]
        if wrong or len(now) != len(paragraphs):
            self._tell(turn, app)
            raise Fail("TEXT_MISMATCH", f"쓴 글이 그대로 들어가지 않은 곳이 있습니다. {' / '.join(wrong[:5])}")
        return {"written": len(paragraphs), **self._tell(turn, app)}

    # ── 표 ───────────────────────────────────────────────────

    def _dialog(self, hwnd: int, title: str) -> int:
        """한글이 띄운 대화상자가 그려질 때까지 기다린다."""

        def there() -> int:
            return next((h for h, _ in self.ui.windows() if win32.owner(h) == hwnd and win32.title(h) == title), 0)

        found = self._wait(there, 5)
        if not found:
            raise Fail("NO_DIALOG", f"한글의 ‘{title}’ 창이 뜨지 않았습니다.")
        time.sleep(0.3)
        return int(found)

    def _number(self, dialog: int, name: str, value: int) -> None:
        """숫자 칸을 누르고 값을 쓴다. 지금 값은 칸의 이름에 함께 적혀 있다."""
        self.ui.press(self._find(dialog, name, "text"))
        self.hand.press("ctrl+a")
        self.hand.type(str(value))
        self.hand.press("tab")
        shown = lambda: re.search(rf" : {value}\b", self._find(dialog, name, "text").name)  # noqa: E731
        if not self._wait(shown, 2):
            raise Fail("NOT_ENTERED", f"‘{name}’에 {value}을(를) 넣지 못했습니다.")

    def _first_cell(self, app: Any, number: int) -> int:
        """number 번째 표의 첫 칸으로 커서를 옮기고 그 칸의 목록 번호를 돌려준다. 나머지 칸은 차례로 하나씩 크다."""
        tables, c = [], app.HeadCtrl
        while c:
            if c.CtrlID == "tbl":
                tables.append(c)
            c = c.Next
        app.SetPosBySet(tables[number].GetAnchorPos(0))
        app.FindCtrl()
        app.Run("ShapeObjTableSelCell")
        app.Run("Cancel")
        return hwp.position(app)[0]

    def table(self, turn: int, rows: list[list[str]], look: dict[str, Any], after: str | None) -> dict[str, Any]:
        hwnd, app = self._paper()
        height, width = len(rows), len(rows[0])
        at = self._new_line(hwnd, app, self._after(turn, app, after))
        self._style(hwnd, app, (look["size"], False, "justify"))
        self._keys(hwnd, "ctrl+n", "t")
        d = self._dialog(hwnd, "표 만들기")
        self._number(d, "줄 개수", height)
        self._number(d, "칸 개수", width)
        inline = self._find(d, "글자처럼 취급", "check box")  # 그래야 표가 쓴 자리에 그대로 있다
        if inline.p["checked"] != 1:
            self.ui.press(inline)
        self.ui.press(self._find(d, "만들기", "button"))
        if not self._wait(lambda: not win32.alive(d) and hwp.position(app)[0] > 0, 5):
            raise Fail("NO_TABLE", "표가 만들어지지 않았습니다. 글로 흉내 내지 말고 다시 시도하거나 못했다고 말하세요.")
        self._into_text(hwnd)
        cells = [c for row in rows for c in row]
        for i, c in enumerate(cells):
            self._type(hwnd, app, c)
            if i + 1 < len(cells):
                self._keys(hwnd, "tab")
        made = lambda: (p := hwp.read(app)[at]).table and p.table.grid() == rows  # noqa: E731
        if not self._wait(made, 2):
            self._tell(turn, app)
            raise Fail(
                "TABLE_MISMATCH",
                "표의 칸이 부탁한 것과 달라 맞춤과 굵게도 넣지 않았습니다. "
                "hancom_read 로 보고 hancom_edit 로 고치세요.",
            )
        number = sum(p.table is not None for p in hwp.read(app)[:at])
        self._dress(hwnd, app, number, height, width, look)
        app.Run("MoveDocEnd")
        return {"rows": height, "columns": width, **self._tell(turn, app)}

    def _dress(self, hwnd: int, app: Any, number: int, height: int, width: int, look: dict[str, Any]) -> None:
        """칸을 묶어 고른 다음 서식 단추를 누른다. 열의 정렬, 머리글 줄, 합계 줄 순서다."""

        def pick(order: int, whole: str) -> None:
            app.SetPos(self._first_cell(app, number) + order, 0, 0)
            self._keys(hwnd, "f5", whole)

        for c, align in enumerate(look["align"]):
            if align != "justify":
                pick(c, "f7")
                self.ui.press(self._find(hwnd, ALIGN[align]))
                self._into_text(hwnd)
                self._keys(hwnd, "escape")
        for on, order, centered in ((look["header"], 0, True), (look["total"], (height - 1) * width, False)):
            if not on:
                continue
            pick(order, "f8")
            if centered:
                self.ui.press(self._find(hwnd, ALIGN["center"]))
            self.ui.press(self._find(hwnd, "진하게"))
            self._into_text(hwnd)
            self._keys(hwnd, "escape")

    # ── 고치기 ───────────────────────────────────────────────

    def edit(self, turn: int, changes: list[dict[str, Any]]) -> dict[str, Any]:
        hwnd, app = self._paper()
        paras = self._known(turn, app)
        jobs = [(self._where(paras, c), c) for c in changes]  # 하나라도 잘못 가리켰으면 아무것도 고치지 않는다
        self._start(hwnd)
        touched: set[str] = set()
        for (number, order, para), c in [j for j in jobs if not j[1]["delete"]]:
            app.Run("Cancel")
            if c["target"] in touched:  # 앞에서 고친 곳을 또 고친다. 글이 이미 달라졌으니 다시 읽는다
                number, order, para = self._where(hwp.read(app), c)
            touched.add(c["target"])
            if number is None:
                self._change_body(hwnd, app, order, para, c)
            else:
                self._change_cell(hwnd, app, number, order, para, c)
        gone = sorted((order for (_, order, _), c in jobs if c["delete"]), reverse=True)
        for order in gone:
            app.SetPos(0, order, 0)
            app.SelectText(order, 0, order + 1, 0)
            self._keys(hwnd, "delete")
        app.Run("Cancel")
        return {"changed": len(changes) - len(gone), "deleted": len(gone), **self._tell(turn, app)}

    @staticmethod
    def _where(paras: list[hwp.Para], c: dict[str, Any]) -> tuple[int | None, int, hwp.Para]:
        """고칠 곳. (몇 번째 표인지 또는 None, 문단의 순서나 칸의 차례, 지금의 글)"""
        name = c["target"]
        if m := re.fullmatch(r"p(\d+)", name):
            n = int(m[1])
            if not 1 <= n <= len(paras):
                raise Fail("NO_PARAGRAPH", f"{name} 문단이 없습니다. 지금 문단은 {len(paras)}개입니다.")
            para = paras[n - 1]
            if para.table and not c["delete"]:
                raise Fail("IS_TABLE", f"{name}은(는) 표입니다. 칸은 t1r2c3 모양으로 가리키세요.")
            if c["delete"] and n == len(paras):
                raise Fail("LAST_PARAGRAPH", f"{name}은(는) 마지막 문단이라 지우지 않습니다. 글을 비우세요.")
            found: tuple[int | None, int, hwp.Para] = (None, n - 1, para)
        else:
            m = re.fullmatch(r"t(\d+)r(\d+)c(\d+)", name)
            tables = [p.table for p in paras if p.table]
            t, r, k = (int(x) for x in m.groups()) if m else (0, 0, 0)
            cell = tables[t - 1].cells.get((r - 1, k - 1)) if 1 <= t <= len(tables) else None
            if cell is None or c["delete"]:
                raise Fail("NO_CELL", f"{name} 칸이 없거나 칸에 할 수 없는 일입니다.")
            para = hwp.Para(cell.text, size=cell.paras[0].size, bold=cell.paras[0].bold, align=cell.paras[0].align)
            found = (t - 1, cell.order, para)
        old = c["replace_only"]
        if old is not None and (times := found[2].text.count(old)) != 1:
            raise Fail("NOT_UNIQUE", f"{name}에 ‘{old}’이(가) {times}번 나옵니다. 한 번만 나오게 적으세요.")
        return found

    @staticmethod
    def _picked(app: Any) -> str:
        return str(app.GetTextFile("UNICODE", "saveblock") or "").replace("\r\n", "\n").strip("\n")

    def _want(self, para: hwp.Para, c: dict[str, Any]) -> Shape:
        size, bold, align = c["size"], c["bold"], c["align"]
        return (size or para.size, para.bold if bold is None else bold, align or para.align)

    def _change_body(self, hwnd: int, app: Any, order: int, para: hwp.Para, c: dict[str, Any]) -> None:
        text, old = c["text"], c["replace_only"]
        start, end = (para.span(old) if old else None) or (para.at[0] if para.at else 0, para.end)
        part = old if old is not None else para.text
        want = self._want(para, c)
        app.SetPos(0, order, 0)  # 고르기는 커서가 있는 곳에서만 된다. 앞에서 칸을 고쳤으면 커서가 아직 표 안에 있다
        if part:
            app.SelectText(order, start, order, end)
            if self._picked(app) != part:
                raise Fail("NOT_SELECTED", f"{c['target']}에서 고칠 글을 고르지 못했습니다.")
        if text is not None:
            if part:
                self._keys(hwnd, "delete")
            self._style(hwnd, app, want)
            self._type(hwnd, app, text)
        elif want != (para.size, para.bold, para.align):
            self._style(hwnd, app, want)
        whole = para.text if text is None else para.text.replace(old, text) if old else text
        self._check(app, lambda: hwp.read(app)[order], whole, c["target"])

    def _change_cell(self, hwnd: int, app: Any, number: int, order: int, para: hwp.Para, c: dict[str, Any]) -> None:
        text, old = c["text"], c["replace_only"]
        whole = para.text if text is None else para.text.replace(old, text) if old else text
        app.SetPos(self._first_cell(app, number) + order, 0, 0)
        if para.text:  # 빈칸에서 모두 고르기를 하면 표 전체가 골라진다
            self._keys(hwnd, "ctrl+a")
            if self._picked(app) != para.text:
                raise Fail("NOT_SELECTED", f"{c['target']} 칸의 글을 고르지 못했습니다.")
            if text is not None:
                self._keys(hwnd, "delete")
        self._style(hwnd, app, self._want(para, c))
        if text is not None:
            self._type(hwnd, app, whole)

        def now() -> hwp.Cell:
            table = [p.table for p in hwp.read(app) if p.table][number]
            return next(x for x in table.cells.values() if x.order == order)

        self._check(app, now, whole, c["target"])

    def _check(self, app: Any, now: Callable[[], hwp.Para | hwp.Cell], want: str, where: str) -> None:
        if not self._wait(lambda: now().text == want, 2):
            raise Fail("TEXT_MISMATCH", f"{where}에 부탁한 글이 그대로 들어가지 않았습니다. 지금: ‘{now().text[:80]}’")

    # ── 저장 ─────────────────────────────────────────────────

    def save(self, turn: int, path: str, again: bool) -> dict[str, Any]:
        """새 이름으로 저장한다. again 이면 지금 문서의 파일에 그대로 저장한다."""
        file = Path(path)
        hwnd, app = self._paper()
        self._start(hwnd)
        app.Run("Cancel")
        if again:
            if Path(self._path(app)) != file:
                raise Fail("OTHER_FILE", f"지금 문서는 {file.name}이(가) 아닙니다.")
            self._keys(hwnd, "alt+s")
        else:
            self._keys(hwnd, "alt+v")
            self._save_as(hwnd, path)
        saved = lambda: Path(self._path(app)) == file and not app.IsModified and file.is_file()  # noqa: E731
        if not self._wait(saved, 10):
            top = self.ui.blocking(self.ui.windows())
            raise Fail("NOT_SAVED", f"저장을 확인하지 못했습니다.{f' 떠 있는 창: {win32.title(top)}' if top else ''}")
        return {"saved": file.name, **self._tell(turn, app)}

    def _save_as(self, hwnd: int, path: str) -> None:
        d = self._dialog(hwnd, "다른 이름으로 저장하기")
        root = self.ui.tree(d)
        nodes = list(root.walk()) if root else []
        box = self.ui.file_box(root) if root else None
        kinds = [str(n.p["content"] or "") for n in nodes if n.role == "combo box" and "형식" in n.name]
        if box is None or not any(".hwpx" in k for k in kinds):
            self._keys_to(d, "escape")
            raise Fail("NOT_HWPX", f"저장 창의 파일 형식이 HWPX가 아닙니다: {', '.join(kinds)[:80]}")
        self.ui.press(box)
        self.hand.press("ctrl+a")
        self.hand.type(path)
        if not self._wait(lambda: self.ui.text_of(self.ui.again(box)) == path, 3):
            self._keys_to(d, "escape")
            raise Fail("TEXT_MISMATCH", "저장 창에 파일 이름이 그대로 들어가지 않았습니다.")
        self.ui.press(next(n for n in nodes if n.p["aid"] == "1" and n.role == "button"))
        self._wait(lambda: not win32.alive(d), 10)

    def _keys_to(self, dialog: int, key: str) -> None:
        if win32.foreground() == dialog:
            self.hand.press(key)
            time.sleep(0.3)
