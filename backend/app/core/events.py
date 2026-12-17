"""작업 이벤트 기록. 화면은 이 기록만 보고 진행 상황을 그린다."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.util import redact
from app.db.models import TaskEvent
from app.db.session import write


def _clean(o: Any) -> Any:
    if isinstance(o, str):
        return redact(o)[:4000]
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    return [_clean(v) for v in o] if isinstance(o, list) else o


def emit_in(s: Session, task_id: str, type: str, **payload: Any) -> None:
    seq = int(s.scalar(select(func.coalesce(func.max(TaskEvent.seq), 0)).where(TaskEvent.task_id == task_id)) or 0) + 1
    s.add(TaskEvent(task_id=task_id, seq=seq, type=type, payload=_clean(payload)))
    s.flush()


def emit(task_id: str, type: str, **payload: Any) -> None:
    with write() as s:
        emit_in(s, task_id, type, **payload)
