"""모델 공급자 공통 계약. 메시지와 도구 블록은 Claude Messages API 형식을 그대로 쓴다.

Claude 에 없는 것은 하나뿐이다: {"type": "reasoning", "text": …} 는 K-EXAONE 의 생각 기록이며 K-EXAONE 에만 돌려보낸다.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

Block = dict[str, Any]


@dataclass
class ModelRequest:
    model: str
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    max_tokens: int = 2_048
    use: str = "chat"  # chat | work. 생각의 깊이와 캐시를 정할 때만 쓴다
    effort: str | None = None  # 사용자가 고른 사고 수준. 비우면 모델의 기본
    schema: dict[str, Any] | None = None  # 정해진 JSON 모양으로 답하게 할 때
    private: bool = False  # 로그인한 사이트의 내용이 섞여 있음. restricted 공급자에게 보내지 않는다


@dataclass
class ModelResponse:
    content: list[Block]
    stop_reason: str
    usage: dict[str, Any]
    model: str
    request_id: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(b["text"] for b in self.content if b["type"] == "text").strip()

    @property
    def tool_uses(self) -> list[Block]:
        return [b for b in self.content if b["type"] == "tool_use"]


class ProviderError(Exception):
    """billing: none=과금되지 않음이 확실, unknown=알 수 없음."""

    def __init__(self, code: str, message: str, *, billing: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.billing, self.retry_after = code, message, billing, retry_after


class ModelProvider(Protocol):
    name: str
    billable: bool
    # 약관상 개인정보를 보낼 수 없는 공급자. gateway 가 보내기 전에 가리고 확인한다.
    restricted: bool

    async def invoke(self, request: ModelRequest) -> ModelResponse: ...

    async def count_tokens(self, request: ModelRequest) -> int | None: ...
