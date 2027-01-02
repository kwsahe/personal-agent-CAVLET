"""문서 프로그램(한글, Excel)을 다루는 코드가 함께 쓰는 것. 창 찾기, 기다리기, 키 누르기, 저장 창."""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.host import win32
from app.host.uia import Fail, Uia


class Paper:
    app = ""  # apps.APPS 의 이름
    name = ""  # 사용자에게 말할 때의 이름
    read_tool = ""  # 문서를 다시 읽을 때 쓰라고 알려 줄 도구
    save_title = ""  # 저장 창의 제목
    save_kind = ""  # 탐색기가 확장자를 숨기면 저장 창의 파일 형식에도 이름만 나온다. 그때의 이름

    def __init__(self, ui: Uia) -> None:
        self.ui, self.hand = ui, ui.hand

    def about(self, hwnd: int) -> dict[str, Any]:
        """창 목록에 붙일 문서의 요약."""
        raise NotImplementedError

    def new(self, open_app: Callable[[str, list[str]], int]) -> None:
        """새 빈 문서를 앞에 둔다."""
        raise NotImplementedError

    def _mine(self) -> list[int]:
        return [h for h, a in self.ui.windows() if a == self.app and h in self.ui.mine]

    def _inside(self, path: str) -> bool:
        """새 문서이거나 시험 폴더 안의 문서인지."""
        return not path or (self.ui.folder is not None and self.ui.folder in Path(path).resolve().parents)

    def _wait(self, ready: Callable[[], Any], seconds: float) -> Any:
        end, nap = time.monotonic() + seconds, 0.02  # 대개 금방 된다. 처음에는 자주 보고 차츰 뜸하게 본다
        while True:
            self.hand.guard.gate()
            if found := ready():
                return found
            if time.monotonic() > end:
                return None
            time.sleep(nap)
            nap = min(0.1, nap * 1.5)

    def _still(self, hwnd: int, menu: bool = False) -> None:
        """글자가 다른 창으로 들어가지 않게, 문서가 아직 앞에 있는지 본다. menu 면 펼친 리본 메뉴도 된다."""
        front = win32.foreground()
        if front == hwnd or (menu and self._is_menu(front)):
            return
        if self.ui.belongs(front):
            raise Fail("BLOCKED_BY_DIALOG", f"{self.name}이 다른 창을 띄웠습니다: {win32.title(front)}")
        self.ui.on_top(hwnd)  # 남의 창이 앞에 있으면 여기서 멈춘다

    def _is_menu(self, hwnd: int) -> bool:
        """이 프로그램의 리본에서 펼친 메뉴. 제목 없는 따로 된 창이고, 답해야 하는 창이 아니다."""
        return bool(self.ui.belongs(hwnd)) and win32.class_name(hwnd) == "Net UI Tool Window"

    def _keys(self, hwnd: int, *keys: str) -> None:
        for k in keys:
            self._still(hwnd)
            self.hand.press(k)
            time.sleep(0.05)

    def _keys_to(self, dialog: int, key: str) -> None:
        if win32.foreground() == dialog:
            self.hand.press(key)
            self._left_front(dialog)

    def _left_front(self, dialog: int) -> None:
        """대화상자가 닫히거나 다른 창에 자리를 내줄 때까지. 그대로면 0.3초만 기다린다."""
        self._wait(lambda: win32.foreground() != dialog, 0.3)

    def _dialog(self, hwnd: int, title: str) -> int:
        """프로그램이 띄운 대화상자가 키보드를 받을 때까지 기다린다. 그 전에 치면 첫 글자들이 사라진다."""

        def there() -> int:
            return next((h for h, _ in self.ui.windows() if h not in self.ui.mine and win32.title(h) == title), 0)

        found = self._wait(there, 5)
        if not found:
            raise Fail("NO_DIALOG", f"{self.name}의 ‘{title}’ 창이 뜨지 않았습니다.")
        if self._wait(lambda: win32.foreground() == found and win32.root(win32.focused(found)) == found, 0.3):
            time.sleep(0.05)
        return int(found)

    def _save_as(self, hwnd: int, path: str) -> None:
        """이미 불러 둔 저장 창에 전체 경로를 쓰고 저장을 누른다. 파일 형식이 다르면 쓰지 않는다."""
        kind = Path(path).suffix
        d = self._dialog(hwnd, self.save_title)
        root = self.ui.tree(d)
        nodes = list(root.walk()) if root else []
        box = self.ui.file_box(root) if root else None
        kinds = [str(n.p["content"] or "") for n in nodes if n.role == "combo box" and "형식" in n.name]
        if box is None or not any(kind in k or k.strip() == self.save_kind for k in kinds):
            self._keys_to(d, "escape")
            raise Fail(
                f"NOT_{kind[1:].upper()}",
                f"저장 창의 파일 형식이 {kind[1:].upper()}가 아닙니다: {', '.join(kinds)[:80]}",
            )
        self.ui.press(box)
        self.hand.press("ctrl+a")
        self.hand.type(path)
        if not self._wait(lambda: self.ui.text_of(self.ui.again(box)) == path, 3):
            self._keys_to(d, "escape")
            raise Fail("TEXT_MISMATCH", "저장 창에 파일 이름이 그대로 들어가지 않았습니다.")
        self.ui.press(next(n for n in nodes if n.p["aid"] == "1" and n.role == "button"))
        self._wait(lambda: not win32.alive(d), 10)
