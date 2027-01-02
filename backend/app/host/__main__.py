"""이 PC 를 직접 다루는 제어 프로세스. 일꾼이 띄우고 표준 입출력으로만 말한다. 포트를 열지 않는다.

한 줄에 하나씩: 요청 {"id", "op", …} → 답 {"id", "ok": …} 또는 {"id", "error", "message", "state"?}
일이 생기면 먼저 알림: {"event": "paused" | "stopped", "why"}

- 주 스레드: 상태 표시창.  감시 스레드: 비상 정지 단축키와 사용자 입력.  일 스레드: 화면 읽기와 조작.
- 일꾼이 사라지면 표준 입력이 닫힌다. 그러면 눌러 둔 것을 떼고 끝낸다.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import comtypes
import psutil  # type: ignore[import-untyped]

from app.host import win32
from app.host.apps import APPS, PAPERS, app_of
from app.host.excel import Excel
from app.host.guard import Guard, Halt
from app.host.hancom import COMError, Hancom
from app.host.hand import Hand
from app.host.panel import Panel
from app.host.paper import Paper
from app.host.uia import Fail, Uia

LAUNCH_SECONDS = 15
LINGER = 6  # 비상 정지를 알린 뒤 스스로 끝낼 때까지(초)


def program_of(hwnd: int) -> tuple[str | None, int]:
    """창의 프로그램과 프로세스. 스토어 앱의 창은 껍데기라 안에 든 것을 본다."""
    cls, pid = win32.class_name(hwnd), win32.process_of(hwnd)
    if cls == "ApplicationFrameWindow":
        inner = [c for c in win32.children(hwnd) if win32.class_name(c) == "Windows.UI.Core.CoreWindow"]
        if not inner:
            return None, 0
        pid = win32.process_of(inner[0])
    if win32.elevated(pid):  # 관리자 권한 창은 건드리지 않는다
        return None, 0
    return app_of(win32.image_of(pid), cls), pid


class Service:
    def __init__(self) -> None:
        self.guard = Guard(on_change=self._changed)
        self.hand = Hand(self.guard, win32.RealDevice())
        self.panel = Panel(
            lambda: self.guard.pause("button"),
            lambda: self.guard.stop("상태 표시창"),
            lambda: self.say(event="resume", why="상태 표시창"),  # 이어 갈지는 일꾼이 작업의 상태를 보고 정한다
        )
        self.watch = win32.Watch(self.guard.user, lambda: self.guard.stop("Ctrl+Alt+F10"))
        self.requests: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.folder = Path()
        self.may_capture = False
        self.ui: Uia
        self.papers: dict[str, Paper] = {}  # 문서를 다루는 프로그램
        self._write = threading.Lock()

    # ── 말하기 ───────────────────────────────────────────────

    def say(self, **out: Any) -> None:
        with self._write:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()

    def _changed(self, state: str, why: str) -> None:
        if state in ("paused", "stopped"):
            self.hand.release()
            self.say(event=state, why=why)
        if state == "stopped":
            why = "비상 정지했습니다. 비서 화면에서 해제하고 다시 켜야 이어서 할 수 있습니다."
            threading.Timer(LINGER, self.requests.put, [None]).start()  # 알리고 나서 끝낸다. 다시 켜면 새로 뜬다
        elif state == "paused":
            why += " 준비되면 ‘이어서 하기’를 눌러 주세요."
        self.panel.show(state, why)

    # ── 요청 ────────────────────────────────────────────────

    def listen(self) -> None:
        """멈추라는 말은 하던 일을 기다리지 않고 바로 듣는다."""
        for line in sys.stdin:
            q = json.loads(line)
            if q["op"] == "disarm":
                self.guard.disarm()
                if q["text"] and self.guard.state == "idle":
                    self.panel.show("idle", text=q["text"], resume=q.get("resume", False))
                self.say(id=q["id"], ok={})
            else:
                self.requests.put(q)
        self.guard.disarm()
        self.requests.put(None)

    def work(self) -> None:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)  # type: ignore[no-untyped-call]
        self.ui = Uia(self.hand)
        self.ui.panel, self.ui.dodge = self.panel.hwnd, self._dodge
        self.papers = {"hancom": Hancom(self.ui), "excel": Excel(self.ui)}
        self.ui.paper = lambda hwnd: self.papers[self.ui.mine[hwnd]].about(hwnd)
        while q := self.requests.get():
            number, op = q.pop("id"), q.pop("op")
            try:
                self.say(id=number, ok=self.do(op, q), hand=self.hand.take(), looked=self.ui.looked())
            except Halt as e:
                state = None
                if isinstance(e, Fail) and op not in ("look", "launch"):
                    state = self.ui.state(q.get("turn", 0))
                done = {"hand": self.hand.take(), "looked": self.ui.looked()}
                self.say(id=number, error=e.code, message=e.message, state=state, **done)
            except Exception as e:  # 하나가 잘못돼도 비상 정지를 듣는 이 프로세스는 살아 있어야 한다
                self.say(id=number, error="HOST_ERROR", message=f"제어 프로그램 오류: {type(e).__name__}: {e}")
        self.hand.release()
        self.watch.close()
        self.panel.close()

    def do(self, op: str, q: dict[str, Any]) -> Any:
        """잠긴 동안 하지 못한 일은 모델이 고쳐서 될 일이 아니다. 까닭을 바로 알리고 멈춰서 사용자를 기다린다."""
        try:
            return getattr(self, f"op_{op}")(**q)
        except Fail as e:
            if win32.locked():
                raise Halt("INPUT_BLOCKED", "화면이 잠겨 멈췄습니다. 잠금을 풀어 주세요.") from e
            raise

    def _dodge(self, x: int, y: int) -> None:
        self.panel.dodge(x, y)
        time.sleep(0.2)

    def op_start(self, folder: str, windows: dict[str, str]) -> dict[str, Any]:
        """단축키와 감시를 건다. 하나라도 걸지 못하면 오류이고, 그러면 아무것도 움직이지 않는다.

        windows 는 앞서 있던 제어 프로세스가 연 창이다. 아직 그 프로그램의 창일 때만 이어받는다.
        """
        self.folder = self.ui.folder = Path(folder)
        self.watch.start()
        for hwnd, app in ((int(h), a) for h, a in windows.items()):
            if win32.alive(hwnd) and program_of(hwnd)[0] == app:
                self.ui.mine[hwnd] = app
        return {}

    def op_arm(self, model: str, visible: bool, capture: bool, folder: str) -> dict[str, Any]:
        self.ui.visible, self.may_capture = visible, capture
        if Path(folder) != self.folder:  # 이어지지 않는 다른 일이다. 창은 닫지 않고, 읽지도 만지지도 않는다
            self.folder = self.ui.folder = Path(folder)
            self.ui.mine.clear()
            self.ui.seen.clear()
        if self.guard.state != "armed":
            self.panel.show("waiting", model=model)
            self.ui.led = False
            self.guard.arm()
            if self.guard.take_touched():  # 사용자가 화면을 만졌다. 모델이 가진 번호를 모두 무효로 한다
                self.ui.seen.clear()
        return {}

    def op_tell(self, text: str) -> dict[str, Any]:
        self.panel.show(self.guard.state, self.guard.why, text=text)
        return {}

    def op_launch(self, app: str, extra: list[str]) -> dict[str, Any]:
        self.guard.gate()
        if app in self.papers:
            self.papers[app].new(self._open)
            self.ui.settle("")
            return {"already_open": False, "windows": self.ui.mine}
        for hwnd, name in self.ui.windows():
            if name == app and hwnd in self.ui.mine:
                self.ui.on_top(hwnd)
                return {"already_open": True, "windows": self.ui.mine}
        # 메모장을 켜면 사용자의 지난 메모가 함께 뜬다. 그 창은 읽지 않고 내려 두고 빈 창을 하나 더 연다.
        for _ in range(2 if app == "editor" else 1):
            opened = self._open(app, extra)
            if opened and (app != "editor" or self.ui.blank(opened)):
                self.ui.mine[opened] = app
                self.ui.on_top(opened)
                self.ui.settle("")
                return {"already_open": False, "windows": self.ui.mine}
            if opened:
                win32.show(opened, "minimize")
        raise Fail("NO_NEW_WINDOW", f"{APPS[app].name}의 새 창이 뜨지 않았습니다. 이미 열려 있던 창은 쓰지 않습니다.")

    def _open(self, app: str, extra: list[str]) -> int:
        """프로그램을 실행하고 그 뒤에 새로 생긴 창을 찾는다. 없으면 0."""
        before = set(win32.windows())
        quiet = subprocess.DEVNULL
        command = [*APPS[app].command(self.folder), *extra]
        subprocess.Popen(command, cwd=self.folder, stdin=quiet, stdout=quiet, stderr=quiet)
        end = time.monotonic() + LAUNCH_SECONDS
        while time.monotonic() < end:
            time.sleep(0.2)
            self.guard.gate()
            for hwnd in win32.windows():
                if hwnd not in before and self._ours(hwnd, app, extra):
                    time.sleep(0.5)
                    return hwnd
        return 0

    @staticmethod
    def _ours(hwnd: int, app: str, extra: list[str]) -> bool:
        found, pid = program_of(hwnd)
        if found != app or (app in PAPERS and not (win32.title(hwnd) and not win32.owner(hwnd))):
            return False  # 켜질 때 잠깐 뜨는 그림 창과 대화상자다
        if app != "browser":
            return True
        profile = next(x for x in extra if x.startswith("--user-data-dir="))  # 사용자의 Chrome 과 가른다
        try:
            return profile in psutil.Process(pid).cmdline()
        except psutil.Error:
            return False

    def op_state(self, turn: int, menus: bool, detail: bool) -> dict[str, Any]:
        return self.ui.state(turn, menus=menus, detail=detail)

    def op_find(self, turn: int, text: str, role: str | None) -> dict[str, Any]:
        return self.ui.find(turn, text, role)

    def op_read(self, turn: int, element_id: str, offset: int, size: int) -> dict[str, Any]:
        return self.ui.read(turn, element_id, offset, size)

    def op_look(self, turn: int, element_id: str | None) -> dict[str, Any]:
        return self.ui.look(turn, element_id)

    def op_act(self, turn: int, verb: str, element_id: str | None, args: dict[str, Any]) -> dict[str, Any]:
        return self.ui.act(turn, verb, element_id, **args)

    def op_enter(self, turn: int, keys: str) -> dict[str, Any]:
        return self.ui.enter(turn, keys)

    def op_paper(self, app: str, turn: int, do: str, args: dict[str, Any]) -> dict[str, Any]:
        """문서를 읽고 쓴다. do 는 hancom.Hancom 이나 excel.Excel 의 일 이름이다."""
        self.guard.gate()
        paper = self.papers[app]
        if do == "open":
            args["open_app"] = self._open
        try:
            done = getattr(paper, do)(turn, **args)
        except COMError as e:
            why = f"{paper.name}이 답하지 않아 멈췄습니다. {paper.read_tool} 로 문서를 확인하세요."
            raise Fail("DOCUMENT_BUSY", why) from e
        return {**done, "state": self.ui.state(turn), "windows": self.ui.mine}

    def op_capture(self) -> dict[str, Any]:
        """앞에 있는 비서 창 하나만 그림으로. 사용자가 켜 두지 않았으면 찍지 않는다."""
        import base64
        import io

        from PIL import ImageGrab

        found = self.ui.windows()
        if not self.may_capture or not found:
            return {}
        picture = ImageGrab.grab(window=found[0][0])
        out = io.BytesIO()
        picture.save(out, "PNG")
        return {"png": base64.b64encode(out.getvalue()).decode(), "size": picture.size}

    def op_adopt(self, hwnd: int, app: str) -> dict[str, Any]:
        """시험용 창을 비서가 연 것으로 친다. 자동 시험에서만 된다."""
        if os.environ.get("APP_ENV") != "test":
            raise Halt("UNSUPPORTED", "시험에서만 쓰는 기능입니다.")
        self.ui.mine[hwnd] = app
        return {}


def main() -> None:
    win32.aware_of_dpi()
    service = Service()
    threading.Thread(target=service.work, name="work", daemon=True).start()
    threading.Thread(target=service.listen, name="listen", daemon=True).start()
    service.panel.root.mainloop()


if __name__ == "__main__":
    main()
