"""실제 Claude API 연결. `anthropic` 을 가져오는 유일한 파일이며 gateway 만 이 클래스를 쓴다."""

import asyncio
import logging
from typing import Any

import anthropic
import httpx2

from app.core.config import get_config
from app.core.util import redact
from app.providers.base import ModelRequest, ModelResponse, ProviderError
from app.providers.models import MODELS

log = logging.getLogger("claude")

# 답을 흘려 받으므로 읽기 시간은 이벤트와 이벤트 사이의 간격이다. 오래 생각해도 서버가 신호를 보내는 동안은 끊지 않는다.
TIMEOUT = httpx2.Timeout(120.0, connect=10.0)
ANSWER_SECONDS = 600  # 신호만 오고 끝나지 않는 답을 기다리는 가장 긴 시간
KNOWN = {"text", "thinking", "redacted_thinking", "tool_use"}


def _own(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """다른 모델의 생각 기록은 Claude 형식이 아니므로 뺀다. Claude 의 생각 기록은 받은 그대로 돌려보낸다."""
    return [
        m
        if isinstance(m["content"], str)
        else {**m, "content": [b for b in m["content"] if b.get("type") != "reasoning"]}
        for m in messages
    ]


def _block(b: Any) -> dict[str, Any]:
    out: dict[str, Any] = b.model_dump(mode="json", exclude_unset=True)
    out.pop("parsed_output", None)  # SDK 가 덧붙인 값. 돌려보내면 요청이 거절된다
    if out["type"] not in KNOWN:  # 내용은 적지 않는다
        log.warning("처음 보는 응답 블록이 있어 실행하지 않고 기록에만 남깁니다: %s", out["type"])
    return out


class ClaudeProvider:
    name = "claude"
    billable = True
    restricted = False

    def __init__(self, client: anthropic.AsyncAnthropic | None = None) -> None:
        # 자동 재시도는 예산 예약 없이 요청을 다시 보내므로 끈다.
        self._client = client or anthropic.AsyncAnthropic(
            api_key=get_config().anthropic_api_key.get_secret_value(), max_retries=0, timeout=TIMEOUT
        )

    def _params(self, r: ModelRequest) -> dict[str, Any]:
        """temperature, thinking, tool_choice 는 보내지 않는다. 5.6 은 생각을 끌 수 없고 이 값들을 거절한다."""
        p: dict[str, Any] = {"model": r.model, "messages": _own(r.messages)}
        if r.system:
            p["system"] = r.system
        if r.tools:
            p["tools"] = r.tools
        if effort := r.effort or (MODELS[r.model].effort if r.model in MODELS else None):
            p["output_config"] = {"effort": effort}
        if get_config().prompt_cache and r.use == "work":
            p["cache_control"] = {"type": "ephemeral"}
        return p

    async def count_tokens(self, request: ModelRequest) -> int | None:
        try:
            result = await self._client.messages.count_tokens(**self._params(request))
        except anthropic.BadRequestError as e:  # 본 호출도 같은 까닭으로 거절당한다
            raise self._status(e) from e
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
            raise ProviderError("TOKEN_COUNT_FAILED", "입력 크기를 확인하지 못했습니다.", billing="none") from e
        return result.input_tokens

    async def invoke(self, request: ModelRequest) -> ModelResponse:
        try:
            async with (
                asyncio.timeout(ANSWER_SECONDS),
                self._client.messages.stream(**self._params(request), max_tokens=request.max_tokens) as stream,
            ):
                m = await stream.get_final_message()
                request_id = stream.request_id
        except anthropic.AuthenticationError as e:
            raise ProviderError("AUTH", "API 키가 올바르지 않습니다.", billing="none") from e
        except anthropic.RateLimitError as e:
            wait = e.response.headers.get("retry-after", "")
            raise ProviderError(
                "RATE_LIMIT",
                "Claude 요청이 잠시 몰려 있습니다.",
                billing="none",
                retry_after=float(wait) if wait.replace(".", "", 1).isdigit() else 30.0,
            ) from e
        except anthropic.APIStatusError as e:
            raise self._status(e) from e
        except (anthropic.APITimeoutError, TimeoutError) as e:
            raise ProviderError("TIMEOUT", "Claude 응답을 기다리다 시간이 초과됐습니다.", billing="unknown") from e
        except (anthropic.APIConnectionError, httpx2.HTTPError) as e:
            # 연결 자체가 안 됐다면 요청이 나가지 않았다.
            sent = not isinstance(e.__cause__, httpx2.ConnectError)
            raise ProviderError(
                "CONNECTION",
                "Claude에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.",
                billing="unknown" if sent else "none",
            ) from e
        except ValueError as e:  # 도구 입력이 JSON 으로 읽히지 않는다
            raise ProviderError("BAD_RESPONSE", "Claude의 답을 이해할 수 없습니다.", billing="unknown") from e
        return ModelResponse(
            content=[_block(b) for b in m.content],
            stop_reason=m.stop_reason or "",
            usage=m.usage.model_dump(mode="json"),
            model=m.model,
            request_id=request_id,
        )

    @staticmethod
    def _status(e: anthropic.APIStatusError) -> ProviderError:
        code, said = e.status_code, redact(str(e.message))[:300]
        log.warning("Claude %s: %s", code, said)
        if code < 400:  # 답을 흘려 받던 중에 온 오류. 이미 요금이 생겼을 수 있다
            return ProviderError("STREAM", "Claude가 답하던 중에 오류가 났습니다.", billing="unknown")
        if "credit balance" in said.lower():
            return ProviderError("NO_CREDIT", "Claude Console의 선불 크레딧이 부족합니다.", billing="none")
        # 4xx 는 처리 전에 거절된 요청이다. 5xx 는 처리 여부를 알 수 없다.
        return ProviderError(f"HTTP_{code}", f"Claude API 오류({code})", billing="none" if code < 500 else "unknown")
