"""대화에서 쓰는 도구. 기억을 다루고, 실제 작업은 사용자가 시작할 수 있게 제안만 한다."""

import re
from typing import Literal

from sqlalchemy import select

from app.agents.verifier import wanted_files
from app.core.policy import ALLOW, Decision
from app.db.models import Memory, Message
from app.db.session import get_setting, read
from app.memory import store
from app.tools.base import Args, Tool, ToolContext, ToolResult, fail
from app.tools.browser import normalize_domain

# 사용자가 직접 저장을 부탁했는지는 모델의 주장이 아니라 사용자의 글로 판단한다.
_ASKED = re.compile(r"기억해|기억하|기억 ?좀|외워|잊지 ?마|알아 ?둬|저장해|remember", re.I)


class RememberArgs(Args):
    content: str
    type: Literal["preference", "semantic", "episodic", "procedural"] = "semantic"


class SearchArgs(Args):
    query: str = ""


class ForgetArgs(Args):
    memory_id: str


class ProposeArgs(Args):
    title: str
    goal: str
    needs_web: bool = False
    needs_desktop: bool = False
    sites: list[str] = []


class AskArgs(Args):
    question: str


def _last_user_message(c: ToolContext) -> Message | None:
    with read() as s:
        return s.scalar(
            select(Message)
            .where(Message.conversation_id == c.conversation_id, Message.role == "user")
            .order_by(Message.created_at.desc())
            .limit(1)
        )


async def _remember(a: RememberArgs, c: ToolContext) -> ToolResult:
    msg = _last_user_message(c)
    asked = bool(msg and _ASKED.search(msg.content))
    with read() as s:
        if not asked and not get_setting(s, "memory_suggest", True):
            return fail("SUGGEST_OFF", "사용자가 기억 자동 제안을 꺼 두었습니다.")
    try:
        m = store.add(
            a.content,
            type=a.type,
            source_id=msg.id if msg else None,
            source_kind="message",
            origin="user" if asked else "inferred",
            confirmed=asked,
            confidence=100 if asked else 60,
        )
    except ValueError as e:
        return fail("NOT_SAVED", str(e))
    state = "저장했습니다." if m.confirmed else "기억 후보로 올렸습니다. 사용자가 확인해야 쓰입니다."
    return ToolResult(True, {"id": m.id, "content": m.content, "confirmed": m.confirmed, "message": state})


async def _search(a: SearchArgs, _c: ToolContext) -> ToolResult:
    found = [m for m in store.search(a.query, status="active", limit=store.MAX_RECALL) if m.confirmed]
    return ToolResult(True, {"memories": [{"id": m.id, "type": m.type, "content": m.content} for m in found]})


async def _assess_forget(a: ForgetArgs, _c: ToolContext) -> Decision:
    with read() as s:
        m = s.get(Memory, a.memory_id)
    if m is None:
        return ALLOW
    return Decision(
        "ask",
        "MEDIUM",
        "기억을 지우면 되돌릴 수 없습니다.",
        params={"memory_id": m.id, "content": m.content},
        summary={"title": "이 기억을 지울까요?", "target": m.content},
    )


async def _forget(a: ForgetArgs, _c: ToolContext) -> ToolResult:
    try:
        store.delete(a.memory_id)
    except KeyError:
        return fail("NOT_FOUND", "그런 기억이 없습니다.")
    return ToolResult(True, {"message": "기억을 지웠습니다."}, side_effect_status="done")


async def _propose(a: ProposeArgs, c: ToolContext) -> ToolResult:
    if not (a.needs_web or a.needs_desktop):
        return fail("NO_TOOL", "웹이나 가상 데스크톱이 필요 없는 일은 지금 대화에서 바로 답하세요.")
    said = _last_user_message(c)
    if said and (lost := [f for f in wanted_files(said.content) if f not in a.goal]):
        return fail("FILE_NAME", f"사용자가 말한 파일 이름을 바꾸지 말고 goal 에 그대로 적으세요: {', '.join(lost)}")
    try:
        sites = list(dict.fromkeys(normalize_domain(x) for x in a.sites))[:10]
    except ValueError as e:
        return fail("BAD_SITE", str(e))
    proposal = {
        "title": a.title[:100],
        "goal": a.goal[:4000],
        "capabilities": [k for k, on in (("web", a.needs_web), ("gui", a.needs_desktop)) if on],
        "domains": sites,
    }
    return ToolResult(True, {"message": "제안 카드를 보여 주었습니다. 시작은 사용자가 정합니다.", "proposal": proposal})


async def _ask(a: AskArgs, _c: ToolContext) -> ToolResult:
    return ToolResult(True, {"message": "사용자에게 물었습니다. 답은 아래에 이어집니다."}, needs_user=a.question[:1000])


CHAT_TOOLS = [
    Tool(
        "memory_remember",
        "사용자의 선호나 사실을 한 문장으로 기억한다. 사용자가 부탁하지 않은 내용은 후보로만 올라간다.",
        RememberArgs,
        _remember,
        "chat",
    ),
    Tool("memory_search", "저장된 기억을 찾는다. query 가 비어 있으면 최근 기억을 본다.", SearchArgs, _search, "chat"),
    Tool(
        "memory_forget",
        "memory_search 로 찾은 기억 하나를 지운다. 사용자 승인이 필요하다.",
        ForgetArgs,
        _forget,
        "chat",
        "MEDIUM",
        side_effect=True,
        assess=_assess_forget,
    ),
    Tool(
        "propose_task",
        "웹페이지를 열거나 파일을 만드는 일을 사용자에게 제안한다. "
        "웹 조사와 글 파일(.md .txt .csv .json) 만들기는 needs_web 하나로 된다. "
        "needs_desktop 은 사용자가 가상 데스크톱이나 그 안의 프로그램을 써 달라고 했을 때만 켠다. "
        "goal 에는 조사할 내용, 주소, 만들 파일 이름까지 빠짐없이 적는다. sites 에는 열어야 할 사이트를 적는다.",
        ProposeArgs,
        _propose,
        "chat",
    ),
]
WORK_TOOLS = [
    Tool("ask_user", "사용자의 답 없이는 더 진행할 수 없을 때만 한 가지를 묻는다.", AskArgs, _ask, "work"),
]
