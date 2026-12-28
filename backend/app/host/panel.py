"""비서가 PC 를 움직이는 동안 늘 위에 떠 있는 작은 창. 지금 하는 일과 단추 두 개를 보여 준다.

왼쪽 단추는 움직이는 동안 ‘일시 정지’이고, 멈춰서 기다리는 동안 ‘이어서 하기’다. 승인이나 답이 필요한 일은 내용을 보고
정해야 하므로 여기서 이어 가지 않는다. 비상 정지도 비서 화면에서만 푼다.

초점을 빼앗지 않고, 누르려는 자리를 덮으면 다른 구석으로 비켜난다. tkinter 는 주 스레드에서만 쓸 수 있어
다른 스레드의 부탁은 줄에 넣어 두고 여기서 처리한다.
"""

import ctypes
import queue
import tkinter as tk
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

from app.host import win32

PAPER, INK, QUIET, ALERT = "#1f2937", "#ffffff", "#cbd5e1", "#b91c1c"
REST, GO = "#475569", "#15803d"
FONT = "맑은 고딕"
TITLE = {
    "idle": "CAVLET · 기다리는 중",
    "waiting": "CAVLET · 곧 시작합니다",
    "armed": "CAVLET · Windows 제어 중",
    "paused": "CAVLET · 멈춤",
    "stopped": "CAVLET · 비상 정지",
}
WAITING = "마우스와 키보드에서 손을 떼 주세요. 다시 쓰시면 바로 멈춥니다."


class Panel:
    def __init__(
        self, on_pause: Callable[[], None], on_stop: Callable[[], None], on_resume: Callable[[], None]
    ) -> None:
        front = win32.foreground()
        self.root = r = tk.Tk()
        r.withdraw()
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.configure(bg=PAPER)
        self.scale = r.winfo_fpixels("1i") / 96
        self.title = tk.Label(r, bg=PAPER, fg=INK, font=(FONT, 10, "bold"), anchor="w")
        self.model = tk.Label(r, bg=PAPER, fg=QUIET, font=(FONT, 9), anchor="w")
        self.text = tk.Label(
            r, bg=PAPER, fg=INK, font=(FONT, 10), anchor="nw", justify="left", height=2, wraplength=self._px(290)
        )  # fmt: skip
        row = tk.Frame(r, bg=PAPER)
        look: dict[str, Any] = {"font": (FONT, 9), "relief": "flat", "fg": INK, "takefocus": 0, "padx": 12, "pady": 4}
        self.pause = tk.Button(row, text="일시 정지", bg=REST, command=on_pause, **look)
        self.stop = tk.Button(row, text="긴급 중단", bg=ALERT, command=on_stop, **look)
        self.keys = tk.Label(row, text="Ctrl+Alt+F10", bg=PAPER, fg=QUIET, font=(FONT, 8))
        self.pause.pack(side="left")
        self.stop.pack(side="left", padx=self._px(8))
        self.keys.pack(side="right")
        for w, below in ((self.title, 0), (self.model, 4), (self.text, 8), (row, 0)):
            w.pack(fill="x", padx=self._px(14), pady=(self._px(10 if w is self.title else 0), self._px(below)))
        row.pack_configure(pady=(0, self._px(12)))
        self.on_pause, self.on_resume = on_pause, on_resume
        self.corner = "se"
        self.said = ""
        self.jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        r.update_idletasks()
        self.hwnd = win32.root(r.winfo_id())
        win32.never_activate(self.hwnd)
        if front and win32.foreground() != front:  # Tk 가 첫 창을 저절로 활성화한다. 쓰던 창으로 돌려놓는다
            win32.bring_front(front)
        self._drain()

    def _px(self, n: float) -> int:
        return round(n * self.scale)

    def _drain(self) -> None:
        while True:
            try:
                self.jobs.get_nowait()()
            except queue.Empty:
                break
        self.root.after(40, self._drain)

    # ── 다른 스레드가 부르는 것 ───────────────────────────────

    def later(self, job: Callable[[], None]) -> None:
        self.jobs.put(job)

    def _resume(self) -> None:
        self.pause.configure(state="disabled")
        self.text.configure(text="곧 이어서 합니다. 마우스와 키보드에서 손을 떼 주세요.")
        self.on_resume()

    def show(
        self, state: str, why: str = "", model: str | None = None, text: str | None = None, resume: bool = False
    ) -> None:
        def job() -> None:
            if state == "idle" and not text:  # 움직이지 않을 때는 보일 것이 없다
                self.root.withdraw()
                return
            if model is not None:
                self.model.configure(text=model)
            if text is not None:
                self.said = text
            body = WAITING if state == "waiting" else why or self.said
            self.title.configure(text=TITLE[state])
            self.text.configure(text=body)
            if resume or state == "paused":
                self.pause.configure(text="이어서 하기", bg=GO, state="normal", command=self._resume)
            else:
                self.pause.configure(text="일시 정지", bg=REST, command=self.on_pause)
                self.pause.configure(state="normal" if state == "armed" else "disabled")
            self.stop.configure(state="disabled" if state == "stopped" else "normal")
            self._place()
            self.root.deiconify()
            self.root.attributes("-topmost", True)

        self.later(job)

    def dodge(self, x: int, y: int) -> None:
        """그 자리를 비켜난다. 오른쪽 아래와 오른쪽 위를 오간다."""

        def job() -> None:
            self.corner = "ne" if self.corner == "se" else "se"
            self._place()

        self.later(job)

    def _place(self) -> None:
        self.root.update_idletasks()
        area = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # 작업 표시줄을 뺀 화면
        w, h, gap = self._px(330), self.root.winfo_reqheight(), self._px(16)
        x = area.right - w - gap
        y = area.bottom - h - gap if self.corner == "se" else area.top + gap
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def close(self) -> None:
        self.later(self.root.destroy)
