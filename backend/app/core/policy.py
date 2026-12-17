"""승인 엔진. 승인은 작업·도구·정규화된 내용에 묶이고, 한 번만 쓸 수 있으며, 10분 뒤 만료된다."""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_config
from app.core.events import emit_in
from app.core.util import now_iso
from app.db.models import Approval, Task
from app.db.session import read, write

Risk = Literal["LOW", "MEDIUM", "HIGH", "BLOCKED"]


@dataclass
class Decision:
    action: Literal["allow", "ask", "block"]
    risk: Risk = "LOW"
    reason: str = ""
    # 승인이 묶일 실제 내용. 실행 직전에 다시 계산해 달라졌으면 새 승인을 받는다.
    params: dict[str, Any] = field(default_factory=dict)
    # 사용자에게 보여 줄 설명
    summary: dict[str, Any] = field(default_factory=dict)
    code: str = "POLICY_BLOCKED"


ALLOW = Decision("allow")


def params_hash(task_id: str, tool: str, params: dict[str, Any]) -> str:
    body = json.dumps([task_id, tool, params], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def lookup(task_id: str, tool: str, params: dict[str, Any]) -> str:
    """이 내용에 대한 최근 승인 상태. 승인됐다면 여기서 바로 소모한다."""
    with write() as s:
        a = s.scalar(
            select(Approval)
            .where(Approval.task_id == task_id, Approval.params_hash == params_hash(task_id, tool, params))
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
        if a is None or a.status == "CONSUMED":
            return "NONE"
        if a.status in ("PENDING", "APPROVED") and a.expires_at <= now_iso():
            a.status = "EXPIRED"
        if a.status == "APPROVED":
            a.status = "CONSUMED"
            return "APPROVED"
        return a.status


def request(task_id: str, tool: str, d: Decision) -> str:
    with write() as s:
        # 내용이 바뀌어 새로 묻는 경우 이전 요청은 무효로 한다.
        void(s, task_id)
        a = Approval(
            task_id=task_id,
            tool=tool,
            params_hash=params_hash(task_id, tool, d.params),
            summary={**d.summary, "risk": d.risk, "reason": d.reason},
            expires_at=now_iso(get_config().approval_ttl_seconds),
        )
        s.add(a)
        s.flush()
        emit_in(s, task_id, "approval_requested", approval_id=a.id, tool=tool, summary=a.summary)
        return a.id


def void(s: Session, task_id: str) -> None:
    """작업을 취소하면 답을 기다리던 승인도 무효로 한다."""
    for a in s.scalars(select(Approval).where(Approval.task_id == task_id, Approval.status == "PENDING")):
        a.status = "EXPIRED"


class ApprovalError(Exception):
    pass


def decide(approval_id: str, approve: bool) -> Approval:
    with write() as s:
        a = s.get(Approval, approval_id)
        if a is None:
            raise KeyError(approval_id)
        if a.status == "PENDING" and a.expires_at <= now_iso():
            a.status = "EXPIRED"
        if a.status == "PENDING":
            a.status, a.decided_at = ("APPROVED" if approve else "REJECTED"), now_iso()
            emit_in(s, a.task_id, "approval_decided", approval_id=a.id, approved=approve)
        elif a.status != "EXPIRED":
            raise ApprovalError("이미 처리된 승인입니다.")
        task = s.get_one(Task, a.task_id)
        if task.status == "WAITING_APPROVAL":
            # 거절과 만료도 실행기에 알려 모델이 다른 방법을 찾거나 끝내게 한다.
            task.status, task.status_detail = "QUEUED", ""
        return a


def expire_stale() -> None:
    """응답 없이 만료된 승인. 작업은 실행하지 않고 사용자를 기다리게 둔다."""
    with read() as s:
        stale = list(
            s.scalars(select(Approval.id).where(Approval.status == "PENDING", Approval.expires_at <= now_iso()))
        )
    for i in stale:
        with write() as s:
            a = s.get_one(Approval, i)
            if a.status != "PENDING":
                continue
            a.status = "EXPIRED"
            task = s.get_one(Task, a.task_id)
            if task.status == "WAITING_APPROVAL":
                task.status = "WAITING_USER"
                task.status_detail = "승인 시간이 지나 실행하지 않았습니다. 계속하려면 '이어서 하기'를 눌러 주세요."
                task.error_code = "APPROVAL_EXPIRED"
                emit_in(s, task.id, "status", status=task.status, detail=task.status_detail)
