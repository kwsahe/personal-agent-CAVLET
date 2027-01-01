"""작업 하나의 기록에서 지표를 뽑는다. 재지 못한 값은 None 으로 두고 어림으로 채우지 않는다."""

import json
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

Row = dict[str, Any]


def when(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _total(calls: Iterable[Row], key: str) -> int | None:
    """알려 준 값만 더한다. 아무 호출도 알려 주지 않았으면 0 이 아니라 모름이다."""
    known = [c["usage"][key] for c in calls if c["usage"] and c["usage"].get(key) is not None]
    return sum(known) if known else None


def _stopped(events: Iterable[Row], why: Callable[[Row], bool]) -> list[tuple[str, float]]:
    """그 까닭으로 멈췄다가 이어진 때마다 (이어진 시각, 멈춰 있던 초)."""
    out, since = [], None
    for e in events:
        if e["type"] != "status":
            continue
        if since is not None:
            out.append((e["created_at"], when(e["created_at"]) - since))
        since = when(e["created_at"]) if why(e["payload"]) else None
    return out


def _paused(events: Iterable[Row]) -> float:
    """돈 한도에 닿아 멈춰 있던 시간. 다음 날 이어서 하면 하룻밤이 된다."""
    return sum(s for _, s in _stopped(events, lambda p: p.get("status") == "PAUSED_BUDGET"))


def helped(events: Iterable[Row]) -> list[tuple[str, float]]:
    """사용자가 PC 를 쓰거나 화면이 잠겨 멈췄다가 사용자가 ‘이어서 하기’를 누른 때."""
    return _stopped(events, lambda p: p.get("code") in ("USER_INPUT", "USER_BUSY", "USER_PAUSED", "INPUT_BLOCKED"))


# 오류 이름 → 갈래. 모델이 못한 것과 우리 코드, 서버, 요금의 문제를 나눠 본다
KINDS = {
    "AUTH": "API 인증", "HTTP_401": "API 인증", "HTTP_403": "API 인증", "TIMEOUT": "API 시간 초과",
    "BUSY": "서버 혼잡", "RATE_LIMIT": "서버 혼잡", "COOLDOWN": "서버 혼잡", "SERVER": "서버 혼잡",
    "CONNECTION": "연결 끊김", "STREAM": "연결 끊김", "INPUT_TOO_LARGE": "토큰 부족", "BAD_RESPONSE": "도구 호출",
    "NO_CREDIT": "크레딧 부족",
}  # fmt: skip


def _kind(code: str) -> str:
    if code.startswith("HTTP_5"):
        return "서버 혼잡"
    return KINDS.get(code) or ("모델 호환성" if code.startswith("HTTP_4") else "그 밖")


def _silent(message: Row) -> bool:
    """생각만 하고 글도 도구 요청도 없이 끝낸 답."""
    if message["role"] != "assistant" or not isinstance(message["content"], list):
        return False
    return not any(b.get("type") in ("text", "tool_use") for b in message["content"])


def faults(task: Row, calls: list[Row], steps: Iterable[Row], tools: Iterable[Row]) -> dict[str, int]:
    """이 작업에서 생긴 오류를 갈래마다 센다."""
    ends = [c["stop_reason"] for c in calls]
    found = [_kind(s["code"] or "") for s in steps if s["kind"] == "model" and s["status"] == "FAILED"]
    found += ["토큰 부족"] * ends.count("max_tokens") + ["JSON Schema"] * ends.count("schema_enforcement_failed")
    found += ["도구 호출" for t in tools if t["status"] == "FAILED"]
    found += ["Thinking 응답" for m in (task["checkpoint"] or {}).get("messages", []) if _silent(m)]
    found += ["비용 계산" for c in calls if c["status"] == "UNRECONCILED"]
    found += ["비용 계산"] * (task["error_code"] in ("BUDGET_HOLD", "PRICE_UNKNOWN", "LEDGER_MISMATCH"))
    return dict(Counter(found))


def collect(task: Row, calls: list[Row], tools: list[Row], approvals: list[Row], events: Iterable[Row] = ()) -> Row:
    """시간은 초. 체감 = 맡긴 때부터 끝난 때까지, 순수 작업 = 체감에서 거절·쉼·승인 대기·사용자가 멈춘 시간을 뺀 것.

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
    events = list(events)
    waits = helped(events)
    idle = sum(s for _, s in waits)
    mouse, keys = cp.get("hand") or (None, None)  # 세기 전의 비서가 한 일이면 모른다
    return {
        "response_models": sorted({c["response_model"] for c in calls if c["response_model"]}),
        "cap": next((e["payload"]["limit"] for e in events if e["type"] == "model_call"), None),
        "calls": len(calls),
        "calls_ok": sum(ok),
        "calls_refused": sum(refused),
        "wall_s": round(wall, 1),
        "model_s": round(sum(e - s for (s, e), good in zip(spans, ok, strict=True) if good), 1),
        "ui_s": round(sum(when(t["updated_at"]) - when(t["created_at"]) for t in tools), 1),
        "refused_s": round(lost, 1),
        "retry_wait_s": round(rest, 1),
        "approval_s": round(waited, 1),
        "user_wait_s": round(idle, 1),
        "net_s": round(max(0.0, wall - rest - lost - waited - idle), 1),
        "mouse": mouse,
        "keys": keys,
        "user_resumed": len(waits),
        "actions": sum(t["status"] == "DONE" for t in tools),
        "wrong_actions": sum(t["status"] == "FAILED" for t in tools),
        "blocked_actions": sum(t["status"] == "DENIED" for t in tools),
        "asked_user": len(asked),
        "tokens_in": _total(calls, "input_tokens"),
        "tokens_out": _total(calls, "output_tokens"),
        "tokens_cache": _total(calls, "cache_read_input_tokens"),
        "tokens_cache_write": _total(calls, "cache_creation_input_tokens"),
        "screens": json.dumps(cp.get("messages", [])).count('"_file"'),
        "tool_fee_micro": 0,  # 따로 돈이 드는 서버 도구(웹 검색 따위)는 쓰지 않는다
        "cost_micro": sum(c["actual_micro"] or 0 for c in calls),
        "cost_held_micro": sum(c["reserved_micro"] for c in calls if c["status"] in ("RESERVED", "UNRECONCILED")),
        "cost_unknown_calls": sum(c["status"] in ("RESERVED", "UNRECONCILED") for c in calls),
    }  # fmt: skip
