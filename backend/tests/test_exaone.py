"""K-EXAONE 추가 지시: 라우팅 · 장애 처리 · 개인정보 차단 · 비용 통제. 실제 API 는 부르지 않는다."""

import json
import re
import time
from datetime import date, timedelta

import httpx2
import pytest
from sqlalchemy import select

from app.agents import harness
from app.budget import gateway
from app.core.config import get_config
from app.core.util import now_iso
from app.db import session
from app.db.migrate import OWNER_ID
from app.db.models import Conversation, LedgerEntry, ModelCall, Task
from app.memory import store
from app.providers import check, exaone_policy, outbound
from app.providers.base import ModelRequest, ModelResponse, ProviderError
from app.providers.claude import ClaudeProvider
from app.providers.exaone import ExaoneProvider, from_response, to_body
from app.providers.fake import FakeProvider, use
from app.providers.models import EXAONE, MODELS
from app.providers.router import PRACTICE, ModelRouter, Unavailable
from app.tools import files, registry
from app.worker import Worker
from tests.test_engine import drain, events, get, make_task, resume

KEY = "exa-test-0123456789abcdef"


@pytest.fixture
def setenv(monkeypatch):
    def put(**kw):
        for k, v in kw.items():
            monkeypatch.setenv(k, str(v))
        get_config.cache_clear()

    return put


@pytest.fixture
def exaone(setenv, monkeypatch):
    """K-EXAONE 만 켜진 상태."""
    monkeypatch.setattr(exaone_policy, "GAP", 0)  # 호출 간격은 그 시험에서만 실제로 기다린다
    setenv(MODEL_PROVIDER="auto", EXAONE_API_KEY=KEY)
    exaone_policy.update(
        consent={"at": now_iso(), "terms": "t1"},
        docs={"at": now_iso(), "tried_at": now_iso(), "free": True, "error": None, "terms": "t1", "changelog": "c1"},
        check={"tools": True, "structured": True, "model": EXAONE, "changelog": "c1"},
    )


@pytest.fixture
def both(exaone, setenv):
    """Claude 도 켜진 상태."""
    setenv(ANTHROPIC_API_KEY="test-key", ALLOW_LIVE_API="true")
    with session.write() as s:
        session.put_setting(s, "live_consent", True)


def calls():
    with session.read() as s:
        return list(s.scalars(select(ModelCall).order_by(ModelCall.created_at)))


def team(ex=(), cl=()):
    e, c = FakeProvider(list(ex), plays="exaone"), FakeProvider(list(cl), plays="claude")
    return e, c, Worker(router=ModelRouter(claude=c, exaone=e))


def pick(tid, messages=(), mode=None):
    return ModelRouter(*(FakeProvider([], plays=p) for p in ("claude", "exaone", "fake"))).pick(
        get(tid), list(messages), mode
    )


def chat(text="안녕", **kw):
    return make_task(text, kind="chat", caps=(), **kw)


IMAGE = [{"role": "user", "content": [{"type": "tool_result", "content": [{"type": "image"}]}]}]

# ── 라우팅 ───────────────────────────────────────────────────


def test_auto_policy(both):
    """Claude 를 켜 두었어도 '자동'은 무료인 K-EXAONE 만 고른다. 유료는 직접 고를 때만 쓴다."""
    for tid in (
        chat(),
        make_task(),
        make_task(escalated=True),
        make_task(caps=("gui",)),
        make_task(caps=("web", "gui")),
    ):
        r = pick(tid)
        assert (r.model, r.provider.name) == (EXAONE, "exaone") and "무료" in r.reason
    assert pick(make_task(caps=("gui",))).desktop_mode == "accessibility" and pick(chat()).desktop_mode is None
    assert pick(make_task(), IMAGE).model == EXAONE
    for tid, mode in ((make_task(caps=("gui",)), "vision"), (make_task(caps=("gui",), screen_mode="vision"), None)):
        with pytest.raises(Unavailable, match="직접 골라") as e:
            pick(tid, mode=mode)
        assert e.value.code == "NEEDS_CLAUDE"


def test_auto_waits_for_tool_check(both):
    for broken in (None, {"tools": False, "structured": True, "model": EXAONE}, {"tools": True, "model": EXAONE}):
        exaone_policy.update(check=broken)
        with pytest.raises(Unavailable) as e:
            pick(chat())
        assert e.value.code == "EXAONE_UNVERIFIED"


@pytest.mark.parametrize("off", [{"MODEL_PROVIDER": "claude"}, {"EXAONE_API_KEY": ""}, {"USAGE_MODE": "commercial"}])
def test_auto_is_never_paid_even_when_only_claude_is_connected(both, setenv, off):
    """쓸 수 있는 것이 Claude 하나뿐이어도 '자동'이 돈을 쓰지 않는다. 연습 모드의 답을 실제 답처럼 주지도 않는다."""
    setenv(**off)
    for tid in (chat(), make_task(), make_task(escalated=True), make_task(caps=("gui",))):
        with pytest.raises(Unavailable, match="직접 골라"):
            pick(tid)
    assert pick(chat(model_choice="claude-haiku-5-5")).model == "claude-haiku-5-5"


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"])
def test_chosen_claude_can_see_either_way(both, model):
    with session.write() as s:
        session.put_setting(s, "opus_consent", {"at": "x"})
    desk = {"caps": ("gui",), "model_choice": model}
    assert pick(make_task(**desk)).desktop_mode == "vision"
    assert pick(make_task(**desk, screen_mode="accessibility")).desktop_mode == "accessibility"
    assert pick(make_task(**desk), mode="accessibility").desktop_mode == "accessibility"


def test_opus_waits_for_the_retention_consent(both):
    with pytest.raises(Unavailable, match="30일") as e:
        pick(chat(model_choice="claude-opus-5-6"))
    assert e.value.code == "RETENTION_CONSENT"


def test_manual_choice_is_never_replaced(both):
    assert pick(chat(model_choice="claude-sonnet-5-5")).model == "claude-sonnet-5-5"
    assert pick(make_task(model_choice=EXAONE, escalated=True)).model == EXAONE
    assert pick(chat(model_choice="practice-rules")).practice
    # 직접 고르면 K-EXAONE 도 가상 데스크톱을 맡는다. 다만 화면 그림으로 시작한 작업을 도중에 이어받지는 못한다.
    desk = make_task(caps=("gui",), model_choice=EXAONE)
    assert pick(desk).desktop_mode == "accessibility"
    with pytest.raises(Unavailable) as e:
        pick(desk, mode="vision")
    assert e.value.code == "MODEL_UNSUITABLE"
    exaone_policy.hold("PAID", "유료")
    with pytest.raises(Unavailable) as e:
        pick(chat(model_choice=EXAONE))
    assert e.value.code == "PAID"


def test_practice_only_when_nothing_is_connected(env, exaone, setenv):
    assert pick(chat()).model == EXAONE
    r = pick(make_task(caps=("gui",)))  # 화면 작업을 연습 규칙으로 몰래 바꾸지 않고 글로 다루는 방식으로 맡긴다
    assert (r.model, r.desktop_mode) == (EXAONE, "accessibility")
    assert pick(make_task(), IMAGE).model == EXAONE
    exaone_policy.hold("PAID", "유료")
    with pytest.raises(Unavailable):
        pick(chat())
    setenv(MODEL_PROVIDER="fake")
    assert pick(chat()).practice


def test_registry_matches_tool_definitions():
    assert not MODELS[EXAONE].vision and not MODELS[EXAONE].computer_use and not MODELS[EXAONE].paid
    for caps in (["web"], ["web", "gui"]):
        defs = registry.definitions(registry.for_task("work", caps))
        if "gui" not in caps:
            assert all(t["function"]["parameters"]["type"] == "object" for t in to_body(_req(tools=defs))["tools"])


async def test_calls_are_recorded_with_reason_and_time(both):
    tid = chat()
    _, c, w = team(["반가워요"])
    await drain(w)
    call = calls()[0]
    assert (call.provider, call.billable, call.actual_micro, call.status) == ("exaone", False, 0, "SETTLED")
    assert "K-EXAONE" in call.route_reason and call.latency_ms is not None and call.usage is not None
    assert get(tid).model == "K-EXAONE 2.5" and events(tid, "model_call")[0].payload["reason"] == call.route_reason
    assert not c.requests
    with session.read() as s:
        assert s.scalar(select(LedgerEntry)) is None


async def test_task_does_not_fall_back_to_practice_midway(exaone, setenv):
    tid = make_task()
    _, _, w = team([[use("ask_user", question="?")]])
    await drain(w)
    setenv(MODEL_PROVIDER="fake")
    resume(tid, "x")
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("PAUSED_POLICY", "MODEL_UNAVAILABLE")


# ── 장애 처리 ─────────────────────────────────────────────────


def limited(wait=5):
    return ProviderError("RATE_LIMIT", "한도", billing="none", retry_after=wait)


async def _wake(w, tid):
    with session.write() as s:
        s.get_one(Task, tid).not_before = now_iso(-1)
    await drain(w)


async def test_trouble_never_moves_the_task_to_a_paid_model(both):
    """한도에 두 번 더 걸려도 Claude 로 넘어가지 않는다. 사용자가 모델을 고르면 그때 이어 간다."""
    tid = chat()
    e, c, w = team([limited()] * 3, ["Claude 답"])
    await drain(w)
    for _ in range(2):
        assert get(tid).status == "RETRY_WAIT" and not c.requests
        await _wake(w, tid)
    assert (get(tid).status, len(e.requests), len(c.requests)) == ("WAITING_USER", 3, 0)
    assert "다른 모델을 골라" in get(tid).status_detail
    with session.write() as s:
        s.get_one(Task, tid).model_choice = "claude-haiku-5-5"
    resume(tid)
    await drain(w)
    assert get(tid).status == "COMPLETED" and len(c.requests) == 1
    assert [x.status for x in calls()] == ["FAILED"] * 3 + ["SETTLED"] and calls()[-1].actual_micro > 0


@pytest.mark.parametrize("off", [{"MODEL_PROVIDER": "claude"}, {"EXAONE_API_KEY": ""}, {"USAGE_MODE": "commercial"}])
async def test_a_free_task_never_turns_paid_when_the_free_model_goes_away(both, setenv, off):
    """붐벼서 쉬는 사이 K-EXAONE 을 꺼도 '자동'이 Claude 로 바뀌지 않는다."""
    tid = chat()
    _, c, w = team([limited()], ["Claude 답"])
    await drain(w)
    setenv(**off)
    await _wake(w, tid)
    assert get(tid).status == "PAUSED_POLICY" and "직접 골라" in get(tid).status_detail and not c.requests
    resume(tid)  # 이어서 하기만으로도 넘어가지 않는다
    await drain(w)
    assert get(tid).status == "PAUSED_POLICY" and not c.requests
    with session.write() as s:
        s.get_one(Task, tid).model_choice = "claude-haiku-5-5"
    resume(tid)
    await drain(w)
    assert get(tid).status == "COMPLETED" and len(c.requests) == 1


def test_the_screen_is_told_which_model_auto_means(both, setenv):
    """'자동 (무료)'라고 적힌 단추가 유료 모델을 부르면 안 된다."""
    from app.api.system import models

    assert models()["auto"] == "k-exaone"
    setenv(EXAONE_API_KEY="")
    assert models()["auto"] == "k-exaone"  # 쓸 수 없는 까닭은 그 모델의 blocker 에 있다
    setenv(ANTHROPIC_API_KEY="")
    assert models()["auto"] == PRACTICE


async def test_long_limit_waits_until_the_server_allows(both):
    tid = chat()
    e, c, w = team([limited(3600)], ["ok"])
    await drain(w)
    assert get(tid).status == "RETRY_WAIT" and get(tid).not_before > now_iso(3500)
    assert len(e.requests) == 1 and not c.requests


def test_waits_grow_and_spread_out(monkeypatch):
    busy, slow = (ProviderError(c, "x", billing="none") for c in ("BUSY", "SERVER"))
    monkeypatch.setattr(harness.random, "uniform", lambda a, b: a)
    assert [harness.retry_wait(busy, n) for n in (1, 2, 3, 4, 5, 24)] == [2, 3, 4.5, 6.75, 10, 10]
    assert [harness.retry_wait(slow, n) for n in (1, 2)] == [10, 20]
    # 서버가 알려 준 시간이 먼저다
    assert harness.retry_wait(ProviderError("BUSY", "x", billing="none", retry_after=40), 1) == 40
    monkeypatch.undo()
    assert len({harness.retry_wait(busy, 5) for _ in range(20)}) > 10


async def test_busy_server_is_retried_often_but_not_forever(exaone):
    """붐벼서 거절당한 것은 0.1초 만에 돌아온다. 짧게 여러 번 부르되 끝은 있고, 끝나면 모두 잠깐 쉰다."""
    tid = chat()
    e, _, w = team([ProviderError("BUSY", "붐빔", billing="none")] * (harness.MAX_BUSY_RETRY + 1) + ["됐다"])
    await drain(w)
    for n in range(1, harness.MAX_BUSY_RETRY + 1):
        t = get(tid)
        assert t.status == "RETRY_WAIT" and t.not_before <= now_iso(harness.BUSY_WAIT_MOST * 1.3)
        assert f"({n}/{harness.MAX_BUSY_RETRY})" in t.status_detail
        await _wake(w, tid)
    assert get(tid).status == "WAITING_USER" and len(e.requests) == harness.MAX_BUSY_RETRY + 1
    assert get(tid).checkpoint["refused"] == harness.MAX_BUSY_RETRY + 1
    other = chat()  # 쉬는 동안에는 다른 작업도 부르지 않고, 끝나면 저절로 이어 간다
    await drain(w)
    assert (get(other).status, get(other).error_code) == ("RETRY_WAIT", "COOLDOWN")
    assert len(e.requests) == harness.MAX_BUSY_RETRY + 1
    exaone_policy.update(cooldown_until="")
    await _wake(w, other)
    assert get(other).status == "COMPLETED"


async def test_no_endless_retry_without_claude(exaone):
    tid = chat()
    e, _, w = team([limited()] * 3)
    await drain(w)
    await _wake(w, tid)
    await _wake(w, tid)
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("WAITING_USER", "RATE_LIMIT") and len(e.requests) == 3


async def test_manual_exaone_never_spends_on_claude(both):
    tid = chat(model_choice=EXAONE)
    _, c, w = team([ProviderError("BAD_RESPONSE", "이상함", billing="none")])
    await drain(w)
    assert get(tid).status == "WAITING_USER" and not c.requests


async def test_chosen_claude_still_obeys_budget(both, setenv):
    setenv(BUDGET_TASK_USD="0")
    tid = chat(model_choice="claude-haiku-5-5")
    _, c, w = team([])
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("PAUSED_BUDGET", "BUDGET_TASK") and not c.requests


async def test_budget_stop_leaves_free_model_working(both, setenv):
    setenv(BUDGET_STOP_USD="0")
    a, b = chat(escalated=True), chat(model_choice="claude-haiku-5-5")
    _, c, w = team(["무료로 답"])
    await drain(w)
    assert get(a).status == "COMPLETED" and not c.requests
    assert (get(b).status, get(b).error_code) == ("PAUSED_POLICY", "BUDGET_STOP")


async def test_loop_on_exaone_stops_without_claude(both):
    tid = make_task()
    same = [use("files_read", name="없음.txt")]
    e, c, w = team([same] * 4, [[use("ask_user", question="?")]])
    await drain(w)
    assert get(tid).error_code == "LOOP_DETECTED" and len(e.requests) == 4 and not c.requests


# ── 도구 호출 검증 ──────────────────────────────────────────────


async def test_written_json_is_not_a_tool_call(both):
    tid = make_task()
    fake_call = '```json\n{"name": "files_write", "arguments": {"name": "a.md", "content": "x"}}\n```'
    e, _, w = team([fake_call, [use("ask_user", question="?")]])
    await drain(w)
    assert get(tid).error_code == "QUESTION" and not events(tid, "artifact")
    assert "도구 호출 기능으로" in json.dumps(e.requests[1].messages, ensure_ascii=False)


async def test_broken_arguments_are_not_run(both):
    tid = make_task()
    raw = {"function": {"name": "files_write", "arguments": '{"name": "a.md", '}}
    bad = from_response({"choices": [{"message": {"tool_calls": [raw]}, "finish_reason": "tool_calls"}]})
    e, _, w = team([bad, [use("ask_user", question="?")]])
    await drain(w)
    result = e.requests[1].messages[-1]["content"][0]
    assert result["is_error"] and "JSON이 아니어서" in result["content"][0]["text"]
    assert get(tid).error_code == "QUESTION"


# ── 개인정보 ──────────────────────────────────────────────────


def _req(text="안녕", **kw):
    return ModelRequest(EXAONE, "지시문", [{"role": "user", "content": text}], **kw)


def sent(text):
    return outbound.prepare(_req(text)).request.messages[0]["content"]


@pytest.mark.parametrize(
    "secret",
    [
        "900101-1234567", "９００１０１-１２３４５６７", "900101 1234567", "4111 1111 1111 1111", "4111111111111111",
        "sk-ant-api03-abcdefghijk", "hunter2!!", "110-234-567890", "M123A4567", "11-12-123456-78",
        "010-1234-5678", "0​10-1234-5678", "+82 10 1234 5678", "02-345-6789", "(031) 123-4567",
        "hong@example.com", "서울특별시 강남구 테헤란로 123", "101동 1502호", "김민수",
        "010 - 1234 - 5678", "010–1234–5678", "010)1234-5678", "(010) 1234-5678", "010/1234/5678", "02 - 123 - 4567",
        "900101 - 1234567", "900101–1234567", "4111 - 1111 - 1111 - 1111", "4111–1111–1111–1111",
        "hong @ example.com", "hong(at)example.com",
    ],
)  # fmt: skip
def test_personal_data_never_leaves(secret):
    before = {
        "hunter2!!": "비밀번호는 ",
        "110-234-567890": "국민은행 계좌 ",
        "M123A4567": "여권번호 ",
        "김민수": "받는 사람: ",
    }
    out = sent(f"이 내용 정리해 줘. {before.get(secret, '')}{secret} 입니다")
    digits = "".join(ch for ch in out if ch.isdigit())
    assert secret not in out and "[" in out and len(digits) <= 1, out


def test_names_next_to_titles():
    out = sent("김민수 씨와 이영희 부장에게 보낼 글. 고객님, 이용자님, 사용자님께 안내")
    assert "김민수" not in out and "이영희" not in out and "고객님, 이용자님, 사용자님" in out


def test_call_numbers_never_look_like_a_phone_number():
    """도구 호출 번호는 가리지 않고 보낸다. 숫자가 이어지면 전송 검사가 전화번호로 보고 막는다."""
    ids = [use("desktop_set_text", text=str(n))["id"] for n in range(50)]
    assert len(set(ids)) == 50 and not any(re.search(r"\d{4}", i) for i in ids)


@pytest.mark.parametrize("tail", ["에게", "한테", "께서", "이랑", "하고", "", "은"])
def test_names_are_hidden_with_any_particle(tail):
    assert "김민수" not in sent(f"김민수 씨{tail} 보낼 글")
    assert "김민수" not in sent(f"김민수 님{tail} 보낼 글")


def test_a_hidden_name_stays_hidden_in_later_turns():
    """모델의 답에서 이름을 되돌려 저장하므로, 다음 차례에는 호칭 없이 이름만 남는다."""

    def out(*texts):
        roles = ("user", "assistant")
        messages = [{"role": roles[i % 2], "content": [{"type": "text", "text": t}]} for i, t in enumerate(texts)]
        r = outbound.prepare(ModelRequest(EXAONE, "", messages)).request.messages
        return [m["content"][0]["text"] for m in r]

    turns = ["받는 사람: 이영희", "이영희에게 보낼 글입니다.", "이영희가 좋아할까?"]
    assert "이영희" not in str(out(*turns))
    assert out(*turns)[0] == out(turns[0])[0]
    # 이미 보낸 글은 나중에 고치지 않는다. 고치면 Claude 가 이력이 바뀌었다고 거절한다
    late = ["박민수가 온대", "네", "받는 사람: 박민수", "박민수에게 전할까요?"]
    assert out(*late)[0] == late[0] and "박민수" not in str(out(*late)[2:])
    assert out("이름: 이유", "이유는 모르지만 자유이유식")[1].endswith("자유이유식")  # 다른 낱말 속은 건드리지 않는다


@pytest.mark.parametrize(
    "ok",
    ["2026-12-16 10:30", "ISBN 978-89-12345-67-8", "가격 1,234,567원", "https://n.example.com/a/001/0012345678",
     "버전 3.12.10", "주문 2026121600012", "대출 금리와 우울증 통계를 조사해 줘"],
)  # fmt: skip
def test_ordinary_text_is_untouched(ok):
    assert sent(ok) == ok


def test_secret_in_json_text_is_removed():
    out = sent('설정 파일이야 {"password": "hunter22", "api_key" : "abcd1234"}')
    assert "hunter22" not in out and "abcd1234" not in out


def test_next_line_after_account_number_survives():
    assert sent("입금 계좌 110-123-456789\n2026-12-17 오후 3시") == "입금 계좌 [계좌번호 제거됨]\n2026-12-17 오후 3시"


def test_line_breaks_in_page_text_survive_masking(exaone):
    """도구 결과는 JSON 글이다. 줄바꿈 표시(\\n)의 n 이 이메일에 붙으면 되돌린 주소가 틀린다."""
    page = json.dumps({"ok": True, "page_text": "문의\ninfo@example.com\n\tsales@example.com"}, ensure_ascii=False)
    result = {"type": "tool_result", "tool_use_id": "x", "content": [{"type": "text", "text": page}]}
    r = _req()
    r.messages = [{"role": "user", "content": [result]}]
    out = outbound.prepare(r)
    body = json.loads(out.request.messages[0]["content"][0]["content"][0]["text"])
    assert body == {"ok": True, "page_text": "문의\n[이메일 1]\n\t[이메일 2]"}
    back = out.restore([{"type": "text", "text": "[이메일 1], [이메일 2]"}])
    assert back[0]["text"] == "info@example.com, sales@example.com"


def test_sensitive_topic_about_a_person_is_blocked():
    for text in ("엄마가 우울증 진단을 받았어", "나는 노조 활동을 해", "김민수 씨가 투병 중이야"):
        with pytest.raises(ProviderError) as e:
            outbound.prepare(_req(text))
        assert e.value.code == "PRIVACY_BLOCKED" and e.value.billing == "none"


def test_whole_memory_is_never_sent(exaone):
    for i in range(9):
        store.add(f"좋아하는 것 {i}번은 책이다")
    body = [f"- 좋아하는 것 {i}번은 책이다" for i in range(9)]
    outbound.prepare(_req("\n".join(body[:8])))
    with pytest.raises(ProviderError) as e:
        outbound.prepare(_req("\n".join(body)))
    assert e.value.code == "PRIVACY_BLOCKED"


def test_api_keys_and_images_are_not_sent(exaone):
    with pytest.raises(ProviderError):
        outbound.prepare(_req(f"이걸 써 {KEY}"))
    shot = {"type": "image", "source": {"type": "base64", "data": "QUJD"}}
    msg = {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": [shot]}]}
    out = outbound.prepare(ModelRequest(EXAONE, "s", [msg]))
    assert "QUJD" not in json.dumps(out.request.messages) and "보내지 않았습니다" in str(out.request.messages)


async def test_masked_values_come_back_only_locally(both):
    """이름표로 보내고, 답과 도구 입력에서는 원래 값으로 되돌린다. 비밀 값은 되돌리지 않는다."""
    tid = make_task("kim@example.com 과 비밀번호는 hunter2!! 를 메모.md 로 저장해 줘")

    def write(r):
        text = json.dumps(r.messages, ensure_ascii=False)
        assert "kim@example.com" not in text and "hunter2" not in text and "[이메일 1]" in text
        return [use("files_write", name="메모.md", content="메일 [이메일 1] 비번 [비밀 값 제거됨]"),
                use("ask_user", question="[이메일 1] 맞나요?")]  # fmt: skip

    _, _, w = team([write])
    await drain(w)
    from app.tools import files

    saved = files.safe_path(tid, "메모.md").read_text("utf-8")
    assert "kim@example.com" in saved and "hunter2" not in saved
    assert get(tid).status_detail == "kim@example.com 맞나요?"
    assert calls()[0].masked == {"이메일": 1, "비밀 값": 1}


async def test_blocked_text_waits_for_the_user(both):
    text = "엄마가 암에 걸려 투병 중이야. 위로 편지를 써 줘"
    tid = chat(text)
    e, c, w = team([], ["편지"])
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("WAITING_USER", "PRIVACY_BLOCKED")
    assert not e.requests and not c.requests and "PRIVACY_BLOCKED" in calls()[0].error
    chat(text, model_choice="claude-haiku-5-5")  # 사용자가 직접 고르면 보낼 수 있다
    await drain(w)
    assert len(c.requests) == 1


async def test_claude_path_is_masked_too(both):
    tid = chat("kim@example.com 기억나?", model_choice="claude-haiku-5-5")
    _, c, w = team([], ["[이메일 1] 기억나요"])
    await drain(w)
    assert "kim@example.com" not in str(c.requests[0].messages) and calls()[0].masked == {"이메일": 1}
    assert get(tid).result["text"] == "kim@example.com 기억나요"


# ── 사용 조건: 비상업 · 키 만료 · 무료 여부 ───────────────────────────


async def test_every_condition_fails_closed(exaone, setenv):
    async def refused(code):
        p = FakeProvider([], plays="exaone")
        with pytest.raises(ProviderError) as e:
            await gateway.invoke(p, _req(), task_id=None)
        assert e.value.code == code and not p.requests
        assert calls()[-1].status == "FAILED" and calls()[-1].actual_micro == 0

    for mode in ("commercial", "shared"):
        setenv(USAGE_MODE=mode)
        await refused("USAGE_MODE")
    setenv(USAGE_MODE="personal", MODEL_PROVIDER="claude")
    await refused("OFF")
    setenv(MODEL_PROVIDER="auto", EXAONE_API_KEY="")
    await refused("NO_KEY")
    setenv(EXAONE_API_KEY=KEY, EXAONE_KEY_ISSUED_ON=date.today() - timedelta(days=31))
    await refused("KEY_EXPIRED")
    setenv(EXAONE_KEY_ISSUED_ON="")
    old = exaone_policy.state()["docs"]
    exaone_policy.update(docs={**old, "at": now_iso(-8 * 86400)})
    await refused("DOCS_STALE")
    exaone_policy.update(docs=old, cooldown_until=now_iso(100))
    await refused("COOLDOWN")
    exaone_policy.update(cooldown_until=now_iso(-1), consent=None)
    await refused("NO_CONSENT")


def test_key_expiry_notice_and_replacement(exaone, setenv):
    k = exaone_policy.key_status()
    assert (k["days_left"], k["exact"], k["warn"]) == (30, False, False)
    setenv(EXAONE_KEY_ISSUED_ON=date.today() - timedelta(days=24))
    k = exaone_policy.key_status()
    assert (k["days_left"], k["exact"], k["warn"], k["expired"]) == (6, True, True, False)
    exaone_policy.mark_key_invalid()
    assert exaone_policy.blocker().code == "KEY_INVALID"
    setenv(EXAONE_API_KEY=KEY + "new", EXAONE_KEY_ISSUED_ON="")
    assert exaone_policy.blocker() is None
    assert KEY not in json.dumps(exaone_policy.state())


def docs_site(changelog="본 서비스는 현재 무료로 제공됩니다.", terms="약관 본문 " * 300, status=200):
    return httpx2.MockTransport(
        lambda r: httpx2.Response(
            status, text=f"<html><script>x</script><p>{changelog if 'changelog' in str(r.url) else terms}</p></html>"
        )
    )


async def test_docs_watch_stops_on_paid_or_new_terms(exaone):
    await exaone_policy.check_docs(docs_site())
    exaone_policy.consent()
    assert exaone_policy.blocker() is None and not exaone_policy.verified()  # 변경 기록이 달라 다시 확인해야 한다
    assert not exaone_policy.docs_due()

    await exaone_policy.check_docs(docs_site(status=500))  # 잠깐 못 읽은 것만으로 멈추지 않는다
    assert exaone_policy.blocker() is None
    await exaone_policy.check_docs(docs_site(terms="새 약관 " * 300))
    assert exaone_policy.blocker().code == "TERMS_CHANGED"
    exaone_policy.consent()
    assert exaone_policy.blocker() is None
    for text in ("2027년부터 유료로 전환됩니다. 본 서비스는 현재 무료로 제공됩니다.", "안내문이 사라짐"):
        await exaone_policy.check_docs(docs_site(changelog=text))
        assert exaone_policy.blocker().code == "PAID"
        with pytest.raises(ValueError):
            exaone_policy.consent()


# ── HTTP 형식 (모의 서버) ──────────────────────────────────────────


def server(status=200, body=None, headers=None, seen=None):
    def handle(r):
        if seen is not None:
            seen.append((r, json.loads(r.content)))
        return httpx2.Response(status, json=body, headers=headers or {})

    return ExaoneProvider(httpx2.MockTransport(handle))


def answer(finish="stop", usage=None, **msg):
    return {
        "id": "x", "model": "k-exaone",
        "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": None, **msg}}],
        "usage": usage or {"prompt_tokens": 22, "completion_tokens": 218, "reasoning_tokens": 209},
    }  # fmt: skip


async def test_request_shape_follows_docs(exaone):
    seen = []
    headers = {"x-request-id": "r1", "x-day-rate-limit": "100", "x-day-rate-limit-remaining": "99"}
    p = server(body=answer(content="\n\n안녕하세요", reasoning_content="생각"), headers=headers, seen=seen)
    _, r = await gateway.invoke(p, _req(use="chat", max_tokens=100), task_id=None)
    req, body = seen[0]
    assert str(req.url) == "https://api.exaone.ai/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}" and KEY not in json.dumps(body)
    assert body["model"] == "k-exaone" and body["stream"] is False and body["max_tokens"] == 100
    assert body["reasoning_effort"] == "low" and "tools" not in body and "response_format" not in body
    assert r.text == "안녕하세요" and r.stop_reason == "end_turn" and r.request_id == "r1"
    assert r.usage == {"input_tokens": 22, "output_tokens": 218, "reasoning_tokens": 209}
    assert exaone_policy.state()["limits"]["day"] == {"limit": 100, "remaining": 99}


def test_tool_history_round_trip():
    raw = {"id": "call_1", "function": {"name": "browser_open_url", "arguments": '{"url": "https://a.kr"}'}}
    r = from_response(answer("tool_calls", tool_calls=[raw, raw], reasoning_content="열어 보자"))
    a, b = r.tool_uses
    assert a["input"] == {"url": "https://a.kr"} and a["id"] != b["id"] and r.stop_reason == "tool_use"
    # 번호에 숫자가 이어지면 개인정보 검사가 주민등록번호로 본다. 2026-12-21 실제 작업이 이렇게 멈췄다.
    assert not any(c.isdigit() for c in a["id"] + b["id"]) and re.fullmatch(r"[a-zA-Z0-9_-]+", a["id"])
    results = [
        {"type": "tool_result", "tool_use_id": x["id"], "content": [{"type": "text", "text": "ok"}]} for x in (a, b)
    ]
    thinking = {"type": "thinking", "thinking": "c", "signature": "s"}
    history = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": [thinking, *r.content]},
        {"role": "user", "content": [*results, {"type": "text", "text": "안내"}]},
    ]
    out = to_body(ModelRequest(EXAONE, "s", history))["messages"]
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert out[2]["reasoning_content"] == "열어 보자" and "signature" not in json.dumps(out)
    assert [c["id"] for c in out[2]["tool_calls"]] == [m["tool_call_id"] for m in out[3:5]]
    wire = ClaudeProvider(client=object())._params(ModelRequest("claude-haiku-5-5", "s", history))["messages"]
    assert [x["type"] for x in wire[1]["content"]] == ["thinking", "tool_use", "tool_use"]


def test_odd_responses():
    assert from_response(answer("length", content="잘린")).stop_reason == "max_tokens"
    assert from_response(answer(reasoning_content="생각만")).content == []
    for bad in ({}, {"choices": []}, {"choices": [{"message": {"tool_calls": [{}]}}]}, {"choices": [{"message": "x"}]}):
        with pytest.raises(ProviderError) as e:
            from_response(bad)
        assert e.value.code == "BAD_RESPONSE"


@pytest.mark.parametrize(
    ("status", "body", "headers", "code", "wait"),
    [
        (429, {}, {"retry-after": "1", "retry-after-ms": "630"}, "RATE_LIMIT", 0.63),
        (429, {}, {"retry-after": "7"}, "RATE_LIMIT", 7),
        (429, {}, {}, "RATE_LIMIT", 10),
        (429, {"error": {"message": "service is busy, please retry later"}}, {}, "BUSY", None),
        (429, {}, {"retry-after": "1", "x-day-rate-limit": "9", "x-day-rate-limit-remaining": "0"}, "RATE_LIMIT", 3600),
        (401, {"result_code": 401, "description": "invalid"}, {}, "AUTH", None),
        (402, {}, {}, "PAID", None),
        (403, {"description": "결제 수단을 등록하세요"}, {}, "PAID", None),
        (500, {"result_code": 500, "description": "temporary"}, {}, "SERVER", None),
        (422, {"description": "bad"}, {}, "HTTP_422", None),
        (302, {}, {"location": "https://evil.example"}, "HTTP_302", None),
    ],
)  # fmt: skip
async def test_errors(exaone, status, body, headers, code, wait):
    seen = []
    with pytest.raises(ProviderError) as e:
        await server(status, body, headers, seen).invoke(_req())
    assert (e.value.code, e.value.billing, len(seen)) == (code, "none", 1)
    assert e.value.retry_after == (pytest.approx(wait) if wait else None)
    after = {"AUTH": "KEY_INVALID", "PAID": "PAID"}.get(code, "COOLDOWN" if wait == 3600 else None)
    assert (b.code if (b := exaone_policy.blocker()) else None) == after


async def test_connection_errors(exaone):
    for exc, code in ((httpx2.ReadTimeout("x"), "TIMEOUT"), (httpx2.ConnectError("x"), "CONNECTION")):

        def boom(r, exc=exc):
            raise exc

        with pytest.raises(ProviderError) as e:
            await ExaoneProvider(httpx2.MockTransport(boom)).invoke(_req())
        assert e.value.code == code


async def test_a_long_answer_is_waited_for(exaone):
    """답을 한꺼번에 받으므로 다 쓸 때까지 기다려야 한다. 2026-12-22~24의 긴 답은 1초에 33토큰쯤(중앙값)이었다."""
    seen = []

    def answer(r):
        seen.append(r.extensions["timeout"]["read"])
        return httpx2.Response(500)

    with pytest.raises(ProviderError):
        await ExaoneProvider(httpx2.MockTransport(answer)).invoke(_req())
    assert seen[0] >= get_config().exaone_max_output_tokens / 33


async def test_price_in_response_stops_next_call(exaone):
    usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_cost": 0.002}
    p = server(body=answer(content="답", usage=usage))
    await gateway.invoke(p, _req(), task_id=None)
    with pytest.raises(ProviderError) as e:
        await gateway.invoke(p, _req(), task_id=None)
    assert e.value.code == "PAID"


# ── 연결 확인 ─────────────────────────────────────────────────


def obedient(r):
    """도구를 제대로 쓰는 모델 흉내."""
    last = r.messages[-1]["content"]
    if r.schema:
        return '{"city": "가람시", "population": 1200}'
    if isinstance(last, list):
        return "제목: " + json.loads(last[0]["content"][0]["text"])["title"]
    return [use("browser_open_url", url="https://example.com")] if r.tools else "확인"


async def test_compat_check_turns_on_auto(both):
    exaone_policy.update(check=None)
    c = await check.run(FakeProvider([obedient] * 4, plays="exaone"))
    assert c["tools"] and c["structured"] and len(c["items"]) == 4 and exaone_policy.verified()
    assert pick(chat()).model == EXAONE and {x.purpose for x in calls()} == {"dev"}


def careful(r):
    """2026-12-17 실제 K-EXAONE 의 행동. 본문이 없는 결과를 받으면 답하지 않고 본문을 더 읽으려 한다."""
    last = r.messages[-1]["content"]
    if isinstance(last, list) and "page_text" not in json.loads(last[0]["content"][0]["text"]):
        return [use("browser_get_text")]
    return obedient(r)


async def test_check_shows_a_page_like_the_real_tool(both):
    exaone_policy.update(check=None)
    await check.run(FakeProvider([careful] * 4, plays="exaone"))
    assert exaone_policy.verified()


async def test_check_keeps_the_pace_the_server_allows(both, monkeypatch):
    """2026-12-17 실제 연결에서 나온 일: 1초에 한 번만 받는데 연달아 보내 세 번째 호출이 거절됐다."""
    monkeypatch.setattr(exaone_policy, "GAP", 1.2)
    exaone_policy.update(check=None)
    came = []

    def server(http):
        now, body = time.monotonic(), json.loads(http.content)
        early = bool(came) and now - came[-1] < 1
        came.append(now)
        headers = {"x-second-rate-limit": "1", "x-second-rate-limit-remaining": "0"}
        if early:
            return httpx2.Response(429, json={}, headers=headers)
        last = body["messages"][-1]
        if "response_format" in body:
            msg = {"content": '{"city": "가람시", "population": 1200}'}
        elif last["role"] == "tool":
            msg = {"content": json.loads(last["content"])["title"]}
        elif "tools" in body:
            f = {"name": "browser_open_url", "arguments": '{"url": "https://example.com"}'}
            msg = {"tool_calls": [{"id": "1", "type": "function", "function": f}]}
        else:
            msg = {"content": "확인"}
        return httpx2.Response(200, json={"choices": [{"message": msg, "finish_reason": "stop"}]}, headers=headers)

    await check.run(ExaoneProvider(httpx2.MockTransport(server)))
    assert [c.error for c in calls()] == [None] * 4 and exaone_policy.verified()
    assert all(c.latency_ms < 1000 for c in calls())  # 순서를 기다린 시간은 응답 시간이 아니다


def test_turns_are_shared_and_survive_clock_change(exaone, monkeypatch):
    monkeypatch.setattr(exaone_policy, "GAP", 1.2)
    waits = [exaone_policy.turn() for _ in range(3)]
    assert waits == pytest.approx([0, 1.2, 2.4], abs=0.3)
    exaone_policy.update(next_at=time.time() + 86_400)  # 시계가 하루 뒤로 감
    assert exaone_policy.turn() <= 5
    exaone_policy.update(next_at=0, limits={"second": {"limit": 10, "remaining": 9}})  # 한도가 늘면 따라간다
    exaone_policy.turn()
    assert exaone_policy.turn() < 0.2


@pytest.mark.parametrize(
    "replies",
    [
        [
            "확인",
            '{"name": "browser_open_url", "arguments": {"url": "https://example.com"}}',
            '{"city": "a", "population": 1}',
        ],
        ["확인", [use("browser_open_url", link="https://example.com")], '{"city": "a", "population": 1}'],
        [
            "확인",
            [use("browser_open_url", url="https://example.com")],
            "모르겠습니다",
            '{"city": "a", "population": 1}',
        ],
        ["확인", [use("browser_open_url", url="https://example.com")], lambda r: obedient(r), "인구는 1명"],
        [ProviderError("SERVER", "서버 문제", billing="none")],
    ],
)
async def test_compat_check_rejects_imitations(both, replies):
    exaone_policy.update(check=None)
    await check.run(FakeProvider(replies, plays="exaone"))
    assert not exaone_policy.verified()


def test_response_object_type():
    assert isinstance(from_response(answer(content="a")), ModelResponse)


def test_signed_in_site_is_not_sent(exaone):
    from app.tools.login import remember_site

    outbound.prepare(_req("https://mail.example.com/ 을 봐 줘"))
    remember_site("www.example.com")
    with pytest.raises(ProviderError) as e:
        outbound.prepare(_req("https://mail.Example.com/ 을 봐 줘"))
    assert e.value.code == "PRIVACY_BLOCKED" and "example.com" in e.value.message


@pytest.mark.parametrize(
    "login, page",
    [("accounts.google.com", "mail.google.com/mail"), ("nid.naver.com", "mail.naver.com/v2"),
     ("m.site.co.kr", "my.site.co.kr/orders")],
)  # fmt: skip
def test_whole_site_counts_as_signed_in(exaone, login, page):
    """로그인은 하위 주소끼리 이어진다. 로그인한 주소와 다른 하위 주소의 내용도 보내지 않는다."""
    from app.tools.login import remember_site

    remember_site(login)
    with pytest.raises(ProviderError) as e:
        outbound.prepare(_req(f"https://{page} 의 내용"))
    assert e.value.code == "PRIVACY_BLOCKED"
    outbound.prepare(_req("https://www.other.co.kr/ 의 내용"))


async def test_answer_from_signed_in_site_stays_away_from_exaone(both):
    """로그인한 사이트를 읽고 쓴 답이 대화에 남아도, 로그인을 지운 뒤에도 K-EXAONE 으로 가지 않는다."""
    from app.tools.login import remember_site

    remember_site("mail.example.com")
    with session.write() as s:
        c = Conversation(user_id=OWNER_ID, title="x")
        s.add(c)
        s.flush()
        conv = c.id
    secret = "납품가가 320만 원으로 올랐습니다."
    first = make_task("메일 확인", caps=(), conversation_id=conv, model_choice="claude-sonnet-5-5")
    files.save(first, "메일.txt", "https://mail.example.com/1 납품가 320만 원".encode())
    e, c, w = team([], [[use("files_read", name="메일.txt")], secret, secret])
    await drain(w)
    with session.write() as s:
        session.put_setting(s, "login_sites", [])
    stay = [chat("고마워", conversation_id=conv), make_task("정리해 줘", caps=(), conversation_id=conv)]
    e, c, w = team([])
    await drain(w)
    assert not e.requests and not c.requests and {get(t).error_code for t in stay} == {"PRIVACY_BLOCKED"}
    new = chat("안녕")  # 다른 대화는 그대로 K-EXAONE 이 맡는다
    e, c, w = team(["네"])
    await drain(w)
    assert get(new).status == "COMPLETED" and len(e.requests) == 1
