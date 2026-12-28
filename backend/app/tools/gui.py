"""격리된 가상 데스크톱. 이 PC 의 화면·파일·네트워크와 이어지지 않은 컨테이너 안에서만 움직인다.

Claude 공식 computer_toolset_20260801 의 멤버 이름과 입력을 그대로 받는다.
"""

import asyncio
import base64
import hashlib
import io
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from PIL import Image, ImageDraw
from pydantic import Field

from app.core.config import get_config
from app.core.policy import Decision
from app.providers import outbound
from app.tools import files
from app.tools.base import Args, Tool, ToolContext, ToolResult, fail

IMAGE = "personal-agent-sandbox:7"
SCREEN = (1024, 768)
MAX_EXPORT = 10
EXPORT_LIMIT = 5 * 1024 * 1024

# 네트워크 없음, 읽기 전용, 권한 전부 제거, 일반 사용자, 이 PC 폴더 연결 없음. /tmp 는 컨테이너 안의 메모리 공간이다.
RUN_ARGS = (
    "--init --network none --read-only --cap-drop ALL --security-opt no-new-privileges --user 1000:1000 "
    "--memory 1g --memory-swap 1g --cpus 2 --pids-limit 400 --shm-size 256m "
    "--tmpfs /tmp:size=64m,mode=1777 --tmpfs /work:size=64m,uid=1000,gid=1000 "
    "--tmpfs /home/agent:size=256m,uid=1000,gid=1000 --label app=personal-agent"
).split()


Xdo = Callable[..., Awaitable[Any]]  # xdotool 에 줄 인자를 받아 마우스와 키보드를 움직인다


class SandboxError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


DOCKER_HELP = "가상 데스크톱을 쓰려면 Docker Desktop이 켜져 있어야 합니다. 켠 뒤 '이어서 하기'를 눌러 주세요."


async def docker(*args: str, stdin: bytes | None = None, timeout: float = 30) -> bytes:
    try:
        p = await asyncio.create_subprocess_exec(
            "docker",
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as e:
        raise SandboxError("SANDBOX_UNAVAILABLE", DOCKER_HELP) from e
    try:
        out, err = await asyncio.wait_for(p.communicate(stdin), timeout)
    except (TimeoutError, asyncio.CancelledError):
        p.kill()
        await p.wait()
        raise
    if p.returncode:
        msg = err.decode("utf-8", "replace")
        if "docker daemon" in msg or "dockerDesktop" in msg or "cannot connect" in msg.lower() or "pipe" in msg:
            raise SandboxError("SANDBOX_UNAVAILABLE", DOCKER_HELP)
        if "No such image" in msg or "pull access denied" in msg:
            raise SandboxError(
                "SANDBOX_IMAGE_MISSING", "가상 데스크톱이 준비되지 않았습니다. scripts\\setup.ps1 을 실행해 주세요."
            )
        raise SandboxError("SANDBOX_ERROR", f"가상 데스크톱 명령이 실패했습니다: {msg.strip()[:200]}")
    return out


def container_name(task_id: str) -> str:
    return f"pa-desktop-{task_id}"


def _owner() -> str:
    """이 비서의 데이터 폴더를 나타내는 표시. 자동 시험처럼 다른 폴더로 켠 비서와 컨테이너를 구별한다."""
    return hashlib.sha256(str(get_config().data_dir.resolve()).encode()).hexdigest()[:16]


_KEY = re.compile(r"[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*")
_KEYMAP = {
    "enter": "Return",
    "return": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "tab": "Tab",
    "space": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Page_Up",
    "page_up": "Page_Up",
    "pagedown": "Page_Down",
    "page_down": "Page_Down",
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "super": "super",
    "cmd": "super",
    "meta": "super",
    "win": "super",
}


def keyspec(text: str) -> str:
    if not _KEY.fullmatch(text):
        raise SandboxError("BAD_KEY", f"알 수 없는 키입니다: {text[:40]}")
    return "+".join(_KEYMAP.get(k.lower(), k) for k in text.split("+"))


@dataclass
class Desktop:
    task_id: str
    started: bool = False
    fresh: bool = False  # 이번에 새로 만든 데스크톱인지 (이어받은 것이 아닌지)

    @property
    def name(self) -> str:
        return container_name(self.task_id)

    async def start(self) -> None:
        if self.started:
            return
        running = await docker("ps", "-q", "--filter", f"name=^{self.name}$")
        if not running.strip():
            zone = f"TZ={get_config().app_timezone}"  # 파일 관리자가 보여 주는 시각을 사용자의 시각에 맞춘다
            await docker(
                "run",
                "-d",
                "--rm",
                "--name",
                self.name,
                "-e",
                zone,
                "--label",
                f"home={_owner()}",
                *RUN_ARGS,
                IMAGE,
                timeout=60,
            )
            self.fresh = True
        for _ in range(60):
            try:
                await docker("exec", self.name, "test", "-f", "/tmp/ready")  # noqa: S108 컨테이너 안 경로
                break
            except SandboxError as e:
                if e.code != "SANDBOX_ERROR":
                    raise
                await asyncio.sleep(0.25)
        else:
            raise SandboxError("SANDBOX_ERROR", "가상 데스크톱이 제때 켜지지 않았습니다.")
        self.started = True

    async def exec(self, *cmd: str, stdin: bytes | None = None, timeout: float = 30) -> bytes:
        flags = ["-i"] if stdin is not None else []
        return await docker("exec", *flags, self.name, *cmd, stdin=stdin, timeout=timeout)

    async def xdo(self, *cmd: str) -> bytes:
        return await self.exec("xdotool", *cmd)

    async def screenshot(self) -> bytes:
        png = await self.exec("maim", "--format=png", "--quality=6")
        with Image.open(io.BytesIO(png)) as im:
            if im.size != SCREEN:
                raise SandboxError("SCREEN_SIZE", f"화면 크기가 예상과 다릅니다: {im.size}")
        return png

    async def open_app(self, app: str) -> None:
        before = (await self._windows()) or set()
        await docker("exec", "-d", self.name, "open-app.sh", app)
        for _ in range(80):
            await asyncio.sleep(0.25)
            fresh = await self._windows() - before
            if fresh:
                await asyncio.sleep(0.6)
                win = sorted(fresh)[-1]
                await self.xdo("windowactivate", "--sync", win)
                return
        raise SandboxError("APP_FAILED", "프로그램 창이 열리지 않았습니다.")

    async def _windows(self) -> set[str]:
        """보이는 창. 작업 표시줄(tint2)은 뺀다. 막 켠 데스크톱에서는 늦게 떠서 방금 연 프로그램으로 보인다."""
        # 결과가 없으면 xdotool 이 실패로 끝나므로 sh 로 감싼다.
        find = "exec 2>/dev/null; xdotool search --onlyvisible --name .; echo -; xdotool search --class tint2; true"
        shown, _, bar = (await self.exec("sh", "-c", find)).decode().partition("-")
        return set(shown.split()) - set(bar.split())

    async def type_text(self, text: str, xdo: Xdo | None = None) -> None:
        xdo = xdo or self.xdo
        if text.isascii() and text.isprintable() and len(text) <= 60:
            await xdo("type", "--delay", "15", "--", text)
            return
        # 한글과 긴 글은 키보드 배열에 없는 글자가 있어 가상 데스크톱 안의 클립보드로 붙여 넣는다.
        # 줄바꿈과 탭도 그렇게 넣는다. 키로 보내면 글자가 아니라 단추를 누르고 초점을 옮기는 일이 된다.
        await self.exec("sh", "-c", "xclip -selection clipboard -i >/dev/null 2>&1", stdin=text.encode())
        await xdo("key", "--clearmodifiers", "ctrl+v")
        await asyncio.sleep(0.2)

    async def list_files(self, deep: bool = False) -> list[tuple[str, int]]:
        depth = "3" if deep else "1"
        out = await self.exec("find", "/work", "-maxdepth", depth, "-type", "f", "-printf", "%s\\t%P\\0")
        rows = [r.split("\t", 1) for r in out.decode("utf-8", "replace").split("\0") if r]
        return [(name, int(size)) for size, name in rows]

    async def hashes(self) -> dict[str, str]:
        out = await self.exec("find", "/work", "-maxdepth", "3", "-type", "f", "-exec", "sha256sum", "-z", "{}", "+")
        rows = [r.split("  ", 1) for r in out.decode("utf-8", "replace").split("\0") if r]
        return {path.removeprefix("/work/"): sha for sha, path in rows}

    async def read_file(self, name: str) -> bytes:
        return await self.exec("head", "-c", str(EXPORT_LIMIT + 1), "--", f"/work/{name}")

    async def stop(self) -> None:
        self.started = False
        try:
            await docker("rm", "-f", self.name, timeout=40)
        except (SandboxError, TimeoutError):
            pass


async def remove_orphans(keep: set[str]) -> int:
    """끝난 작업의 가상 데스크톱을 치운다. 이 비서가 만든 이름표가 붙은 것만 건드린다."""
    out = await docker("ps", "-a", "--filter", "label=app=personal-agent", "--format", '{{.Names}}|{{.Label "home"}}')
    found = [line.split("|") for line in out.decode().split()]
    # 주인 표시가 없는 것은 이 표시를 붙이기 전 판이 남긴 것이라 함께 치운다.
    gone = [n for n, home in found if home in ("", _owner()) and n not in {container_name(t) for t in keep}]
    if gone:
        await docker("rm", "-f", *gone, timeout=60)
    return len(gone)


async def export_files(desktop: Desktop, given: dict[str, str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """가상 데스크톱의 /work 파일을 검사한 뒤 작업 폴더로 꺼낸다.

    given 은 시작할 때 넣어 준 파일(경로 → SHA-256)이다. 있으면 하위 폴더까지 보고, 바뀌지 않은 것은 꺼내지 않는다.
    """
    evidence, skipped = [], []
    found = await desktop.list_files() if given is None else await desktop.list_files(deep=True)
    found = [f for f in found if not f[0].endswith("~") and not any(p.startswith(".") for p in f[0].split("/"))]
    if given:
        now = await desktop.hashes()
        found = [f for f in found if f[0] not in given or now.get(f[0]) != given[f[0]]]
    for name, _ in found[MAX_EXPORT:]:
        skipped.append(f"{name}: 한 번에 {MAX_EXPORT}개까지만 꺼냅니다.")
    taken: set[str] = set()
    for name, size in found[:MAX_EXPORT]:
        base = name.rpartition("/")[2]
        try:
            if base in taken:
                raise files.UnsafePath("다른 폴더에 같은 이름의 파일이 있어 하나만 꺼냈습니다.")
            if size > EXPORT_LIMIT:
                raise files.UnsafePath("파일이 5MB를 넘습니다.")
            data = await desktop.read_file(name)
            art = files.save(desktop.task_id, base, data, meta={"made_in": "desktop"}, overwrite=True)
        except files.UnsafePath as e:
            skipped.append(f"{name}: {e}")
            continue
        taken.add(base)
        evidence.append(
            {"kind": "file", "name": art.name, "size": art.size, "sha256": art.sha256, "made_in": "desktop"}
        )
    return evidence, skipped


# ── 도구 ────────────────────────────────────────────────────


class OpenAppArgs(Args):
    app: Literal["editor", "files", "calculator", "browser"]


class Empty(Args):
    pass


Point = tuple[int, int]


class ClickArgs(Args):
    coordinate: Point | None = None
    text: str | None = None


class DragArgs(Args):
    start_coordinate: Point
    coordinate: Point
    text: str | None = None


class MoveArgs(Args):
    coordinate: Point


class ScrollArgs(Args):
    scroll_direction: Literal["up", "down", "left", "right"]
    scroll_amount: int = Field(ge=1, le=30)
    coordinate: Point | None = None
    text: str | None = None


class TypeArgs(Args):
    text: str = Field(max_length=8000)


class KeyArgs(Args):
    text: str
    repeat: int = Field(default=1, ge=1, le=100)


class WaitArgs(Args):
    duration: float = Field(ge=0, le=300)


def _check(p: Point) -> tuple[str, str]:
    if not (0 <= p[0] < SCREEN[0] and 0 <= p[1] < SCREEN[1]):
        raise SandboxError("OUT_OF_SCREEN", f"화면({SCREEN[0]}×{SCREEN[1]}) 밖의 좌표입니다: {list(p)}")
    return str(p[0]), str(p[1])


async def picture(d: Desktop) -> bytes:
    """모델에게 보낼 화면 그림. 개인정보가 적힌 자리는 검게 칠한다. 확인하지 못하면 보내지 않는다.

    ponytail: 접근성으로 읽히는 글만 본다. 그림이나 캔버스에 그려진 글자는 알아보지 못한다. 가상 데스크톱에는 사용자가
    건넨 파일만 있어 그대로 두었다. 이 PC의 화면을 그림으로 보내려면 글자 인식을 더해야 한다(docs/adr/0008).
    """
    from app.tools.ui_driver import AtspiDriver, UiError

    ui = AtspiDriver(d)
    try:
        rows = await ui.texts()
        for _ in range(3):
            png = await d.screenshot()
            again = await ui.texts()
            if again == rows:
                break
            rows = again  # 찍는 사이에 화면이 바뀌었다. 가릴 자리가 어긋날 수 있어 다시 찍는다
        else:
            raise SandboxError("MASK_FAILED", "화면이 계속 바뀌어 개인정보를 가리지 못했습니다. 잠시 뒤 다시 보세요.")
    except UiError as e:
        raise SandboxError("MASK_FAILED", "화면에 개인정보가 있는지 확인하지 못해 그림을 보내지 않았습니다.") from e
    hide = [r["box"] for r in rows if r.get("secret") or outbound.private(r["text"])]
    if not hide:
        return png
    with Image.open(io.BytesIO(png)) as shot:
        im = shot.convert("RGB")
        pen = ImageDraw.Draw(im)
        for x, y, w, h in hide:
            pen.rectangle((x - 2, y - 2, x + w + 2, y + h + 2), fill="black")
        out = io.BytesIO()
        im.save(out, "PNG")
    return out.getvalue()


async def act(d: Desktop, name: str, a: Any, xdo: Xdo | None = None) -> ToolResult:
    """한 가지 동작. 작업 실행기와 사용자의 직접 조작이 같은 함수를 쓴다.

    작업 실행기는 판정한 화면에서만 움직이는 xdo 를 준다. 사용자의 직접 조작은 판정하지 않는다.
    """
    await d.start()
    xdo = xdo or d.xdo
    if name == "screenshot":
        png = await picture(d)
        return ToolResult(
            True, {"sha256": hashlib.sha256(png).hexdigest()}, image=(base64.b64encode(png).decode(), *SCREEN)
        )
    if name == "cursor_position":
        out = (await d.xdo("getmouselocation", "--shell")).decode()
        x, y = (int(v) for v in re.findall(r"[XY]=(\d+)", out)[:2])
        return ToolResult(True, {"x": x, "y": y})
    if name == "wait":
        await asyncio.sleep(min(a.duration, 10))
        return ToolResult(True)
    if name == "type":
        await d.type_text(a.text, xdo)
    elif name == "key":
        await xdo("key", "--clearmodifiers", "--repeat", str(a.repeat), "--delay", "40", keyspec(a.text))
    elif name == "mouse_move":
        await xdo("mousemove", "--sync", *_check(a.coordinate))
    else:
        held = keyspec(a.text) if a.text else ""
        cmd: list[str] = ["keydown", held] if held else []
        if name == "left_click_drag":
            cmd += [
                "mousemove",
                *_check(a.start_coordinate),
                "mousedown",
                "1",
                "sleep",
                "0.1",
                "mousemove",
                *_check(a.coordinate),
                "sleep",
                "0.1",
                "mouseup",
                "1",
            ]
        else:
            if a.coordinate:
                cmd += ["mousemove", *_check(a.coordinate)]
            if name == "scroll":
                button = {"up": "4", "down": "5", "left": "6", "right": "7"}[a.scroll_direction]
                cmd += ["click", "--repeat", str(a.scroll_amount), "--delay", "30", button]
            else:
                button, times = {
                    "left_click": ("1", "1"),
                    "right_click": ("3", "1"),
                    "double_click": ("1", "2"),
                    "triple_click": ("1", "3"),
                }[name]
                cmd += ["click", "--repeat", times, "--delay", "80", button]
        await xdo(*cmd, *(["keyup", held] if held else []))
    await asyncio.sleep(0.25)  # 화면이 바뀔 시간을 준다
    return ToolResult(True, side_effect_status="done")


def _member(name: str) -> Any:
    async def run(a: Any, c: ToolContext) -> ToolResult:
        try:
            if e := c.memo.get("error"):
                raise e  # 판정할 때 이미 화면과 맞지 않았다. 움직이지 않는다
            return await act(await c.backend.desktop(), name, a, c.memo["xdo"])
        except SandboxError as e:
            return _failed(e)

    return run


def _judge(name: str) -> Any:
    async def assess(a: Any, c: ToolContext) -> Decision:
        from app.tools import desktop  # 규칙은 글 방식과 함께 있다. 그 파일이 이 파일을 쓰므로 여기서 가져온다

        return await desktop.assess_vision(name, a, c)

    return assess


def _failed(e: SandboxError) -> ToolResult:
    waiting = e.message if e.code in ("SANDBOX_UNAVAILABLE", "SANDBOX_IMAGE_MISSING") else None
    return fail(e.code, e.message, needs_user=waiting)


async def _open_app(a: OpenAppArgs, c: ToolContext) -> ToolResult:
    try:
        if e := c.memo.get("error"):
            raise e
        d: Desktop = await c.backend.desktop()
        await d.open_app(a.app)
        shot = await act(d, "screenshot", None)
    except SandboxError as e:
        return _failed(e)
    return ToolResult(True, {"opened": a.app, "work_folder": "/work"}, image=shot.image, side_effect_status="done")


MEMBERS: dict[str, type[Args]] = {
    "screenshot": Empty,
    "cursor_position": Empty,
    "left_click": ClickArgs,
    "right_click": ClickArgs,
    "double_click": ClickArgs,
    "triple_click": ClickArgs,
    "left_click_drag": DragArgs,
    "mouse_move": MoveArgs,
    "scroll": ScrollArgs,
    "type": TypeArgs,
    "key": KeyArgs,
    "wait": WaitArgs,
}
DISABLED = ("zoom", "middle_click", "left_mouse_down", "left_mouse_up", "hold_key")

# 모델에는 멤버별 정의 대신 공식 도구 세트 하나를 보낸다.
TOOLSET = {"type": "computer_toolset_20260801", "configs": {n: {"enabled": False} for n in DISABLED}}

TOOLS = [
    Tool(
        "desktop_open_app",
        "가상 데스크톱에서 프로그램을 연다. editor=글 편집기, files=파일 관리자, "
        "calculator=계산기, browser=오프라인 브라우저. 결과로 화면을 함께 돌려준다. "
        "파일은 반드시 /work 폴더에 저장한다.",
        OpenAppArgs,
        _open_app,
        "gui",
        "MEDIUM",
        assess=_judge("desktop_open_app"),
    ),
    *(
        Tool(
            n,
            n,
            model,
            _member(n),
            "gui",
            "LOW" if n in ("screenshot", "cursor_position", "wait") else "MEDIUM",
            assess=_judge(n),
            toolset="computer",
        )
        for n, model in MEMBERS.items()
    ),
]


def enabled() -> bool:
    return get_config().enable_computer_use
