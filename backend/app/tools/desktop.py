"""가상 데스크톱을 글로 조작하는 도구. 화면 그림을 보지 못하는 모델(K-EXAONE)이 쓴다.

사용자 지시서의 desktop.xxx 는 여기서 desktop_xxx 다. 도구 이름에 점을 쓸 수 없는 API 가 있기 때문이다.
조작하기 전에 요소가 무엇인지 컨테이너에 물어보고(look), 그 답으로 위험을 판정한 뒤에만 움직인다.
"""

import asyncio
import contextlib
import hashlib
import io
import json
import posixpath
import re
import tarfile
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select

from app.core.config import get_config
from app.core.policy import ALLOW, Decision
from app.core.util import now_iso
from app.db.models import Artifact, Task
from app.db.session import read as db_read
from app.memory.store import SensitiveContent, check_sensitive
from app.tools import files, gui, isolation
from app.tools.base import Args, Tool, ToolContext, ToolResult, fail
from app.tools.gui import Desktop, SandboxError, keyspec
from app.tools.ui_driver import AtspiDriver, UiDriver, UiError

APPS = {
    "editor": (
        "mousepad",
        "글 편집기. .txt .md .csv .json 같은 글 파일을 쓰고 고친다. 저장 창은 ctrl+shift+s 로 연다.",
    ),
    "files": ("pcmanfm", "파일 관리자. /work 폴더의 파일 이름, 종류, 크기, 고친 날짜를 본다."),
    "calculator": ("mate-calc", "계산기. 글 칸에 (3+4)*5 처럼 식을 통째로 쓰고 Return 을 누르면 결과가 나온다."),
    "browser": ("Firefox", "인터넷과 분리된 브라우저. 웹 주소는 열리지 않는다."),
}
EARLIER = "이전결과"  # 전에 만든 결과 파일을 복사해 두는 /work 안의 폴더
GIVEN = "/tmp/given.json"  # noqa: S108 컨테이너 안 경로
MAX_EARLIER = 50
EARLIER_LIMIT = 1024 * 1024
READ_SIZE = 4000
# 이 PC 를 다룰 때 사용자가 풀어 주어야 이어 갈 수 있는 일
NEEDS_USER = (
    *("USER_INPUT", "USER_BUSY", "WINDOWS_OFF", "HOTKEY_FAILED", "INPUT_BLOCKED", "BROWSER_LEFT", "HANCOM_OPEN"),
)


# ── 위험 판정 ────────────────────────────────────────────────

_OUTSIDE = re.compile(
    r"terminal|run a command|^execute|open with|as root|connect to server|^(network|devices|applications|desktop)$"
    r"|home folder|trash can|file system|other locations|^customize$|^preferences|^(move|copy) to$|create link"
    r"|^places$",
    re.I,
)
_DELETE = re.compile(r"^(move to trash|remove|delete|empty trash)\b|삭제|휴지통", re.I)
_REPLACE = re.compile(r"^(replace|overwrite|바꾸기|덮어쓰기)$", re.I)
_SAVE = re.compile(r"^(save|save all|저장|모두 저장)$", re.I)
# 이 보기로 바꾸면 무엇을 누르는지 접근성 정보로 알 수 없거나 한 번 눌러 /work 밖으로 나갈 수 있다.
_BLIND = re.compile(r"^(icon|compact|thumbnail) view$|side pane|directory tree|^buttons$", re.I)
_DEVTOOLS = re.compile(r"developer|console|inspect|debugging", re.I)
_TITLE = re.compile(r"^(\*?)(/.+) - Mousepad$")
_UNTITLED = re.compile(r"^\*?Untitled \d+ - Mousepad$")
_BUTTONS = ("button", "push button")
_LISTS = ("combo box", "list", "list box", "table", "tree table", "tree")

# 키는 초점이 있는 것을 누르는 일이라 이름으로 판정할 수 없는 일까지 해 버린다(열린 메뉴에서 s 는 저장이다).
# 그래서 막을 키가 아니라 쓸 키를 적는다. 여기에 없는 키는 모두 막는다.
_MOVE = {"up", "down", "left", "right", "home", "end", "page_up", "page_down", "tab"}
_SYMBOLS = {
    *("space", "period", "comma", "minus", "plus", "slash", "asterisk", "equal", "parenleft", "parenright"),
    *("percent", "colon", "semicolon", "underscore", "question", "exclam", "apostrophe", "quotedbl"),
}
_EDIT = {f"ctrl+{k}" for k in ("a", "c", "x", "v", "z", "y", "shift+z", "backspace", "delete")}
_WINDOW_KEYS = {
    "mousepad": {f"ctrl+{k}" for k in ("s", "shift+s", "n", "o", "f", "h", "g", "w")},
    "pcmanfm": {*(f"ctrl+{k}" for k in ("a", "c", "x", "v", "l", "h", "shift+n", "w")), "f2", "f5"}
    | {"alt+left", "alt+right", "alt+return"},
    "Firefox": {f"ctrl+{k}" for k in ("l", "f", "w")},
}


def _inside(path: str) -> bool:
    """/work 안을 가리키는지. 폴더 없이 이름만 적은 것은 지금 폴더로 본다."""
    path = path.strip().removeprefix("file://")
    if "~" in path[:1] or "://" in path or "\x00" in path:
        return False
    full = posixpath.normpath(posixpath.join("/work", path))
    return full == "/work" or full.startswith("/work/")


def _block(reason: str, code: str) -> Decision:
    return Decision("block", "BLOCKED", reason, code=code)


def _outside() -> Decision:
    return _block("작업 폴더(/work) 밖으로 나가거나 명령을 실행하는 기능은 쓰지 않습니다.", "OUTSIDE_WORK_FOLDER")


def _where(info: dict[str, Any]) -> tuple[bool, bool]:
    """파일 관리자인지, 파일을 고르는 창(저장·열기)인지."""
    return info["application"] == APPS["files"][0], info["window_kind"] == "file chooser"


def _command_box(info: dict[str, Any]) -> bool:
    """명령을 적는 창. 열 길은 모두 막았지만, 혹시 열려도 닫는 것 말고는 하지 않는다."""
    return info["window_kind"] not in ("frame", "file chooser") and bool(_OUTSIDE.search(info["window"]))


def _to_be_saved(info: dict[str, Any], everything: bool) -> list[str]:
    """저장하면 바뀔 파일. 이름이 아직 없는 새 문서는 저장 창이 떠서 이름부터 묻는다."""
    in_window = info["window_kind"] == "frame"
    titles = [info["window"]] if in_window and not everything else info["titles"]
    changed = [t for t in titles if t.startswith("*")]
    named = [m[2] if (m := _TITLE.match(t)) else t.lstrip("*") for t in changed if not _UNTITLED.match(t)]
    # 대화상자나 '모두 저장'은 어느 문서인지 다 알 수 없다. 새 문서뿐이라는 것이 확실하지 않으면 묻는다.
    unsure = everything or (not in_window and not changed)
    return named or (["이름을 알 수 없는 문서"] if unsure else [])


def _ask_overwrite(names: list[str], info: dict[str, Any]) -> Decision:
    return Decision(
        "ask",
        "MEDIUM",
        "가상 데스크톱에 이미 있는 파일을 새 내용으로 바꿉니다.",
        params={"files": names, "new": info["document_sha"]},
        summary={
            "title": "파일을 덮어쓸까요?",
            "target": ", ".join(posixpath.basename(n) for n in names),
            "details": {"새 크기": f"{info['document_bytes']:,}바이트"},
        },
    )


def _judge_press(info: dict[str, Any], value: str = "") -> Decision:
    """단추, 메뉴, 줄을 누르거나 고르는 일."""
    leaf = re.split(r" > ", value or info["name"])[-1].strip(" .…")
    in_files, dialog = _where(info)
    if _command_box(info) and leaf.lower() != "cancel":
        return _outside()
    if in_files or dialog:
        if _OUTSIDE.search(leaf) or (leaf.lower() == "parent folder" and (dialog or info["window"] == "work")):
            return _outside()
        if in_files and _BLIND.search(leaf):
            return _block("파일 관리자는 목록 보기로만 씁니다.", "BLOCKED_FEATURE")
        go = info["role"] in _BUTTONS and (leaf.lower() == "jump to" or (dialog and leaf.lower() != "cancel"))
        if go and not _inside(info.get("file_name", "")):
            return _outside()
        if info["role"] == "row" and not value:
            kind = next((v for k, v in info.get("columns", {}).items() if k in ("Description", "Type")), "")
            folder = kind.lower() in ("folder", "") and "." not in leaf
            if not folder and Path(leaf).suffix.lower() not in files.TEXT_EXT:
                return _block("글 파일과 폴더만 열 수 있습니다.", "FILE_TYPE")
    # 저장·열기 창의 메뉴와 확인 창에서는 지우기가 단추다. 편집기의 '줄 지우기' 같은 메뉴 항목은 파일과 상관없다.
    if _DELETE.search(leaf) and (in_files or info["role"] in _BUTTONS):
        names = info.get("selected") or ["고른 파일"]
        shown = ", ".join(names[:20]) + (f" 외 {len(names) - 20}개" if len(names) > 20 else "")
        return Decision(
            "ask",
            "HIGH",
            "가상 데스크톱의 파일을 지웁니다.",
            params={"delete": names},
            summary={"title": "파일을 지울까요?", "target": shown, "details": {"개수": f"{len(names)}개"}},
        )
    if info["application"] == APPS["browser"][0]:
        if _DEVTOOLS.search(leaf):
            return _block("브라우저의 개발자 도구는 쓰지 않습니다.", "BLOCKED_FEATURE")
        if info["role"] == "list item" and (url := re.search(r"\w+://\S*", leaf)):  # 주소 칸 아래의 제안
            return _judge_address({**info, "name": "address"}, url[0])
    if _REPLACE.search(leaf) and "find" not in info["window"].lower():
        said = re.findall(r"[“\"‘']([^”\"’']+)[”\"’']", info["labels"])
        return _ask_overwrite(said[:1] or ["이름을 알 수 없는 파일"], info)
    # 저장 창에서 같은 이름이 있으면 프로그램이 한 번 더 묻는다. 그 대답(Replace)에서 승인을 받는다.
    if _SAVE.search(leaf) and info["application"] == APPS["editor"][0] and not dialog:
        if changed := _to_be_saved(info, everything=bool(re.search(r"all|모두", leaf, re.I))):
            return _ask_overwrite(changed, info)
    return ALLOW


def _judge_address(info: dict[str, Any], text: str) -> Decision:
    """경로나 주소를 적는 칸의 글. 본문을 쓰는 칸은 묻지 않는다."""
    if _command_box(info):
        return _outside()
    if any(_where(info)):
        return ALLOW if _inside(text) else _outside()
    if info["application"] == APPS["browser"][0] and "address" in info["name"].lower():
        local = text.startswith("file:///work/") and _inside(text)
        if not local and text != "file:///opt/welcome.html":
            return _block("이 브라우저는 인터넷과 분리되어 있어 file:///work/ 안의 파일만 열 수 있습니다.", "OFFLINE")
    return ALLOW


def _judge_text(info: dict[str, Any], text: str) -> Decision:
    try:
        check_sensitive(text, inferred=False)
    except SensitiveContent:
        return _block("비밀번호나 카드 번호로 보이는 내용은 입력하지 않습니다.", "SECRET_TEXT")
    return _judge_address(info, text)


def _judge_key(info: dict[str, Any], key: str, repeat: int = 1) -> Decision:
    parts = [p.lower() for p in keyspec(key).split("+")]
    last, held = parts[-1], set(parts[:-1])
    combo = "+".join([*sorted(held), last])
    in_files, dialog = _where(info)
    if (last in _MOVE and held <= {"shift", "ctrl"}) or combo == "escape":
        return ALLOW
    if info["protected"]:
        return _block("비밀번호나 인증 값을 적는 칸에는 사용자가 직접 입력해야 합니다.", "PROTECTED")
    if info["menu_open"]:
        return _block(
            "메뉴가 열려 있습니다. 항목은 desktop_invoke_element 로 누르고, 닫으려면 Escape 를 누르세요.", "MENU_OPEN"
        )
    writing = info["role"] == "text"
    erase = writing and last in ("backspace", "delete") and held <= {"ctrl"}
    if repeat > 1 and not erase and combo not in ("ctrl+z", "ctrl+y"):
        return _block("이 키는 한 번씩만 누르고 바뀐 화면을 확인하세요.", "ONE_AT_A_TIME")
    if erase or (writing and combo in _EDIT):
        return ALLOW
    if in_files and last == "delete" and held <= {"shift"}:
        return _judge_press({**info, "role": "button", "name": "Delete"})
    if in_files and combo in ("backspace", "alt+up"):
        return _judge_press({**info, "role": "button", "name": "Parent Folder"})
    if not held and last in ("return", "kp_enter", "space"):
        return _judge_enter(info, last)
    # 글자. 계산기는 초점이 단추에 있어도 식에 들어간다.
    if (writing or info["application"] == APPS["calculator"][0]) and held <= {"shift"}:
        if len(last) == 1 or last in _SYMBOLS:
            return ALLOW
    if info["window_kind"] == "frame" and combo in _WINDOW_KEYS.get(info["application"], ()):
        return _judge_press({**info, "role": "menu item", "name": "Save"}) if combo == "ctrl+s" else ALLOW
    if dialog and combo == "ctrl+l":  # 저장·열기 창의 위치 칸. 적은 경로는 따로 판정한다
        return ALLOW
    return _block(
        "쓰지 않는 키이거나 지금 창에서는 통하지 않는 키입니다. 단추와 메뉴는 desktop_invoke_element 로 누르고 "
        "글은 desktop_set_text 로 쓰세요. 대화상자가 떠 있으면 먼저 답하세요.",
        "KEY_NOT_ALLOWED",
    )


def _judge_enter(info: dict[str, Any], key: str) -> Decision:
    """Return 과 space 는 초점이 있는 것을 누르는 일이다."""
    if info["role"] == "text":
        return ALLOW if key == "space" else _judge_address(info, info.get("text", ""))
    if info["role"] in ("row", "toggle button", *_BUTTONS):
        return _judge_press(info)
    if info["role"] == "table cell" or (info["role"] in _LISTS and any(_where(info))):
        return _block("목록의 줄은 desktop_invoke_element 로 여세요.", "KEY_NOT_ALLOWED")
    # 어느 단추가 눌릴지 모르면 그 창에서 가장 위험한 단추로 본다.
    risky = next((b for b in info["buttons"] if _REPLACE.search(b) or _SAVE.search(b) or _DELETE.search(b)), "")
    return _judge_press({**info, "role": "button", "name": risky or info["name"]})


# ── 화면 그림 방식의 판정 ────────────────────────────────────

# 두 번 누르거나 끌어도 되는 자리. 단추나 메뉴는 첫 누름으로 뜬 창에 두 번째 누름이 들어간다.
_READ = ("", "text", "row", "label", "heading", "paragraph", "static", "status bar", "list item")
_WITH_MOUSE = {
    "MENU_OPEN": "메뉴가 열려 있습니다. 항목은 마우스로 누르고, 닫으려면 Escape 를 누르세요.",
    "KEY_NOT_ALLOWED": "쓰지 않는 키이거나 지금 초점이 있는 곳에는 쓸 수 없습니다. 단추와 메뉴는 마우스로 누르고, "
    "글은 칸을 먼저 눌러 커서를 둔 뒤 입력하세요. 열기 창의 경로 칸은 ctrl+l 로 엽니다. "
    "대화상자가 떠 있으면 먼저 답하세요.",
}


def _judge_vision(name: str, a: Any, info: dict[str, Any] | None, end: dict[str, Any] | None = None) -> Decision:
    """좌표나 키만 받은 동작. 그 자리(info, 끌기면 end 까지)나 초점에 실제로 있는 것을 글 방식과 같은 규칙으로 본다."""
    if name in ("type", "key"):
        assert info is not None
        if name == "key" and keyspec(a.text).lower() in ("alt+f4", "alt+tab") and a.repeat == 1:
            return ALLOW  # 창 관리자가 받는 키다. 그림 방식에는 창을 닫거나 바꾸는 도구가 따로 없다
        d = _judge_text(info, a.text) if name == "type" else ALLOW
        if d.action == "allow":  # 글자도 키다. 메뉴가 열려 있거나 단추에 초점이 있으면 누르는 일이 된다
            d = _judge_key(info, "a") if name == "type" else _judge_key(info, a.text, a.repeat)
        return replace(d, reason=_WITH_MOUSE.get(d.code, d.reason))
    held = keyspec(a.text).lower() if getattr(a, "text", None) else "shift"
    if not set(held.split("+")) <= {"ctrl", "shift"}:
        return _block("누른 채 쓸 수 있는 키는 ctrl 과 shift 뿐입니다.", "KEY_NOT_ALLOWED")
    if info is None:  # 마우스를 옮길 뿐 누르지 않는다
        return ALLOW
    role = info["role"]
    if role == "background":  # 접근성 정보가 없어 무엇을 누르는지 알 수 없다
        return _block(
            "프로그램 창이 아니거나 무엇인지 읽을 수 없는 자리입니다. 바탕화면과 작업 표시줄은 쓰지 않습니다. "
            "다른 창은 그 창을 누르거나 alt+Tab 으로 바꾸고, 프로그램은 desktop_open_app 으로 여세요.",
            "OUTSIDE_WINDOWS",
        )
    if name == "scroll":
        return ALLOW
    if name == "left_click_drag":
        assert end is not None
        same = all(info.get(k) == end.get(k) for k in ("role", "name", "application", "window"))
        moving = role == "" or role == end["role"] == "row"  # 창이나 막대, 파일
        if not info.get("menu_open") and (moving or (role in _READ and same)):
            return ALLOW
        return _block(
            "끌기는 한 칸 안에서 글을 고르거나 창을 옮길 때만 씁니다. 단추와 메뉴는 누르세요.", "DRAG_NOT_ALLOWED"
        )
    if name == "right_click" and info["window_kind"] == "file chooser":
        return _block("저장·열기 창의 오른쪽 메뉴 대신 파일 관리자를 쓰세요.", "BLOCKED_FEATURE")
    if name in ("double_click", "triple_click") and (role not in _READ or (role, name) == ("row", "triple_click")):
        return _block("이 자리는 한 번만 누르고 바뀐 화면을 확인하세요.", "ONE_AT_A_TIME")
    if role == "row" and info.get("columns") and name in ("left_click", "right_click"):
        return ALLOW  # 고르기만 한다. 이름 말고 다른 칸이 없는 줄은 옆 창의 것이라 한 번만 눌러도 열린다
    return _judge_press(info)


async def assess_vision(name: str, a: Any, c: ToolContext) -> Decision:
    """누르기 직전에 그 자리에 무엇이 있는지 컨테이너에 물어 판정하고, 그 화면에서만 움직이게 한다."""
    try:
        d = await _ready(c)
        c.memo["xdo"] = d.xdo
        if name in ("desktop_open_app", "screenshot", "cursor_position", "wait"):
            return ALLOW
        if name == "mouse_move":
            return _judge_vision(name, a, None)
        ui, end = AtspiDriver(d), None
        for spot in (getattr(a, "start_coordinate", None), getattr(a, "coordinate", None)):
            if spot:
                gui._check(spot)
        if name in ("type", "key"):
            info = await ui.look(c.turn, None)
        elif name == "left_click_drag":
            info, end = await ui.look_at(a.start_coordinate), await ui.look_at(a.coordinate)
        else:
            info = await ui.look_at(a.coordinate)
        c.memo["xdo"] = partial(ui.xdo, info["signature"])
        return _judge_vision(name, a, info, end)
    except SandboxError as e:
        c.memo["error"] = e
        return ALLOW  # 실행할 때 움직이지 않고 그 이유를 돌려준다


# ── 공통 처리 ────────────────────────────────────────────────


async def _ready(c: ToolContext) -> Desktop:
    """켜져 있는 가상 데스크톱. 새로 켰으면 전에 만든 결과를 넣어 둔다."""
    d: Desktop = await c.backend.desktop()
    new = not d.started
    await d.start()
    if new and d.fresh:
        await bring_earlier(d)
    return d


async def _driver(c: ToolContext) -> UiDriver:
    """작업이 고른 환경의 장치. 이 PC 를 다루는 작업에만 host 가 있다."""
    if host := getattr(c.backend, "host", None):
        from app.tools.windows import Driver  # 그 파일이 이 파일의 도구를 가져다 쓰므로 여기서 가져온다

        return Driver(await host.ready(), c)
    return AtspiDriver(await _ready(c))


async def _look(c: ToolContext, element_id: str | None) -> dict[str, Any] | None:
    """위험을 판정할 사실. 화면과 맞지 않으면 여기서 멈추고, 도구가 지금 화면과 함께 그 이유를 돌려준다."""
    try:
        c.memo["look"] = await (await _driver(c)).look(c.turn, element_id)
    except (UiError, SandboxError) as e:
        c.memo["error"] = e
        return None
    return dict(c.memo["look"])


def _named(d: Decision, info: dict[str, Any], extra: str = "") -> Decision:
    """진행 기록에 요소 번호 대신 사람이 알아볼 이름을 남긴다."""
    if d.action == "allow":
        return Decision("allow", summary={"target": extra or info["name"] or info["window"]})
    return d


async def _assess_invoke(a: "InvokeArgs", c: ToolContext) -> Decision:
    info = await _look(c, a.element_id)
    return _named(_judge_press(info), info) if info else ALLOW


async def _assess_select(a: "SelectArgs", c: ToolContext) -> Decision:
    info = await _look(c, a.element_id)
    if not info:
        return ALLOW
    # 줄을 고르기만 하는 일은 위험하지 않다. 목록 상자의 항목은 고르는 순간 실행될 수 있다.
    item = (a.item or "") if info["role"] in _LISTS else ""  # 목록이 아니면 적어 준 항목이 아니라 그 요소가 눌린다
    return _named(_judge_press(info, item) if info["role"] != "row" else ALLOW, info, item)


async def _assess_text(a: "SetTextArgs", c: ToolContext) -> Decision:
    info = await _look(c, a.element_id)
    return _named(_judge_text(info, a.text), info, a.text[:60]) if info else ALLOW


async def _assess_key(a: "KeyArgs", c: ToolContext) -> Decision:
    try:
        keyspec(a.key)
    except SandboxError as e:
        return _block(e.message, e.code)
    info = await _look(c, None)
    return _named(_judge_key(info, a.key, a.repeat), info, a.key) if info else ALLOW


async def _assess_window(a: "WindowArgs", c: ToolContext) -> Decision:
    info = await _look(c, a.window_id)
    return _named(ALLOW, info, info["window"]) if info else ALLOW


def _public(state: dict[str, Any]) -> dict[str, Any]:
    """모델에 보일 화면. 지금 창은 active_window 에 다 적혀 있어 창 목록에서는 번호만 적는다."""
    out = {k: v for k, v in state.items() if k != "signature"}
    front = out.get("active_window") or {}
    if "windows" in out:
        out["windows"] = [
            {k: v for k, v in w.items() if not (w.get("active") and k in front and front[k] == v)}
            for w in out["windows"]
        ]
    return out


def _evidence(state: dict[str, Any]) -> list[dict[str, Any]]:
    """완료 판정에 쓸 화면 기록. 본문은 남기지 않는다."""
    win = state.get("active_window")
    if not win:
        return []
    e = {"kind": "ui", **win, "sha256": state["signature"], "at": now_iso()}
    if win["application"] == APPS["calculator"][0]:
        e["display"] = next((x["text"] for x in state["elements"] if x["role"] == "text" and x.get("editable")), "")
    return [e]


def _result(out: dict[str, Any], c: ToolContext, *key: Any) -> ToolResult:
    """조작 결과. 한 차례에 묶어 보낸 마지막 행동에만 화면 전체를 붙여 같은 글을 되풀이해 보내지 않는다."""
    state, spot = out.pop("state"), out.pop("spot", None)
    data = {**out, **({"state": _public(state)} if c.last else {"active_window": state["active_window"]})}
    if out.get("changed") is False:
        data["hint"] = "화면이 바뀌지 않았습니다. 같은 행동을 되풀이하지 말고 상태를 보고 다시 정하세요."
    look = c.memo.get("look", {})
    sig = [*key, look.get("role"), look.get("name"), look.get("window"), state["signature"], spot]
    return ToolResult(
        True,
        data,
        _evidence(state),
        side_effect_status="done",
        signature=hashlib.sha256(json.dumps(sig, ensure_ascii=False).encode()).hexdigest(),
    )


Run = Callable[[Any, ToolContext, UiDriver], Awaitable[ToolResult]]


def _tool(run: Run) -> Callable[[Any, ToolContext], Awaitable[ToolResult]]:
    async def execute(a: Any, c: ToolContext) -> ToolResult:
        try:
            if e := c.memo.get("error"):
                raise e  # 판정할 때 이미 화면과 맞지 않았다. 움직이지 않는다
            return await run(a, c, await _driver(c))
        except UiError as e:
            r = fail(e.code, e.message)
            if e.code in NEEDS_USER:
                r.needs_user = e.message
                r.data["message"] += " " + c.memo.get("resume", "이어서 할 때는 지금 화면부터 다시 확인하세요.")
                return r
            state = e.state
            if state is None and e.code != "UI_NO_ANSWER":  # 판정하다 멈춘 것이면 지금 화면을 따로 읽어 준다
                with contextlib.suppress(UiError, SandboxError):
                    state = await (await _driver(c)).state(c.turn)
            if state:
                r.data["state"], r.evidence = _public(state), _evidence(state)
            # 같은 요청이 같은 이유로 되풀이되는지 알아볼 수 있게 요소 번호는 뺀다.
            r.signature = f"{run.__name__}:{e.code}:{state and state['signature']}"
            return r
        except SandboxError as e:
            return gui._failed(e)

    return execute


def _snapshot(state: dict[str, Any]) -> ToolResult:
    return ToolResult(True, _public(state), _evidence(state), signature=f"state:{state['signature']}")


# ── 입력 ────────────────────────────────────────────────────


class Empty(Args):
    pass


class RefreshArgs(Args):
    wait_seconds: int = Field(default=0, ge=0, le=10, description="읽기 전에 기다릴 시간(초)")


class LaunchArgs(Args):
    application: Literal["editor", "files", "calculator", "browser"]


class TreeArgs(Args):
    include_menus: bool = Field(default=False, description="닫힌 메뉴의 항목까지 본다")
    include_boxes: bool = Field(default=False, description="화면 좌표와 크기 [x, y, 너비, 높이]를 붙인다")


class FindArgs(Args):
    text: str = Field(min_length=1, max_length=100, description="이름이나 내용에 들어 있는 글")
    role: str | None = Field(default=None, description="button, menu item, text, row 같은 종류. 모르면 비운다")


class InvokeArgs(Args):
    element_id: str
    action: str | None = Field(default=None, description="actions 에 적힌 것 중 하나. 보통은 비운다")


class SetTextArgs(Args):
    element_id: str
    text: str = Field(max_length=20_000)
    replace_only: str | None = Field(
        default=None, min_length=1, description="본문에 한 번만 나오는 이 글만 text 로 바꾼다. 비우면 전체를 바꾼다"
    )


class ReadArgs(Args):
    element_id: str
    offset: int = Field(default=0, ge=0)


class SelectArgs(Args):
    element_id: str
    item: str | None = Field(default=None, description="목록 상자(combo box)에서 고를 항목 이름")


class ScrollArgs(Args):
    direction: Literal["up", "down"]
    pages: int = Field(default=1, ge=1, le=20)
    element_id: str | None = None


class KeyArgs(Args):
    key: str = Field(max_length=60, description="Return, Escape, Tab, ctrl+s, ctrl+shift+s, alt+Return 같은 이름")
    repeat: int = Field(default=1, ge=1, le=30)


class WindowArgs(Args):
    window_id: str = Field(description="windows 목록의 번호(s3-w1 모양)")


# ── 도구 ────────────────────────────────────────────────────


async def _list_apps(_a: Empty, c: ToolContext, d: UiDriver) -> ToolResult:
    s = await d.state(c.turn)
    opened = {w["application"] for w in s["windows"]}
    apps = [{"application": k, "about": about, "open": name in opened} for k, (name, about) in APPS.items()]
    return ToolResult(True, {"applications": apps, "windows": s["windows"]}, signature=f"apps:{s['signature']}")


async def _launch(a: LaunchArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    await d.launch(a.application)
    s = await d.state(c.turn)
    if not s["active_window"]:
        raise UiError("NOT_ACCESSIBLE", "프로그램은 열렸지만 요소 목록을 주지 않습니다.", s)
    return _result({"opened": a.application, "state": s}, c, "launch", a.application)


async def _active(_a: Empty, c: ToolContext, d: UiDriver) -> ToolResult:
    s = await d.state(c.turn)
    shown = _public({k: s[k] for k in ("active_window", "windows")})
    return ToolResult(True, shown, _evidence(s), signature=f"active:{s['signature']}")


async def _tree(a: TreeArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    return _snapshot(await d.state(c.turn, menus=a.include_menus, detail=a.include_boxes))


async def _refresh(a: RefreshArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    await asyncio.sleep(a.wait_seconds)
    return _snapshot(await d.state(c.turn))


async def _find(a: FindArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    out = await d.find(c.turn, a.text, a.role)
    if not out["matches"]:
        out["hint"] = "지금 창에 그런 요소가 없습니다. 지어내지 말고 다른 이름이나 다른 창을 찾아보세요."
    return ToolResult(True, _public(out), signature=f"find:{a.text}:{a.role}:{out['signature']}")


async def _invoke(a: InvokeArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    return _result(await d.act(c.turn, "invoke", a.element_id, action=a.action), c, "invoke", a.action)


async def _set_text(a: SetTextArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    out = await d.act(c.turn, "set_text", a.element_id, text=a.text, find=a.replace_only)
    return _result(out, c, "set_text", a.text, a.replace_only)


async def _read_text(a: ReadArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    out = await d.read(c.turn, a.element_id, a.offset, READ_SIZE)
    return ToolResult(True, out, signature=f"read:{a.offset}:{hashlib.sha256(out['text'].encode()).hexdigest()}")


async def _select(a: SelectArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    return _result(await d.act(c.turn, "select", a.element_id, item=a.item), c, "select", a.item)


async def _scroll(a: ScrollArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    out = await d.act(c.turn, "scroll", a.element_id, direction=a.direction, pages=a.pages)
    return _result(out, c, "scroll", a.direction, a.pages)


async def _press(a: KeyArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    seen = c.memo["look"]["signature"]
    out = await d.act(c.turn, "key", None, key=keyspec(a.key), repeat=a.repeat, expect=seen)
    return _result(out, c, "key", a.key, a.repeat)


async def _focus(a: WindowArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    return _result(await d.act(c.turn, "focus", a.window_id), c, "focus")


async def _close(a: WindowArgs, c: ToolContext, d: UiDriver) -> ToolResult:
    return _result(await d.act(c.turn, "close", a.window_id), c, "close")


TOOLS = [
    Tool("desktop_list_applications", "쓸 수 있는 프로그램과 열린 창을 본다.", Empty, _tool(_list_apps), "gui"),
    Tool(
        "desktop_launch_application",
        "허용된 프로그램 하나를 연다. " + " ".join(f"{k}={about}" for k, (_, about) in APPS.items()),
        LaunchArgs,
        _tool(_launch),
        "gui",
        "MEDIUM",
    ),
    Tool("desktop_get_active_window", "지금 쓰는 창과 창 목록만 짧게 본다.", Empty, _tool(_active), "gui"),
    Tool(
        "desktop_get_ui_tree",
        "지금 창의 요소 목록을 본다. 각 요소의 id, role(종류), name(이름), text(내용), actions(할 수 있는 일)가 온다. "
        "enabled 가 false 면 누를 수 없고, 적혀 있지 않으면 누를 수 있다.",
        TreeArgs,
        _tool(_tree),
        "gui",
    ),
    Tool(
        "desktop_find_element",
        "지금 창에서 이름이나 내용으로 요소를 찾는다. 닫힌 메뉴의 항목과 화면 밖의 줄도 찾는다.",
        FindArgs,
        _tool(_find),
        "gui",
    ),
    Tool(
        "desktop_invoke_element",
        "단추, 메뉴, 메뉴 항목을 누른다. 목록의 줄(파일, 폴더)은 열린다. 고르기만 하려면 desktop_select_item 을 쓴다.",
        InvokeArgs,
        _tool(_invoke),
        "gui",
        "MEDIUM",
        assess=_assess_invoke,
    ),
    Tool(
        "desktop_set_text",
        "editable 인 칸에 글을 쓴다. 있던 글은 지워진다. 일부만 고치려면 replace_only 에 바꿀 글을 적는다.",
        SetTextArgs,
        _tool(_set_text),
        "gui",
        "MEDIUM",
        assess=_assess_text,
    ),
    Tool(
        "desktop_read_text",
        f"요소의 글을 {READ_SIZE}자까지 읽는다. 더 있으면 next_offset 이 온다. 목록의 text 는 앞부분만 보여 준다.",
        ReadArgs,
        _tool(_read_text),
        "gui",
    ),
    Tool(
        "desktop_select_item",
        "목록의 줄이나 탭을 고른다(열지는 않는다). 목록 상자는 item 에 options 중 하나를 적는다.",
        SelectArgs,
        _tool(_select),
        "gui",
        "MEDIUM",
        assess=_assess_select,
    ),
    Tool("desktop_scroll", "글이나 목록을 위아래로 넘긴다.", ScrollArgs, _tool(_scroll), "gui", "MEDIUM"),
    Tool(
        "desktop_press_key",
        "지금 창에 키를 누른다. 글을 쓰는 데는 desktop_set_text 를 쓴다.",
        KeyArgs,
        _tool(_press),
        "gui",
        "MEDIUM",
        assess=_assess_key,
    ),
    Tool(
        "desktop_focus_window",
        "열려 있는 다른 창을 앞으로 가져온다.",
        WindowArgs,
        _tool(_focus),
        "gui",
        "MEDIUM",
        assess=_assess_window,
    ),
    Tool(
        "desktop_close_window",
        "창 닫기를 부탁한다. 저장하지 않은 글이 있으면 프로그램이 묻는 창이 뜬다.",
        WindowArgs,
        _tool(_close),
        "gui",
        "MEDIUM",
        assess=_assess_window,
    ),
    Tool(
        "desktop_refresh_state",
        "지금 화면 상태를 다시 읽는다. 아직 불러오는 화면이면 wait_seconds 만큼 기다렸다가 읽는다.",
        RefreshArgs,
        _tool(_refresh),
        "gui",
    ),
]


# ── 파일 넣고 빼기 ───────────────────────────────────────────


def earlier_results(task_id: str) -> list[tuple[str, bytes, str]]:
    """전에 만든 글 파일(이름, 내용, 만든 때). 이름이 같으면 가장 새것만.

    로그인한 사이트를 읽은 작업의 파일은 넣지 않는다. 글로 다루는 화면은 K-EXAONE 으로 나갈 수 있기 때문이다.
    비교 시험에는 이어 하기로 한 앞 시험의 것만 넣는다(isolation.py). 다른 시험의 답도, 사용자의 글도 넣지 않는다.
    """
    with db_read() as s:
        is_test = s.get_one(Task, task_id).purpose == "dev"
        whose = Task.id.in_(isolation.lineage(s, task_id)) if is_test else Task.purpose == "user"
        rows = s.execute(
            select(Artifact, Task.checkpoint)
            .join(Task, Task.id == Artifact.task_id)
            .where(Artifact.kind == "file", Artifact.task_id != task_id, Artifact.size <= EARLIER_LIMIT)
            .where(whose)
            .order_by(Artifact.created_at.desc())
        )
        newest: dict[str, Artifact] = {}
        for a, cp in rows:
            if (cp or {}).get("private") or a.meta.get("made_by") == "app":
                continue
            if Path(a.name).suffix.lower() in files.TEXT_EXT:
                newest.setdefault(a.name, a)
    out = []
    for a in list(newest.values())[:MAX_EARLIER]:
        try:
            out.append((a.name, (get_config().workspace_dir / a.rel_path).read_bytes(), a.created_at))
        except OSError:  # 사용자가 지운 파일
            continue
    return out


async def given_files(d: Desktop) -> dict[str, str]:
    """시작할 때 넣어 준 파일의 경로와 지문. 바뀐 것만 결과로 꺼내는 데 쓴다."""
    try:
        return dict(json.loads(await d.exec("cat", GIVEN)))
    except (SandboxError, ValueError):  # 넣다가 끊겼으면 모두 새 결과로 본다
        return {}


async def bring_earlier(d: Desktop) -> None:
    """전에 만든 결과를 복사해 넣는다. 이 PC 의 폴더를 연결하지 않으므로 원본은 바뀌지 않는다."""
    found = earlier_results(d.task_id)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data, created_at in found:
            info = tarfile.TarInfo(f"{EARLIER}/{name}")
            info.size, info.mode, info.uid, info.gid = len(data), 0o644, 1000, 1000
            info.mtime = int(datetime.fromisoformat(created_at).timestamp())
            tar.addfile(info, io.BytesIO(data))
    if found:
        await d.exec("tar", "-xf", "-", "-C", "/work", stdin=buf.getvalue())
    # 멈춰 있는 동안 다른 작업이 파일을 더 만들 수 있다. 이 데스크톱에 실제로 넣은 것을 컨테이너와 함께 남긴다.
    given = {f"{EARLIER}/{name}": hashlib.sha256(data).hexdigest() for name, data, _ in found}
    await d.exec("tee", GIVEN, stdin=json.dumps(given).encode())


async def seen(d: Desktop) -> list[dict[str, Any]]:
    """화면 그림을 받은 순간의 실제 창과 계산기 값. 완료 판정에만 쓰고 모델에는 보내지 않는다.

    ponytail: 맨 앞 창만 읽는다. 계산기가 다른 창 뒤에 있을 때 찍은 화면의 값은 근거로 남지 않는다.
    """
    try:
        return _evidence(await AtspiDriver(d).state(1_000_000))
    except (UiError, SandboxError):  # 모델은 그림을 보았다. 무엇이었는지만 모른다
        return [{"kind": "ui", "title": "창 이름을 읽지 못함", "at": now_iso()}]


async def final_windows(d: Desktop) -> dict[str, Any]:
    """끝났다고 한 순간의 실제 창과 파일. 저장하지 않은 문서가 남았는지, 지운 파일이 정말 없는지 본다."""
    left = [path.rpartition("/")[2] for path, _ in await d.list_files(deep=True)]
    try:
        titles = [w["title"] for w in (await AtspiDriver(d).state(1_000_000))["windows"]]
    except UiError:  # 읽지 못했으면 모른다고 남긴다. 확인한 것처럼 넘어가지 않는다
        titles = None
    return {"kind": "ui_final", "titles": titles, "left": left, "at": now_iso()}
