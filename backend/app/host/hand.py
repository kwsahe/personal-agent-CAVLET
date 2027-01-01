"""실제 마우스와 키보드를 움직이는 손. 한 조각을 보낼 때마다 멈춤 규칙(guard)을 확인한다.

실제 장치는 win32.Device 이고, 시험에서는 가짜 장치를 끼운다.
"""

import math
import time
from collections.abc import Callable
from typing import Any, Protocol

from app.host.guard import Guard, Halt

Event = tuple[Any, ...]  # ("move", x, y) ("button", 이름, 누름) ("wheel", 칸) ("key", 번호, 누름) ("unit", 글자, 누름)

STEP = 0.01  # 커서를 옮기는 간격(초)
SPEED = 3200.0  # 커서의 평균 빠르기(픽셀/초)
MOVE_MIN, MOVE_MAX = 0.25, 1.2  # 한 번 옮기는 데 걸리는 시간(초)
SETTLE = 0.12  # 누르기 전에 멈칫하는 시간(초). 무엇을 누르려는지 사용자가 볼 수 있다
KEY_GAP = 0.012  # 글자 사이(초)
TYPE_MAX = 60.0  # 긴 글도 이 시간(초) 안에 쓰도록 간격을 줄인다
STRAY = 40  # 놓아둔 자리에서 이만큼 벗어나 있으면 사용자가 옮긴 것이다(픽셀)

MODIFIERS = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12}
KEYS = {
    "return": 0x0D, "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "space": 0x20,
    "home": 0x24, "end": 0x23, "page_up": 0x21, "page_down": 0x22, "left": 0x25, "up": 0x26, "right": 0x27,
    "down": 0x28, "hangul": 0x15,
    "multiply": 0x6A, "add": 0x6B, "subtract": 0x6D, "decimal": 0x6E, "divide": 0x6F, "equals": 0xBB,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
}  # fmt: skip


class Device(Protocol):
    def cursor(self) -> tuple[int, int]: ...

    def send(self, events: list[Event]) -> None: ...


def absolute(at: int, start: int, size: int) -> int:
    """화면 전체(시작점과 크기)에서의 픽셀을 SendInput 의 0~65535 로 바꾼다. 다시 픽셀로 내려도 같은 자리다."""
    return -(-((at - start) << 16) // size)


def path(start: tuple[int, int], end: tuple[int, int]) -> list[tuple[int, int, float]]:
    """천천히 떠나 천천히 도착하는 점들 (x, y, 떠난 뒤 초)."""
    far = math.dist(start, end)
    if not far:
        return []
    seconds = min(MOVE_MAX, max(MOVE_MIN, MOVE_MIN + far / SPEED))
    n = max(2, round(seconds / STEP))
    out = []
    for i in range(1, n + 1):
        t = i / n
        k = t * t * (3 - 2 * t)
        x, y = (round(a + (b - a) * k) for a, b in zip(start, end, strict=True))
        out.append((x, y, seconds * t))
    return out


def strokes(text: str) -> list[tuple[str, int]]:
    """글을 유니코드 입력으로. 한/영 상태와 상관없이 글자가 그대로 들어간다. 줄바꿈과 탭만 키로 누른다."""
    out: list[tuple[str, int]] = []
    for c in text.replace("\r\n", "\n"):
        if c in "\n\t":
            out.append(("key", KEYS["return" if c == "\n" else "tab"]))
        else:
            raw = c.encode("utf-16-le")
            out += [("unit", int.from_bytes(raw[i : i + 2], "little")) for i in range(0, len(raw), 2)]
    return out


# 두벌식 자판에서 첫소리, 가운뎃소리, 끝소리를 치는 키. 대문자는 Shift 와 함께 누른다. 순서는 유니코드와 같다.
_FIRST = "r R s e E f a q Q t T d w W c z x v g".split()
_MIDDLE = "k o i O j p u P h hk ho hl y n nj np nl b m ml l".split()
_LAST = " r R rt s sw sg e f fr fa fq ft fx fv fg a q qt t T d w c z x v g".split(" ")


def dubeolsik(syllable: str) -> list[str]:
    """한글 한 글자를 두벌식 자판으로 칠 때 누르는 키."""
    n = ord(syllable) - 0xAC00
    letters = _FIRST[n // 588] + _MIDDLE[n % 588 // 28] + _LAST[n % 28]
    return [f"shift+{k.lower()}" if k.isupper() else k for k in letters]


def chord(key: str) -> list[int]:
    """ctrl+shift+s 같은 이름을 키 번호로. 모르는 키와 Windows 키는 받지 않는다."""
    *held, last = key.lower().split("+")
    if last not in KEYS or not set(held) <= set(MODIFIERS) or len(set(held)) != len(held):
        raise ValueError(f"쓰지 않는 키입니다: {key}")
    return [*(MODIFIERS[h] for h in held), KEYS[last]]


class Hand:
    def __init__(self, guard: Guard, device: Device, sleep: Callable[[float], None] = time.sleep) -> None:
        self.guard, self.device, self.sleep = guard, device, sleep
        self.held: list[Event] = []
        self.counts = [0, 0]  # 마우스를 누르거나 굴린 횟수, 키를 누른 횟수

    def take(self) -> list[int]:
        """지난번에 물은 뒤로 누른 횟수."""
        now, self.counts = self.counts, [0, 0]
        return now

    def _down(self, *e: Any) -> None:
        self.guard.gate()
        self.counts[e[0] != "button"] += 1
        self.held.append(e)  # 보내다 끊겨도 떼는 신호는 반드시 간다
        self.device.send([(*e, True)])

    def release(self) -> None:
        """눌러 둔 것을 모두 뗀다. 멈춘 상태에서도 한다."""
        while self.held:
            self.device.send([(*self.held.pop(), False)])

    def _taken(self) -> Halt:
        self.guard.user("grab")
        try:
            self.guard.gate()
        except Halt as e:
            return e
        return Halt("USER_INPUT", "마우스를 움직이셔서 멈췄습니다.")

    def move(self, x: int, y: int) -> None:
        self.guard.gate()
        at = self.device.cursor()
        put = [at]
        for px, py, _ in path(at, (x, y)):
            self.guard.gate()
            now = self.device.cursor()
            if min(math.dist(now, p) for p in put[-3:]) > STRAY:
                raise self._taken()
            self.device.send([("move", px, py)])
            put.append((px, py))
            self.sleep(STEP)
        for _ in range(10):
            if math.dist(self.device.cursor(), (x, y)) <= 1:
                return
            self.sleep(STEP)
        raise self._taken()

    def click(self, times: int = 1) -> None:
        self.guard.gate()
        self.sleep(SETTLE)
        for i in range(times):
            if i:
                self.sleep(0.06)
            try:
                self._down("button", "left")
                self.sleep(0.05)
            finally:
                self.release()

    def wheel(self, notches: int) -> None:
        for _ in range(abs(notches)):
            self.guard.gate()
            self.counts[0] += 1
            self.device.send([("wheel", 1 if notches > 0 else -1)])
            self.sleep(0.05)

    def type(self, text: str) -> None:
        keys = strokes(text)
        gap = min(KEY_GAP, TYPE_MAX / max(1, len(keys)))
        for kind, code in keys:
            try:
                self._down(kind, code)
            finally:
                self.release()
            self.sleep(gap)

    def press(self, key: str) -> None:
        try:
            for code in chord(key):
                self._down("key", code)
            self.sleep(0.03)
        finally:
            self.release()
