"""LG AI연구원 K-EXAONE 연결. OpenAI 호환 형식과 이 앱의 공통 형식을 서로 바꾼다.

공식 문서: https://docs.exaone.ai/ko/docs/k-exaone (2026-12-16 확인)
문서의 요청 표에는 tools 와 response_format 이 없고 "OpenAI Compatible", "Tool calling / Structured outputs" 라고만
적혀 있다. 그래서 OpenAI 표준 모양으로 보내되, `check.py` 로 실제 동작을 확인하기 전에는 자동으로 쓰지 않는다.
"""

import json
import logging
from typing import Any

import httpx2

from app.core.config import get_config
from app.core.util import new_id, redact
from app.providers import exaone_policy
from app.providers.base import Block, ModelRequest, ModelResponse, ProviderError
from app.providers.models import EXAONE

log = logging.getLogger("exaone")

# 답을 한꺼번에 받으므로 다 쓸 때까지 기다린다. 긴 답은 1초에 33토큰쯤이라 8,192토큰이면 250초다.
# ponytail: 이어 받기(stream)를 쓰면 멈춘 서버를 더 빨리 알아챌 수 있다.
ANSWER_SECONDS = 300
URL = "https://api.exaone.ai/v1/chat/completions"
# 문서 권장: 빠른 답은 low, 어려운 문제는 high
EFFORT = {"chat": "low", "work": "high"}
STOP = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens", "content_filter": "refusal"}
DAY_LIMIT_REST = 3600  # 하루 한도의 초기화 시각은 문서에 없다. 한 시간마다 다시 확인한다.


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b["text"] for b in content if b.get("type") == "text")


def to_messages(request: ModelRequest) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
    for m in request.messages:
        content = m["content"]
        if isinstance(content, str):
            out.append({"role": m["role"], "content": content})
        elif m["role"] == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": _text(content)}
            if thought := "\n".join(b["text"] for b in content if b["type"] == "reasoning"):
                msg["reasoning_content"] = thought
            if calls := [b for b in content if b["type"] == "tool_use"]:
                msg["tool_calls"] = [
                    {
                        "id": b["id"],
                        "type": "function",
                        "function": {"name": b["name"], "arguments": json.dumps(b["input"], ensure_ascii=False)},
                    }
                    for b in calls
                ]
            out.append(msg)
        else:
            # 도구 결과는 요청 바로 뒤에 와야 하므로 먼저 놓고, 덧붙인 글은 그다음에 둔다.
            for b in content:
                if b["type"] == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": _text(b["content"])})
            if rest := _text(content):
                out.append({"role": "user", "content": rest})
    return out


def to_body(request: ModelRequest) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": request.model,
        "messages": to_messages(request),
        "max_tokens": request.max_tokens,
        "temperature": 1.0,
        "top_p": 0.95,
        "reasoning_effort": request.effort or EFFORT.get(request.use, "high"),
        "chat_template_kwargs": {"preserve_thinking": True},
        "stream": False,
    }
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]},
            }
            for t in request.tools
        ]
    if request.schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": request.schema, "strict": True},
        }
    return body


def _call(raw: dict[str, Any]) -> Block:
    """도구 요청 하나. 번호는 겹치지 않게 새로 붙인다(다른 모델로 이어 갈 때도 유효한 모양)."""
    f = raw["function"]
    # 숫자가 우연히 13자리 이어지면 개인정보 검사가 주민등록번호로 보고 전송을 막는다. 번호는 글자로만 만든다.
    letters = new_id().replace("-", "").translate(str.maketrans("0123456789", "ghijklmnop"))
    block: Block = {"type": "tool_use", "id": f"ex_{letters}", "name": str(f["name"]), "input": {}}
    try:
        args = json.loads(f.get("arguments") or "{}")
        if not isinstance(args, dict):
            raise ValueError
        block["input"] = args
    except ValueError:
        block["_broken"] = True  # 하네스가 실행하지 않고 다시 요청하게 한다
    return block


def from_response(data: dict[str, Any]) -> ModelResponse:
    try:
        choice = data["choices"][0]
        msg = choice["message"]
        text = (msg.get("content") or "").strip()
        calls = [_call(c) for c in msg.get("tool_calls") or []]
        usage = data.get("usage") or {}
        out = {
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
            "reasoning_tokens": int(usage.get("reasoning_tokens") or 0),
        }
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
        raise ProviderError("BAD_RESPONSE", "K-EXAONE의 답을 이해할 수 없습니다.", billing="none") from e
    blocks: list[Block] = [{"type": "text", "text": text}] if text else []
    blocks += calls
    if blocks and (thought := (msg.get("reasoning_content") or "").strip()):
        blocks.insert(0, {"type": "reasoning", "text": thought})
    stop = STOP.get(choice.get("finish_reason") or "", "end_turn")
    if calls and stop == "end_turn":
        stop = "tool_use"
    return ModelResponse(blocks, stop, out, str(data.get("model") or EXAONE), data.get("id"))


def _charged(data: dict[str, Any], headers: httpx2.Headers) -> bool:
    """무료인데 요금이 적혀 있으면 유료로 바뀐 것으로 본다."""
    usage = data.get("usage")
    fields = [*(usage.items() if isinstance(usage, dict) else []), *headers.items()]
    for k, v in fields:
        if any(w in k.lower() for w in ("cost", "price", "charge", "billed")):
            try:
                if float(v) > 0:
                    return True
            except (TypeError, ValueError):
                continue
    return False


class ExaoneProvider:
    name = "exaone"
    billable = False
    restricted = True

    def __init__(self, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def count_tokens(self, request: ModelRequest) -> int | None:
        return None

    async def invoke(self, request: ModelRequest) -> ModelResponse:
        key = get_config().exaone_api_key.get_secret_value().strip()
        try:
            async with httpx2.AsyncClient(
                timeout=httpx2.Timeout(ANSWER_SECONDS, connect=10), transport=self._transport, follow_redirects=False
            ) as client:
                r = await client.post(URL, json=to_body(request), headers={"Authorization": f"Bearer {key}"})
        except httpx2.TimeoutException as e:
            raise ProviderError("TIMEOUT", "K-EXAONE의 답을 기다리다 시간이 초과됐습니다.", billing="none") from e
        except httpx2.HTTPError as e:
            raise ProviderError("CONNECTION", "K-EXAONE에 연결하지 못했습니다.", billing="none") from e

        limits = exaone_policy.record_limits(r.headers)
        try:
            data = r.json()
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        if r.status_code != 200:
            raise self._error(r, data, limits)
        if _charged(data, r.headers):
            exaone_policy.hold("PAID", "K-EXAONE 응답에 요금이 표시되어 있어 더 부르지 않습니다.")
        result = from_response(data)
        result.request_id = r.headers.get("x-request-id") or result.request_id
        return result

    def _error(self, r: httpx2.Response, data: dict[str, Any], limits: dict[str, Any]) -> ProviderError:
        error = data.get("error")
        said = redact(str(data.get("description") or (isinstance(error, dict) and error.get("message")) or ""))[:200]
        code = r.status_code
        # 한도가 남아 있는데도 거절하는 때가 있다. 서버가 적은 까닭과 그때의 남은 한도를 로그에 남긴다.
        log.warning("K-EXAONE %s: %s %s", code, said or redact(r.text)[:200], limits)
        if code == 402 or (code in (400, 401, 403, 429) and exaone_policy.PAID_WORDS.search(said)):
            exaone_policy.hold("PAID", "K-EXAONE이 요금을 요구했습니다. 무료 제공이 끝났을 수 있어 멈췄습니다.")
            return ProviderError("PAID", "K-EXAONE이 유료로 바뀐 것 같아 부르지 않습니다.", billing="none")
        if code == 401:
            exaone_policy.mark_key_invalid()
            return ProviderError("AUTH", "K-EXAONE이 API 키를 거절했습니다(만료 또는 오타).", billing="none")
        if code == 429:
            wait = exaone_policy.retry_after(r.headers)
            if "busy" in said.lower() and limits.get("day", {}).get("remaining") != 0:
                return ProviderError("BUSY", "K-EXAONE 서버가 붐빕니다.", billing="none", retry_after=wait)
            if limits.get("day", {}).get("remaining") == 0:
                wait = max(wait or 0, DAY_LIMIT_REST)
            wait = wait or 10.0
            exaone_policy.cool_down(wait)
            return ProviderError("RATE_LIMIT", "K-EXAONE 호출 한도에 닿았습니다.", billing="none", retry_after=wait)
        if code >= 500:
            return ProviderError("SERVER", f"K-EXAONE 서버에 문제가 있습니다({code}).", billing="none")
        detail = f": {said}" if said else ""
        return ProviderError(f"HTTP_{code}", f"K-EXAONE이 요청을 거절했습니다({code}){detail}", billing="none")
