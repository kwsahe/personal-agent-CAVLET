"""이 PC 의 프로그램을 다루는 도구. 이름과 쓰는 법은 가상 데스크톱(desktop.py)과 같고, 위험 판정이 다르다.

실제 PC 라서 막을 것이 아니라 해도 되는 것을 적는다. 여기 적히지 않은 단추와 키는 모두 막는다.
- 파일은 시험 폴더(workspace/windows-test) 안에서만 다룬다. 이미 있는 파일은 덮어쓰지 않고,
  비서가 만든 파일을 고칠 때만 사용자에게 묻고 저장한다.
- 비교 시험은 그 안의 자기 폴더(bench/…)에서만 일한다. 다른 시험의 폴더와 사용자의 파일은 폴더 밖으로 본다.
- 브라우저는 로그인하지 않은 시험용이고, 허용한 사이트를 읽기만 한다.
"""

import hashlib
import json
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import psutil  # type: ignore[import-untyped]
from pydantic import Field, field_validator
from sqlalchemy import select

from app.core.config import get_config
from app.core.policy import ALLOW, Decision
from app.core.util import now_iso
from app.db.models import Artifact
from app.db.session import read as db_read
from app.host.apps import APPS, PAPERS
from app.memory.store import SensitiveContent, check_sensitive
from app.tools import browser, desktop, files, hwpx, isolation, xlsx
from app.tools.base import Args, Tool, ToolContext, ToolResult
from app.tools.gui import SandboxError, keyspec
from app.tools.net import EgressProxy
from app.tools.ui_driver import UiError

if TYPE_CHECKING:
    from app.host.client import HostClient

MAX_EXPORT = 20
BENCH = "bench"  # 시험 폴더 안에서 비교 시험들이 쓰는 자리
SAVE_FIRST = "이미 있는 파일은 덮어쓰지 않습니다. 아직 없는 새 이름으로 저장하세요."


def folder(task_id: str = "") -> Path:
    """시험 폴더. 비교 시험에는 그 안에 따로 둔 폴더를 주고, 이어지는 시험끼리만 같은 폴더를 쓴다."""
    d = get_config().workspace_dir / isolation.WINDOWS
    if task_id and (test := isolation.group(task_id)):
        d = d / BENCH / test[:8]  # ponytail: 모델이 전체 경로를 베껴 쓰므로 짧게 둔다. 겹칠 만큼 쌓이면 늘린다
    d.mkdir(parents=True, exist_ok=True)
    return d.resolve()


def _within(path: Path, root: Path) -> bool:
    """root 와 그 안. 시험 폴더 전체를 쓰는 사용자의 일에는 비교 시험의 자리를 밖으로 본다."""
    if path.name.startswith("~$"):  # Office 가 문서를 연 동안 옆에 만드는 잠금 파일. 읽을 수 없고 곧 사라진다
        return False
    theirs = root / BENCH
    if root == folder() and (path == theirs or theirs in path.parents):
        return False
    return path == root or root in path.parents


def snapshot(root: Path) -> dict[str, str]:
    """폴더에 있는 것. 파일은 지문, 폴더는 빈 글."""
    out = {}
    for p in sorted(x for x in root.rglob("*") if _within(x, root)):
        try:
            out[p.relative_to(root).as_posix()] = "" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:  # 다른 프로그램이 잡고 있는 파일
            out[p.relative_to(root).as_posix()] = "?"
    return out


def inside(text: str, root: Path) -> Path | None:
    """이 작업의 폴더 안을 가리키는 전체 경로. 이름만 적거나 밖을 가리키면 None."""
    text = text.strip().strip('"')
    if re.search(r'[<>|?*%"/\x00-\x1f]', text) or text.count(":") != 1 or not Path(text).is_absolute():
        return None
    full = Path(os.path.realpath(text))  # 링크를 따라간 실제 자리로 본다
    return full if _within(full, root) else None


def _known(path: Path) -> str:
    """기록에 남기는 이름. 시험마다 같은 이름의 파일이 있어 시험 폴더 전체에서 본 자리로 적는다."""
    return path.relative_to(folder()).as_posix()


def ours(path: Path, c: ToolContext) -> bool:
    """비서가 만든 것인지. 이번 작업에서 새로 생겼거나 전에 결과로 기록해 둔 파일이다."""
    if not _within(path, folder(c.task_id)):  # 처음 목록에 없지만 새로 생긴 것이 아니라 볼 수 없던 것이다
        return False
    if path.relative_to(folder(c.task_id)).as_posix() not in c.backend.before:
        return True
    q = select(Artifact.id).where(Artifact.meta["windows"].as_string() == _known(path))
    with db_read() as s:
        return s.scalar(q.limit(1)) is not None


# ── 위험 판정 ────────────────────────────────────────────────

_DECLINE = re.compile(r"^(취소|아니요|닫기|cancel|no|close)$", re.I)
_SAVE = re.compile(r"^(저장|save)$", re.I)  # ‘모두 저장’은 보이지 않는 탭까지 바꾸므로 쓰지 않는다
_EDITOR = re.compile(
    r"^(파일|편집|보기|새 탭|새 탭 추가|새 창|열기|다른 이름으로 저장|탭 닫기|창 닫기|저장 안 함|저장하지 않음|확인"
    r"|실행 취소|다시 실행|모두 선택|찾기|다음 찾기|이전 찾기|바꾸기|모두 바꾸기|이동|시간/날짜|확대/축소|확대|축소"
    r"|기본 크기로 복원|상태 표시줄|자동 줄 바꿈|찾기 닫기"
    r"|file|edit|view|new tab|add new tab|new window|open|save as|close tab|close window|don'?t save|ok"
    r"|undo|redo|select all|find|find next|find previous|replace|replace all|go to|time/date|zoom|zoom in|zoom out"
    r"|status bar|word wrap)$",
    re.I,
)
_FILES = re.compile(
    r"^(새로 만들기|폴더|새 폴더|새로 고침|뒤로|앞으로|닫기"
    r"|new|folder|new folder|refresh|back|forward|close)(\s*\(.*\))?$",
    re.I,
)
_UP = re.compile(r"^(위로|위쪽|상위|up)\b", re.I)
_RENAME = re.compile(r"^(이름 바꾸기|rename)$", re.I)
_CALC_OUT = re.compile(r"설정|피드백|사용권|개인정보|서비스 계약|settings|feedback|license|privacy|agreement", re.I)
_TOOLBAR = re.compile(
    r"^(뒤로|앞으로|새로고침|새로 고침|중지|탭 닫기|닫기|back|forward|reload|refresh|stop|close)$", re.I
)
_OVERWRITE = re.compile(r"이미 있|바꾸시겠|덮어쓰|already exists|replace it|overwrite", re.I)

SYMBOLS = {"*": "multiply", "+": "add", "-": "subtract", "/": "divide", ".": "decimal", "=": "equals"}
_MOVE = {"up", "down", "left", "right", "home", "end", "page_up", "page_down", "tab"}
_ERASE = {"backspace", "delete", "ctrl+backspace", "ctrl+delete"}
_KEYS = {
    "calculator": {"backspace", "delete", *"0123456789", *SYMBOLS.values()},
    "editor": {f"ctrl+{k}" for k in ("n", "o", "shift+s", "f", "h", "g", "w")},
    "files": {"ctrl+shift+n", "f5", "alt+left", "alt+right", "ctrl+l"},
    "browser": {"f5", "alt+left", "alt+right", "ctrl+l"},
}


def _block(reason: str, code: str) -> Decision:
    return Decision("block", "BLOCKED", reason, code=code)


def _unlisted(name: str) -> Decision:
    return _block(f"‘{name[:60]}’은(는) 이 PC 에서 쓰도록 허락된 기능이 아닙니다. 다른 방법을 쓰세요.", "NOT_ALLOWED")


def _outside(c: ToolContext) -> Decision:
    return _block(
        f"시험 폴더 안의 전체 경로만 쓸 수 있습니다. 예: {folder(c.task_id)}\\이름.txt",
        "OUTSIDE_WORK_FOLDER",
    )


def _leaf(name: str) -> str:
    """단추 이름에서 (S) 나 ‘: ALT+N’ 같은 단축 글자와 말줄임표를 뗀다."""
    return re.sub(r"\s*\(&?\w\)|\s+: ALT\+\w$|\.{3}$|…$|:$", "", name).strip()


def _judge_path(info: dict[str, Any], text: str, c: ToolContext) -> Decision:
    """저장·열기 창에 적은 경로."""
    root = folder(c.task_id)
    path = inside(text, root)
    if path is None or path == root:
        return _outside(c)
    if path.suffix.lower() not in files.TEXT_EXT:
        return _block(f"글 파일만 다룹니다: {', '.join(sorted(files.TEXT_EXT))}", "FILE_TYPE")
    if any(_SAVE.match(_leaf(b)) for b in info["buttons"]):
        if path.exists():
            return _block(f"{path.name}은(는) 이미 있습니다. {SAVE_FIRST}", "FILE_EXISTS")
        if not path.parent.is_dir():
            return _block("그 폴더가 없습니다. 먼저 파일 탐색기에서 만드세요.", "NO_FOLDER")
    elif not path.is_file():
        return _block(f"{path.name}은(는) 시험 폴더에 없는 파일입니다.", "NOT_FOUND")
    return ALLOW


def _judge_save(info: dict[str, Any], c: ToolContext) -> Decision:
    """메모장의 저장. 이름이 있는 문서면 그 파일이 바뀌고, 새 문서면 이름을 묻는 창이 뜬다."""
    title = re.sub(r"\s+-\s+[^-]+$", "", info["window"]).lstrip("*").strip()
    if info["window_kind"] != "frame":
        title = next((re.sub(r"\s+-\s+[^-]+$", "", t).lstrip("*").strip() for t in info["titles"][1:]), "")
    root = folder(c.task_id)
    there = [p for p in root.rglob("*") if _within(p, root) and p.is_file()]
    same = [p for p in there if title.lower() in (p.name.lower(), p.stem.lower())]
    if not same:
        return ALLOW
    if theirs := [p.name for p in same if not ours(p, c)]:
        return _block(f"{theirs[0]}은(는) 비서가 만든 파일이 아니라 고치지 않습니다. {SAVE_FIRST}", "NOT_OURS")
    names = [p.relative_to(root).as_posix() for p in same]
    return Decision(
        "ask",
        "MEDIUM",
        "이 PC 에 비서가 만든 파일을 새 내용으로 바꿉니다.",
        params={"files": names, "new": info.get("document_sha", "")},
        summary={
            "title": "파일을 고쳐 저장할까요?",
            "target": ", ".join(names),
            "details": {"폴더": str(root), "새 길이": f"{info.get('document_chars', 0):,}자"},
        },
    )


def _judge_site(url: str, c: ToolContext, title: str) -> Decision:
    if bad := browser._url_problem(url):
        return bad
    if not browser.domain_allowed(url, browser.approved_domains(c)):
        return browser._ask_domain(url, "아직 허용하지 않은 사이트입니다.")
    return browser._ask_risky(url, title) if browser._risky(url) else ALLOW


def _judge_files(info: dict[str, Any], name: str, c: ToolContext) -> Decision:
    root = folder(c.task_id)
    here = inside(info.get("folder", ""), root)
    if here is None:
        return _block("탐색기 창이 시험 폴더 밖을 보고 있어 만지지 않습니다. 창을 닫으세요.", "OUTSIDE_WORK_FOLDER")
    if info["role"] == "row":
        if inside(str(here / name), root) and (here / name).is_dir():
            return ALLOW
        return _block("탐색기에서는 폴더만 엽니다. 글 파일은 메모장의 열기로 여세요.", "FILE_TYPE")
    if _UP.match(name):
        return ALLOW if here != root else _outside(c)
    if _RENAME.match(name):
        picked = [here / n for n in info.get("selected", [])]
        if picked and all(ours(p, c) for p in picked):
            return ALLOW
        return _block("비서가 이번에 만든 것의 이름만 바꿉니다.", "NOT_OURS")
    return ALLOW if _FILES.match(name) else _unlisted(name)


def _judge_press(info: dict[str, Any], c: ToolContext, item: str = "") -> Decision:
    """단추, 메뉴, 줄을 누르거나 고르는 일."""
    name, app, kind = _leaf(item or info["name"]), info["app"], info["window_kind"]
    if app == "browser" and kind != "frame":  # 내려받기와 알림 창은 닫기만 한다
        return ALLOW if _DECLINE.match(name) else _unlisted(name)
    if app in PAPERS and (kind != "dialog" or info["role"] != "button"):  # 문서와 저장 창은 저마다의 도구가 쓴다
        return ALLOW if kind != "frame" and _DECLINE.match(name) else _unlisted(name)
    if kind == "file chooser":
        if _SAVE.match(name) or re.match(r"^(열기|open)$", name, re.I):
            return _judge_path(info, info.get("file_name", ""), c)
        allowed = _DECLINE.match(name) or info["role"] in ("combo box", "row")  # 파일 형식과 인코딩 고르기
        return ALLOW if allowed else _unlisted(name)
    if kind == "dialog" and not _DECLINE.match(name):
        if _OVERWRITE.search(f"{info['labels']} {info['window']}"):
            return _block(SAVE_FIRST, "FILE_EXISTS")
        only = [b for b in info["buttons"] if not _DECLINE.match(_leaf(b))]
        if app != "editor" and not (len(only) == 1 and re.match(r"^(확인|ok)$", name, re.I)):
            return _unlisted(name)
        if app in PAPERS:  # 답이 하나뿐인 알림이다
            return ALLOW
    if _DECLINE.match(name) and app not in ("files", "browser"):
        return ALLOW
    if app == "calculator":
        return _unlisted(name) if info["role"] == "link" or _CALC_OUT.search(name) else ALLOW
    if app == "editor":
        if _SAVE.match(name):
            return _judge_save(info, c)
        return ALLOW if info["role"] == "tab" or _EDITOR.match(name) else _unlisted(name)
    if app == "files":
        return ALLOW if kind != "frame" and _DECLINE.match(name) else _judge_files(info, name, c)
    if info["role"] == "link" and info["in_page"]:
        if browser._PAY.search(name):
            return _block("결제나 주문으로 이어지는 일은 하지 않습니다.", "PAYMENT")
        return _judge_site(info["url"], c, "이 링크를 열어도 될까요?")
    if not info["in_page"] and (info["role"] == "tab" or _TOOLBAR.match(name)):
        return ALLOW
    return _block("이 브라우저에서는 링크를 따라가고 읽기만 합니다. 입력과 단추는 쓰지 않습니다.", "READ_ONLY")


def _judge_text(info: dict[str, Any], text: str, c: ToolContext) -> Decision:
    try:
        check_sensitive(text, inferred=False)
    except SensitiveContent:
        return _block("비밀번호나 카드 번호로 보이는 내용은 입력하지 않습니다.", "SECRET_TEXT")
    app, where = info["app"], f"{info['name']} {info['automation_id']}"
    if info["window_kind"] == "file chooser":
        if app in ("browser", *PAPERS) or info["automation_id"] not in ("1001", "1148"):
            return _unlisted(info["name"])
        return _judge_path(info, text, c)
    if app == "editor":
        return ALLOW
    if app == "browser":
        if info["in_page"]:
            return _block("웹페이지의 칸에는 입력하지 않습니다.", "READ_ONLY")
        return _judge_site(text.strip(), c, "이 주소를 열어도 될까요?")
    if app == "files":
        root = folder(c.task_id)
        here = inside(info.get("folder", ""), root)
        if here is None or re.search(r"검색|search", where, re.I):
            return _unlisted(info["name"] or "검색")
        if re.search(r"주소|address", where, re.I):
            target = inside(text, root)
            return ALLOW if target and target.is_dir() else _outside(c)
        picked = [here / n for n in info.get("selected", [])]
        if not picked or not all(ours(p, c) for p in picked):
            return _block("비서가 이번에 만든 것의 이름만 정할 수 있습니다.", "NOT_OURS")
        try:
            files.check_name(text.strip())
        except files.UnsafePath as e:
            return _block(str(e), "BAD_NAME")
        return _block(f"‘{text}’은(는) 이미 있습니다.", "FILE_EXISTS") if (here / text.strip()).exists() else ALLOW
    return _unlisted(info["name"])


def _judge_enter(info: dict[str, Any], c: ToolContext) -> Decision:
    """Return 과 space 는 초점이 있는 것을 누르거나 적은 것을 확정하는 일이다."""
    app, frame = info["app"], info["window_kind"] == "frame"
    if info["role"] == "text":
        if info["window_kind"] == "file chooser" or app == "browser":
            return _judge_text(info, info.get("file_name", info.get("text", "")), c)
        if app == "files" and re.search(r"주소|address|검색|search", f"{info['name']} {info['automation_id']}", re.I):
            return _judge_text(info, info.get("text", ""), c)
        return ALLOW  # 새 폴더의 이름은 쓸 때 이미 확인했다
    if info["role"] in ("button", "row", "menu item", "link", "tab"):
        return _judge_press(info, c)
    if app == "files" and frame:  # 목록에 초점이 있으면 골라 둔 것이 열린다
        opened = [_judge_files({**info, "role": "row"}, n, c) for n in info.get("selected", [])]
        return next((d for d in opened if d.action != "allow"), ALLOW)
    if app in ("calculator", "editor") and frame:
        return ALLOW
    # 어느 단추가 눌릴지 모르면 그 창에서 가장 위험한 단추로 본다.
    risky = next((b for b in info["buttons"] if not _DECLINE.match(_leaf(b))), "") or info["name"] or "Return"
    return _judge_press({**info, "role": "button", "name": risky, "in_page": True}, c)


def _judge_key(info: dict[str, Any], key: str, repeat: int, c: ToolContext) -> Decision:
    *held, last = keyspec(key).lower().split("+")
    combo = "+".join([*sorted(held), last])
    if info["app"] in PAPERS and combo != "escape":
        name = f"{info['app']}_ 로 시작하는 도구"
        return _block(f"이 프로그램의 문서는 키 대신 {name}로 읽고 쓰고 저장합니다.", "KEY_NOT_ALLOWED")
    if (last in _MOVE and set(held) <= {"shift", "ctrl"}) or combo == "escape":
        return ALLOW
    if info["protected"]:
        return _block("비밀번호나 인증 값을 적는 칸에는 사용자가 직접 입력해야 합니다.", "PROTECTED")
    writing, app, frame = info["role"] == "text", info["app"], info["window_kind"] == "frame"
    if writing and combo in (*_ERASE, "ctrl+a", "ctrl+z", "ctrl+y"):
        return ALLOW
    if repeat > 1:
        return _block("이 키는 한 번씩만 누르고 바뀐 화면을 확인하세요.", "ONE_AT_A_TIME")
    if combo in ("return", "space"):
        return ALLOW if writing and combo == "space" else _judge_enter(info, c)
    if frame and app == "files" and combo in ("alt+up", "f2"):
        return _judge_press({**info, "role": "button", "name": "위로" if combo == "alt+up" else "이름 바꾸기"}, c)
    if frame and app == "editor" and combo == "ctrl+s":
        return _judge_save(info, c)
    if frame and combo in _KEYS[app]:
        if app == "files" and inside(info.get("folder", ""), folder(c.task_id)) is None:
            return _outside(c)
        return ALLOW
    return _block(
        "쓰지 않는 키이거나 지금 창에서는 통하지 않는 키입니다. 단추와 메뉴는 desktop_invoke_element 로 누르고 "
        "글은 desktop_set_text 로 쓰세요. 대화상자가 떠 있으면 먼저 답하세요.",
        "KEY_NOT_ALLOWED",
    )


# ── 판정 연결 ────────────────────────────────────────────────


async def _assess_invoke(a: desktop.InvokeArgs, c: ToolContext) -> Decision:
    info = await desktop._look(c, a.element_id)
    return desktop._named(_judge_press(info, c), info) if info else ALLOW


async def _assess_select(a: desktop.SelectArgs, c: ToolContext) -> Decision:
    info = await desktop._look(c, a.element_id)
    if not info:
        return ALLOW
    only_picks = info["role"] == "row" and info["window_kind"] == "frame"  # 고르기만 하고 열지 않는다
    d = ALLOW if only_picks else _judge_press(info, c, (a.item or "") if info["role"] == "list" else "")
    return desktop._named(d, info, a.item or "")


async def _assess_text(a: desktop.SetTextArgs, c: ToolContext) -> Decision:
    info = await desktop._look(c, a.element_id)
    return desktop._named(_judge_text(info, a.text, c), info, a.text[:60]) if info else ALLOW


async def _assess_key(a: desktop.KeyArgs, c: ToolContext) -> Decision:
    try:
        keyspec(a.key)
    except SandboxError as e:
        return _block(e.message, e.code)
    info = await desktop._look(c, None)
    return desktop._named(_judge_key(info, a.key, a.repeat, c), info, a.key) if info else ALLOW


async def _assess_launch(a: "LaunchArgs", c: ToolContext) -> Decision:
    return ALLOW if a.application in APPS else _block("이 PC 에 설치되어 있지 않습니다.", "NOT_INSTALLED")


async def _assess_window(a: desktop.WindowArgs, c: ToolContext) -> Decision:
    info = await desktop._look(c, a.window_id)
    return desktop._named(ALLOW, info, info["window"]) if info else ALLOW


# ── 드라이버 ─────────────────────────────────────────────────


def _profile(task_id: str) -> Path:
    """시험용 Chrome 의 프로필. 비교 시험에는 방문 기록이 없는 새것을 준다."""
    test = isolation.group(task_id)
    return isolation.scratch(test) / "windows-browser" if test else get_config().data_dir / "windows-browser"


def _browser_flags(proxy: str, profile: Path) -> list[str]:
    """시험용 Chrome. 사용자의 Chrome 과 프로필을 나누고 모든 통신을 관문(net.py)으로 보낸다."""
    prefs = profile / "Default" / "Preferences"
    if not prefs.exists():
        prefs.parent.mkdir(parents=True, exist_ok=True)
        ask = {"download": {"prompt_for_download": True}, "credentials_enable_service": False}
        prefs.write_text(json.dumps(ask), "utf-8")
    return [
        f"--user-data-dir={profile}",
        f"--proxy-server={proxy}",
        "--proxy-bypass-list=<-loopback>",
        *("--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions"),
        *("--disable-background-networking", "--disable-quic", "--force-renderer-accessibility"),
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        *("--new-window", "about:blank"),
    ]


def _browser_running(profile: Path) -> bool:
    flag = f"--user-data-dir={profile}"
    for p in psutil.process_iter(["name", "cmdline"]):
        if p.info["name"] == "chrome.exe" and flag in (p.info["cmdline"] or []):
            return True
    return False


class Driver:
    """제어 프로세스를 감싸 시험용 브라우저를 준비하고, 허락하지 않은 사이트의 내용을 가린다."""

    def __init__(self, host: "HostClient", c: ToolContext) -> None:
        self.host, self.c = host, c

    def _screen(self, seen: dict[str, Any]) -> dict[str, Any]:
        """다른 사이트로 넘어갔으면 그 내용을 보여 주지 않는다."""
        url = (seen.get("active_window") or {}).get("url", "")
        if not url.startswith("http") or browser.domain_allowed(url, browser.approved_domains(self.c)):
            return seen
        note = f"허용하지 않은 사이트({browser.host_of(url)})로 넘어가 내용을 가렸습니다. 뒤로 가거나 주소를 바꾸세요."
        return {**seen, **{k: [] for k in ("elements", "matches") if k in seen}, "text": "", "note": note}

    async def launch(self, app: str) -> None:
        extra: list[str] = []
        if app == "browser":
            profile = _profile(self.c.task_id)
            if self.host.proxy is None:
                if _browser_running(profile):  # 앞서 쓰던 창은 이미 없는 관문을 보고 있다
                    raise UiError("BROWSER_LEFT", "지난번에 쓰던 시험용 Chrome이 아직 열려 있습니다. 닫아 주세요.")
                self.host.proxy = EgressProxy(get_config().test_hosts)
                await self.host.proxy.start()
            extra = _browser_flags(self.host.proxy.url, profile)
        await self.host.launch(app, extra)

    async def state(self, turn: int, *, menus: bool = False, detail: bool = False) -> dict[str, Any]:
        return self._screen(await self.host.state(turn, menus=menus, detail=detail))

    async def find(self, turn: int, text: str, role: str | None) -> dict[str, Any]:
        return self._screen(await self.host.find(turn, text, role))

    async def read(self, turn: int, element_id: str, offset: int, size: int) -> dict[str, Any]:
        out = self._screen(await self.host.read(turn, element_id, offset, size))
        out.pop("active_window", None)
        return out

    async def look(self, turn: int, element_id: str | None) -> dict[str, Any]:
        return await self.host.look(turn, element_id)

    async def enter(self, turn: int, keys: str) -> dict[str, Any]:
        return await self.host.enter(turn, keys)

    async def hancom(self, turn: int, do: str, **args: Any) -> dict[str, Any]:
        return await self.host.hancom(turn, do, **args)

    async def excel(self, turn: int, do: str, **args: Any) -> dict[str, Any]:
        return await self.host.excel(turn, do, **args)

    async def act(self, turn: int, verb: str, element_id: str | None, **args: Any) -> dict[str, Any]:
        root = folder(self.c.task_id)
        before = snapshot(root)
        args.pop("action", None)  # 가상 데스크톱에만 있는 고르기
        out = await self.host.act(turn, verb, element_id, **args)
        out["state"] = self._screen(out["state"])
        now = snapshot(root)
        made = [n if now[n] else f"{n} (폴더)" for n in now if n not in before]
        changed = [n for n in now if n in before and now[n] != before[n]]
        facts = {"made": made, "changed": changed, "gone": [n for n in before if n not in now]}
        if any(facts.values()):
            out["test_folder"] = {k: v for k, v in facts.items() if v}
        return out


# ── 도구 ────────────────────────────────────────────────────


class LaunchArgs(Args):
    application: Literal["editor", "files", "calculator", "browser", "hancom", "excel"]


class EnterArgs(Args):
    keys: str = Field(
        description="누를 차례대로. 숫자, + - * / . = 와 지우기 C 만 쓴다. 예: 12*3= 식이 여럿이면 줄을 바꿔 적는다. "
        "결과는 results 에 식마다 온다."
    )

    @field_validator("keys")
    @classmethod
    def _only(cls, v: str) -> str:
        v = re.sub(r"=[\s;]+", "=", v).replace(" ", "")  # = 뒤에서만 나눈다. 다른 곳에서 붙이면 다른 수가 된다
        if not re.fullmatch(r"[0-9+\-*/.=C]{1,60}", v):
            raise ValueError("숫자와 + - * / . = C 만, 60개까지 적으세요. × 는 *, ÷ 는 / 로 적습니다.")
        return v


class ArrangeArgs(Args):
    window_id: str
    how: Literal["maximize", "minimize", "restore"]


class KeyArgs(desktop.KeyArgs):
    @field_validator("key")
    @classmethod
    def _symbol(cls, v: str) -> str:
        """계산기의 기호는 키 이름이 따로 있다."""
        return SYMBOLS.get(v.strip(), v)


def _papers(place: Path) -> list[str]:
    """그 프로그램의 자리에 있는 문서. 이름을 알면 탐색기를 열지 않고 바로 연다. 많으면 최근 것만."""
    there = [p for p in place.glob("*.*") if p.suffix in (".hwpx", ".xlsx") and not p.name.startswith("~$")]
    return [p.name for p in sorted(there, key=lambda p: p.stat().st_mtime, reverse=True)[:20]]


async def _list_apps(_a: Any, c: ToolContext, d: Any) -> ToolResult:
    s = await d.state(c.turn)
    opened = {w["application"] for w in s["windows"]}
    root = folder(c.task_id)
    apps = [  # 쓰임새는 desktop_launch_application 의 설명에 있다
        {"application": k, "open": a.name in opened} | ({"documents": _papers(root / k)} if k in PAPERS else {})
        for k, a in APPS.items()
    ]
    data = {"applications": apps, "windows": s["windows"], "test_folder": str(root)}
    return ToolResult(True, data, signature=f"apps:{s['signature']}")


async def _arrange(a: ArrangeArgs, c: ToolContext, d: Any) -> ToolResult:
    return desktop._result(await d.act(c.turn, "arrange", a.window_id, how=a.how), c, "arrange", a.how)


async def _enter(a: EnterArgs, c: ToolContext, d: Any) -> ToolResult:
    """식마다 = 까지 누르고 그때 화면에 나온 결과를 읽는다. 앞 식의 결과는 다음 식을 누르면 사라진다."""
    shown, evidence = [], []
    for one in re.findall(r"[^=]*=|[^=]+$", a.keys):
        out = await d.enter(c.turn, one)
        if one.endswith("="):
            shown.append({"keys": one, "display": out["state"]["active_window"].get("display", "")})
            evidence += desktop._evidence(out["state"])
    r = desktop._result({**out, "pressed": len(a.keys), "results": shown}, c, "enter", a.keys)
    r.evidence = evidence or r.evidence
    return r


_CHANGED: dict[str, dict[str, Any]] = {
    "desktop_list_applications": {"execute": desktop._tool(_list_apps)},
    "desktop_launch_application": {
        "description": "이 PC 의 허용된 프로그램 하나를 새 창으로 연다. "
        + " ".join(f"{k}={a.about}" for k, a in APPS.items()),
        "args": LaunchArgs,
        "assess": _assess_launch,
    },
    "desktop_invoke_element": {"assess": _assess_invoke},
    "desktop_set_text": {"assess": _assess_text},
    "desktop_select_item": {"assess": _assess_select},
    "desktop_press_key": {"assess": _assess_key, "args": KeyArgs},
    "desktop_focus_window": {"assess": _assess_window},
    "desktop_close_window": {"assess": _assess_window},
}
TOOLS = [
    *(replace(t, **_CHANGED.get(t.name, {})) for t in desktop.TOOLS),
    Tool(
        "desktop_arrange_window",
        "비서가 연 창을 최대화, 최소화하거나 원래 크기로 되돌린다.",
        ArrangeArgs,
        desktop._tool(_arrange),
        "gui",
        "MEDIUM",
        assess=_assess_window,
    ),
    Tool(
        "desktop_enter_keys",
        "열어 둔 계산기의 단추를 적은 차례대로 하나씩 누른다. 여러 단추를 한 번에 부탁할 때 쓴다.",
        EnterArgs,
        desktop._tool(_enter),
        "gui",
        "MEDIUM",
    ),
]


# ── 마무리 ──────────────────────────────────────────────────


async def collect(task_id: str, before: dict[str, str], host: "HostClient") -> tuple[list[dict[str, Any]], list[str]]:
    """이번에 만들거나 고친 글 파일의 사본을 작업 결과로 남기고, 마지막 화면과 폴더를 기록한다."""
    root = folder(task_id)
    evidence, skipped, now = [], [], snapshot(root)
    fresh = [n for n, sha in now.items() if sha and before.get(n) != sha]
    for name in fresh[:MAX_EXPORT]:
        path = root / name
        if inside(str(path), root) is None:  # 밖을 가리키는 링크
            continue
        try:
            meta = {"made_in": "desktop", "windows": _known(path)}
            art = files.save(task_id, path.name, path.read_bytes(), meta=meta, overwrite=True)
        except (files.UnsafePath, OSError) as e:
            skipped.append(f"{name}: {e}")
            continue
        found = {"kind": "file", "name": art.name, "size": art.size, "sha256": art.sha256, "made_in": "desktop"}
        if path.suffix.lower() == ".hwpx":
            try:
                found["document"] = hwpx.summary(path)
            except (hwpx.NotHwpx, OSError):  # 읽히지 않는 문서는 완료 점검에서 떨어진다
                found["document"] = None
        if path.suffix.lower() == ".xlsx":
            try:
                found["workbook"] = xlsx.summary(path)
            except (xlsx.NotXlsx, OSError):
                found["workbook"] = None
        evidence.append(found)
    skipped += [f"{n}: 한 번에 {MAX_EXPORT}개까지만 남깁니다." for n in fresh[MAX_EXPORT:]]
    titles, written = None, 0
    if host.alive:
        try:
            s = await host.state(1_000_000)
            titles = [w["title"] for w in s["windows"]]
            sizes = [x.get("text_length", len(x.get("text", ""))) for x in s["elements"]]
            written = max([*sizes, *(w.get("characters", 0) for w in s["windows"])], default=0)
        except UiError:  # 읽지 못했으면 모른다고 남긴다
            titles = None
    given = {n.rpartition("/")[2]: sha for n, sha in before.items() if sha}
    evidence.append({"kind": "given", "names": list(given), "sha256": given})
    evidence.append(
        {
            "kind": "ui_final",
            "environment": "windows",
            "titles": titles,
            "written": written,
            "left": [n.rpartition("/")[2] for n, sha in now.items() if sha],
            "folders": [
                n.rpartition("/")[2] for n, sha in now.items() if not sha and n not in before and n not in PAPERS
            ],  # 문서의 자리는 프로그램이 만든다
            "at": now_iso(),
        }
    )
    return evidence, skipped
