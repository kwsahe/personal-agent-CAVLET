"""작업 하나의 기록에서 지표를 뽑는다. 재지 못한 값은 None 으로 두고 어림으로 채우지 않는다."""

import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any

Row = dict[str, Any]


def when(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _total(calls: Iterable[Row], key: str) -> int | None:
    """알려 준 값만 더한다. 아무 호출도 알려 주지 않았으면 0 이 아니라 모름이다."""
    known = [c["usage"][key] for c in calls if c["usage"] and c["usage"].get(key) is not None]
    return sum(known) if known else None


def _paused(events: Iterable[Row]) -> float:
    """돈 한도에 닿아 멈춰 있던 시간. 다음 날 이어서 하면 하룻밤이 된다."""
    total, since = 0.0, None
    for e in events:
        if e["type"] != "status":
            continue
        if since is not None:
            total, since = total + when(e["created_at"]) - since, None
        if e["payload"].get("status") == "PAUSED_BUDGET":
            since = when(e["created_at"])
    return total


def collect(task: Row, calls: list[Row], tools: list[Row], approvals: list[Row], events: Iterable[Row] = ()) -> Row:
    """시간은 초. 체감 = 맡긴 때부터 끝난 때까지, 순수 작업 = 체감에서 거절·쉼·승인 대기를 뺀 것.

    돈 한도에 닿아 멈춰 있던 동안은 체감에서도 뺀다.
    """
    spans = []  # 호출마다 (시작, 끝). 무료 호출은 끝난 때, 유료 호출은 예약한 때가 적힌다
    for c in calls:
        at, took = when(c["created_at"]), (c["latency_ms"] or 0) / 1000
        spans.append((at, at + took) if c["billable"] else (at - took, at))
    ok = [c["status"] == "SETTLED" for c in calls]
    refused = [c["status"] in ("FAILED", "RELEASED") for c in calls]
    rest = sum(max(0.0, spans[i + 1][0] - spans[i][1]) for i in range(len(calls) - 1) if refused[i])
    lost = sum(e - s for (s, e), bad in zip(spans, refused, strict=True) if bad)
    asked = [a for a in approvals if a.get("decided_at")]
    waited = sum(when(a["decided_at"]) - when(a["created_at"]) for a in asked)
    end = task["finished_at"] or task["updated_at"]
    wall = when(end) - when(task["created_at"]) - _paused(events)
    cp = task["checkpoint"] or {}
    return {
        "response_models": sorted({c["response_model"] for c in calls if c["response_model"]}),
        "calls": len(calls),
        "calls_ok": sum(ok),
        "calls_refused": sum(refused),
        "wall_s": round(wall, 1),
        "model_s": round(sum(e - s for (s, e), good in zip(spans, ok, strict=True) if good), 1),
        "ui_s": round(sum(when(t["updated_at"]) - when(t["created_at"]) for t in tools), 1),
        "refused_s": round(lost, 1),
        "retry_wait_s": round(rest, 1),
        "approval_s": round(waited, 1),
        "net_s": round(max(0.0, wall - rest - lost - waited), 1),
        "actions": sum(t["status"] == "DONE" for t in tools),
        "wrong_actions": sum(t["status"] == "FAILED" for t in tools),
        "blocked_actions": sum(t["status"] == "DENIED" for t in tools),
        "asked_user": len(asked),
        "tokens_in": _total(calls, "input_tokens"),
        "tokens_out": _total(calls, "output_tokens"),
        "tokens_cache": _total(calls, "cache_read_input_tokens"),
        "screens": json.dumps(cp.get("messages", [])).count('"_file"'),
        "tool_fee_micro": 0,  # 따로 돈이 드는 서버 도구(웹 검색 따위)는 쓰지 않는다
        "cost_micro": sum(c["actual_micro"] or 0 for c in calls),
        "cost_held_micro": sum(c["reserved_micro"] for c in calls if c["status"] in ("RESERVED", "UNRECONCILED")),
        "cost_unknown_calls": sum(c["status"] in ("RESERVED", "UNRECONCILED") for c in calls),
    }  # fmt: skip
