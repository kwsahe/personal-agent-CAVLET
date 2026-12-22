"""화면을 글(요소 목록)로 읽고 조작하는 장치의 경계.

격리된 가상 데스크톱은 AT-SPI 로(desktop.py), 이 PC 의 프로그램은 Microsoft UI Automation 으로(windows.py,
app/host) 같은 함수들을 구현한다. 위험 판정·승인·기록·한도는 모두 이 경계 바깥에 있어 장치가 바뀌어도 그대로 쓴다.
"""

import json
from typing import Any, Protocol

from app.tools.gui import Desktop, SandboxError


class UiError(SandboxError):
    """화면과 맞지 않아 하지 않은 일. 지금 화면을 함께 담아 추측하지 않고 다시 정하게 한다."""

    def __init__(self, code: str, message: str, state: dict[str, Any] | None = None) -> None:
        super().__init__(code, message)
        self.state = state


class UiDriver(Protocol):
    """turn 은 모델 호출 차례다. 모델이 마지막으로 받은 화면의 요소 번호인지 가리는 데 쓴다."""

    async def launch(self, app: str) -> None: ...

    async def state(self, turn: int, *, menus: bool = False, detail: bool = False) -> dict[str, Any]: ...

    async def find(self, turn: int, text: str, role: str | None) -> dict[str, Any]: ...

    async def read(self, turn: int, element_id: str, offset: int, size: int) -> dict[str, Any]: ...

    async def look(self, turn: int, element_id: str | None) -> dict[str, Any]: ...

    async def act(self, turn: int, verb: str, element_id: str | None, **args: Any) -> dict[str, Any]: ...


class AtspiDriver:
    """컨테이너 안의 sandbox/ui.py 에 요청 하나를 보내고 답을 받는다."""

    def __init__(self, desktop: Desktop) -> None:
        self.desktop = desktop

    async def _ask(self, op: str, turn: int, **q: Any) -> dict[str, Any]:
        body = json.dumps({"op": op, "turn": turn, **q}).encode()
        try:
            out = json.loads(await self.desktop.exec("python3", "-I", "/usr/local/bin/ui.py", stdin=body, timeout=45))
        except TimeoutError as e:
            raise UiError("UI_NO_ANSWER", "가상 데스크톱의 프로그램이 답하지 않습니다.") from e
        except ValueError as e:
            raise SandboxError("SANDBOX_ERROR", "가상 데스크톱의 화면 정보를 읽지 못했습니다.") from e
        if "error" in out:
            raise UiError(out["error"], out["message"], out.get("state"))
        return dict(out)

    async def launch(self, app: str) -> None:
        await self.desktop.open_app(app)

    async def state(self, turn: int, *, menus: bool = False, detail: bool = False) -> dict[str, Any]:
        return await self._ask("state", turn, menus=menus, detail=detail)

    async def find(self, turn: int, text: str, role: str | None) -> dict[str, Any]:
        return await self._ask("find", turn, text=text, role=role)

    async def read(self, turn: int, element_id: str, offset: int, size: int) -> dict[str, Any]:
        return await self._ask("read", turn, id=element_id, offset=offset, size=size)

    async def look(self, turn: int, element_id: str | None) -> dict[str, Any]:
        return await self._ask("look", turn, id=element_id)

    async def act(self, turn: int, verb: str, element_id: str | None, **args: Any) -> dict[str, Any]:
        return await self._ask("act", turn, verb=verb, id=element_id, **args)

    async def look_at(self, spot: tuple[int, int] | None) -> dict[str, Any]:
        """화면의 그 자리(비우면 마우스가 있는 자리)를 누르면 실제로 눌릴 것. 그림 방식의 판정에 쓴다."""
        return await self._ask("look", 0, at=spot)

    async def texts(self) -> list[dict[str, Any]]:
        """보이는 모든 창의 글과 자리. 그림에서 개인정보를 가릴 때 쓴다."""
        return list((await self._ask("texts", 0))["rows"])

    async def xdo(self, expect: str, *args: str) -> None:
        """화면이 판정할 때와 같으면 마우스와 키보드를 움직인다."""
        await self._ask("xdo", 0, expect=expect, args=args)

    async def forget(self) -> None:
        """사용자가 화면을 직접 만졌다. 모델이 가진 번호를 모두 무효로 한다."""
        await self._ask("forget", 0)
