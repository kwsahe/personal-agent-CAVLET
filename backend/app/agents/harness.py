"""작업 실행기. 모델은 제안만 하고, 검증·승인·실행·기록·판정은 모두 여기서 한다.

단계가 끝날 때마다 체크포인트를 저장하므로 언제 끊겨도 마지막 단계부터 이어 간다.
"""

import asyncio
import base64
import contextlib
import hashlib
import json
import random
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.agents import prompts, verifier
from app.agents.backend import ExecutionBackend, Runtime
from app.budget import gateway
from app.budget.guard import BudgetBlocked
from app.core import policy
from app.core.config import get_config
from app.core.events import emit, emit_in
from app.core.util import awake_seconds, now_iso, redact
from app.db.models import Approval, Artifact, Conversation, Memory, Message, Task, TaskStep, ToolRun
from app.db.session import get_setting, read, write
from app.memory import store
from app.providers import exaone_policy, outbound
from app.providers.base import ModelRequest, ProviderError
from app.providers.models import MODELS, label
from app.providers.router import Route, Router, Unavailable
from app.tools import desktop, files, gui, registry, windows
from app.tools.base import Tool, ToolContext, ToolResult, fail
from app.tools.browser import VIEW
from app.tools.ui_driver import UiError

SKIPPED = "Not executed: an earlier computer action in this turn failed."  # 공식 문서가 정한 문구
HISTORY = 12
MAX_RETRY = 2
MAX_SCHEMA_RETRY = 1  # 정해진 모양을 지키지 못한 응답도 요금이 든다. 한 번만 다시 부른다
# 무료 서버가 붐벼 거절하는 일은 잦다. 2026-12 실제 기록 881번 가운데 261번이고, 잇달아서는 많아야 8번이었다. 거절은
# 0.1초 만에 오고 오래 쉰다고 덜 거절당하지도 않았다. 그래서 2초부터 1.5배씩 늘리되 10초에서 멈추고, 모두 4분쯤 뒤에는
# 그만둔다. 여러 작업이 한꺼번에 다시 부르지 않게 무작위로 조금씩 어긋나게 한다(docs/adr/0009).
MAX_BUSY_RETRY, BUSY_WAIT, BUSY_WAIT_MOST = 24, 2.0, 10.0
REST_AFTER_BUSY = 60  # 끝까지 거절당하면 모든 작업이 쉬는 시간(초)
TRANSIENT = ("RATE_LIMIT", "BUSY", "CONNECTION", "TOKEN_COUNT_FAILED", "SERVER", "TIMEOUT")
# 글로 다루는 방식이 화면을 읽지 못하고 끝났을 때만 그림 방식을 권한다. 유료라 저절로 바꾸지 않는다(docs/adr/0008).
UNSEEN_LIMIT = 2
UNSEEN_HERE = "화면에 글로 읽히지 않는 부분이 있었습니다. 이런 프로그램은 이 PC에서 아직 다루지 못합니다."
TRY_PICTURE = (
    "화면에 글로 읽히지 않는 부분이 있었습니다. 화면을 그림으로 보는 방식(유료 Claude)으로 새로 맡겨 볼 수 있습니다."
)
TERMINAL = ("COMPLETED", "FAILED", "CANCELLED")
ACTIVE = ("PLANNING", "RUNNING", "VERIFYING")
TOOL_SECONDS = 180  # 도구 하나가 쓸 수 있는 시간

ACTION_LABEL = {
    "browser_open_url": "페이지 열기",
    "browser_get_text": "본문 읽기",
    "browser_get_elements": "버튼과 입력란 찾기",
    "browser_click": "누르기",
    "browser_fill": "입력하기",
    "browser_scroll": "화면 넘기기",
    "browser_screenshot": "화면 찍기",
    "browser_download": "파일 내려받기",
    "desktop_open_app": "프로그램 열기",
    "desktop_list_applications": "프로그램 목록 보기",
    "desktop_launch_application": "프로그램 열기",
    "desktop_get_active_window": "지금 창 확인",
    "desktop_get_ui_tree": "화면 요소 읽기",
    "desktop_find_element": "화면에서 찾기",
    "desktop_invoke_element": "누르기",
    "desktop_set_text": "글쓰기",
    "desktop_read_text": "화면의 글 읽기",
    "desktop_select_item": "고르기",
    "desktop_scroll": "화면 넘기기",
    "desktop_press_key": "키 누르기",
    "desktop_focus_window": "창 바꾸기",
    "desktop_close_window": "창 닫기",
    "desktop_refresh_state": "화면 다시 읽기",
    "desktop_arrange_window": "창 크기 바꾸기",
    "desktop_enter_keys": "계산기 단추 누르기",
    "hancom_read": "한글 문서 읽기",
    "hancom_write": "한글 문서에 글쓰기",
    "hancom_table": "한글 표 만들기",
    "hancom_edit": "한글 문서 고치기",
    "hancom_save": "한글 문서 저장",
    "hancom_open": "한글 문서 열기",
    "excel_read": "통합 문서 읽기",
    "excel_write": "칸에 값과 식 쓰기",
    "excel_format": "칸 꾸미기",
    "excel_sheet": "시트 다루기",
    "excel_rows": "줄과 열 넣고 지우기",
    "excel_copy": "복사해 붙여넣기",
    "excel_sort": "정렬하기",
    "excel_filter": "줄 거르기",
    "excel_condition": "조건부 서식 넣기",
    "excel_chart": "차트 만들기",
    "excel_save": "통합 문서 저장",
    "excel_open": "통합 문서 열기",
    "files_write": "파일 저장",
    "files_read": "파일 읽기",
    "memory_remember": "기억하기",
    "memory_search": "기억 찾기",
    "memory_forget": "기억 지우기",
    "propose_task": "작업 제안",
    "ask_user": "질문하기",
    "screenshot": "가상 화면 확인",
    "type": "글자 입력",
    "key": "키 누르기",
    "wait": "잠시 기다리기",
    "scroll": "화면 넘기기",
    "cursor_position": "커서 위치 확인",
    "mouse_move": "마우스 옮기기",
    "left_click_drag": "끌어서 옮기기",
}


def unseen(r: ToolResult) -> bool:
    """글(요소 목록)로는 화면을 알 수 없다는 신호. 찾는 요소가 없거나, 창은 있는데 읽히는 요소가 없다."""
    state = r.data.get("state") or r.data
    window = state.get("active_window") or {}
    empty = (
        bool(window) and state.get("elements") == [] and not {"paragraphs", "sheets"} & set(window)
    )  # 문서는 따로 읽는다
    return r.data.get("matches") == [] or empty


def retry_wait(e: ProviderError, n: int) -> float:
    """n 번째 다시 부르기 전에 쉴 시간(초). 서버가 알려 준 시간이 있으면 그보다 짧게 쉬지 않는다."""
    base = min(BUSY_WAIT * 1.5 ** (n - 1), BUSY_WAIT_MOST) if e.code == "BUSY" else 10.0 * 2 ** (n - 1)
    return max(e.retry_after or 0.0, base) * random.uniform(1.0, 1.3)  # noqa: S311 비밀 값이 아니다


@dataclass(eq=False)
class Stop(Exception):
    """작업을 멈추고 상태를 바꾼다."""

    status: str
    code: str | None = None
    detail: str = ""
    not_before: str | None = None


def _cells(args: dict[str, Any]) -> str:
    """Excel 도구가 다루는 자리. 여러 곳이면 첫 자리와 나머지의 수. 모양이 틀려 돌려보낸 입력도 온다."""
    lists = (args.get(k) for k in ("blocks", "changes", "parts"))
    many = next((x for x in lists if isinstance(x, list) and x), [args.get("to") or args])
    first = many[0] if isinstance(many[0], dict) else {}
    spot = " ".join(str(first[k]) for k in ("sheet", "range", "at") if first.get(k))
    return f"{spot} 외 {len(many) - 1}곳" if len(many) > 1 else spot


def describe(name: str, args: dict[str, Any], target: str = "") -> str:
    label = ACTION_LABEL.get(name, "누르기" if "click" in name else name)
    keys = ("application", "url", "name", "title", "app", "text", "keys")
    if name == "desktop_press_key":  # 승인을 받은 키의 target 은 저장할 파일 이름이다
        target = args.get("key", "")
    what = target or next((args[k] for k in keys if args.get(k) and isinstance(args[k], str)), "")
    if name.startswith("excel_") and not what:
        what = _cells(args)
    if not what and args.get("coordinate"):
        what = f"({args['coordinate'][0]}, {args['coordinate'][1]})"
    what = " ".join(str(what).split())
    return f"{label}: {what[:80]}" if what else label


def set_status(task_id: str, status: str, *, code: str | None = None, detail: str = "", **fields: Any) -> None:
    with write() as s:
        t = s.get_one(Task, task_id)
        if t.control == "CANCEL" and status not in (*TERMINAL, *ACTIVE):
            # 단계가 끝나는 순간 누른 취소다. 기다리는 상태로 덮으면 취소가 사라진다.
            # 계속 일하는 상태라면 control 을 남겨 실행기가 다음 확인 때 멈추게 한다.
            status, code, detail = "CANCELLED", None, "취소했습니다. 이미 한 일은 되돌리지 않습니다."
        elif status == "WAITING_APPROVAL":
            asked = select(Approval.id).where(Approval.task_id == task_id, Approval.status == "PENDING")
            if s.scalar(asked.limit(1)) is None:
                status, detail = "QUEUED", ""  # 상태를 바꾸기 전에 이미 답했다
        if status == "CANCELLED":
            policy.void(s, task_id)
        t.status, t.error_code, t.status_detail = status, code, redact(detail)
        for k, v in fields.items():
            setattr(t, k, v)
        if status in TERMINAL:
            t.finished_at, t.control = now_iso(), ""
        emit_in(s, task_id, "status", status=status, code=code, detail=detail)


def delete_screens(before: str | None = None) -> int:
    """끝난 작업의 화면 그림을 지운다. 하던 일은 이어서 할 때 그림이 필요하므로 남긴다."""
    n = 0
    with write() as s:
        alive = select(Task.id).where(Task.status.not_in(TERMINAL))
        q = select(Artifact).where(Artifact.kind == "screen", Artifact.task_id.not_in(alive))
        for a in s.scalars(q.where(Artifact.created_at < before) if before else q):
            try:
                (get_config().data_dir / a.rel_path).unlink(missing_ok=True)
            except OSError:  # 다른 프로그램이 열어 둔 그림은 기록을 남겨 다음에 다시 지운다
                continue
            s.delete(a)
            n += 1
    return n


def _written_call(text: str, tools: dict[str, Tool]) -> bool:
    """도구를 부르지 않고 {"name": "browser_open_url", …} 처럼 글로만 적었는지 본다."""
    body = re.sub(r"^```(?:json)?|```$|</?tool_call>", "", text.strip()).strip()
    try:
        data = json.loads(body)
    except ValueError:
        return False
    data = data[0] if isinstance(data, list) and data else data
    return isinstance(data, dict) and (data.get("name") or data.get("tool")) in tools


def _outdated(s: Session, m: Message) -> bool:
    """지우거나 고친 기억을 바탕으로 한 예전 답인지 본다."""
    used = [s.get(Memory, i) for i in m.meta.get("memory_ids", [])]
    return any(x is None or x.updated_at > m.created_at for x in used)


def call_limit(task: Task) -> int:
    """작업 하나에 모델을 부를 수 있는 횟수. 돈이 들지 않는 모델이 가상 데스크톱을 다룰 때만 넉넉하다(docs/adr/0012)."""
    cfg = get_config()
    picked = MODELS.get(task.model_choice)
    free = task.model_choice == "auto" or (picked is not None and not picked.paid)  # "자동"은 언제나 무료다
    if free and "gui" in task.capabilities and task.environment != "windows":
        return cfg.max_gui_model_calls
    return cfg.max_agent_model_calls


class Runner:
    def __init__(self, task: Task, router: Router, backend: ExecutionBackend, runtime: Runtime) -> None:
        cfg = get_config()
        self.task, self.router, self.backend, self.runtime = task, router, backend, runtime
        self.gui = "gui" in task.capabilities
        self.host = runtime.host  # 이 PC 를 다루는 작업에만 있다
        self.cp: dict[str, Any] = task.checkpoint or {}
        runtime.before = self.cp.get("before", {})
        self.tools = registry.for_task(
            task.kind, task.capabilities, self.cp.get("desktop_mode"), task.environment, task.goal
        )
        self.max_actions = cfg.max_gui_actions if self.gui else cfg.max_tool_actions
        self.max_seconds = cfg.max_gui_task_seconds if self.gui else cfg.max_task_seconds
        if self.host:
            self.max_actions, self.max_seconds = cfg.max_windows_actions, cfg.max_windows_task_seconds
        self.max_calls = call_limit(task)
        self.cap_usd = cfg.budget_gui_task_usd if self.gui else cfg.budget_task_usd
        self._t0 = awake_seconds()

    # ── 시작과 끝 ────────────────────────────────────────────

    async def run(self) -> None:
        """끝나거나 멈출 때까지 진행한다. 취소(CancelledError)는 일꾼이 처리한다."""
        try:
            if not self.cp:
                self._begin()
            while True:
                self._check_limits()
                if self.cp["pending"]:
                    await self._tool_step()
                elif self.cp["answer"] is not None:
                    if await self._finish():
                        return
                else:
                    await self._model_step()
        except Stop as e:
            if e.status == "FAILED" and self.by_text and self.cp.get("unseen", 0) >= UNSEEN_LIMIT:
                e.detail += f" {TRY_PICTURE if not self.host else UNSEEN_HERE}"
            self._save()
            if e.status == "FAILED":
                await self._collect()
                self._partial(e)
            set_status(self.task.id, e.status, code=e.code, detail=e.detail, not_before=e.not_before)
            if e.status == "FAILED":
                self._post_message(e.detail, failed=True)

    def _begin(self) -> None:
        t = self.task
        with read() as s:
            name = get_setting(s, "assistant_name", "Personal Agent")
        memories = [] if t.purpose == "dev" else store.recall(t.goal)  # 시험에는 사용자의 기억을 보내지 않는다
        messages: list[dict[str, Any]] = []
        if t.kind == "chat":
            messages += self._history()
            body = t.goal
        else:
            sites = ", ".join(t.domains) or "아직 없음 (열 때마다 사용자에게 승인을 묻는다)"
            body = f"[목표]\n{t.goal}"
            if "web" in t.capabilities:
                body += f"\n\n[허용된 사이트] {sites}"
        first = {"role": "user", "content": f"{prompts.context_block(memories, name)}\n\n{body}"}
        self.cp = {
            "messages": [*messages, first],
            "pending": [],
            "results": [],
            "notes": [],
            "answer": None,
            "model_calls": 0,
            "actions": 0,
            "recent": [],
            "evidence": [],
            "retries": 0,
            "verify_fails": 0,
            "memories": [{"id": m.id, "content": m.content} for m in memories],
            "last_url": None,
            "desktop": False,
            "desktop_mode": None,  # vision(화면 그림) 또는 accessibility(글). 처음 고른 모델로 정해지고 바뀌지 않는다
            "gui_failed": False,
            "practice": None,  # 연습 모드로 시작한 작업인지. 도중에 바뀌지 않는다
            "refused": 0,  # 공급자에게 거절당한 횟수
            "private": self._private_conversation(),  # 로그인한 사이트의 내용이 섞였는지
            "cuts": 0,  # 답이 잘린 횟수
            "schema_fails": 0,
        }
        if self.host:
            self.cp |= {"desktop_mode": "accessibility", "before": windows.snapshot(windows.folder(self.task.id))}
            self.runtime.before = self.cp["before"]
        if memories:
            emit(t.id, "memory_used", items=self.cp["memories"])
        self._save()

    def _history(self) -> list[dict[str, Any]]:
        """같은 대화의 최근 글. 지운 기억의 출처였던 글은 보내지 않는다."""
        with read() as s:
            rows = list(
                s.scalars(
                    select(Message)
                    .where(Message.conversation_id == self.task.conversation_id, Message.excluded.is_(False))
                    .order_by(Message.created_at.desc())
                    .limit(HISTORY + 1)
                )
            )
            rows = [m for m in reversed(rows) if m.meta.get("task_id") != self.task.id and not _outdated(s, m)]
        while rows and rows[0].role != "user":
            rows.pop(0)
        return [{"role": m.role, "content": m.content[:4000]} for m in rows]

    def _private_conversation(self) -> bool:
        """로그인한 사이트를 읽고 쓴 답이 있는 대화인지. 거기서 나온 말과 일은 K-EXAONE 에 맡기지 않는다."""
        with read() as s:
            q = select(Message.id).where(
                Message.conversation_id == self.task.conversation_id, Message.meta["private"].as_boolean()
            )
            return s.scalar(q.limit(1)) is not None

    def _forget_changed_memories(self) -> None:
        """하던 중에 지우거나 고친 기억을 앞서 보낸 글에서도 바꾼다.

        ponytail: 기억 문장 그대로 적힌 곳만 바꾼다. 모델이 풀어서 다시 쓴 말은 알아보지 못한다.
        """
        with read() as s:
            now = {m["id"]: s.get(Memory, m["id"]) for m in self.cp["memories"]}
        swaps = []
        for m in self.cp["memories"]:
            row = now[m["id"]]
            if row is None or row.content != m["content"]:
                new = row.content if row else "[지운 기억]"
                swaps.append((f"- {m['content']}\n", f"- {new}\n"))
                swaps.append((json.dumps(m["content"], ensure_ascii=False), json.dumps(new, ensure_ascii=False)))
        if not swaps:
            return

        def walk(o: Any) -> Any:
            if isinstance(o, str):
                for old, new in swaps:
                    o = o.replace(old, new)
                return o
            if isinstance(o, dict):
                return {k: walk(v) for k, v in o.items()}
            return [walk(v) for v in o] if isinstance(o, list) else o

        for m in self.cp["messages"]:
            m["content"] = walk(m["content"])
        self._drop_thoughts()  # 앞 글을 고치면 거기에 묶인 생각 기록은 더 쓸 수 없다
        self.cp["memories"] = [{"id": i, "content": row.content} for i, row in now.items() if row is not None]

    def _drop_thoughts(self) -> bool:
        """지난 생각 기록을 모두 뺀다. 확인된 일(도구 요청과 결과, 글)은 그대로 남는다. 뺀 것이 있으면 True."""
        found = False
        for m in self.cp["messages"]:
            if m["role"] == "assistant" and isinstance(m["content"], list):
                kept = [b for b in m["content"] if b["type"] not in ("thinking", "redacted_thinking", "reasoning")]
                found = found or len(kept) < len(m["content"])
                m["content"] = kept or [{"type": "text", "text": "(생략)"}]
        return found

    def _elapsed(self) -> int:
        return self.task.elapsed_ms + int((awake_seconds() - self._t0) * 1000)

    def _late(self) -> bool:
        return self._elapsed() > self.max_seconds * 1000

    def _save(self) -> None:
        with write() as s:
            t = s.get_one(Task, self.task.id)
            t.checkpoint = json.loads(json.dumps(self.cp, ensure_ascii=False))
            t.elapsed_ms = self._elapsed()

    def _check_limits(self) -> None:
        with read() as s:
            if get_setting(s, "emergency_stop", False):
                raise Stop("PAUSED_POLICY", "EMERGENCY_STOP", "비상 정지로 멈췄습니다.")
            control = s.get_one(Task, self.task.id).control
        if control == "CANCEL":
            raise Stop("CANCELLED", None, "취소했습니다. 이미 한 일은 되돌리지 않습니다.")
        if control == "PAUSE":
            with write() as s:
                s.get_one(Task, self.task.id).control = ""
            raise Stop("WAITING_USER", "USER_PAUSED", "잠시 멈췄습니다. '이어서 하기'를 누르면 계속합니다.")
        if self.host and self.host.paused:  # 모델이 생각하는 동안 사용자가 마우스나 키보드를 썼다
            raise Stop("WAITING_USER", "USER_INPUT", self.host.paused)
        # 다 쓴 답이 늦게 왔으면 점검까지는 마친다. 모델을 더 부르거나 새 행동을 하지는 않는다(docs/adr/0013).
        if self.cp["answer"] is None and self._late():
            raise Stop("FAILED", "LIMIT_TIME", f"제한 시간 {self.max_seconds // 60}분을 넘겨 멈췄습니다.")

    # ── 모델 단계 ────────────────────────────────────────────

    async def _model_step(self) -> None:
        cfg = get_config()
        if self.cp["model_calls"] >= self.max_calls:
            raise Stop("FAILED", "LIMIT_MODEL_CALLS", f"모델 호출 한도 {self.max_calls}번을 다 썼습니다.")
        left = self.max_calls - self.cp["model_calls"]
        if left == 1:
            self.cp["notes"].append(
                "[안내] 이번이 마지막 모델 호출입니다. 도구를 부르지 말고 지금까지 한 일로 답을 마무리하세요."
            )
        elif left == 2:
            self.cp["notes"].append(
                "[안내] 모델 호출이 2번 남았습니다. 꼭 필요한 저장만 하고 다음 차례에 답을 마무리하세요."
            )
        # 요소를 하나씩 누르는 방식은 행동을 빨리 쓴다. 얼마나 남았는지 알아야 묶거나 줄일 수 있다.
        if self.by_text and left > 1 and (acts := self.max_actions - self.cp["actions"]) <= 10:
            self.cp["notes"].append(f"[안내] 행동이 {acts}번 남았습니다. 저장에 쓸 행동을 남겨 두세요.")
        self._flush_notes()
        self._forget_changed_memories()
        route = self._pick()
        request = ModelRequest(
            model=route.model,
            system=prompts.CHAT
            if self.task.kind == "chat"
            else prompts.work(
                self.cp.get("desktop_mode"), self.task.environment, self.max_calls, self.task.id, self.tools
            ),
            messages=self._hydrate(self.cp["messages"]),
            tools=registry.definitions(self.tools),
            max_tokens=cfg.exaone_max_output_tokens if route.provider.restricted else self._output_room(),
            use=self.task.kind,
            effort=self.task.effort if self.task.effort in route.efforts else None,
            private=bool(self.cp.get("private")),
        )
        self.cp["model_calls"] += 1
        self._save()
        name = label(route.model)
        if self.host:
            self.host.model = name
            await self.host.tell("다음에 할 일을 생각하고 있습니다.")
        with write() as s:
            s.get_one(Task, self.task.id).model = name
            emit_in(
                s, self.task.id, "model_call", call=self.cp["model_calls"], limit=self.max_calls,
                model=name, reason=route.reason,
            )  # fmt: skip
        asked = awake_seconds()
        try:
            call_id, r = await gateway.invoke(
                route.provider,
                request,
                task_id=self.task.id,
                purpose=self.task.purpose,
                task_cap_usd=self.cap_usd,
                reason=route.reason,
            )
        except BudgetBlocked as e:
            self.cp["model_calls"] -= 1  # 실제로 부르지 않았다
            status = "PAUSED_POLICY" if e.code == "EMERGENCY_STOP" else "PAUSED_BUDGET"
            raise Stop(status, e.code, e.message) from e
        except ProviderError as e:
            self._t0 += awake_seconds() - asked  # 답을 받지 못한 시간은 일한 시간이 아니다
            if e.code == "HTTP_400" and self._drop_thoughts():
                # 지시문이나 도구가 바뀐 뒤 이어서 하면 예전 생각 기록 때문에 거절당한다. 그것만 빼고 다시 보낸다.
                self.cp["model_calls"] -= 1
                self._step("model", None, "FAILED", e.code)
                self._save()
                return
            raise self._provider_stop(route, e) from e
        self.cp["retries"] = 0
        self._step("model", call_id, "DONE", r.stop_reason)
        if r.stop_reason == "refusal":
            raise Stop("FAILED", "REFUSED", "모델이 이 요청은 도와드릴 수 없다고 답했습니다.")

        if r.stop_reason == "schema_enforcement_failed":
            # 요금은 들지만 믿을 수 없는 응답이다. 대화에 남기지 않고 도구 요청도 하나도 실행하지 않는다.
            self.cp["schema_fails"] = self.cp.get("schema_fails", 0) + 1
            emit(self.task.id, "action_failed", tool="model", code="SCHEMA_FAILED",
                 text="모델이 정해진 모양을 지키지 못해 그 응답을 버렸습니다.")  # fmt: skip
            if self.cp["schema_fails"] > MAX_SCHEMA_RETRY:
                self.cp["schema_fails"] = 0
                raise Stop(
                    "WAITING_USER", "SCHEMA_FAILED",
                    "모델이 정해진 모양의 답을 만들지 못했습니다. 다른 모델을 고르거나 이어서 하기를 눌러 주세요.",
                )  # fmt: skip
            self._save()
            return

        uses = r.tool_uses
        cut = r.stop_reason not in ("end_turn", "stop_sequence", "tool_use")
        self.cp["cuts"] = self.cp.get("cuts", 0) + (r.stop_reason == "max_tokens")
        if r.content:
            self.cp["messages"].append({"role": "assistant", "content": r.content})
        if uses:
            # 도구를 쓰려고 멈춘 응답만 실행한다. 잘렸거나 모르는 까닭으로 멈췄으면 내용이 불완전할 수 있다.
            self.cp["pending"] = [{**b, "_cut": r.stop_reason != "tool_use"} for b in uses]
            self.cp["results"] = []
            self.cp["gui_failed"] = False
        elif _written_call(r.text, self.tools):
            # 글로 적은 JSON 은 도구 요청이 아니다. 실행하지 않고 제대로 요청하게 한다.
            self.cp["notes"].append("도구 이름과 입력을 글로 적으면 실행되지 않습니다. 도구 호출 기능으로 요청하세요.")
        elif cut or not r.text:
            # 생각하다 잘린 것은 일이 끝난 것이 아니다. 잘린 생각은 남지 않으니 무엇을 할지 알린다.
            self.cp["notes"].append(
                "답이 길어 도중에 잘렸습니다. 생각을 짧게 하고 하던 일을 이어서 하세요. "
                "일이 모두 끝났으면 결과만 짧게 적으세요."
                if r.stop_reason == "max_tokens"
                else "답이 끊겼거나 비어 있습니다. 더 짧게, 결과를 글로 마무리해 주세요."
            )
        else:
            self.cp["answer"] = r.text
        self._save()

    def _output_room(self) -> int:
        """생각도 출력 한도에 들어간다. 처음부터 크게 잡지 않고, 답이 잘릴 때마다 두 배씩 늘린다.

        늘린 것은 그 작업이 끝날 때까지 둔다. 도로 줄이면 비슷한 길이의 생각이 또 잘려 호출을 버린다.
        """
        cfg = get_config()
        steps = int(self.cp.get("cuts", 0)) + (self.task.effort == "high")
        return min(cfg.max_output_tokens << steps, max(cfg.max_output_tokens, cfg.max_output_tokens_retry))

    def _pick(self) -> Route:
        practice = self.cp.get("practice")
        try:
            # 방식을 적어 두기 전(2026-12 이전)에 데스크톱을 켠 작업은 화면 그림으로 하던 일이다.
            mode = self.cp.get("desktop_mode") or ("vision" if self.cp.get("desktop") else None)
            route = self.router.pick(self.task, self.cp["messages"], mode)
            if practice is False and route.practice:
                raise Unavailable("MODEL_UNAVAILABLE", "이 작업을 하던 AI 모델의 연결이 꺼졌습니다.")
        except Unavailable as e:
            if e.code == "COOLDOWN":  # 쉬는 시간이 정해져 있다. 끝나면 저절로 이어 간다
                raise Stop("RETRY_WAIT", e.code, e.message, exaone_policy.state()["cooldown_until"]) from e
            raise Stop("PAUSED_POLICY", e.code, f"{e.message} 해결한 뒤 '이어서 하기'를 눌러 주세요.") from e
        self.cp["practice"] = route.practice
        if self.gui and mode is None:
            self.cp["desktop_mode"] = route.desktop_mode
            self.tools = registry.for_task(self.task.kind, self.task.capabilities, route.desktop_mode)
        return route

    @property
    def by_text(self) -> bool:
        """가상 데스크톱을 글로 다루는 작업인지."""
        return self.cp.get("desktop_mode") == "accessibility"

    def _provider_stop(self, route: Route, e: ProviderError) -> Stop:
        self._step("model", None, "FAILED", e.code)
        if e.billing != "none":
            return Stop(
                "WAITING_USER",
                "MODEL_CALL_UNCERTAIN",
                f"{e.message} 비용이 나갔는지 알 수 없어 자동으로 다시 부르지 않았습니다. "
                "계속하려면 '이어서 하기'를 눌러 주세요.",
            )
        self.cp["model_calls"] -= 1
        self.cp["refused"] = self.cp.get("refused", 0) + 1
        if e.code in TRANSIENT:
            most = MAX_BUSY_RETRY if e.code == "BUSY" else MAX_RETRY
            if self.cp["retries"] < most:
                self.cp["retries"] += 1
                n = self.cp["retries"]
                wait = retry_wait(e, n)
                return Stop("RETRY_WAIT", e.code, f"{e.message} 약 {wait:.0f}초 뒤 다시 해 봅니다({n}/{most}).",
                            now_iso(wait))  # fmt: skip
            self.cp["retries"] = 0
            if e.code == "BUSY":  # 잇달아 거절당했다. 다른 작업도 잠깐 쉬게 한다
                exaone_policy.rest(REST_AFTER_BUSY)
            return Stop(
                "WAITING_USER", e.code,
                f"{e.message} {most}번 다시 해도 풀리지 않았습니다. 잠시 뒤 이어서 하거나 다른 모델을 골라 주세요.",
            )  # fmt: skip
        if e.code == "EMERGENCY_STOP":
            return Stop("PAUSED_POLICY", e.code, "비상 정지로 멈췄습니다.")
        if e.code == "AUTH":
            return Stop("PAUSED_POLICY", e.code, f"{label(route.model)}의 API 키를 확인해 주세요.")
        if route.provider.restricted:
            # 개인정보나 이용 조건 때문에 보내지 않은 것이다. 사용자가 모델을 바꾸거나 고치면 이어 갈 수 있다.
            return Stop("WAITING_USER", e.code, f"{e.message} 다른 모델을 고르거나 내용을 바꿔 주세요.")
        return Stop("FAILED", e.code, e.message)

    def _flush_notes(self) -> None:
        """사용자의 추가 글과 안내를 새 사용자 메시지로 붙인다. 이전 기록은 고치지 않는다."""
        if not self.cp["notes"]:
            return
        blocks = [{"type": "text", "text": n} for n in self.cp["notes"]]
        last = self.cp["messages"][-1]
        # 아직 보내지 않은 도구 결과가 마지막이면 같은 메시지 뒤에 이어 붙인다.
        if last["role"] == "user" and isinstance(last["content"], list):
            last["content"] += blocks
        else:
            self.cp["messages"].append({"role": "user", "content": blocks})
        self.cp["notes"] = []

    def _hydrate(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """저장해 둔 화면 파일을 보낼 때만 채운다."""

        def walk(o: Any) -> Any:
            if isinstance(o, dict):
                if o.get("type") == "image" and "_file" in o:
                    data = (get_config().data_dir / o["_file"]).read_bytes()
                    src = {"type": "base64", "media_type": "image/png", "data": base64.b64encode(data).decode()}
                    return {"type": "image", "source": src, "_size": o["_size"]}
                return {k: walk(v) for k, v in o.items()}
            return [walk(v) for v in o] if isinstance(o, list) else o

        return [walk(m) for m in messages]

    # ── 도구 단계 ────────────────────────────────────────────

    async def _tool_step(self) -> None:
        if self.task.status != "RUNNING":
            self.task.status = "RUNNING"
            set_status(self.task.id, "RUNNING")
        block = self.cp["pending"][0]
        name, args = block["name"], block.get("input") or {}
        tool = self.tools.get(name)
        ctx = ToolContext(
            self.task.id, self.task.conversation_id, self.task.domains, self.runtime,
            turn=self.cp["model_calls"], last=len(self.cp["pending"]) == 1,
        )  # fmt: skip

        result: ToolResult | None = None
        parsed: Any = None
        looked = self.host.looking if self.host else 0
        if block.get("_cut"):
            result = fail("TRUNCATED", "요청이 길어 잘렸습니다. 실행하지 않았습니다. 더 짧게 나눠 다시 요청하세요.")
        elif block.get("_broken"):
            result = fail("BAD_INPUT", "도구 입력이 올바른 JSON이 아니어서 실행하지 않았습니다. 다시 요청하세요.")
        elif tool is None or bool(block.get("toolset_name")) != bool(tool.toolset):
            result = fail("UNKNOWN_TOOL", f"쓸 수 없는 도구입니다: {name}")
        elif tool.toolset and self.cp["gui_failed"]:
            result = fail("SKIPPED", SKIPPED)
        elif self.by_text and tool.capability == "gui" and tool.risk_level != "LOW" and self.cp["gui_failed"]:
            result = fail(
                "SKIPPED",
                "앞의 행동이 되지 않았거나 그사이 화면이 달라져 하지 않았습니다. 지금 화면을 보고 다시 정하세요.",
            )
        elif (broken := self._interrupted(block["id"], tool)) is not None:
            result = broken
        else:
            try:
                parsed = tool.args.model_validate(args)
            except ValidationError as e:
                problems = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
                result = fail("BAD_INPUT", f"입력이 올바르지 않습니다: {problems}")

        if result is None and tool is not None:
            try:
                # 멈춘 페이지는 답을 주지 않는다. 일꾼이 하나라 여기서 끊지 않으면 모든 일이 멈춘다.
                result = await asyncio.wait_for(self._authorize_and_run(block, tool, parsed, ctx), TOOL_SECONDS)
            except Stop:
                raise
            except TimeoutError:
                late = fail("TOOL_TIMEOUT", f"{TOOL_SECONDS}초 안에 끝나지 않아 멈췄습니다. 다른 방법을 쓰세요.")
                result = self._interrupted(block["id"], tool) or late
                if tool.capability == "web":
                    await self.runtime.suspend()
            except Exception as e:  # 실행 전 판정에서 난 오류. 실행 중 오류는 안에서 따로 다룬다
                result = fail("TOOL_ERROR", f"도구를 준비하다 오류가 났습니다: {type(e).__name__}: {str(e)[:200]}")
        assert result is not None
        if self.host:
            self.cp["looked_ms"] = self.cp.get("looked_ms", 0) + self.host.looking - looked
        if tool and tool.capability == "gui" and result.image:  # 모델이 본 그림이 실제로 어떤 창이었는지 남긴다
            result.evidence += await desktop.seen(await self.runtime.desktop())
        self._record(block, tool, result)
        if tool and tool.capability in ("web", "gui"):
            await self._after_screen_action(tool, result)
        if result.side_effect_status == "unknown":
            raise Stop(
                "WAITING_USER",
                "SIDE_EFFECT_UNKNOWN",
                f"'{describe(name, args)}' 도중 끊겨서 실제로 처리됐는지 알 수 없습니다. "
                "직접 확인한 뒤 '이어서 하기'를 눌러 주세요. 자동으로 다시 실행하지 않습니다.",
            )
        if result.needs_user:
            raise Stop("WAITING_USER", result.error_code or "QUESTION", result.needs_user)
        self._detect_loop(name, args, result)

    async def _authorize_and_run(self, block: dict[str, Any], tool: Tool, parsed: Any, ctx: ToolContext) -> ToolResult:
        if self.cp["actions"] >= self.max_actions:
            raise Stop("FAILED", "LIMIT_ACTIONS", f"행동 한도 {self.max_actions}번을 다 썼습니다.")
        await self._restore_page(tool)
        d = await tool.assess(parsed, ctx)
        if d.action == "block":
            emit(self.task.id, "blocked", tool=tool.name, code=d.code, reason=d.reason)
            return self._refused(tool, parsed, d.code, d.reason)
        if d.action == "ask":
            state = policy.lookup(self.task.id, tool.name, d.params)
            if state == "REJECTED":
                return self._refused(
                    tool, parsed, "USER_REJECTED", "사용자가 허락하지 않았습니다. 같은 요청을 되풀이하지 마세요."
                )
            if state != "APPROVED":
                if state != "PENDING":
                    policy.request(self.task.id, tool.name, d)
                raise Stop("WAITING_APPROVAL", None, d.summary.get("title", "승인이 필요합니다."))
            if domain := d.params.get("allow_domain"):
                ctx.domains = self._allow_domain(domain)
                # 사이트 허락과 동작 허락은 따로다. 허락된 사이트에서 동작의 의미를 다시 판정한다.
                return await self._authorize_and_run(block, tool, parsed, ctx)

        self.cp["actions"] += 1
        text = describe(tool.name, block.get("input") or {}, d.summary.get("target", "") if self.by_text else "")
        with write() as s:
            s.add(
                ToolRun(
                    task_id=self.task.id,
                    tool_use_id=block["id"],
                    tool=tool.name,
                    args=json.loads(redact(json.dumps(block.get("input") or {}, ensure_ascii=False))),
                )
            )
            emit_in(
                s, self.task.id, "action", tool=tool.name, text=text, count=self.cp["actions"], limit=self.max_actions,
            )  # fmt: skip
        self._save()
        if self.host:
            program = ctx.memo.get("look", {}).get("application")
            await self.host.tell(f"{program}에서 {text}" if program else text)
        before = list(self.host.hand) if self.host else []
        try:
            return await tool.execute(parsed, ctx)
        except Exception as e:  # 도구 하나의 오류가 작업 전체를 죽이지 않게 한다
            unknown = "unknown" if tool.side_effect else "none"
            return fail("TOOL_ERROR", f"도구 오류: {type(e).__name__}: {str(e)[:200]}", side_effect_status=unknown)
        finally:
            if self.host:  # 모델에는 알리지 않고 기록에만 남긴다
                was = self.cp.get("hand", [0, 0])
                self.cp["hand"] = [n + b - a for n, a, b in zip(was, before, self.host.hand, strict=True)]

    def _refused(self, tool: Tool, parsed: Any, code: str, reason: str) -> ToolResult:
        r = fail(code, reason)
        if self.by_text:  # 요소 번호만 바꿔 막힌 일을 되풀이하는 것을 알아본다
            args = {k: v for k, v in parsed.model_dump().items() if not k.endswith("_id")}
            r.signature = f"{code}:{reason}:{json.dumps(args, ensure_ascii=False, sort_keys=True)}"
        return r

    def _interrupted(self, tool_use_id: str, tool: Tool) -> ToolResult | None:
        """이전 실행이 이 도구를 실행하던 중 끊겼는지 본다. 읽기 도구는 그냥 다시 실행한다."""
        with read() as s:
            run = s.scalar(
                select(ToolRun).where(
                    ToolRun.task_id == self.task.id,
                    ToolRun.tool_use_id == tool_use_id,
                    # 끝났다고 적혀 있어도 체크포인트를 쓰기 전에 꺼졌을 수 있다.
                    or_(ToolRun.status.in_(("STARTED", "DONE")), ToolRun.side_effect_status == "unknown"),
                )
            )
        if run is None:
            return None
        if tool.side_effect:
            return fail(
                "INTERRUPTED",
                "실행 중 프로그램이 꺼져 결과를 알 수 없습니다. 다시 실행하지 말고 먼저 상태를 확인하세요.",
                side_effect_status="unknown",
            )
        if tool.toolset:
            return fail("INTERRUPTED", "실행 중 끊겼습니다. screenshot 으로 지금 화면을 먼저 확인하세요.")
        if self.by_text and tool.capability == "gui" and tool.risk_level != "LOW":
            return fail("INTERRUPTED", "실행 중 끊겼습니다. desktop_refresh_state 로 지금 화면을 먼저 확인하세요.")
        if run.status == "STARTED":
            with write() as s:
                s.get_one(ToolRun, run.id).status = "FAILED"
        return None

    async def _restore_page(self, tool: Tool) -> None:
        """브라우저를 새로 켠 경우 마지막으로 보던 페이지를 다시 연다."""
        if tool.capability != "web" or tool.name == "browser_open_url" or not self.cp["last_url"]:
            return
        b = await self.runtime.browser()
        if b.page is None or b.page.is_closed():
            open_tool = self.tools["browser_open_url"]
            ctx = ToolContext(self.task.id, self.task.conversation_id, self.task.domains, self.runtime)
            args = open_tool.args.model_validate({"url": self.cp["last_url"]})
            if (await open_tool.assess(args, ctx)).action == "allow":  # 승인이 필요한 주소를 몰래 다시 열지 않는다
                await open_tool.execute(args, ctx)

    def _allow_domain(self, domain: str) -> list[str]:
        with write() as s:
            t = s.get_one(Task, self.task.id)
            if domain not in t.domains:
                t.domains = [*t.domains, domain]
            self.task.domains = t.domains
            return t.domains

    def _record(self, block: dict[str, Any], tool: Tool | None, r: ToolResult) -> None:
        """결과를 기록하고 모델에 돌려줄 블록을 만든다. 모든 도구 요청에는 반드시 결과가 하나 있다."""
        with write() as s:
            run = s.scalar(
                select(ToolRun)
                .where(ToolRun.task_id == self.task.id, ToolRun.tool_use_id == block["id"])
                .order_by(ToolRun.created_at.desc())
            )
            if run is None:
                run = ToolRun(
                    task_id=self.task.id, tool_use_id=block["id"], tool=block["name"], args={}, status="DENIED"
                )
                s.add(run)
            else:
                run.status = "DONE" if r.ok else "FAILED"
            run.error_code, run.side_effect_status = r.error_code, r.side_effect_status
            self.cp["last_error"] = "" if r.ok else r.data.get("message", "")
            run.result = json.loads(redact(json.dumps(r.as_dict(), ensure_ascii=False)))
            s.flush()
            if not r.ok:
                emit_in(s, self.task.id, "action_failed", tool=block["name"], code=r.error_code,
                        text=r.data.get("message", ""))  # fmt: skip
        self._step("tool", run.id, run.status, describe(block["name"], block.get("input") or {}))

        if r.ok and r.data.get("proposal"):
            self.cp["proposal"] = r.data["proposal"]
        if r.ok and block["name"] == "memory_remember":
            self.cp["memories"].append({"id": r.data["id"], "content": r.data["content"]})
        if r.ok and block["name"] == "memory_search":
            known = {m["id"] for m in self.cp["memories"]}
            found = [m for m in r.data["memories"] if m["id"] not in known]
            self.cp["memories"] += [{"id": m["id"], "content": m["content"]} for m in found]
        if r.ok and tool and tool.capability == "web" and r.data.get("url"):
            self.cp["last_url"] = r.data["url"]
        self.cp["evidence"] += r.evidence
        if self.by_text and unseen(r):
            self.cp["unseen"] = self.cp.get("unseen", 0) + 1

        content: list[dict[str, Any]] = []
        if tool and tool.toolset:
            # 공식 형식: 화면만 그림으로, 나머지는 짧은 글로 답한다.
            if not r.ok:
                content.append({"type": "text", "text": r.data.get("message", "failed")})
            elif r.image is None:
                content.append({"type": "text", "text": json.dumps(r.data) if r.data else "OK"})
        else:
            code = {"error_code": r.error_code} if r.error_code else {}
            body = json.dumps({"ok": r.ok, **code, **r.data}, ensure_ascii=False)
            content.append({"type": "text", "text": redact(body)})
        if r.image:
            content.append(self._store_screen(base64.b64decode(r.image[0]), "png", r.image[1:]))
        out = {"type": "tool_result", "tool_use_id": block["id"], "content": content, "is_error": not r.ok}
        if block.get("toolset_name"):
            out["toolset_name"] = block["toolset_name"]
        if not self.cp.get("private"):
            self.cp["private"] = outbound.signed_in_site([out]) is not None
        self.cp["results"].append(out)
        self.cp["pending"].pop(0)
        if not self.cp["pending"]:
            self.cp["messages"].append({"role": "user", "content": self.cp["results"]})
            self.cp["results"] = []
        self._save()

    async def _after_screen_action(self, tool: Tool, r: ToolResult) -> None:
        """사용자에게 보여 줄 지금 화면을 남긴다. 모델에는 보내지 않는다."""
        if tool.capability == "gui" and not r.ok:
            self.cp["gui_failed"] = True
        b, d = self.runtime._browser, self.runtime._desktop
        if d and d.fresh:
            d.fresh = False
            if self.cp["desktop"]:
                self.cp["notes"].append("[안내] 가상 데스크톱이 새로 켜졌습니다. 이전에 열어 둔 창과 파일은 없습니다.")
            self.cp["desktop"] = True
        if not r.ok or r.image or (self.by_text and tool.capability == "gui" and tool.risk_level == "LOW"):
            return
        if tool.name in ("browser_get_text", "browser_get_elements"):
            return
        with contextlib.suppress(Exception):  # 미리보기 실패가 작업을 막지는 않는다
            if tool.capability == "web" and b and b.page and b.page.url.startswith("http"):
                self._store_screen(await b.screenshot(), "jpg", VIEW)
            elif tool.capability == "gui" and d and d.started:
                self._store_screen(await d.screenshot(), "png", gui.SCREEN)
            elif tool.capability == "gui" and self.host and (shot := await self.host.capture()):
                self._store_screen(shot[0], "png", shot[1])

    def _store_screen(self, data: bytes, ext: str, size: tuple[int, ...]) -> dict[str, Any]:
        digest = hashlib.sha256(data).hexdigest()
        rel = f"screens/{self.task.id}/{digest[:24]}.{ext}"
        path = get_config().data_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        with write() as s:
            a = s.scalar(select(Artifact).where(Artifact.rel_path == rel))
            if a is None:
                a = Artifact(
                    task_id=self.task.id, kind="screen", name=path.name, rel_path=rel, size=len(data), sha256=digest,
                    mime="image/png" if ext == "png" else "image/jpeg", meta={"size": list(size)},
                )  # fmt: skip
                s.add(a)
                s.flush()
            emit_in(s, self.task.id, "screen", artifact_id=a.id, width=size[0], height=size[1])
        return {"type": "image", "_file": rel, "_size": list(size)}

    def _detect_loop(self, name: str, args: dict[str, Any], r: ToolResult) -> None:
        # 가상 데스크톱의 요소 번호는 볼 때마다 달라진다. 도구가 준 값으로 실제로 같은 일인지 본다.
        same = [name, r.signature] if r.signature else [name, args, r.data, r.error_code]
        body = json.dumps(same, ensure_ascii=False, sort_keys=True, default=str)
        recent = self.cp["recent"] = [*self.cp["recent"], hashlib.sha256(body.encode()).hexdigest()[:16]][-8:]
        if (len(recent) >= 4 and len(set(recent[-4:])) == 1) or (len(recent) == 8 and len(set(recent)) <= 2):
            raise Stop("FAILED", "LOOP_DETECTED", "같은 행동이 되풀이되고 진전이 없어 멈췄습니다.")

    def _step(self, kind: str, ref: str | None, status: str, summary: str) -> None:
        with write() as s:
            q = select(func.coalesce(func.max(TaskStep.idx), 0)).where(TaskStep.task_id == self.task.id)
            idx = int(s.scalar(q) or 0) + 1
            s.add(TaskStep(task_id=self.task.id, idx=idx, kind=kind, ref_id=ref, status=status, summary=summary))

    # ── 마무리 ──────────────────────────────────────────────

    async def _collect(self) -> None:
        """가상 데스크톱에 저장된 파일을 꺼낸다. 이 PC 에서는 시험 폴더에서 새로 생긴 파일의 사본을 남긴다."""
        if self.host:
            evidence, skipped = await windows.collect(self.task.id, self.runtime.before, self.host)
            self.cp["evidence"] += evidence
            for text in skipped:
                emit(self.task.id, "action_failed", tool="export", code="EXPORT_SKIPPED", text=text)
            return
        if not (self.gui and self.cp["desktop"]):
            return
        d = await self.runtime.desktop()
        try:
            await d.start()  # 프로그램을 다시 켠 뒤라면 켜져 있던 데스크톱을 이어받는다
            given = await desktop.given_files(d)
            evidence, skipped = await gui.export_files(d, given)
            shas = {path.rpartition("/")[2]: sha for path, sha in given.items()}
            evidence += [{"kind": "given", "names": list(shas), "sha256": shas}, await desktop.final_windows(d)]
        except (gui.SandboxError, UiError, TimeoutError) as e:
            emit(self.task.id, "action_failed", tool="export", code="EXPORT_FAILED", text=str(e))
            return
        self.cp["evidence"] += evidence
        for text in skipped:
            emit(self.task.id, "action_failed", tool="export", code="EXPORT_SKIPPED", text=text)

    async def _finish(self) -> bool:
        """점검을 통과해 끝났으면 True."""
        t, answer = self.task, self.cp["answer"]
        if t.kind == "chat":
            self._post_message(answer)
            set_status(t.id, "COMPLETED", result={"text": answer})
            return True
        set_status(t.id, "VERIFYING")
        await self._collect()
        manifest = self.backend.artifact_manifest(t.id)
        checks = verifier.verify(t.goal, t.capabilities, answer, self.cp["evidence"], manifest)
        bad = [c for c in checks if not c["ok"]]
        emit(t.id, "verified", checks=checks, ok=not bad)
        if bad:
            reason = " / ".join(f"{c['name']}: {c['detail']}" for c in bad)
            late = not self.cp["verify_fails"] and self._late()  # 다시 맡길 시간이 없다. 온 답은 지우지 않고 남긴다
            if self.cp["verify_fails"] or late:
                if why := self.cp.get("last_error"):
                    reason += f" / 마지막 오류: {why}"
                if late:
                    reason += f" / 제한 시간 {self.max_seconds // 60}분이 지나 다시 맡기지 않았습니다."
                raise Stop("FAILED", "VERIFY_FAILED", f"결과 점검을 통과하지 못했습니다. {reason}")
            # 같은 모델에게 한 번만 다시 맡긴다. 더 비싼 모델로 바꾸는 것은 사용자가 정한다.
            self.cp["verify_fails"] = 1
            self.cp["answer"] = None
            self.cp["notes"].append(f"[점검 결과] 아직 끝나지 않았습니다. 부족한 점: {reason}")
            t.escalated, t.status = True, "PLANNING"
            self._save()
            set_status(t.id, "PLANNING", escalated=True, detail="점검에서 부족한 점을 찾아 다시 합니다.")
            return False
        self._write_report(answer, checks)
        self._save()
        result = {"text": answer, "checks": checks, "pages": self._pages()}
        self._post_message(answer)
        set_status(t.id, "COMPLETED", result=result)
        return True

    def _pages(self) -> list[dict[str, Any]]:
        pages = {e["url"]: e for e in self.cp["evidence"] if e.get("kind") == "page"}
        return [{k: e[k] for k in ("url", "title", "accessed_at", "sha256", "quote")} for e in pages.values()]

    def _write_report(self, answer: str, checks: list[dict[str, Any]]) -> None:
        body = verifier.report(self.task.title, self.task.goal, answer, self.cp["evidence"], checks)
        files.save(self.task.id, "결과 보고.md", redact(body).encode(), meta={"made_by": "app"}, overwrite=True)

    def _partial(self, e: Stop) -> None:
        """실패해도 여기까지 확인한 내용은 남긴다."""
        result = {"text": self.cp.get("answer") or "", "checks": [], "pages": self._pages(), "partial": True}
        self._save()
        with write() as s:
            s.get_one(Task, self.task.id).result = {**result, "reason": e.detail}

    def _post_message(self, text: str, *, failed: bool = False) -> None:
        """대화에 결과를 남긴다."""
        t = self.task
        if not t.conversation_id:
            return
        with write() as s:
            meta: dict[str, Any] = {"task_id": t.id, "kind": t.kind}
            if self.cp["memories"]:
                meta["memory_ids"] = [m["id"] for m in self.cp["memories"]]
            if self.cp.get("private"):
                meta["private"] = True
            if failed:
                meta["failed"] = True
            elif self.cp.get("proposal"):
                meta["proposal"] = self.cp["proposal"]
            s.add(Message(conversation_id=t.conversation_id, role="assistant", content=redact(text), meta=meta))
            s.get_one(Conversation, t.conversation_id).updated_at = now_iso()
