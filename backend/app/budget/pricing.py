"""Claude API 단가표. 단위는 100만 토큰당 micro-USD(정수).

출처: https://platform.claude.com/docs/en/about-claude/pricing (2026-12-22 확인)
단가가 바뀌면 이 파일과 PRICE_VERSION 만 고친다.
"""

from dataclasses import dataclass
from typing import Any

PRICE_VERSION = "2026-12-22"
HAIKU_TIER_LIMIT = 100_000


class UnknownPrice(Exception):
    """단가를 모르는 모델이나 과금 항목. 호출하지 않는다."""


@dataclass(frozen=True)
class Rate:
    input: int
    write_5m: int
    write_1h: int
    read: int
    output: int


_HAIKU_LONG = Rate(500_000, 625_000, 1_000_000, 50_000, 2_500_000)
PRICES: dict[str, Rate] = {
    "claude-haiku-5-5": Rate(100_000, 125_000, 200_000, 10_000, 500_000),
    "claude-sonnet-5-5": Rate(2_000_000, 2_500_000, 4_000_000, 100_000, 10_000_000),
    "claude-sonnet-5-6": Rate(2_000_000, 2_500_000, 4_000_000, 100_000, 10_000_000),
    "claude-opus-5-6": Rate(4_000_000, 5_000_000, 8_000_000, 200_000, 20_000_000),
    "claude-opus-5-5": Rate(4_000_000, 5_000_000, 8_000_000, 200_000, 20_000_000),
    "claude-fable-5-2": Rate(8_000_000, 10_000_000, 16_000_000, 200_000, 40_000_000),
}
# ALLOW_PREMIUM_MODELS 로 풀어야 하는 모델. Opus 5.6 은 화면에서 보관 조건에 동의해야 열린다(guard.reserve)
PREMIUM = {"claude-opus-5-5", "claude-fable-5-2"}


def rate_for(model: str, prompt_tokens: int) -> Rate:
    if model not in PRICES:
        raise UnknownPrice(f"단가를 확인하지 못한 모델입니다: {model}")
    if model == "claude-haiku-5-5" and prompt_tokens > HAIKU_TIER_LIMIT:
        return _HAIKU_LONG
    return PRICES[model]


def _ceil(numerator: int) -> int:
    return -(-numerator // 1_000_000)


def max_cost(model: str, input_tokens: int, max_output: int) -> int:
    """예약액. 입력 전체가 5분 캐시 쓰기 단가로 과금되고 출력을 다 쓴다고 본다."""
    r = rate_for(model, input_tokens)
    return _ceil(input_tokens * r.write_5m + max_output * r.output)


_TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def actual_cost(model: str, usage: dict[str, Any]) -> int:
    """응답 usage 로 계산한 실제 비용. 모르는 과금 요소가 있으면 UnknownPrice.

    생각 토큰은 output_tokens 에, 그림 토큰은 input_tokens 에 이미 들어 있어 따로 더하지 않는다.
    """
    if usage.get("input_tokens") is None or usage.get("output_tokens") is None:
        raise UnknownPrice("응답에 사용량이 없습니다.")
    inp, out, written, read = (int(usage.get(k) or 0) for k in _TOKEN_KEYS)
    if any(v for v in (usage.get("server_tool_use") or {}).values()):
        raise UnknownPrice("예상하지 않은 서버 도구 과금이 있습니다.")
    if usage.get("speed") not in (None, "standard"):
        raise UnknownPrice("예상하지 않은 속도 요금이 있습니다.")
    if usage.get("inference_geo") == "us":
        raise UnknownPrice("예상하지 않은 지역 요금이 있습니다.")
    r = rate_for(model, inp + written + read)
    w1h = int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    return _ceil(inp * r.input + (written - w1h) * r.write_5m + w1h * r.write_1h + read * r.read + out * r.output)
