"""작업마다 필요한 도구만 골라 준다."""

import re
from typing import Any

from app.host.apps import APPS
from app.tools import browser, chat, desktop, excel, files, gui, hancom, windows
from app.tools.base import Tool

GROUPS = [chat.CHAT_TOOLS, chat.WORK_TOOLS, files.TOOLS, browser.TOOLS, gui.TOOLS, desktop.TOOLS]
ALL = {t.name: t for group in GROUPS for t in group}


# 통합 문서만 다루는 일에는 쓸 데가 없는 도구. Phase 5.4 본시험의 모델 호출 187번에서 한 번도 부르지 않았다.
# 대화상자를 읽고 답하는 것(refresh_state, invoke, set_text, select_item, press_key)은 늘 준다
_SPARE = {
    "desktop_get_active_window", "desktop_get_ui_tree", "desktop_find_element", "desktop_read_text", "desktop_scroll",
    "desktop_arrange_window", "desktop_enter_keys",
}  # fmt: skip
_OTHERS = re.compile(
    r"메모장|계산기|브라우저|크롬|chrome|사이트|웹|인터넷|https?:|한글 ?문서|한컴|\.hwpx?|탐색기|폴더"
    r"|\.(txt|md|csv|json)\b",
    re.I,
)


def _documents(goal: str) -> list[Tool]:
    """문서 프로그램의 도구. Excel 을 말한 일에는 Excel 의 것을, 나머지에는 한글의 것을 준다.

    도구마다 설명이 길어 둘 다 주면 부를 때마다 4천 토큰쯤 더 든다. 한 일에서 둘을 함께 쓰는 것은 Phase 5.6 이다.
    """
    sheets = "excel" in APPS and re.search(r"엑셀|excel|\.xlsx|스프레드\s?시트|통합 문서", goal, re.I)
    return excel.TOOLS if sheets else hancom.TOOLS if "hancom" in APPS else []


def for_task(
    kind: str, capabilities: list[str], desktop_mode: str | None = None, environment: str = "docker", goal: str = ""
) -> dict[str, Tool]:
    if environment == "windows":  # 이름이 같은 도구라도 이 PC 에서는 위험 판정이 다르다
        papers = _documents(goal)
        skip = _SPARE if papers is excel.TOOLS and not _OTHERS.search(goal) else set()
        every = [*chat.WORK_TOOLS, *windows.TOOLS, *papers]
        return {t.name: t for t in every if t.capability in ("work", "gui") and t.name not in skip}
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
