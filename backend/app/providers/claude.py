"""실제 Claude API 연결. `anthropic` 을 가져오는 유일한 파일이며 gateway 만 이 클래스를 쓴다."""

from typing import Any

import anthropic
import httpx2

from app.core.config import get_config
from app.providers.base import ModelRequest, ModelResponse, ProviderError

# 생각 토큰도 출력 상한에 포함되므로 낮은 단계에서 시작한다.
EFFORT = {"claude-haiku-5-5": "low", "claude-sonnet-5-5": "medium"}


def _own(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """다른 모델의 생각 기록은 Claude 형식이 아니므로 뺀다."""
    return [
        m
        if isinstance(m["content"], str)
        else {**m, "content": [b for b in m["content"] if b.get("type") != "reasoning"]}
        for m in messages
    ]


class ClaudeProvider:
    name = "claude"
    billable = True
    restricted = False

    def __init__(self, client: anthropic.AsyncAnthropic | None = None) -> None:
        # 자동 재시도는 예산 예약 없이 요청을 다시 보내므로 끈다.
        self._client = client or anthropic.AsyncAnthropic(
            api_key=get_config().anthropic_api_key.get_secret_value(), max_retries=0, timeout=120.0
        )

    def _params(self, r: ModelRequest) -> dict[str, Any]:
        p: dict[str, Any] = {"model": r.model, "system": r.system, "messages": _own(r.messages)}
        if r.tools:
            p["tools"] = r.tools
        if effort := EFFORT.get(r.model):
            p["output_config"] = {"effort": effort}
        if get_config().prompt_cache:
            p["cache_control"] = {"type": "ephemeral"}
        return p

    async def count_tokens(self, request: ModelRequest) -> int | None:
        try:
            result = await self._client.messages.count_tokens(**self._params(request))
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
            raise ProviderError("TOKEN_COUNT_FAILED", "입력 크기를 확인하지 못했습니다.", billing="none") from e
        return result.input_tokens

    async def invoke(self, request: ModelRequest) -> ModelResponse:
        try:
            m = await self._client.messages.create(**self._params(request), max_tokens=request.max_tokens)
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
            # 4xx 는 처리 전에 거절된 요청이다. 5xx 는 처리 여부를 알 수 없다.
            billing = "none" if e.status_code < 500 else "unknown"
            raise ProviderError(f"HTTP_{e.status_code}", f"Claude API 오류({e.status_code})", billing=billing) from e
        except anthropic.APITimeoutError as e:
            raise ProviderError("TIMEOUT", "Claude 응답을 기다리다 시간이 초과됐습니다.", billing="unknown") from e
        except anthropic.APIConnectionError as e:
            # 연결 자체가 안 됐다면 요청이 나가지 않았다.
            sent = not isinstance(e.__cause__, httpx2.ConnectError)
            raise ProviderError(
                "CONNECTION",
                "Claude에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.",
                billing="unknown" if sent else "none",
            ) from e
        return ModelResponse(
            content=[b.model_dump(mode="json", exclude_unset=True) for b in m.content],
            stop_reason=m.stop_reason or "",
            usage=m.usage.model_dump(mode="json"),
            model=m.model,
            request_id=m._request_id,
        )
