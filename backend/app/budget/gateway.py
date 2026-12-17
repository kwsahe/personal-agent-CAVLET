"""모델 호출의 유일한 통로. 여기를 거치지 않는 호출 경로를 만들지 않는다."""

import asyncio
import json
import math
import time
from dataclasses import replace
from decimal import Decimal
from typing import Any

from app.budget import guard
from app.budget.guard import BudgetBlocked
from app.core.config import get_config
from app.core.util import new_id, redact, whole_characters
from app.db.models import ModelCall
from app.db.session import get_setting, read, write
from app.providers import exaone_policy, outbound
from app.providers.base import ModelProvider, ModelRequest, ModelResponse, ProviderError

TOOL_PROMPT_TOKENS = 300  # 도구를 하나라도 쓰면 붙는 안내문 (공식 286)
TOOLSET_TOKENS = 4_600  # computer_toolset 정의 (공식 약 4,520~4,590)


def estimate_tokens(r: ModelRequest) -> int:
    """넘을 수 없는 상한. 토큰 하나는 최소 1바이트이므로 글은 UTF-8 바이트 수로 센다."""
    images = 0

    def strip(o: Any) -> Any:
        nonlocal images
        if isinstance(o, dict):
            if o.get("type") == "image":
                w, h = o.get("_size", (2576, 1456))
                images += math.ceil(w / 28) * math.ceil(h / 28)
                return "img"
            return {k: strip(v) for k, v in o.items()}
        return [strip(v) for v in o] if isinstance(o, list) else o

    body = json.dumps([r.system, strip(r.messages), r.tools], ensure_ascii=False)
    extra = TOOL_PROMPT_TOKENS if r.tools else 0
    extra += TOOLSET_TOKENS * sum(str(t.get("type", "")).startswith("computer_toolset") for t in r.tools)
    return len(body.encode()) + images + extra


def _wire(o: Any) -> Any:
    """내부용 표시(_size 등)를 떼고 보낼 모양으로 만든다."""
    if isinstance(o, dict):
        return {k: _wire(v) for k, v in o.items() if not k.startswith("_")}
    return [_wire(v) for v in o] if isinstance(o, list) else o


async def invoke(
    provider: ModelProvider,
    request: ModelRequest,
    *,
    task_id: str | None,
    purpose: str = "user",
    task_cap_usd: Decimal | None = None,
    reason: str = "",
) -> tuple[str, ModelResponse]:
    cfg = get_config()
    estimate = estimate_tokens(request)
    wire = replace(request, messages=_wire(request.messages))

    if not provider.billable:
        return await _invoke_free(provider, wire, estimate, task_id=task_id, purpose=purpose, reason=reason)

    try:
        with read() as s:
            guard.check_open(s, cfg)
    except BudgetBlocked:
        raise
    except Exception as e:
        raise BudgetBlocked("BUDGET_DB_ERROR", "예산 기록에 문제가 있어 유료 호출을 막았습니다.") from e

    if estimate > cfg.max_input_tokens:
        # 바이트 상한은 실제보다 크다. 한도를 넘겨 보일 때만 무료 계산 API 로 정확히 센다.
        counted = await provider.count_tokens(wire)
        if counted is not None:
            estimate = min(estimate, counted + counted // 10)
        if estimate > cfg.max_input_tokens:
            raise BudgetBlocked("INPUT_TOO_LARGE", f"입력이 너무 깁니다(약 {estimate:,} 토큰).")

    call_id = guard.reserve(
        task_id=task_id,
        model=request.model,
        provider=provider.name,
        est_input=estimate,
        max_output=request.max_tokens,
        purpose=purpose,
        task_cap_usd=task_cap_usd,
        route_reason=reason,
    )
    started = time.monotonic()
    try:
        response = await provider.invoke(wire)
    except ProviderError as e:
        if e.billing == "none":
            guard.release(call_id, redact(e.message))
        else:
            guard.mark_unreconciled(call_id, redact(e.message))
        raise
    except (Exception, asyncio.CancelledError) as e:
        guard.mark_unreconciled(call_id, f"호출이 중단되어 과금 여부를 알 수 없습니다: {type(e).__name__}")
        raise
    finally:
        with write() as s:
            s.get_one(ModelCall, call_id).latency_ms = int((time.monotonic() - started) * 1000)
    guard.settle(call_id, response.usage, response.request_id)
    response.content = whole_characters(response.content)
    return call_id, response


async def _invoke_free(
    provider: ModelProvider, wire: ModelRequest, estimate: int, *, task_id: str | None, purpose: str, reason: str
) -> tuple[str, ModelResponse]:
    """무료 호출. 장부에는 올리지 않지만 성공과 실패를 모두 기록한다."""
    call = ModelCall(
        id=new_id(),
        task_id=task_id,
        purpose=purpose,
        provider=provider.name,
        model=wire.model,
        billable=False,
        status="FAILED",  # 끝까지 성공해야 바뀐다
        est_input_tokens=estimate,
        max_output_tokens=wire.max_tokens,
        actual_micro=0,
        route_reason=reason,
    )
    started = time.monotonic()
    out = None
    try:
        if provider.restricted:
            # 고른 뒤 상황이 바뀌었을 수 있으므로 보내기 직전에 한 번 더 확인한다.
            if b := exaone_policy.blocker():
                raise ProviderError(b.code, b.message, billing="none")
            await asyncio.sleep(exaone_policy.turn())
            started = time.monotonic()  # 차례를 기다린 시간은 응답 시간에 넣지 않는다
            with read() as s:
                if get_setting(s, "emergency_stop", False):
                    raise ProviderError("EMERGENCY_STOP", "비상 정지 상태입니다.", billing="none")
            if estimate > get_config().exaone_max_input_tokens:
                raise ProviderError("INPUT_TOO_LARGE", f"입력이 너무 깁니다(약 {estimate:,} 토큰).", billing="none")
            out = outbound.prepare(wire)
            wire, call.masked = out.request, out.masked or None
        response = await provider.invoke(wire)
        call.status, call.usage, call.request_id = "SETTLED", response.usage, response.request_id
        response.content = whole_characters(out.restore(response.content) if out else response.content)
        return call.id, response
    except ProviderError as e:
        call.error = redact(f"{e.code}: {e.message}")
        raise
    except asyncio.CancelledError:
        call.error = "CANCELLED"
        raise
    finally:
        call.latency_ms = int((time.monotonic() - started) * 1000)
        with write() as s:
            s.add(call)
