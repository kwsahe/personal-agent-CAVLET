"""지금 PC 를 움직여도 되는지 정하는 규칙. Windows 함수를 부르지 않아 그대로 시험할 수 있다.

쉼(idle) → 조작 중(armed) → 일시 정지(paused). 비상 정지(stopped)는 이 프로세스가 끝날 때까지 풀리지 않는다.
입력을 보내는 쪽은 한 번 움직일 때마다 gate() 를 지나야 한다.
"""

import threading
import time
from collections import deque
from collections.abc import Callable

QUIET = 1.2  # 시작하기 전에 사용자가 손을 뗀 채 있어야 하는 시간(초)
WAIT = 30.0  # 손을 떼기를 기다리는 가장 긴 시간(초)
SHAKE = 3  # 이보다 작은 움직임은 책상이 흔들린 것으로 본다(픽셀)
MOVED = 24  # 0.5초 안에 이만큼 움직이면 사용자가 마우스를 잡은 것이다(픽셀)

STOPPED = "비상 정지로 멈췄습니다."
WHY = {
    "move": "마우스를 움직이셔서 멈췄습니다.",
    "grab": "마우스를 움직이셔서 멈췄습니다.",
    "click": "마우스를 누르셔서 멈췄습니다.",
    "wheel": "휠을 굴리셔서 멈췄습니다.",
    "key": "키보드를 쓰셔서 멈췄습니다.",
    "window": "다른 창이 앞으로 나와 멈췄습니다.",
    "button": "일시 정지를 누르셔서 멈췄습니다.",
}


class Halt(Exception):
    """더 움직이면 안 된다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class Guard:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        on_change: Callable[[str, str], None] | None = None,
    ) -> None:
        self.clock, self.sleep = clock, sleep
        self.on_change = on_change or (lambda _state, _why: None)
        self.state, self.why = "idle", ""
        self._touched = False
        self._last = float("-inf")
        self._moves: deque[tuple[float, float]] = deque()
        self._lock = threading.RLock()

    def _set(self, state: str, why: str = "", *, only: tuple[str, ...] | None = None) -> bool:
        with self._lock:
            if self.state in ("stopped", state) or (only and self.state not in only):
                return False
            self.state, self.why = state, why
        self.on_change(state, why)
        return True

    def user(self, kind: str, amount: float = 0) -> None:
        """표식이 없는 입력 하나. 비서가 보낸 입력은 부르는 쪽에서 걸러 낸다."""
        now = self.clock()
        if kind == "move":
            if amount < SHAKE:
                return
            self._last = now
            self._moves.append((now, amount))
            while self._moves and self._moves[0][0] < now - 0.5:
                self._moves.popleft()
            if sum(a for _, a in self._moves) < MOVED:
                return
        self._last = now
        self.pause(kind)

    def pause(self, kind: str) -> None:
        if self._set("paused", WHY[kind], only=("armed",)):
            self._touched = True

    def stop(self, why: str) -> None:
        self._set("stopped", why)

    def disarm(self) -> None:
        """일이 끝났거나 사용자의 답을 기다린다. 이때의 사용자 입력은 개입이 아니다."""
        self._set("idle")

    def arm(self, quiet: float = QUIET, limit: float = WAIT) -> None:
        """사용자가 손을 떼기를 기다렸다가 조작을 시작한다."""
        end = self.clock() + limit
        self._set("waiting")
        while self.state == "waiting" and (left := self._last + quiet - self.clock()) > 0:
            if self.clock() >= end:
                self._set("idle")
                raise Halt("USER_BUSY", "마우스와 키보드를 계속 쓰고 계셔서 시작하지 않았습니다.")
            self.sleep(min(left, 0.1))
        with self._lock:
            self._moves.clear()
        if not self._set("armed", only=("waiting",)):
            self.gate()

    def take_touched(self) -> bool:
        """멈춘 사이 화면이 바뀌었을 수 있는지. 한 번 알려 주면 잊는다."""
        with self._lock:
            touched, self._touched = self._touched, False
            return touched

    def gate(self) -> None:
        if self.state == "armed":
            return
        if self.state == "stopped":
            raise Halt("EMERGENCY_STOP", STOPPED)
        if self.state == "paused":
            raise Halt("USER_INPUT", self.why)
        raise Halt("NOT_ARMED", "PC 조작을 시작하지 않은 상태입니다.")
