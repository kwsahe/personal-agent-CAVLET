"""작업마다 필요한 도구만 골라 준다."""

from typing import Any

from app.host.apps import APPS
from app.tools import browser, chat, desktop, files, gui, hancom, windows
from app.tools.base import Tool

GROUPS = [chat.CHAT_TOOLS, chat.WORK_TOOLS, files.TOOLS, browser.TOOLS, gui.TOOLS, desktop.TOOLS]
ALL = {t.name: t for group in GROUPS for t in group}


def for_task(
    kind: str, capabilities: list[str], desktop_mode: str | None = None, environment: str = "docker"
) -> dict[str, Tool]:
    if environment == "windows":  # 이름이 같은 도구라도 이 PC 에서는 위험 판정이 다르다
        documents = hancom.TOOLS if "hancom" in APPS else []
        return {t.name: t for t in [*chat.WORK_TOOLS, *windows.TOOLS, *documents] if t.capability in ("work", "gui")}
    allowed = {"chat"} if kind == "chat" else {"work", *capabilities}
    # 가상 데스크톱은 화면 그림으로 다루는 도구와 글로 다루는 도구를 섞어 주지 않는다. 글로 다룰 때는 문서도
    # 프로그램으로 만들어야 하므로 파일을 바로 쓰는 도구를 뺀다.
    hidden = [gui.TOOLS, files.TOOLS] if desktop_mode == "accessibility" else [desktop.TOOLS]
    skip = {t.name for group in hidden for t in group}
    return {n: t for n, t in ALL.items() if t.capability in allowed and n not in skip}


def definitions(tools: dict[str, Tool]) -> list[dict[str, Any]]:
    out = [t.definition() for t in tools.values() if t.toolset is None]
    if any(t.toolset for t in tools.values()):
        out.append(gui.TOOLSET)
    return out
