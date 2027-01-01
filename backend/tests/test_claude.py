"""Claude 5.6 대응: 모델 등록, 가격, 스트리밍 응답, 종료 사유, 사고 수준. 실제 API 대신 같은 모양의 응답을 만들어 보낸다."""

import json

import anthropic
import httpx2
import pytest

from app.budget import pricing
from app.core.config import get_config
from app.db import session
from app.db.models import ModelCall
from app.providers.base import ModelRequest, ModelResponse, ProviderError
from app.providers.claude import ClaudeProvider
from app.providers.fake import FakeProvider, use
from app.providers.models import MODELS
from app.tools import gui, registry
from tests.test_engine import drain, events, make_task, play
from tests.test_exaone import setenv  # noqa: F401 준비물

HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"
THOUGHT = {"type": "thinking", "thinking": "", "signature": "c2lnbmF0dXJl"}


# ── 응답을 흘려 보내는 가짜 서버 ─────────────────────────────


def stream(*blocks, stop="end_turn", model=SONNET, usage=None):
    """공식 문서의 스트리밍 이벤트 순서대로 만든 응답."""
    u = {"input_tokens": 40, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1}
    out = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": u | (usage or {}),
            },
        },
        {"type": "ping"},
    ]  # fmt: skip
    for i, b in enumerate(blocks):
        empty, deltas = dict(b), []
        if b["type"] == "text":
            empty, deltas = b | {"text": ""}, [{"type": "text_delta", "text": b["text"]}]
        elif b["type"] == "thinking":
            empty, deltas = b | {"signature": ""}, [{"type": "signature_delta", "signature": b["signature"]}]
        elif b["type"] == "tool_use":
            empty = b | {"input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": json.dumps(b["input"], ensure_ascii=False)}]
        out.append({"type": "content_block_start", "index": i, "content_block": empty})
        out += [{"type": "content_block_delta", "index": i, "delta": d} for d in deltas]
        out.append({"type": "content_block_stop", "index": i})
    end = {"output_tokens": 25} | {k: v for k, v in (usage or {}).items() if k == "output_tokens"}
    out.append({"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": end})
    return [*out, {"type": "message_stop"}]


def sse(rows):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in rows)


def claude(reply, sent=None):
    """reply 는 이벤트 목록, httpx2.Response, 예외 가운데 하나다."""

    def handle(request):
        if sent is not None:
            sent.append(json.loads(request.content))
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx2.Response):
            return reply
        return httpx2.Response(
            200, text=sse(reply), headers={"content-type": "text/event-stream", "request-id": "req_9"}
        )

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
    return ClaudeProvider(anthropic.AsyncAnthropic(api_key="test", http_client=http, max_retries=0))


def req(model=SONNET, **kw):
    return ModelRequest(model, "s", [{"role": "user", "content": "안녕"}], **kw)


# ── 등록부와 가격 ────────────────────────────────────────────


def test_new_models_are_registered_with_official_limits():
    for m in (HAIKU, SONNET, OPUS):
        info = MODELS[m]
        assert info.paid and info.vision and info.modes == ("vision", "accessibility")
        assert info.efforts == ("low", "medium", "high") and info.best_for
    assert MODELS[SONNET].effort == MODELS[OPUS].effort == "medium"
    assert MODELS[HAIKU].effort is None  # 공식 기본 설정에 맡긴다
    assert MODELS["claude-sonnet-5-5"].legacy and not MODELS[SONNET].legacy
    assert MODELS["k-exaone"].modes == ("accessibility",) and not MODELS["k-exaone"].vision
    cfg = get_config()
    assert (cfg.claude_model_default, cfg.claude_model_complex, cfg.claude_model_expert) == (HAIKU, SONNET, OPUS)


@pytest.mark.parametrize(
    ("model", "usage", "micro"),
    [
        (SONNET, {"input_tokens": 1_000_000, "output_tokens": 0}, 2_000_000),
        (SONNET, {"input_tokens": 0, "output_tokens": 1_000_000}, 10_000_000),
        (OPUS, {"input_tokens": 1_000_000, "output_tokens": 0}, 4_000_000),
        (OPUS, {"input_tokens": 0, "output_tokens": 1_000_000}, 20_000_000),
        # 캐시: 5분 쓰기 1.25배, 1시간 쓰기 2배, 읽기는 정가의 1/20
        (OPUS, {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 1_000_000}, 200_000),
        (SONNET, {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 1_000_000}, 100_000),
        (SONNET, {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 1_000_000}, 2_500_000),
        (
            OPUS,
            {
                "input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 1_000_000,
                "cache_creation": {"ephemeral_1h_input_tokens": 1_000_000},
            },
            8_000_000,
        ),
        # 생각 토큰은 출력 토큰에 이미 들어 있다. 따로 적혀 와도 더하지 않는다
        (SONNET, {"input_tokens": 0, "output_tokens": 100, "output_tokens_details": {"thinking_tokens": 80}}, 1_000),
    ],
)  # fmt: skip
def test_price_of_new_models(model, usage, micro):
    assert pricing.actual_cost(model, usage) == micro


def test_haiku_long_prompt_counts_cached_tokens_toward_the_tier():
    short = {"input_tokens": 1_000, "output_tokens": 0, "cache_read_input_tokens": 99_000}
    long = {"input_tokens": 1_000, "output_tokens": 0, "cache_read_input_tokens": 99_001}
    assert pricing.actual_cost(HAIKU, short) == 100 + 990
    assert pricing.actual_cost(HAIKU, long) == 500 + 4_951


# ── 보내는 모양 ──────────────────────────────────────────────


def test_request_has_only_fields_the_model_accepts(setenv):  # noqa: F811
    p = ClaudeProvider(client=object())
    for m in (HAIKU, SONNET, OPUS):
        body = p._params(req(m, use="work"))
        assert not {"temperature", "top_p", "top_k", "thinking", "tool_choice"} & set(body)
        assert body["cache_control"] == {"type": "ephemeral"}  # 여러 번 이어 부르는 일은 앞부분을 다시 쓴다
    assert "output_config" not in p._params(req(HAIKU))
    assert p._params(req(OPUS))["output_config"] == {"effort": "medium"}
    assert p._params(req(OPUS, effort="low"))["output_config"] == {"effort": "low"}
    assert "cache_control" not in p._params(req(SONNET))  # 한 번 묻고 끝나는 대화는 캐시에 쓰는 값만 더 든다


STANDARD = {
    "type", "properties", "required", "additionalProperties", "description", "enum", "const", "anyOf", "allOf", "items",
    "prefixItems", "default", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "$ref", "$defs",
    "title", "format", "pattern",
}  # fmt: skip


def test_every_tool_schema_is_plain_json_schema():
    """5.6 은 nullable 같은 표준 밖의 낱말이 있으면 요청을 거절한다."""

    def walk(schema, where):
        assert set(schema) <= STANDARD, (where, set(schema) - STANDARD)
        for k in ("properties", "$defs"):
            for name, sub in schema.get(k, {}).items():
                walk(sub, f"{where}.{name}")
        for k in ("anyOf", "allOf", "prefixItems"):
            for sub in schema.get(k, []):
                walk(sub, where)
        for k in ("items", "additionalProperties"):
            if isinstance(schema.get(k), dict):
                walk(schema[k], where)

    seen = 0
    for kind, caps, mode, env in (
        ("chat", [], None, "docker"), ("work", ["web", "gui"], "vision", "docker"),
        ("work", ["web", "gui"], "accessibility", "docker"), ("work", ["gui"], "accessibility", "windows"),
    ):  # fmt: skip
        for t in registry.definitions(registry.for_task(kind, caps, mode, env)):
            if t is not gui.TOOLSET:
                walk(t["input_schema"], t["name"])
                assert t["input_schema"]["additionalProperties"] is False
                seen += 1
    assert seen > 40


# ── 받은 응답 ────────────────────────────────────────────────


async def test_answer_is_read_by_block_type_and_thinking_is_kept_as_is():
    sent = []
    call = {"type": "tool_use", "id": "toolu_1", "name": "ask_user", "input": {"question": "어디요?"}}
    hidden = {"type": "redacted_thinking", "data": "ZW5j"}
    p = claude(
        stream(
            THOUGHT, hidden, {"type": "text", "text": "잠깐만요"}, call, stop="tool_use", usage={"output_tokens": 77}
        ),
        sent,
    )
    r = await p.invoke(req(max_tokens=500))
    assert r.content == [THOUGHT, hidden, {"type": "text", "text": "잠깐만요"}, call]
    assert r.text == "잠깐만요" and r.tool_uses == [call] and r.stop_reason == "tool_use"
    assert r.model == SONNET and r.request_id == "req_9"
    assert r.usage["input_tokens"] == 40 and r.usage["output_tokens"] == 77
    assert sent[0]["stream"] is True and sent[0]["max_tokens"] == 500


async def test_unknown_blocks_and_stop_reasons_do_not_break_reading(caplog):
    odd = {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {}}
    new = {"type": "brand_new_block", "secret_words": "생각 내용"}
    r = await claude(stream(odd, new, stop="schema_enforcement_failed")).invoke(req())
    assert r.stop_reason == "schema_enforcement_failed" and not r.tool_uses
    assert [b["type"] for b in r.content] == ["server_tool_use", "brand_new_block"]
    assert "brand_new_block" in caplog.text and "생각 내용" not in caplog.text


@pytest.mark.parametrize(
    ("reply", "code", "billing"),
    [
        (httpx2.Response(401, json={"error": {"type": "authentication_error", "message": "x"}}), "AUTH", "none"),
        (httpx2.Response(400, json={"error": {"type": "invalid_request_error", "message": "x"}}), "HTTP_400", "none"),
        (httpx2.Response(529, json={"error": {"type": "overloaded_error", "message": "x"}}), "HTTP_529", "unknown"),
        # 답을 보내다 난 오류는 상태가 200 이다. 이미 요금이 생겼을 수 있다
        (
            [*stream()[:2], {"type": "error", "error": {"type": "overloaded_error", "message": "x"}}],
            "STREAM",
            "unknown",
        ),
        (httpx2.ConnectError("no"), "CONNECTION", "none"),
        (httpx2.ReadTimeout("slow"), "TIMEOUT", "unknown"),
        (httpx2.ReadError("cut"), "CONNECTION", "unknown"),
    ],
)
async def test_errors_never_claim_a_started_answer_was_free(reply, code, billing):
    with pytest.raises(ProviderError) as e:
        await claude(reply).invoke(req())
    assert (e.value.code, e.value.billing) == (code, billing)


async def test_missing_credit_is_explained():
    r = httpx2.Response(
        400, json={"error": {"type": "invalid_request_error", "message": "Your credit balance is too low to access"}}
    )
    with pytest.raises(ProviderError, match="크레딧") as e:
        await claude(r).invoke(req())
    assert e.value.code == "NO_CREDIT" and e.value.billing == "none"


# ── 종료 사유 ────────────────────────────────────────────────


def reply(*blocks, stop):
    return ModelResponse(list(blocks), stop, {"input_tokens": 10, "output_tokens": 5}, HAIKU)


@pytest.mark.parametrize("stop", ["max_tokens", "model_context_window_exceeded", "pause_turn", "something_new", ""])
async def test_tools_run_only_when_the_model_stopped_to_use_them(stop):
    ask = use("ask_user", question="어디요?")
    t, p = await play([reply(ask, stop=stop), "끝났습니다."], make_task())
    result = p.requests[1].messages[-1]["content"][0]
    assert result["is_error"] and "TRUNCATED" in result["content"][0]["text"]
    assert not events(t.id, "action") and t.error_code != "QUESTION"


async def test_schema_failure_is_thrown_away_and_asked_again():
    ask = use("ask_user", question="어디요?")
    t, p = await play([reply(ask, stop="schema_enforcement_failed"), [ask]], make_task())
    assert len(p.requests) == 2 and len(p.requests[1].messages) == 1  # 버린 응답은 대화에 남기지 않는다
    assert t.error_code == "QUESTION" and len(events(t.id, "action")) == 1


async def test_repeated_schema_failure_stops_for_the_user():
    ask = use("ask_user", question="어디요?")
    bad = [reply(ask, stop="schema_enforcement_failed") for _ in range(2)]
    t, p = await play(bad, make_task())
    assert len(p.requests) == 2 and not events(t.id, "action")
    assert (t.status, t.error_code) == ("WAITING_USER", "SCHEMA_FAILED")


async def test_refusal_is_final_and_runs_nothing(setenv):  # noqa: F811
    ask = use("ask_user", question="어디요?")
    t, p = await play([reply(ask, stop="refusal")], make_task())
    assert len(p.requests) == 1 and t.error_code == "REFUSED" and not events(t.id, "action")


async def test_output_room_grows_only_after_an_answer_was_cut():
    cap = get_config().max_output_tokens
    t, p = await play([reply(THOUGHT, stop="max_tokens"), "짧게 답합니다."], make_task(kind="chat", caps=()))
    assert [r.max_tokens for r in p.requests] == [cap, cap * 2]


async def test_an_answer_cut_while_thinking_is_not_told_to_stop_working():
    """생각하다 잘린 것은 일이 끝난 것이 아니다. 마무리하라고 하면 하던 일을 그만둔다."""
    t, p = await play([reply(THOUGHT, stop="max_tokens"), "짧게 답합니다."], make_task(kind="chat", caps=()))
    told = json.dumps(p.requests[1].messages[-1], ensure_ascii=False)
    assert "잘렸습니다" in told and "이어서" in told and "마무리해 주세요" not in told


async def test_rejected_history_is_sent_again_without_old_thoughts():
    """지시문이나 도구가 바뀐 뒤 이어서 하면 예전 생각 기록 때문에 거절당한다. 기록만 빼고 한 번 더 보낸다."""
    think = reply(THOUGHT, use("memory_search", query="x"), stop="tool_use")
    no = ProviderError("HTTP_400", "거절", billing="none")
    t, p = await play([think, no, "답"], make_task(kind="chat", caps=()))
    kinds = [[b["type"] for m in r.messages if m["role"] == "assistant" for b in m["content"]] for r in p.requests]
    assert kinds == [[], ["thinking", "tool_use"], ["tool_use"]] and t.status == "COMPLETED"


async def test_counting_tokens_reports_a_rejected_history_the_same_way():
    """크기를 셀 때도 이력이 거절당할 수 있다. 같은 오류로 알려야 생각 기록을 빼고 다시 보낸다."""
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "thinking block"}}
    with pytest.raises(ProviderError) as e:
        await claude(httpx2.Response(400, json=body)).count_tokens(req())
    assert (e.value.code, e.value.billing) == ("HTTP_400", "none")
    with pytest.raises(ProviderError) as e:
        await claude(httpx2.Response(529, json=body)).count_tokens(req())
    assert e.value.code == "TOKEN_COUNT_FAILED"


async def test_task_effort_reaches_the_model_and_is_recorded():
    p = FakeProvider(["답"], plays="claude")
    from app.worker import Worker

    tid = make_task(kind="chat", caps=(), effort="low")
    await drain(Worker(p))
    assert p.requests[0].effort == "low"
    with session.read() as s:
        c = s.query(ModelCall).filter_by(task_id=tid).one()
        assert (c.effort, c.stop_reason, c.response_model) == ("low", "end_turn", HAIKU)
