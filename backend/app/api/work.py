"""대화, 작업, 승인, 결과 파일."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.backend import get_backend
from app.agents.harness import ACTIVE, TERMINAL, call_limit
from app.budget import guard
from app.core import policy
from app.core.config import get_config, micro
from app.core.events import emit_in
from app.core.util import now_iso, redact
from app.db.migrate import OWNER_ID
from app.db.models import Approval, Artifact, Conversation, Memory, Message, ModelCall, Task, TaskEvent
from app.db.session import get_setting, read, write
from app.host.client import switched_on
from app.providers.models import MODELS, label
from app.providers.router import unsuitable
from app.tools import gui, isolation
from app.tools.browser import normalize_domain
from app.tools.ui_driver import AtspiDriver, UiError

router = APIRouter(prefix="/api")
RESUMABLE = ("WAITING_USER", "RETRY_WAIT", "PAUSED_BUDGET", "PAUSED_POLICY")
Key = Annotated[str | None, Header(alias="Idempotency-Key", max_length=100)]


def problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None
    model: str | None = Field(None, description="비우면 설정에서 고른 모델. auto · practice-rules · 모델 이름")


class TaskIn(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    title: str = Field("", max_length=100)
    capabilities: list[Literal["web", "gui"]] = Field(min_length=1)
    domains: list[str] = Field([], max_length=20, description="승인 없이 열어도 되는 사이트")
    conversation_id: str | None = None
    model: str | None = None
    environment: Literal["docker", "windows"] = Field("docker", description="docker=가상 데스크톱, windows=이 PC")
    screen_mode: Literal["", "accessibility", "vision"] = Field(
        "", description="데스크톱을 보는 방식. accessibility=글(요소 목록), vision=화면 그림, 비우면 모델의 기본"
    )
    effort: Literal["", "low", "medium", "high"] = Field("", description="사고 수준. 비우면 모델의 기본")
    purpose: Literal["user", "dev"] = Field("user", description="dev=개발 검증. 개발 예산의 용도별 상한을 함께 지킨다")
    follows: str | None = Field(
        None, description="dev 에서만. 이어 할 앞 시험의 작업 번호. 그 시험의 결과만 물려받는다"
    )
    input_mode: Literal["visible", "accessibility"] = Field(
        "visible", description="이 PC 에서만. visible=커서를 옮겨 누르기, accessibility=요소의 기능을 바로 부르기"
    )


class ResumeIn(BaseModel):
    message: str = Field("", max_length=4000, description="비서의 질문에 대한 답이나 추가 안내")
    model: str | None = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]


class DesktopIn(BaseModel):
    action: str = Field(description="screenshot · left_click · type · key 등 가상 데스크톱 동작 이름")
    args: dict[str, Any] = {}


# ── 만들기 ───────────────────────────────────────────────────


def _guard_start(s: Session) -> None:
    if get_setting(s, "emergency_stop", False):
        raise problem(409, "EMERGENCY_STOP", "비상 정지 상태입니다. 설정에서 해제한 뒤 다시 해 주세요.")


def _model(s: Session, choice: str | None) -> str:
    choice = choice or get_setting(s, "model_choice", "auto")
    if choice != "auto" and choice not in MODELS:
        raise problem(422, "MODEL_UNKNOWN", "모르는 모델입니다.")
    return str(choice)


def _suits(model: str, body: TaskIn) -> None:
    """고른 모델이 할 수 없는 조합이면 시작하기 전에 알려 준다."""
    info = MODELS.get(model)
    if info and "gui" in body.capabilities and (why := unsuitable(info, body.environment, body.screen_mode or None)):
        raise problem(422, "MODEL_UNSUITABLE", why)
    if info and body.effort and body.effort not in info.efforts:
        raise problem(422, "BAD_EFFORT", f"{info.label}은 고른 사고 수준을 쓸 수 없습니다.")


def _followed(s: Session, body: TaskIn, model: str) -> Task | None:
    """이어 하겠다는 앞 시험. 같은 모델과 같은 조건으로 끝난 시험이고, 그 결과가 그대로 남아 있을 때만 잇는다."""
    if body.follows is None:
        if body.purpose == "dev" and body.conversation_id:
            raise problem(
                422, "BAD_FOLLOW", "개발 시험은 대화를 고를 수 없습니다. 이어 할 앞 시험을 follows 로 적으세요."
            )
        return None
    t = s.get(Task, body.follows)
    want = (model, body.environment, body.screen_mode, body.effort)
    twin = t and t.purpose == body.purpose == "dev" and t.status == "COMPLETED"
    if not (t and twin and (t.model_choice, t.environment, t.screen_mode, t.effort) == want):
        raise problem(422, "BAD_FOLLOW", "같은 모델과 같은 조건으로 끝난 앞 시험만 이어 할 수 있습니다.")
    if bad := isolation.altered(s, [t.id, *isolation.lineage(s, t.id)]):
        raise problem(409, "FOLLOW_CHANGED", f"앞 시험의 결과가 없거나 바뀌어 이어 할 수 없습니다: {', '.join(bad)}")
    return t


def _conversation(s: Session, cid: str | None, title: str) -> Conversation:
    if cid:
        c = s.get(Conversation, cid)
        if c is None:
            raise problem(404, "NOT_FOUND", "대화를 찾을 수 없습니다.")
        return c
    c = Conversation(user_id=OWNER_ID, title=" ".join(title.split())[:60])
    s.add(c)
    s.flush()
    return c


def _same(s: Session, key: str | None) -> Task | None:
    return s.scalar(select(Task).where(Task.idempotency_key == key)) if key else None


@router.post("/chat", status_code=202, summary="말 걸기")
def chat(body: ChatIn, key: Key = None) -> dict[str, Any]:
    """메시지를 저장하고 답할 작업을 줄에 세운다. 같은 Idempotency-Key 로 다시 보내면 처음 결과를 돌려준다."""
    with write() as s:
        if old := _same(s, key):
            return {"conversation_id": old.conversation_id, "task_id": old.id}
        _guard_start(s)
        model = _model(s, body.model)
        c = _conversation(s, body.conversation_id, body.message)
        t = Task(
            user_id=OWNER_ID, conversation_id=c.id, kind="chat", title=" ".join(body.message.split())[:60],
            goal=body.message, capabilities=[], domains=[], model_choice=model, idempotency_key=key,
        )  # fmt: skip
        s.add(t)
        s.flush()
        s.add(Message(conversation_id=c.id, role="user", content=body.message, meta={"task_id": t.id}))
        c.updated_at = now_iso()
        emit_in(s, t.id, "status", status="QUEUED")
        return {"conversation_id": c.id, "task_id": t.id}


@router.post("/tasks", status_code=202, summary="일 맡기기")
def create_task(body: TaskIn, key: Key = None) -> dict[str, Any]:
    can = get_backend().capabilities()
    if body.environment == "windows":
        if body.capabilities != ["gui"]:
            raise problem(422, "BAD_ENVIRONMENT", "이 PC를 다루는 작업에는 다른 도구를 함께 쓸 수 없습니다.")
        if not (get_config().enable_host_control and switched_on()):
            raise problem(409, "WINDOWS_OFF", "Windows 제어가 꺼져 있습니다. 설정에서 먼저 켜 주세요.")
    elif off := [c for c in body.capabilities if not can[c]]:
        raise problem(409, "CAPABILITY_OFF", f"설정 파일에서 꺼져 있는 기능입니다: {', '.join(off)}")
    try:
        domains = list(dict.fromkeys(normalize_domain(d) for d in body.domains))
    except ValueError as e:
        raise problem(422, "BAD_SITE", str(e)) from e
    with write() as s:
        if old := _same(s, key):
            return {"conversation_id": old.conversation_id, "task_id": old.id}
        _guard_start(s)
        # 이 PC 는 따로 고르지 않으면 무료 모델이 맡는다. 평소 모델로 골라 둔 Claude 가 저절로 다루지 않게 한다.
        model = _model(s, body.model or ("auto" if body.environment == "windows" else None))
        _suits(model, body)
        before = _followed(s, body, model)
        title = body.title.strip() or " ".join(body.goal.split())[:60]
        c = _conversation(s, before.conversation_id if before else body.conversation_id, title)
        t = Task(
            user_id=OWNER_ID, conversation_id=c.id, kind="work", title=title, goal=body.goal,
            capabilities=list(dict.fromkeys(body.capabilities)), domains=domains, idempotency_key=key,
            model_choice=model, environment=body.environment, input_mode=body.input_mode,
            screen_mode=body.screen_mode, effort=body.effort, purpose=body.purpose,
            follows=body.follows,
        )  # fmt: skip
        s.add(t)
        s.flush()
        s.add(Message(conversation_id=c.id, role="note", content=title, meta={"task_id": t.id, "kind": "task"}))
        c.updated_at = now_iso()
        emit_in(s, t.id, "status", status="QUEUED")
        return {"conversation_id": c.id, "task_id": t.id}


# ── 보기 ─────────────────────────────────────────────────────


def _brief(t: Task) -> dict[str, Any]:
    cp = t.checkpoint or {}
    return {
        "id": t.id,
        "kind": t.kind,
        "title": t.title,
        "goal": t.goal,
        "capabilities": t.capabilities,
        "domains": t.domains,
        "environment": t.environment,
        "input_mode": t.input_mode,
        "screen_mode": cp.get("desktop_mode") or t.screen_mode,
        "effort": t.effort,
        "purpose": t.purpose,
        "status": t.status,
        "status_detail": t.status_detail,
        "error_code": t.error_code,
        "conversation_id": t.conversation_id,
        "model": t.model,
        "model_choice": t.model_choice,
        "elapsed_ms": t.elapsed_ms,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
        "finished_at": t.finished_at,
    }


def _task(s: Session, task_id: str) -> Task:
    t = s.get(Task, task_id)
    if t is None:
        raise problem(404, "NOT_FOUND", "작업을 찾을 수 없습니다.")
    return t


@router.get("/conversations", summary="최근 대화")
def conversations(limit: int = 30) -> list[dict[str, Any]]:
    with read() as s:
        rows = s.scalars(select(Conversation).order_by(Conversation.updated_at.desc()).limit(min(limit, 100)))
        return [{"id": c.id, "title": c.title, "updated_at": c.updated_at} for c in rows]


@router.get("/conversations/{conversation_id}", summary="대화 내용")
def conversation(conversation_id: str) -> dict[str, Any]:
    with read() as s:
        c = s.get(Conversation, conversation_id)
        if c is None:
            raise problem(404, "NOT_FOUND", "대화를 찾을 수 없습니다.")
        q = select(Message).where(Message.conversation_id == c.id).order_by(Message.created_at)
        rows = list(s.scalars(q))
        used = {i for m in rows for i in m.meta.get("memory_ids", [])}
        known = {m.id: m.content for m in s.scalars(select(Memory).where(Memory.id.in_(used)))}
        tasks = s.scalars(select(Task).where(Task.conversation_id == c.id).order_by(Task.created_at))
        return {
            "id": c.id,
            "title": c.title,
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "meta": m.meta,
                    "created_at": m.created_at,
                    "memories": [{"id": i, "content": known.get(i)} for i in m.meta.get("memory_ids", [])],
                }
                for m in rows
            ],
            "tasks": [_brief(t) for t in tasks],
        }


@router.get("/tasks", summary="작업 목록")
def list_tasks(limit: int = 50, kind: Literal["work", "chat", "all"] = "work") -> list[dict[str, Any]]:
    with read() as s:
        q = select(Task).order_by(Task.created_at.desc()).limit(min(limit, 200))
        return [_brief(t) for t in s.scalars(q if kind == "all" else q.where(Task.kind == kind))]


def _can_take_over(t: Task) -> bool:
    """멈춘 가상 데스크톱만 사용자가 이 화면에서 넘겨받는다. 이 PC 는 사용자가 이미 직접 쓰고 있다."""
    on_docker = t.environment != "windows" and "gui" in t.capabilities and bool((t.checkpoint or {}).get("desktop"))
    return on_docker and t.status in RESUMABLE


@router.get("/tasks/{task_id}", summary="작업 상태·단계·결과")
def get_task(task_id: str) -> dict[str, Any]:
    cfg = get_config()
    with read() as s:
        t = _task(s, task_id)
        pending = s.scalar(
            select(Approval).where(
                Approval.task_id == t.id, Approval.status == "PENDING", Approval.expires_at > now_iso()
            )
        )
        calls = list(s.scalars(select(ModelCall).where(ModelCall.task_id == t.id).order_by(ModelCall.created_at)))
        screen = s.scalar(
            select(Artifact)
            .where(Artifact.task_id == t.id, Artifact.kind == "screen")
            .order_by(Artifact.updated_at.desc())
            .limit(1)
        )
        steps = s.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.task_id == t.id))
    backend = get_backend()
    files = backend.artifact_manifest(t.id)
    cap = cfg.budget_gui_task_usd if "gui" in t.capabilities else cfg.budget_task_usd
    cp = t.checkpoint or {}
    acts = cfg.max_gui_actions if "gui" in t.capabilities else cfg.max_tool_actions
    seen = [e for e in cp.get("evidence", []) if e.get("kind") == "ui"]
    return {
        **_brief(t),
        "result": t.result,
        "memories": cp.get("memories", []),
        "progress": {
            "model_calls": cp.get("model_calls", 0),
            "model_limit": call_limit(t),
            "actions": cp.get("actions", 0),
            "action_limit": cfg.max_windows_actions if t.environment == "windows" else acts,
            "program": seen[-1].get("application") if seen else None,
            "events": steps,
            "refused": cp.get("refused", 0),
            "seconds": round(t.elapsed_ms / 1000),
        },
        "approval": pending
        and {"id": pending.id, "tool": pending.tool, "summary": pending.summary, "expires_at": pending.expires_at},
        "files": [{k: f[k] for k in ("id", "name", "size", "sha256", "mime")} for f in files],
        "screen": screen and {"id": screen.id, "size": screen.meta.get("size"), "at": screen.updated_at},
        "can_control": _can_take_over(t),
        "cost": {
            "settled_micro": sum(c.actual_micro or 0 for c in calls if c.status == "SETTLED"),
            "held_micro": sum(c.reserved_micro for c in calls if c.status in ("RESERVED", "UNRECONCILED")),
            "limit_micro": micro(cap),
        },
        "calls": [
            {
                "model": label(c.model),
                "reason": c.route_reason,
                "status": c.status,
                "micro": c.actual_micro,
                "latency_ms": c.latency_ms,
                "input_tokens": (c.usage or {}).get("input_tokens"),
                "output_tokens": (c.usage or {}).get("output_tokens"),
                "masked": c.masked,
                "effort": c.effort,
                "stop_reason": c.stop_reason,
                "at": c.created_at,
            }
            for c in calls
        ],
    }


@router.get(
    "/tasks/{task_id}/events",
    summary="실시간 진행 기록(SSE)",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "id 는 작업 안에서 1부터 늘어나는 번호"}},
)
async def task_events(
    task_id: str, request: Request, after: int = 0, last_event_id: Annotated[str | None, Header()] = None
) -> StreamingResponse:
    with read() as s:
        _task(s, task_id)
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def stream() -> AsyncIterator[str]:
        seen, quiet = start, 0.0
        while not await request.is_disconnected():
            with read() as s:
                # 상태를 먼저 읽어야 마지막 이벤트를 빠뜨리지 않는다.
                done = s.get_one(Task, task_id).status in TERMINAL
                rows = list(
                    s.scalars(
                        select(TaskEvent)
                        .where(TaskEvent.task_id == task_id, TaskEvent.seq > seen)
                        .order_by(TaskEvent.seq)
                    )
                )
            for e in rows:
                seen, quiet = e.seq, 0.0
                data = {"seq": e.seq, "type": e.type, "at": e.created_at, "payload": e.payload}
                yield f"id: {e.seq}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            if done and not rows:
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.3)
            quiet += 0.3
            if quiet > 15:
                quiet = 0.0
                yield ": 연결 유지\n\n"

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"cache-control": "no-store", "x-accel-buffering": "no"}
    )


# ── 조종 ─────────────────────────────────────────────────────


def _set(s: Session, t: Task, status: str, detail: str, code: str | None = None) -> None:
    t.status, t.status_detail, t.error_code, t.not_before = status, detail, code, None
    if status in TERMINAL:
        t.finished_at, t.control = now_iso(), ""
    emit_in(s, t.id, "status", status=status, code=code, detail=detail)


@router.post("/tasks/{task_id}/cancel", summary="중단하기")
def cancel(task_id: str) -> dict[str, Any]:
    with write() as s:
        t = _task(s, task_id)
        if t.status in TERMINAL:
            raise problem(409, "ALREADY_DONE", "이미 끝난 작업입니다.")
        if (mine := guard.trial(s)) and guard.is_benchmark(t) and t.created_at >= mine["at"]:
            guard.end_trial(s, "시험을 취소했습니다.")
        if t.status in ACTIVE:
            t.control = "CANCEL"  # 일꾼이 1초 안에 멈춘다
        else:
            policy.void(s, t.id)
            _set(s, t, "CANCELLED", "취소했습니다. 이미 한 일은 되돌리지 않습니다.")
        return {"status": t.status}


@router.post("/tasks/{task_id}/pause", summary="잠시 멈추기")
def pause(task_id: str) -> dict[str, Any]:
    with write() as s:
        t = _task(s, task_id)
        if t.status in ACTIVE:
            t.control = "PAUSE"  # 지금 하는 동작 하나가 끝나면 멈춘다
        elif t.status == "QUEUED":
            _set(s, t, "WAITING_USER", "잠시 멈췄습니다. '이어서 하기'를 누르면 계속합니다.", "USER_PAUSED")
        else:
            raise problem(409, "NOT_RUNNING", "지금 멈출 수 있는 상태가 아닙니다.")
        return {"status": t.status}


@router.post("/tasks/{task_id}/resume", summary="이어서 하기")
def resume(task_id: str, body: ResumeIn) -> dict[str, Any]:
    with write() as s:
        _guard_start(s)
        t = _task(s, task_id)
        if t.status not in RESUMABLE:
            raise problem(409, "NOT_PAUSED", "이어서 할 수 있는 상태가 아닙니다.")
        if body.model:
            before = call_limit(t)
            t.model_choice = _model(s, body.model)
            used, most = (t.checkpoint or {}).get("model_calls", 0), call_limit(t)
            if used >= most < before:  # 그대로 이어 가면 곧바로 실패로 끝나 되살릴 수 없다
                raise problem(
                    409,
                    "LIMIT_MODEL_CALLS",
                    f"이 작업은 모델을 이미 {used}번 불렀습니다. 고른 모델은 작업 하나에 {most}번까지만 부를 수 있어 "
                    "이어서 할 수 없습니다. 하던 모델로 이어서 하거나 새 작업으로 맡겨 주세요.",
                )
        if text := redact(body.message.strip()):
            if t.checkpoint:
                t.checkpoint = {**t.checkpoint, "notes": [*t.checkpoint["notes"], f"[사용자의 답] {text}"]}
            else:
                t.goal = f"{t.goal}\n{text}"
            emit_in(s, t.id, "user_message", text=text)
        _set(s, t, "QUEUED", "")
        return {"status": t.status}


@router.post("/approvals/{approval_id}/decision", summary="승인 또는 거절")
def decide(approval_id: str, body: DecisionIn) -> dict[str, Any]:
    try:
        a = policy.decide(approval_id, body.decision == "approve")
    except KeyError as e:
        raise problem(404, "NOT_FOUND", "승인 요청을 찾을 수 없습니다.") from e
    except policy.ApprovalError as e:
        raise problem(409, "ALREADY_DECIDED", str(e)) from e
    return {"status": a.status, "task_id": a.task_id}


@router.post(
    "/tasks/{task_id}/desktop",
    summary="가상 데스크톱 직접 조작",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}, "description": "동작한 뒤의 화면"}},
)
async def control_desktop(task_id: str, body: DesktopIn) -> Response:
    """작업이 멈춰 있을 때만 사용자가 넘겨받을 수 있다. 비서는 이어서 할 때 바뀐 화면부터 확인한다."""
    with read() as s:
        _guard_start(s)
        t = _task(s, task_id)
        if not _can_take_over(t):
            raise problem(409, "NOT_PAUSED", "작업을 잠시 멈춘 뒤에 직접 조작할 수 있습니다.")
    if body.action not in gui.MEMBERS:
        raise problem(422, "BAD_ACTION", "모르는 동작입니다.")
    try:
        args = gui.MEMBERS[body.action].model_validate(body.args)
    except ValueError as e:
        raise problem(422, "BAD_INPUT", "동작 내용이 올바르지 않습니다.") from e
    d = gui.Desktop(task_id)
    try:
        # 사용자가 자기 화면을 보는 것이라 모델에게 보낼 때 하는 가리기를 거치지 않는다
        await (d.start() if body.action == "screenshot" else gui.act(d, body.action, args))
        png = await d.screenshot()
    except gui.SandboxError as e:
        raise problem(409, e.code, e.message) from e
    if body.action != "screenshot":
        by_text = (t.checkpoint or {}).get("desktop_mode") == "accessibility"
        look = "desktop_refresh_state" if by_text else "screenshot"
        note = f"[안내] 멈춘 동안 사용자가 화면을 직접 조작했습니다. {look} 으로 지금 상태부터 확인하세요."
        if by_text:
            try:
                await AtspiDriver(d).forget()  # 모델이 가진 요소 번호는 사용자가 바꾸기 전 화면의 것이다
            except (UiError, gui.SandboxError) as e:
                raise problem(409, e.code, e.message) from e
        with write() as s:
            t = _task(s, task_id)
            if t.checkpoint and note not in t.checkpoint["notes"]:
                # 글 방식에서 한 차례에 묶여 남아 있던 조작은 예전 화면을 보고 정한 것이라 하지 않는다(gui_failed)
                skip = {"gui_failed": True} if by_text else {}
                t.checkpoint = {**t.checkpoint, "notes": [*t.checkpoint["notes"], note], **skip}
                emit_in(s, t.id, "user_control", text="사용자가 화면을 직접 조작했습니다.")
    return Response(png, media_type="image/png", headers={"cache-control": "no-store"})


@router.get("/artifacts/{artifact_id}", summary="결과 파일·화면 받기", response_class=FileResponse)
def artifact(artifact_id: str) -> FileResponse:
    cfg = get_config()
    with read() as s:
        a = s.get(Artifact, artifact_id)
    root: Path = cfg.workspace_dir if a and a.kind == "file" else cfg.data_dir
    path = (root / a.rel_path).resolve() if a else None
    if a is None or path is None or not path.is_relative_to(root.resolve()) or not path.is_file():
        raise problem(404, "NOT_FOUND", "파일이 없습니다. 보관 기간이 지나 지워졌을 수 있습니다.")
    inline = a.kind == "screen"
    return FileResponse(
        path, media_type=a.mime, filename=None if inline else a.name, headers={"cache-control": "private, max-age=3600"}
    )
