"""작업마다 필요한 도구만 골라 준다."""

from typing import Any

from app.tools import browser, chat, files, gui
from app.tools.base import Tool

ALL = {t.name: t for t in [*chat.CHAT_TOOLS, *chat.WORK_TOOLS, *files.TOOLS, *browser.TOOLS, *gui.TOOLS]}


def for_task(kind: str, capabilities: list[str]) -> dict[str, Tool]:
    allowed = {"chat"} if kind == "chat" else {"work", *capabilities}
    return {n: t for n, t in ALL.items() if t.capability in allowed}


def definitions(tools: dict[str, Tool]) -> list[dict[str, Any]]:
    out = [t.definition() for t in tools.values() if t.toolset is None]
    if any(t.toolset for t in tools.values()):
        out.append(gui.TOOLSET)
    return out
