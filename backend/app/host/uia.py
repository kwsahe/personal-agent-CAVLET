"""UI Automation 으로 창을 글로 읽고 조작한다. sandbox/ui.py 가 가상 데스크톱에서 하는 일을 이 PC 에서 한다.

- 비서가 연 창과 그 창이 띄운 창만 있다고 본다. 사용자가 열어 둔 창은 목록에도 나오지 않는다.
- 모델은 가장 최근에 받은 번호로만 요소를 가리키고, 누르기 직전에 그 요소를 다시 확인한다.
- 조작 방식은 둘이다. 접근성(요소의 기능을 바로 부름)과 보이는 마우스(커서를 옮겨 실제로 누름).
"""

import hashlib
import itertools
import re
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

import comtypes
import comtypes.client

from app.host import win32
from app.host.apps import APPS, PAPERS
from app.host.guard import Halt
from app.host.hand import Hand

COMError = comtypes.COMError  # type: ignore[attr-defined]
UIA: Any = comtypes.client.GetModule("UIAutomationCore.dll")

ROLES = {
    50000: "button", 50031: "button", 50002: "check box", 50013: "radio button", 50003: "combo box", 50004: "text",
    50030: "document", 50005: "link", 50007: "row", 50029: "row", 50024: "row", 50011: "menu item", 50019: "tab",
    50020: "label", 50015: "slider", 50016: "spinner", 50008: "list", 50028: "table", 50036: "table", 50023: "tree",
    50009: "menu", 50010: "menu bar", 50032: "window", 50017: "status bar",
}  # fmt: skip
PRESSED = {"button", "check box", "radio button", "combo box", "link", "row", "menu item", "tab", "slider", "spinner"}
SKIP = {50037, 50014, 50038, 50027, 50006, 50012}  # 제목 줄, 스크롤 막대, 구분선, 손잡이, 그림, 진행 막대
SECRET = re.compile(
    r"passw|passcode|passphrase|\botp\b|\bpin\b|token|secret|api.?(key|키)|비밀\s*번호|암호|인증\s*(번호|코드)|토큰"
    r"|보안\s*코드|카드\s*번호|cvc|cvv",
    re.I,
)
KEYPAD = {  # 계산기 단추의 이름표(AutomationId). 화면의 이름과 달리 언어에 따라 바뀌지 않는다
    **{str(i): f"num{i}Button" for i in range(10)}, "+": "plusButton", "-": "minusButton", "*": "multiplyButton",
    "/": "divideButton", "=": "equalButton", ".": "decimalSeparatorButton", "C": "clearButton",
}  # fmt: skip
KEEP = 6  # 기억해 둘 지난 화면 수. 모델의 한 차례에 하나씩이다
MAX_NODES = 4000
MAX_ELEMENTS = 160
PREVIEW = 600
MAX_NAME = 160
MAX_TEXT = 200_000

# 요소에서 한꺼번에 읽어 올 것 (UI Automation 속성 번호)
P = {
    "rid": 30000, "pid": 30002, "type": 30003, "name": 30005, "aid": 30011, "cls": 30012, "help": 30013,
    "enabled": 30010, "offscreen": 30022, "focused": 30008, "focusable": 30009, "password": 30019, "box": 30001,
    "hwnd": 30020, "invoke": 30031, "toggle": 30041, "expand": 30028, "select": 30036, "value": 30043, "text": 30040,
    "scroll": 30034, "item_scroll": 30035, "content": 30045, "readonly": 30046, "checked": 30086, "expanded": 30070,
    "selected": 30079,
}  # fmt: skip


class Fail(Halt):
    """화면과 맞지 않아 하지 않은 일."""


def squash(text: Any) -> str:
    return " ".join(str(text or "").replace("￼", " ").split())


@dataclass(eq=False)
class Node:
    el: Any
    p: dict[str, Any]
    up: "Node | None" = None
    kids: "list[Node]" = field(default_factory=list)

    @property
    def role(self) -> str:
        r = ROLES.get(self.p["type"], "pane")
        page = self.p["readonly"] or "Chrome" in (self.p["cls"] or "")  # 웹페이지는 글 칸이 아니다
        return "text" if r == "document" and self.p["text"] and not page else r

    @property
    def name(self) -> str:
        return (squash(self.p["name"]) or squash(self.p["help"]))[:MAX_NAME]

    @property
    def protected(self) -> bool:
        return bool(self.p["password"]) or (self.role == "text" and bool(SECRET.search(f"{self.name} {self.p['aid']}")))

    @property
    def box(self) -> tuple[int, int, int, int] | None:
        b = self.p["box"]
        return (round(b[0]), round(b[1]), round(b[2]), round(b[3])) if b and b[2] >= 1 and b[3] >= 1 else None

    @property
    def rid(self) -> tuple[int, ...]:
        return tuple(self.p["rid"] or ())

    def walk(self) -> "Iterator[Node]":
        yield self
        for k in self.kids:
            yield from k.walk()


@dataclass
class Seen:
    n: int
    turn: int
    sig: str
    items: dict[str, tuple[str, Any]]  # 번호 → ("element", Node) 또는 ("window", 창 번호)


def chrome_ui(p: dict[str, Any]) -> bool:
    """Chrome 이 자기 화면을 그리려고 쓰는 문서(주소 추천 목록 등). 웹페이지가 아니다."""
    return p["type"] == 50030 and ".top-chrome/" in str(p["content"] or "")


def letters(i: int) -> str:
    """1 → a, 27 → aa. 숫자로 매기면 모델이 계산기에서 3 을 누르려다 3번 요소를 고른다."""
    out = ""
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(97 + r) + out
    return out


def codes(rows: list[tuple[Any, dict[str, Any]]]) -> list[str]:
    """요소마다 붙일 번호. 이름이 짧고 하나뿐인 단추는 이름이 곧 번호라 모델이 짝을 잘못 짓지 않는다."""
    named = {"button", "menu item", "tab", "check box", "radio button"}  # 줄과 링크의 이름은 개인정보일 수 있다
    names = [d["name"] if d["role"] in named and re.fullmatch(r"(?!w\d)\w{1,10}", d["name"]) else "" for _, d in rows]
    names = ["0" if n == "공" else n for n in names]  # 한국어 계산기의 0. 다른 숫자는 이름도 숫자다
    only = {n for n in names if n and names.count(n) == 1}
    spare = (c for i in itertools.count(1) if (c := letters(i)) not in only)
    return [n if n in only else next(spare) for n in names]


Screen = tuple[list[tuple[int, str]], Node | None, list[tuple[Node, dict[str, Any]]], str]


class Uia:
    """작업 스레드 하나에서만 쓴다."""

    def __init__(self, hand: Hand, visible: bool = True) -> None:
        self.hand, self.visible = hand, visible
        self.auto: Any = comtypes.client.CreateObject(UIA.CUIAutomation8, interface=UIA.IUIAutomation2)
        self.auto.ConnectionTimeout = self.auto.TransactionTimeout = 4000
        self.cache, self.one = self._request(), self._request()
        self.cache.TreeScope = UIA.TreeScope_Subtree
        self.cache.TreeFilter = self.auto.ControlViewCondition
        self.mine: dict[int, str] = {}  # 비서가 연 창 → 프로그램
        self.seen: deque[Seen] = deque(maxlen=KEEP)
        self.count = 0
        self.spent = 0.0  # 화면을 읽는 데 쓴 시간(초)
        self.led = False  # 이번에 비서 창이 앞에 있었는지
        self.panel = 0  # 상태 표시창
        self.folder: Path | None = None  # 탐색기로 볼 수 있는 폴더
        self._shell: Any = None
        self.dodge: Callable[[int, int], None] = lambda _x, _y: None
        self.paper: Callable[[int], dict[str, Any]] = lambda _hwnd: {}  # 문서 창이 열고 있는 문서의 요약

    def _request(self) -> Any:
        r = self.auto.CreateCacheRequest()
        for number in P.values():
            r.AddProperty(number)
        return r

    # ── 읽기 ────────────────────────────────────────────────

    def _node(self, el: Any, up: Node | None = None) -> Node:
        return Node(el, {k: el.GetCachedPropertyValue(n) for k, n in P.items()}, up)

    def again(self, node: Node) -> Node:
        """같은 요소를 지금 상태로 다시 읽는다."""
        now = self._node(node.el.BuildUpdatedCache(self.one), node.up)
        now.kids = node.kids
        return now

    def tree(self, hwnd: int) -> Node | None:
        try:
            top = self.auto.ElementFromHandleBuildCache(hwnd, self.cache)
        except COMError:  # 그사이 닫혔거나 답하지 않는 창
            return None
        root, left = self._node(top), [MAX_NODES]

        def grow(node: Node) -> None:
            kids = node.el.GetCachedChildren()
            for i in range(kids.Length if kids else 0):
                if left[0] <= 0:
                    return
                left[0] -= 1
                kid = self._node(kids.GetElement(i), node)
                if chrome_ui(kid.p):
                    continue
                if not kid.p["rid"]:  # 번호를 주지 않는 프로그램이 있다. 부모 안의 순서로 가린다
                    kid.p["rid"] = (*node.rid, -1 - i)
                node.kids.append(kid)
                if kid.p["type"] not in SKIP:
                    grow(kid)

        grow(root)
        return root

    def windows(self) -> list[tuple[int, str]]:
        """비서가 다룰 수 있는 창 (번호, 프로그램). 맨 앞에 있는 것부터."""
        self.mine = {h: a for h, a in self.mine.items() if win32.alive(h)}
        out = []
        for h in win32.windows():
            if (top := self.belongs(h)) and not self._floats(h):
                out.append((h, self.mine[top]))
        return out

    def _floats(self, hwnd: int) -> bool:
        """Excel 이 잠깐 띄우는 단추(빠른 분석)와 리본 메뉴, 풍선 도움말. 답을 기다리는 창이면 주인 창이 막혀 있다.

        읽지 않는다. 풍선 도움말에는 사용자의 최근 문서 경로가 나올 수 있다.
        """
        small = win32.class_name(hwnd) in ("NUIDialog", "Net UI Tool Window")
        return hwnd not in self.mine and small and win32.enabled(win32.owner(hwnd))

    def belongs(self, hwnd: int) -> int:
        """비서가 연 창이면 그 번호, 거기서 뜬 메뉴와 대화상자면 주인 창의 번호, 남의 창이면 0."""
        while hwnd and hwnd not in self.mine:
            above = win32.owner(hwnd)
            if not above and win32.class_name(hwnd) == "XLMAIN" and not win32.visible(hwnd):
                # Excel 의 어떤 대화상자는 문서 창이 아니라 같은 프로세스의 숨은 창에 딸려 뜬다
                pid = win32.process_of(hwnd)
                return next((h for h, a in self.mine.items() if a == "excel" and win32.process_of(h) == pid), 0)
            hwnd = above
        return hwnd

    def place(self, hwnd: int) -> str | None:
        """탐색기 창이 보고 있는 폴더. 시험 폴더 밖이거나 알 수 없으면 None 이고, 그런 창은 읽지 않는다."""
        self._shell = self._shell or comtypes.client.CreateObject("Shell.Application", dynamic=True)
        seen = []
        try:
            all_windows = self._shell.Windows()
            for i in range(all_windows.Count):
                w = all_windows.Item(i)
                if w is not None and w.HWND == hwnd:  # 탭마다 하나씩 나온다
                    seen.append(url2pathname(urlsplit(w.LocationURL or "").path))
        except (COMError, OSError, AttributeError):
            return None
        root = str(self.folder).rstrip("\\").lower()
        inside = [p for p in seen if p.lower() == root or p.lower().startswith(root + "\\")]
        return seen[0] if self.folder and seen and len(inside) == len(seen) else None

    def blank(self, hwnd: int) -> bool:
        """메모장 창이 빈 새 문서 하나뿐인지. 지난 메모가 복원된 창은 비서가 쓰지 않는다."""
        for _ in range(4):
            root = self.tree(hwnd)
            nodes = list(root.walk()) if root else []
            texts = [n for n in nodes if n.role == "text" and not n.p["offscreen"]]
            if not texts or any(self.text_of(n, 1) for n in texts) or sum(n.role == "tab" for n in nodes) > 1:
                return False
            time.sleep(0.25)
        return True

    def kind(self, hwnd: int, node: Node | None) -> str:
        if hwnd in self.mine:
            return "frame"
        if node and self.file_box(node):
            return "file chooser"
        return "dialog" if win32.class_name(hwnd) == "#32770" or (node and node.role == "window") else "menu"

    @staticmethod
    def file_box(node: Node) -> Node | None:
        """저장·열기 창의 파일 이름 칸."""
        return next((n for n in node.walk() if n.role == "text" and n.p["aid"] in ("1001", "1148")), None)

    def blocking(self, found: list[tuple[int, str]]) -> int | None:
        """먼저 답해야 하는 창. 딸린 창이 떠 있고 원래 창이 막혀 있으면 그 딸린 창이다."""
        top = found[0][0] if found else 0
        return top if top and top not in self.mine and not win32.enabled(win32.owner(top)) else None

    def text_of(self, node: Node, limit: int = MAX_TEXT) -> str:
        """입력칸의 글. 줄바꿈은 \\n 하나로 맞춘다."""
        text = ""
        if node.p["value"]:
            text = str(node.p["content"] or "")
        elif node.p["text"]:
            try:
                text = str(self._pattern(node, "Text").DocumentRange.GetText(limit))
            except (COMError, ValueError):
                return ""
        return text.replace("\r\n", "\n").replace("\r", "\n")[:limit]

    @staticmethod
    def _hidden(node: Node, app: str, kind: str) -> bool:
        """모델에 보여 주지 않을 부분. 사용자의 다른 폴더와 계정이 보이는 곳이다."""
        role = node.role
        if kind == "file chooser":
            return role in ("list", "table", "tree", "row", "menu bar") or node.p["type"] == 50021  # 도구 모음
        if app in PAPERS and kind == "frame":  # 단추 90개 대신 문서의 요약을 준다. 시작 화면의 최근 문서도 가려진다
            return True
        return app == "files" and role == "tree"

    def listed(self, root: Node, app: str, kind: str, hidden: bool = False) -> Iterator[tuple[Node, dict[str, Any]]]:
        def visit(node: Node, inside: bool) -> Iterator[tuple[Node, dict[str, Any]]]:
            shell = not node.box and node.kids  # 크기 없는 껍데기는 '숨김'이라도 안의 메뉴는 보일 수 있다
            away = node.p["offscreen"] and not hidden and not shell
            if node.p["type"] in SKIP or self._hidden(node, app, kind) or away:
                return
            role = node.role
            if role == "text":
                yield node, self.describe(node)
                return
            if role in PRESSED and node.name:
                yield node, self.describe(node)
                inside = True
            elif (role == "label" or node.p["aid"] == "PART_Message") and node.name and not inside:  # 한글의 알림 글
                yield node, {"role": "label", "name": node.name}
            for k in node.kids:
                yield from visit(k, inside)

        for k in root.kids:
            yield from visit(k, False)

    def describe(self, node: Node) -> dict[str, Any]:
        p, role = node.p, node.role
        d: dict[str, Any] = {"role": role, "name": node.name}
        if node.protected:
            return {**d, "protected": True}
        if role == "text":
            text = self.text_of(node)
            d["text"] = text[:PREVIEW]
            if len(text) > PREVIEW:
                d["text_length"] = len(text)
                d["more"] = f"앞 {PREVIEW}자만 보임. 나머지는 desktop_read_text 로 읽는다"
            d["editable"] = not (p["value"] and p["readonly"])
            d["actions"] = ["set_text"] if d["editable"] else []
        else:
            can = {"invoke": p["invoke"] or p["toggle"] or p["expand"], "select": p["select"]}
            d["actions"] = [k for k, v in can.items() if v] or ["invoke"]
            if role == "row" and (cells := self._cells(node)):
                d["columns"] = cells
            if role in ("combo box", "slider", "spinner") and p["value"]:
                d["text"] = squash(p["content"])[:PREVIEW]
        if not p["enabled"]:
            d["enabled"] = False
        if p["focused"]:
            d["focused"] = True
        if p["toggle"]:
            d["checked"] = p["checked"] == 1
        if p["select"] and p["selected"]:
            d["selected"] = True
        if p["expand"] and p["expanded"] in (0, 1):
            d["expanded"] = p["expanded"] == 1
        return d

    @staticmethod
    def _cells(node: Node) -> dict[str, str]:
        """목록 한 줄의 나머지 칸(크기, 고친 날짜)."""
        cells = {}
        for k in node.walk():
            if k is not node and k.p["value"] and k.name and (text := squash(k.p["content"])) and text != node.name:
                cells[k.name] = text[:MAX_NAME]
        return cells

    def observe(self) -> Screen:
        """지금 화면을 읽고 걸린 시간을 센다."""
        began = time.perf_counter()
        try:
            return self._observe()
        finally:
            self.spent += time.perf_counter() - began

    def looked(self) -> int:
        """지난번에 물은 뒤로 화면을 읽는 데 쓴 시간(1000분의 1초)."""
        spent, self.spent = self.spent, 0.0
        return round(spent * 1000)

    def _observe(self) -> Screen:
        """창 목록, 앞 창의 나무, 보여 줄 요소, 지문."""
        found = self.windows()
        root = self.tree(found[0][0]) if found else None
        if root and found[0][1] == "files" and found[0][0] in self.mine and not self.place(found[0][0]):
            root = None  # 시험 폴더 밖을 보고 있다. 사용자의 파일 이름을 읽지 않는다
        rows = list(self.listed(root, found[0][1], self.kind(found[0][0], root))) if root else []
        paper = self.paper(found[0][0]) if found and found[0][1] in PAPERS and found[0][0] in self.mine else {}
        body = repr([[win32.title(h) for h, _ in found], [d for _, d in rows], *([paper] if paper else [])])
        return found, root, rows, hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()[:24]

    def _remember(
        self, turn: int, sig: str, rows: list[tuple[Node, dict[str, Any]]], found: list[tuple[int, str]]
    ) -> tuple[int, list[str]]:
        self.count += 1
        ids = codes(rows)
        items: dict[str, tuple[str, Any]] = {i: ("element", node) for i, (node, _) in zip(ids, rows, strict=True)}
        items |= {f"w{i}": ("window", h) for i, (h, _) in enumerate(found, 1)}
        if self.seen and self.seen[-1].turn == turn:  # 한 차례에 여러 번 눌러도 모델이 보고 있던 화면이 밀려나지 않게
            self.seen.pop()
        self.seen.append(Seen(self.count, turn, sig, items))
        return self.count, ids

    def _window(self, hwnd: int, app: str, root: Node | None = None) -> dict[str, Any]:
        d = {"application": APPS[app].name, "title": squash(win32.title(hwnd))}
        if app == "files" and hwnd in self.mine:
            place = self.place(hwnd)
            d |= {"folder": place} if place else {"title": "시험 폴더 밖", "note": "시험 폴더 밖이라 읽지 않습니다."}
        if app == "calculator" and root:
            named = {n.p["aid"]: n.name for n in root.walk() if n.p["aid"]}
            shown = re.sub(r"^(표시는|Display is)\s*", "", named.get("CalculatorResults", ""))
            said = re.sub(r"^(식은|Expression is)\s*", "", named.get("CalculatorExpression", "")).rstrip()
            done = said.endswith("=")  # = 를 누르기 전의 숫자는 결과가 아니다
            d |= {"display" if done else "entering": shown} if shown else {}
            d |= {"expression": said} if said else {}
        if app == "browser" and root and (page := self._page(root)):
            d["url"] = page
        if app in PAPERS and hwnd in self.mine:
            d |= {k: v for k, v in self.paper(hwnd).items() if k != "document"}
        return d

    @staticmethod
    def _page(root: Node) -> str:
        """지금 열린 웹페이지의 실제 주소. 주소 칸은 고치는 중일 수 있어 쓰지 않는다."""
        pages = [n for n in root.walk() if n.p["type"] == 50030 and n.p["value"] and not n.p["offscreen"]]
        return str(pages[0].p["content"] or "") if pages else ""

    def state(self, turn: int, *, menus: bool = False, detail: bool = False, seen: Any = None) -> dict[str, Any]:
        found, root, rows, sig = seen or self.observe()
        if menus and root:
            rows = list(self.listed(root, found[0][1], self.kind(found[0][0], root), hidden=True))
        n, ids = self._remember(turn, sig, rows[:MAX_ELEMENTS], found)
        blocking = self.blocking(found)
        wins = []
        for i, (h, app) in enumerate(found, 1):
            w: dict[str, Any] = {"id": f"s{n}-w{i}", **self._window(h, app)}
            if h not in self.mine:
                w["kind"] = self.kind(h, root if i == 1 else self.tree(h))
            if i == 1:
                w["active"] = True
            if h == blocking:
                w["blocks_others"] = True
            if detail:
                w |= {"box": win32.box(h), "shown_as": win32.shown_as(h)}
            wins.append(w)
        els = [
            {"id": f"s{n}-{i}", **d, **({"box": node.box} if detail else {})}
            for i, (node, d) in zip(ids, rows, strict=False)
        ]
        out = {
            "snapshot_id": f"s{n}",
            "active_window": self._window(found[0][0], found[0][1], root) if found else None,
            "windows": wins,
            "elements": els,
            "signature": sig,
        }
        return {**out, "omitted": len(rows) - MAX_ELEMENTS} if len(rows) > MAX_ELEMENTS else out

    def find(self, turn: int, text: str, role: str | None) -> dict[str, Any]:
        found, root, _, sig = self.observe()
        rows = self.listed(root, found[0][1], self.kind(found[0][0], root), hidden=True) if root else iter(())
        want = squash(text).lower()
        hits = [
            (node, d)
            for node, d in rows
            if role in (None, d["role"]) and want in f"{d['name']} {d.get('text', '')} {d.get('columns', '')}".lower()
        ]
        n, ids = self._remember(turn, sig, hits[:20], found)
        return {
            "snapshot_id": f"s{n}",
            "matches": [{"id": f"s{n}-{i}", **d} for i, (_, d) in zip(ids, hits, strict=False)],
            "total": len(hits),
            "active_window": self._window(found[0][0], found[0][1], root) if found else None,
            "signature": sig,
        }

    def read(self, turn: int, element_id: str, offset: int, size: int) -> dict[str, Any]:
        node = self._element(turn, element_id)
        if node.protected:
            raise Fail("PROTECTED", "비밀번호나 인증 값을 적는 칸은 읽지 않습니다.")
        text = self.text_of(node) or node.name
        part = text[offset : offset + size]
        more = {"next_offset": offset + len(part)} if offset + len(part) < len(text) else {}
        up = node
        while up.up:
            up = up.up
        hwnd = self._top(node)
        window = self._window(hwnd, next(a for h, a in self.windows() if h == hwnd), up)
        return {"text": part, "text_length": len(text), **more, "active_window": window}

    # ── 번호로 찾기 ──────────────────────────────────────────

    def _resolve(self, turn: int, element_id: str) -> tuple[str, Any]:
        given = [s for s in self.seen if s.turn < turn]  # 모델이 이미 받아 본 화면
        m = re.fullmatch(r"s(\d+)-(\w+)", element_id)
        if not given or not m or int(m[1]) != given[-1].n or m[2] not in given[-1].items:
            raise Fail("STALE_ELEMENT", "화면이 바뀌어 이전 번호는 쓸 수 없습니다. 지금 화면의 번호를 쓰세요.")
        return given[-1].items[m[2]]

    def _element(self, turn: int, element_id: str) -> Node:
        """번호가 가리키는 요소를 지금 상태로 다시 읽는다. 없어졌거나 달라졌으면 멈춘다."""
        kind, old = self._resolve(turn, element_id)
        if kind != "element":
            raise Fail("UNSUPPORTED", "창이 아니라 요소의 번호(s3-ac, s3-저장 모양)를 주세요.")
        root = self.tree(self._top(old))  # 숨긴 요소는 예전 참조로는 멀쩡해 보인다. 창을 다시 읽어 거기 있는지 본다
        now = next((n for n in root.walk() if n.rid == old.rid), None) if root else None
        if now is None:
            raise Fail("ELEMENT_GONE", "그 요소가 사라졌습니다. 지금 화면을 보고 다시 정하세요.")
        if (now.role, now.name) != (old.role, old.name):
            raise Fail("CHANGED", "그 요소가 다른 것으로 바뀌었습니다. 지금 화면을 보고 다시 정하세요.")
        return now

    def _top(self, node: Node) -> int:
        """요소가 들어 있는 창. 비서의 창이 아니면 멈춘다."""
        up: Node | None = node
        while up and not up.p["hwnd"]:
            up = up.up
        hwnd = win32.root(up.p["hwnd"]) if up else 0
        if hwnd not in [h for h, _ in self.windows()]:
            raise Fail("WINDOW_GONE", "그 창이 없어졌거나 비서가 연 창이 아닙니다.")
        return hwnd

    # ── 판정에 쓸 사실 ───────────────────────────────────────

    def look(self, turn: int, element_id: str | None) -> dict[str, Any]:
        """누르거나 쓰려는 것(비우면 초점이 있는 것)이 무엇인지. 모델에는 보내지 않고 위험 판정에만 쓴다."""
        found, root, rows, sig = self.observe()
        if not found or not root:
            raise Fail("NO_WINDOW", "비서가 연 창이 없습니다. 먼저 프로그램을 여세요.")
        if not any(s.turn < turn for s in self.seen):
            raise Fail("LOOK_FIRST", "아직 지금 화면을 보지 않았습니다. 화면을 먼저 보고 정하세요.")
        kind, target = self._resolve(turn, element_id) if element_id else ("focus", None)
        node = self._element(turn, element_id) if element_id and kind == "element" else None
        hwnd = self._top(node) if node else int(target or found[0][0])
        app = next((a for h, a in found if h == hwnd), None)
        if app is None:
            raise Fail("WINDOW_GONE", "그 창이 없어졌습니다. 지금 화면을 보고 다시 정하세요.")
        if hwnd != found[0][0]:
            root = self.tree(hwnd) or root
        node = node or next((n for n in reversed(list(root.walk())) if n.p["focused"]), root)
        info = {
            "role": node.role,
            "name": node.name,
            "automation_id": node.p["aid"] or "",
            "application": APPS[app].name,
            "app": app,
            "window": squash(win32.title(hwnd)),
            "window_kind": self.kind(hwnd, root),
            "titles": [squash(win32.title(h)) for h, _ in found],
            "buttons": [n.name for n in root.walk() if n.role == "button" and n.name and not n.p["offscreen"]],
            "labels": " ".join(d["name"] for _, d in rows if d["role"] == "label")[:PREVIEW],
            "selected": [n.name for n in root.walk() if n.role == "row" and n.p["selected"]],
            "protected": node.protected,
            "signature": sig,
        }
        if node.role == "text" and not node.protected:
            info["text"] = self.text_of(node, PREVIEW)
        if node.role == "row":
            info["columns"] = self._cells(node)
        if app == "files":  # 새로 만들기 같은 메뉴는 따로 뜨는 창이라 주인 창의 폴더를 본다
            info["folder"] = self.place(self.belongs(hwnd)) or ""
        if app == "editor" and hwnd in self.mine:  # 저장하면 파일에 들어갈 글
            text = "\n".join(self.text_of(n) for n in root.walk() if n.role == "text" and n.p["type"] == 50030)
            info |= {"document_sha": hashlib.sha256(text.encode()).hexdigest(), "document_chars": len(text)}
        if app in PAPERS:
            info["document_sha"] = self.paper(self.belongs(hwnd)).get("document", "")
        if app == "browser":
            up: Node | None = node
            while up and up.p["type"] != 50030:
                up = up.up
            info |= {"in_page": bool(up), "page": self._page(root), "url": str(node.p["content"] or "")}
        if file_box := self.file_box(root):
            info["file_name"] = self.text_of(file_box, 1000)
        return info

    # ── 조작 ────────────────────────────────────────────────

    def on_top(self, hwnd: int) -> bool:
        """그 창을 앞에 둔다. 비서가 일하는 사이 다른 창이 앞을 차지했으면 멈춘다."""
        front = win32.foreground()  # 방금 닫힌 메뉴는 보이지 않아도 한동안 앞 창으로 남는다
        if not self.belongs(front) and front != self.panel and self.led:
            self.hand.guard.pause("window")
            self.hand.guard.gate()
        if front != hwnd and front == self.belongs(hwnd) and self.kind(hwnd, self.tree(hwnd)) == "menu":
            self.led = True
            return True  # 메뉴는 주인 창이 앞에 있어야 떠 있다. 앞으로 가져오면 닫힌다
        if front != hwnd:
            win32.bring_front(hwnd)
            for _ in range(20):
                if win32.foreground() == hwnd:
                    break
                time.sleep(0.05)
        self.led = bool(self.belongs(win32.foreground()))
        return win32.foreground() == hwnd

    def covered(self, node: Node, x: int, y: int) -> str | None:
        """그 자리를 누르면 다른 것이 눌리는지. 요소 자신, 그 안쪽, 그것을 담은 것이 눌리면 괜찮다."""
        if win32.at_point(x, y) == self.panel:
            self.dodge(x, y)
        hit = win32.at_point(x, y)  # 누르면 실제로 받는 창
        if hit not in [h for h, _ in self.windows()]:
            return "다른 창이 그 자리를 덮고 있습니다."
        other = "그 자리에 다른 것이 떠 있습니다."
        walker, inside = self.auto.ControlViewWalker, False
        chain: list[Any] = []
        up = self.auto.ElementFromPointBuildCache(UIA.tagPOINT(x, y), self.one)
        while up and len(chain) < 20:
            chain.append(self._who(up))
            inside |= win32.root(up.GetCachedPropertyValue(P["hwnd"])) == hit
            up = walker.GetParentElementBuildCache(up, self.one)
        holders, one = [], node.up
        while one:
            holders.append(self._who(one.el))
            one = one.up
        if inside:
            return None if self._who(node.el) in chain or chain[0] in holders else other
        # 눌러도 지나가는 투명한 창이 위에 있으면(LG 그램의 LGDisplayService) UI Automation 은 그 창으로 답한다.
        # 그때는 누르면 받을 창을 다시 읽어, 상관없는 누를 것이 그 자리에 겹쳐 있는지 본다.
        root = self.tree(hit) if hit == self._top(node) else None
        if root is None:
            return other
        kin = {n.rid for n in node.walk()} | {tuple(h) for h in holders}
        inner = self._native(node)
        sure = inner == win32.child_at(x, y)  # 요소가 든 안쪽 창이 클릭을 받으면, 다른 안쪽 창의 것은 그 밑에 있다
        for n in root.walk():
            b = n.box
            if sure and self._native(n) != inner:
                continue
            if n.role in PRESSED and n.rid not in kin and not n.p["offscreen"] and b:
                if b[0] <= x < b[0] + b[2] and b[1] <= y < b[1] + b[3]:
                    return other
        return None

    @staticmethod
    def _native(node: Node | None) -> int:
        """요소가 들어 있는 가장 안쪽 창."""
        while node and not node.p["hwnd"]:
            node = node.up
        return int(node.p["hwnd"]) if node else 0

    @staticmethod
    def _who(el: Any) -> Any:
        """요소를 가리는 값. 번호를 주지 않는 요소는 종류와 이름으로 본다."""
        return tuple(el.GetCachedPropertyValue(P["rid"]) or ()) or (
            el.GetCachedPropertyValue(P["type"]),
            el.GetCachedPropertyValue(P["name"]),
        )

    def _front(self, node: Node) -> None:
        if not self.on_top(self._top(node)):
            raise Fail("NOT_IN_FRONT", "창을 앞으로 가져오지 못했습니다.")

    @staticmethod
    def _spot(node: Node) -> tuple[int, int]:
        b = node.box
        if not b:
            raise Fail("HIDDEN", "그 요소가 화면에 보이지 않습니다. 넘기거나 먼저 그 부분을 여세요.")
        return b[0] + b[2] // 2, b[1] + b[3] // 2

    def press(self, node: Node, times: int = 1) -> None:
        """커서를 요소로 옮겨 실제로 누른다. 옮기는 사이 요소가 움직였으면 따라가고, 덮였으면 누르지 않는다."""
        self._front(node)
        point = self._spot(node)
        self.hand.move(*point)
        if (now := self._spot(self.again(node))) != point:
            point = now
            self.hand.move(*point)
        if why := self.covered(node, *point):
            raise Fail("COVERED", f"{why} 지금 화면을 보고 다시 정하세요.")
        self.hand.click(times)

    def _ready(self, node: Node) -> Node:
        if node.protected:
            raise Fail("PROTECTED", "비밀번호나 인증 값을 적는 칸에는 사용자가 직접 입력해야 합니다.")
        if not node.p["enabled"]:
            raise Fail("DISABLED", "지금은 누를 수 없는 요소입니다. 먼저 해야 할 일이 있는지 보세요.")
        blocking = self.blocking(self.windows())
        if blocking and self._top(node) != blocking:
            raise Fail("BLOCKED_BY_DIALOG", f"먼저 답해야 하는 창이 있습니다: {win32.title(blocking)}")
        if node.p["offscreen"] and node.p["item_scroll"]:
            self._pattern(node, "ScrollItem").ScrollIntoView()
            time.sleep(0.2)
            node = self.again(node)
        if node.p["offscreen"]:
            raise Fail("HIDDEN", "그 요소가 화면에 보이지 않습니다. 넘기거나 먼저 그 부분을 여세요.")
        return node

    @staticmethod
    def _pattern(node: Node, name: str) -> Any:
        found = node.el.GetCurrentPattern(getattr(UIA, f"UIA_{name}PatternId"))
        if not found:
            raise Fail("UNSUPPORTED", "이 요소는 그 일을 지원하지 않습니다.")
        return found.QueryInterface(getattr(UIA, f"IUIAutomation{name}Pattern"))

    def do_invoke(self, node: Node, _q: dict[str, Any]) -> dict[str, Any]:
        if self.visible:
            self.press(node, 2 if node.role == "row" else 1)  # 목록의 줄은 두 번 눌러야 열린다
            return {"method": "mouse"}
        p = node.p
        if p["invoke"]:
            self._pattern(node, "Invoke").Invoke()
        elif p["toggle"]:
            self._pattern(node, "Toggle").Toggle()
        elif p["expand"]:
            e = self._pattern(node, "ExpandCollapse")
            (e.Collapse if p["expanded"] == 1 else e.Expand)()
        elif p["select"]:
            self._pattern(node, "SelectionItem").Select()
        else:
            self._pattern(node, "LegacyIAccessible").DoDefaultAction()
        return {"method": "accessibility:invoke"}

    def do_select(self, node: Node, q: dict[str, Any]) -> dict[str, Any]:
        item = q.get("item")
        if item and node.role in ("combo box", "list"):
            if node.p["expand"]:
                self._pattern(node, "ExpandCollapse").Expand()
                time.sleep(0.2)
            rows = [n for h, _ in self.windows() if (r := self.tree(h)) for n in r.walk() if n.name == squash(item)]
            found = next((n for n in rows if n.p["select"]), None)
            if not found:
                raise Fail("NO_ITEM", f"목록에 ‘{item}’ 항목이 없습니다.")
            node = found
        elif not node.p["select"]:
            raise Fail("UNSUPPORTED", "고르는 요소가 아닙니다. 누르려면 desktop_invoke_element 를 쓰세요.")
        if self.visible:
            self.press(node)
            return {"method": "mouse", "selected": node.name}
        self._pattern(node, "SelectionItem").Select()
        return {"method": "accessibility:select", "selected": node.name}

    def do_set_text(self, node: Node, q: dict[str, Any]) -> dict[str, Any]:
        text, old = q["text"].replace("\r\n", "\n"), q.get("find")
        if node.role != "text" or (node.p["value"] and node.p["readonly"]):
            raise Fail("UNSUPPORTED", "글을 쓸 수 있는 칸이 아닙니다.")
        before, want = self.text_of(node), text
        if old is not None:
            if before.count(old) != 1:
                raise Fail(
                    "NOT_UNIQUE", f"바꿀 글이 본문에 {before.count(old)}번 나옵니다. 한 번만 나오게 길게 적으세요."
                )
            want = before.replace(old, text)
        if self.visible or not node.p["value"]:
            self._write(node, text, old)
            method = "keyboard"
        else:
            self._pattern(node, "Value").SetValue(want.replace("\n", "\r\n"))
            method = "accessibility:set_text"
        for _ in range(20):
            if self.text_of(self.again(node)).rstrip("\n") == want.rstrip("\n"):
                return {"method": method, "text_length": len(want)}
            time.sleep(0.1)
        raise Fail("TEXT_MISMATCH", "쓴 글이 화면에 그대로 들어가지 않았습니다. 지금 내용을 확인하세요.")

    def _write(self, node: Node, text: str, old: str | None) -> None:
        """칸을 누르고 키보드로 쓴다. 일부만 바꿀 때는 그 부분을 골라 놓고 쓴다."""
        if self.visible:
            self.press(node)
        else:
            self._front(node)
            node.el.SetFocus()
        if old is None:
            self.hand.press("ctrl+a")
        else:
            spot = self._pattern(node, "Text").DocumentRange.FindText(old, False, False)
            if not spot:
                raise Fail("UNSUPPORTED", "이 칸에서는 일부만 고를 수 없습니다. 전체를 다시 쓰세요.")
            spot.Select()
        if text:
            self.hand.type(text)
        else:
            self.hand.press("delete")

    def enter(self, turn: int, keys: str) -> dict[str, Any]:
        """계산기의 단추를 적은 차례대로 하나씩 누른다. 무엇을 어떤 차례로 누를지는 모델이 정한다."""
        found = self.windows()
        hwnd = next((h for h, a in found if a == "calculator" and h in self.mine), 0)
        if not hwnd:
            raise Fail("NO_WINDOW", "열어 둔 계산기가 없습니다. 먼저 계산기를 여세요.")
        if not self.on_top(hwnd):
            raise Fail("NOT_IN_FRONT", "계산기를 앞으로 가져오지 못했습니다.")
        before, root = self.observe()[3], self.tree(hwnd)
        pad = {n.p["aid"]: n for n in root.walk() if n.role == "button" and n.box} if root else {}
        if missing := [k for k in keys if KEYPAD[k] not in pad]:
            raise Fail("NO_KEY", f"지금 계산기에는 {missing[0]} 단추가 없습니다. 표준 계산기인지 보세요.")
        for k in keys:
            self.do_invoke(pad[KEYPAD[k]], {})
        now = self.settle(before)
        return {"pressed": len(keys), "state": self.state(turn, seen=now)}

    def do_scroll(self, node: Node | None, q: dict[str, Any]) -> dict[str, Any]:
        found = self.windows()
        root = self.tree(found[0][0]) if found else None
        pane = node
        while pane and not pane.p["scroll"]:
            pane = pane.up
        if not pane and root:
            panes = [n for n in root.walk() if n.p["scroll"] and n.box and not n.p["offscreen"]]
            pane = max(panes, key=lambda n: (n.box or (0, 0, 0, 0))[3], default=None)
        if not pane:
            raise Fail("NO_SCROLL", "넘길 수 있는 부분이 없습니다.")
        down = q["direction"] == "down"
        if self.visible:
            self._front(pane)
            self.hand.move(*self._spot(pane))
            self.hand.wheel((-1 if down else 1) * 5 * q["pages"])
            return {"method": "mouse"}
        for _ in range(q["pages"]):
            self.hand.guard.gate()
            self._pattern(pane, "Scroll").Scroll(2, 3 if down else 0)  # 가로는 그대로, 세로로 한 쪽
        return {"method": "accessibility:scroll"}

    def _on_window(self, hwnd: int, verb: str, q: dict[str, Any]) -> dict[str, Any]:
        found = self.windows()
        if hwnd not in [h for h, _ in found]:
            raise Fail("WINDOW_GONE", "그 창이 없어졌습니다. 지금 화면을 보고 다시 정하세요.")
        blocking = self.blocking(found)
        if blocking and hwnd != blocking:
            raise Fail("BLOCKED_BY_DIALOG", f"먼저 답해야 하는 창이 있습니다: {win32.title(blocking)}")
        if verb == "focus":
            self.on_top(hwnd)
        elif verb == "close":
            win32.ask_close(hwnd)
        elif verb == "arrange":
            win32.show(hwnd, q["how"])
        else:
            raise Fail("UNSUPPORTED", "창에는 앞으로 가져오기, 크기 바꾸기, 닫기만 할 수 있습니다.")
        time.sleep(0.3)
        return {"method": "window"}

    def _key(self, before: str, q: dict[str, Any]) -> dict[str, Any]:
        found = self.windows()
        if not found:
            raise Fail("NO_WINDOW", "비서가 연 창이 없습니다. 먼저 프로그램을 여세요.")
        if q["expect"] != before:
            raise Fail(
                "STALE_SCREEN", "키를 누르기 직전에 화면이 바뀌어 누르지 않았습니다. 지금 화면을 보고 다시 정하세요."
            )
        if not self.on_top(found[0][0]):
            raise Fail("NOT_IN_FRONT", "창을 앞으로 가져오지 못했습니다.")
        for _ in range(q["repeat"]):
            self.hand.press(q["key"])
            time.sleep(0.04)
        return {"method": "keyboard"}

    def act(self, turn: int, verb: str, element_id: str | None, **q: Any) -> dict[str, Any]:
        self.hand.guard.gate()
        before = self.observe()[3]
        try:
            kind, target = self._resolve(turn, element_id) if element_id else ("", 0)
            if verb == "key":
                done = self._key(before, q)
            elif kind == "window":
                done = self._on_window(target, verb, q)
            elif verb == "scroll":
                done = self.do_scroll(self._element(turn, element_id) if element_id else None, q)
            elif element_id and verb in ("invoke", "select", "set_text"):
                do = {"invoke": self.do_invoke, "select": self.do_select, "set_text": self.do_set_text}[verb]
                node = self._ready(self._element(turn, element_id))
                done = {"target": node.name, **do(node, q)}
            else:
                raise Fail("UNSUPPORTED", "요소에는 할 수 없는 일입니다.")
        except COMError as e:
            raise Fail("ELEMENT_GONE", "조작하는 사이 화면이 바뀌었습니다. 지금 화면을 보고 다시 정하세요.") from e
        now = self.settle(before)
        return {**done, "changed": now[3] != before, "state": self.state(turn, seen=now)}

    def settle(self, before: str) -> Any:
        """바뀐 화면이 멈출 때까지 기다린다. 창은 늦게 뜰 수 있어 그대로면 1초까지 더 본다."""
        time.sleep(0.1)
        began, last = time.monotonic(), self.observe()
        while time.monotonic() - began < (1.0 if last[3] == before else 3.0):
            time.sleep(0.1)
            now = self.observe()
            if now[3] == last[3] != before:
                return now
            last = now
        return last
