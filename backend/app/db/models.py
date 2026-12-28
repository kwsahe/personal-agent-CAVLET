"""MVP 테이블 13개. 시각은 모두 UTC ISO 문자열, 금액은 정수 micro-USD."""

from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.util import new_id, now_iso


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


def pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=new_id)


class Stamped:
    created_at: Mapped[str] = mapped_column(String(32), default=now_iso)
    updated_at: Mapped[str] = mapped_column(String(32), default=now_iso, onupdate=now_iso)


class User(Stamped, Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(100))


class Conversation(Stamped, Base):
    __tablename__ = "conversations"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200), default="새 대화")


class Message(Stamped, Base):
    __tablename__ = "messages"
    id: Mapped[str] = pk()
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # 지운 기억의 출처가 된 메시지. 모델에 다시 보내지 않는다.
    excluded: Mapped[bool] = mapped_column(default=False)


class Task(Stamped, Base):
    __tablename__ = "tasks"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.id"))
    kind: Mapped[str] = mapped_column(String(16))  # chat | work
    title: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(Text)
    capabilities: Mapped[list[Any]] = mapped_column(default=list)  # web, gui
    domains: Mapped[list[Any]] = mapped_column(default=list)  # 사용자가 허용한 사이트
    status: Mapped[str] = mapped_column(String(24), default="QUEUED", index=True)
    control: Mapped[str] = mapped_column(String(8), default="")  # "" | PAUSE | CANCEL
    status_detail: Mapped[str] = mapped_column(Text, default="")
    error_code: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    checkpoint: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    model: Mapped[str | None] = mapped_column(String(64))  # 마지막으로 쓴 모델
    model_choice: Mapped[str] = mapped_column(String(64), default="auto")  # auto | practice-rules | 모델 이름
    environment: Mapped[str] = mapped_column(String(8), default="docker")  # docker(가상 데스크톱) | windows(이 PC)
    input_mode: Mapped[str] = mapped_column(String(16), default="visible")  # 이 PC 에서만: visible | accessibility
    # 데스크톱을 보는 방식: ""(모델의 기본) | accessibility(글) | vision(그림)
    screen_mode: Mapped[str] = mapped_column(String(16), default="")
    effort: Mapped[str] = mapped_column(String(8), default="")  # ""(모델의 기본) | low | medium | high
    escalated: Mapped[bool] = mapped_column(default=False)
    purpose: Mapped[str] = mapped_column(String(8), default="user")  # user | dev
    follows: Mapped[str | None] = mapped_column(String(36))  # 비교 시험에서만: 결과를 물려받는 앞 시험의 작업 번호
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    not_before: Mapped[str | None] = mapped_column(String(32))
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[str | None] = mapped_column(String(32))
    idempotency_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    started_at: Mapped[str | None] = mapped_column(String(32))
    finished_at: Mapped[str | None] = mapped_column(String(32))


class TaskStep(Stamped, Base):
    __tablename__ = "task_steps"
    __table_args__ = (UniqueConstraint("task_id", "idx"),)
    id: Mapped[str] = pk()
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    idx: Mapped[int]
    kind: Mapped[str] = mapped_column(String(8))  # model | tool
    ref_id: Mapped[str | None] = mapped_column(String(36))  # model_calls.id 또는 tool_runs.id
    status: Mapped[str] = mapped_column(String(16))
    summary: Mapped[str] = mapped_column(Text, default="")


class TaskEvent(Base):
    __tablename__ = "task_events"
    __table_args__ = (UniqueConstraint("task_id", "seq"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    seq: Mapped[int]
    type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[str] = mapped_column(String(32), default=now_iso)


class ToolRun(Stamped, Base):
    __tablename__ = "tool_runs"
    id: Mapped[str] = pk()
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    tool_use_id: Mapped[str] = mapped_column(String(100))
    tool: Mapped[str] = mapped_column(String(64))
    args: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(String(16), default="STARTED")  # STARTED DONE FAILED DENIED
    side_effect_status: Mapped[str] = mapped_column(String(16), default="none")
    error_code: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Approval(Stamped, Base):
    __tablename__ = "approvals"
    id: Mapped[str] = pk()
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    params_hash: Mapped[str] = mapped_column(String(64))
    summary: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # PENDING APPROVED REJECTED EXPIRED CONSUMED
    status: Mapped[str] = mapped_column(String(12), default="PENDING")
    expires_at: Mapped[str] = mapped_column(String(32))
    decided_at: Mapped[str | None] = mapped_column(String(32))


class Memory(Stamped, Base):
    __tablename__ = "memories"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    type: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    source_id: Mapped[str | None] = mapped_column(String(36))  # messages.id 또는 tasks.id
    source_kind: Mapped[str] = mapped_column(String(12), default="manual")  # message task manual
    origin: Mapped[str] = mapped_column(String(12), default="user")  # user | inferred
    confidence: Mapped[int] = mapped_column(default=100)  # 0~100
    confirmed: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | candidate
    scope: Mapped[str] = mapped_column(String(32), default="global")


class Artifact(Stamped, Base):
    __tablename__ = "artifacts"
    id: Mapped[str] = pk()
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # file | screen
    name: Mapped[str] = mapped_column(String(200))
    rel_path: Mapped[str] = mapped_column(String(400))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(100))
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)


class ModelCall(Stamped, Base):
    __tablename__ = "model_calls"
    id: Mapped[str] = pk()
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(8), default="user")
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(64))
    billable: Mapped[bool]
    # RESERVED SETTLED RELEASED UNRECONCILED. 무료 호출은 SETTLED 또는 FAILED
    status: Mapped[str] = mapped_column(String(16), index=True)
    est_input_tokens: Mapped[int] = mapped_column(default=0)
    max_output_tokens: Mapped[int] = mapped_column(default=0)
    reserved_micro: Mapped[int] = mapped_column(default=0)
    actual_micro: Mapped[int | None]
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    price_version: Mapped[str | None] = mapped_column(String(32))
    request_id: Mapped[str | None] = mapped_column(String(100))
    response_model: Mapped[str | None] = mapped_column(String(64))  # 실제로 답한 모델
    stop_reason: Mapped[str | None] = mapped_column(String(40))
    effort: Mapped[str | None] = mapped_column(String(8))
    bucket: Mapped[str | None] = mapped_column(String(16))  # 개발 검증의 용도(guard.PHASE_LIMITS)
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None]
    route_reason: Mapped[str | None] = mapped_column(Text)
    masked: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # 보내기 전에 가린 정보의 종류와 수


class LedgerEntry(Base):
    """추가만 되는 장부. 수정·삭제는 DB 트리거가 거부한다."""

    __tablename__ = "budget_ledger"
    __table_args__ = (Index("ix_ledger_day", "day"), Index("ix_ledger_task", "task_id"))
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    model_call_id: Mapped[str] = mapped_column(ForeignKey("model_calls.id"))
    task_id: Mapped[str | None] = mapped_column(String(36))
    purpose: Mapped[str] = mapped_column(String(8))
    entry: Mapped[str] = mapped_column(String(8))  # RESERVE(+) RELEASE(-) SETTLE(+)
    amount_micro: Mapped[int]
    day: Mapped[str] = mapped_column(String(10))  # 예약한 날(서울 기준)
    created_at: Mapped[str] = mapped_column(String(32), default=now_iso)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(String(32), default=now_iso, onupdate=now_iso)
