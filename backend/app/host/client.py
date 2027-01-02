"""일꾼이 제어 프로세스(python -m app.host)를 띄우고 말을 주고받는 곳. 이 파일은 Windows 함수를 부르지 않는다.

프로세스는 일꾼 하나에 하나다. 작업이 바뀌어도 비서가 연 창을 이어서 쓴다(“방금 쓴 문서를 저장해 줘”).
사용자가 끼어들거나 비상 정지를 누르면 저쪽이 먼저 멈추고, 여기서는 그 사실을 받아 적는다.
"""

import asyncio
import base64
import contextlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import ROOT
from app.db.session import get_setting, put_setting, read, write
from app.tools.net import EgressProxy
from app.tools.ui_driver import UiError
from app.tools.windows import folder

log = logging.getLogger("worker")
HELD = ("KEY", "TOKEN", "SECRET", "PASSWORD")  # 이런 이름의 환경 변수는 물려주지 않는다
ANSWER_SECONDS = 150
LINE = 16 * 1024 * 1024
NO_WINDOW = 0x08000000


def switched_on() -> bool:
    with read() as s:
        return bool(get_setting(s, "windows_control"))


class HostClient:
    def __init__(self) -> None:
        self.model, self.visible = "", True
        self.paused = ""  # 사용자가 끼어들어 멈춘 이유. 이어서 할 때 지운다
        self.resumed = False  # 상태 표시창의 ‘이어서 하기’를 눌렀다. 일꾼이 보고 지운다
        self._stop_heard = False  # 지금 제어 프로세스가 비상 정지를 알렸다
        self._stop_unsaved = False  # 비상 정지를 아직 DB 에 적지 못했다. 적기 전에는 움직이지 않는다
        self.looking = 0  # 지금까지 화면을 읽는 데 쓴 시간(1000분의 1초)
        self.hand = [0, 0]  # 지금까지 마우스와 키보드를 누른 횟수. 하네스가 작업마다 나눠 적는다
        self.proxy: EgressProxy | None = None  # 시험용 Chrome 이 지나는 관문
        self._p: asyncio.subprocess.Process | None = None
        self._listener: asyncio.Task[None] | None = None
        self._waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._n = 0
        self._armed = False
        self._windows: dict[str, str] = {}
        self._folder: Path | None = None  # 지금 작업이 쓰는 시험 폴더

    # ── 켜고 끄기 ────────────────────────────────────────────

    def begin(self, *, visible: bool, folder: Path) -> None:
        """작업을 시작하거나 이어서 한다. 폴더가 다르면 이어지는 일이 아니라서 앞서 연 창을 잊는다."""
        self.visible, self.paused, self.resumed, self._armed = visible, "", False, False
        if folder != self._folder:
            self._folder, self._windows = folder, {}

    @property
    def alive(self) -> bool:
        return self._p is not None and self._p.returncode is None

    async def ready(self) -> "HostClient":
        """움직일 준비. 켜져 있는지 확인하고, 사용자가 손을 떼기를 기다린다."""
        self.keep_stop()
        if self._stop_unsaved:
            raise UiError("EMERGENCY_STOP", "비상 정지로 멈췄습니다.")
        if not switched_on():
            raise UiError("WINDOWS_OFF", "Windows 제어가 꺼져 있습니다. 설정에서 켠 뒤 이어서 해 주세요.")
        if self.paused:
            raise UiError("USER_INPUT", self.paused)
        if not self.alive:
            await self._start()
        if not self._armed:
            with read() as s:
                capture = bool(get_setting(s, "windows_capture", False))
            await self._ask(
                "arm", model=self.model, visible=self.visible, capture=capture, folder=str(self._folder or folder())
            )
            self._armed = True
        return self

    async def _start(self) -> None:
        env = {k: v for k, v in os.environ.items() if not any(h in k.upper() for h in HELD)}
        self._p = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.host",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=LINE,
            cwd=str(ROOT / "backend"), env=env, creationflags=NO_WINDOW,
        )  # fmt: skip
        self._stop_heard = False
        self._listener = asyncio.create_task(self._listen(self._p))
        try:
            await self._ask("start", folder=str(self._folder or folder()), windows=self._windows)
        except UiError:
            await self.close()
            raise

    async def rest(self, text: str = "", resume: bool = False) -> None:
        """조작을 마치거나 사용자를 기다린다. text 는 상태 표시창에 남길 말이고, resume 이면 거기서 이어 갈 수 있다."""
        self._armed = False
        if self.alive:
            with contextlib.suppress(UiError):
                await self._ask("disarm", text=text, resume=resume)

    async def close(self) -> None:
        if self.proxy:
            await self.proxy.stop()
            self.proxy = None
        p, self._p, self._armed = self._p, None, False
        if p is None or p.returncode is not None:
            return
        assert p.stdin
        p.stdin.close()  # 표준 입력이 닫히면 눌러 둔 것을 떼고 스스로 끝낸다
        try:
            await asyncio.wait_for(p.wait(), 10)
        except TimeoutError:
            p.kill()

    # ── 말하기 ───────────────────────────────────────────────

    async def _listen(self, p: asyncio.subprocess.Process) -> None:
        assert p.stdout
        while line := await p.stdout.readline():
            out = json.loads(line)
            self.looking += out.pop("looked", 0)
            self.hand = [a + b for a, b in zip(self.hand, out.pop("hand", [0, 0]), strict=True)]
            if "event" in out:
                self._event(out["event"], out["why"])
            elif (f := self._waiting.get(out["id"])) and not f.done():
                f.set_result(out)
        await p.wait()
        gone = {"error": "HOST_GONE", "message": "Windows 제어 프로그램이 끝났습니다. 다시 시도하면 새로 켭니다."}
        for f in list(self._waiting.values()):
            if not f.done():
                f.set_result(gone)

    def _event(self, event: str, why: str) -> None:
        log.info("Windows 제어 %s: %s", event, why)
        if event == "resume":
            self.resumed = True
            return
        self._armed = False
        if event == "paused":
            self.paused, self.resumed = why, False
        else:  # 비상 정지. 모델의 답을 기다리는 중이라도 0.3초 안에 일꾼이 보고 멈춘다
            self._stop_heard = self._stop_unsaved = True
            self.keep_stop()

    def keep_stop(self) -> None:
        """들은 비상 정지를 앱 전체에 적는다. 적지 못하면 일꾼이 다시 부른다. 푸는 곳은 사용자의 화면뿐이다."""
        if not self._stop_unsaved:
            return
        try:
            with write() as s:
                put_setting(s, "emergency_stop", True)
                put_setting(s, "windows_control", None)
        except SQLAlchemyError:
            log.exception("비상 정지를 적지 못했습니다. 적을 때까지 다시 합니다.")
        else:
            self._stop_unsaved = False

    def _send(self, **q: Any) -> None:
        if self.alive:
            assert self._p and self._p.stdin
            self._p.stdin.write(json.dumps(q).encode() + b"\n")

    async def _ask(self, op: str, **q: Any) -> dict[str, Any]:
        if not self.alive:
            raise UiError("HOST_GONE", "Windows 제어 프로그램이 꺼져 있습니다.")
        self._n += 1
        n, f = self._n, asyncio.get_running_loop().create_future()
        self._waiting[n] = f
        try:
            self._send(id=n, op=op, **q)
            out = await asyncio.wait_for(f, ANSWER_SECONDS)
        except (TimeoutError, asyncio.CancelledError) as e:  # 취소하면 하던 마우스와 키보드를 바로 멈춘다
            self._send(id=0, op="disarm", text="")
            self._armed = False
            if isinstance(e, TimeoutError):
                raise UiError("UI_NO_ANSWER", "프로그램이 답하지 않습니다.") from e
            raise
        finally:
            del self._waiting[n]
        if out.get("error") == "EMERGENCY_STOP" and not self._stop_heard:  # 알림을 놓쳤다
            self._event("stopped", out["message"])
        if "error" in out:
            raise UiError(out["error"], out["message"], out.get("state"))
        return dict(out["ok"])

    # ── 화면 (ui_driver.UiDriver 와 같은 모양) ─────────────────

    def _own(self, windows: dict[str, str]) -> None:
        """비서가 연 창. 기록에도 남긴다. 비교 시험의 뒷정리는 여기에 적힌 창만 닫는다."""
        if windows != self._windows:
            log.info("비서가 연 창: %s", " ".join(f"{h}={app}" for h, app in windows.items()))
        self._windows = windows

    async def launch(self, app: str, extra: list[str] | None = None) -> dict[str, Any]:
        out = await self._ask("launch", app=app, extra=extra or [])
        self._own(out.pop("windows"))
        return out

    async def state(self, turn: int, *, menus: bool = False, detail: bool = False) -> dict[str, Any]:
        return await self._ask("state", turn=turn, menus=menus, detail=detail)

    async def find(self, turn: int, text: str, role: str | None) -> dict[str, Any]:
        return await self._ask("find", turn=turn, text=text, role=role)

    async def read(self, turn: int, element_id: str, offset: int, size: int) -> dict[str, Any]:
        return await self._ask("read", turn=turn, element_id=element_id, offset=offset, size=size)

    async def look(self, turn: int, element_id: str | None) -> dict[str, Any]:
        return await self._ask("look", turn=turn, element_id=element_id)

    async def act(self, turn: int, verb: str, element_id: str | None, **args: Any) -> dict[str, Any]:
        return await self._ask("act", turn=turn, verb=verb, element_id=element_id, args=args)

    async def enter(self, turn: int, keys: str) -> dict[str, Any]:
        return await self._ask("enter", turn=turn, keys=keys)

    async def hancom(self, turn: int, do: str, **args: Any) -> dict[str, Any]:
        return await self._paper("hancom", turn, do, args)

    async def excel(self, turn: int, do: str, **args: Any) -> dict[str, Any]:
        return await self._paper("excel", turn, do, args)

    async def _paper(self, app: str, turn: int, do: str, args: dict[str, Any]) -> dict[str, Any]:
        out = await self._ask("paper", app=app, turn=turn, do=do, args=args)
        self._own(out.pop("windows"))  # 문서를 열면 창이 새로 생긴다
        return out

    async def tell(self, text: str) -> None:
        """상태 표시창에 지금 하는 일을 적는다."""
        if self.alive:
            with contextlib.suppress(UiError):
                await self._ask("tell", text=text)

    async def capture(self) -> tuple[bytes, tuple[int, int]] | None:
        """앞에 있는 비서 창 하나의 그림. 사용자가 허락하지 않았으면 None. 모델에는 보내지 않는다."""
        out = await self._ask("capture")
        return (base64.b64decode(out["png"]), (out["size"][0], out["size"][1])) if out else None
