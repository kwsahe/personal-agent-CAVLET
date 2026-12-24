"""Phase 5 의 안전선: 용도별 개발 예산, 첫 연결 시험(A02) 문턱, Opus 보관 동의, Claude 로 나가는 개인정보."""

import json
import threading
from pathlib import Path

import pytest

from app.budget import gateway, guard
from app.budget.guard import BudgetBlocked
from app.core.config import get_config
from app.db import session
from app.db.models import LedgerEntry, ModelCall
from app.providers import outbound
from app.providers.base import ModelRequest, ModelResponse, ProviderError
from app.providers.fake import FakeProvider, use
from app.tools import gui
from app.worker import Worker
from tests.test_api import api, ok, refused  # noqa: F401 준비물
from tests.test_budget import Paid, blocked, req
from tests.test_engine import drain, get, make_task
from tests.test_exaone import both, exaone, setenv  # noqa: F401 준비물

HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6"


def put(key, value):
    with session.write() as s:
        session.put_setting(s, key, value)


@pytest.fixture
def a02(env):
    """첫 연결 시험을 마치고 Console 금액까지 맞춰 본 상태."""
    put("claude_check", {"ok": True, "console": "match"})


def used(bucket, usd, task_id=None):
    """개발 검증에서 이미 쓴 돈."""
    micro = int(usd * 1e6)
    with session.write() as s:
        c = ModelCall(provider="claude", model=HAIKU, billable=True, status="SETTLED", purpose="dev", bucket=bucket,
                      reserved_micro=0, actual_micro=micro)  # fmt: skip
        s.add(c)
        s.flush()
        s.add(
            LedgerEntry(
                model_call_id=c.id, task_id=task_id, purpose="dev", entry="SETTLE", amount_micro=micro, day="2026-01-01"
            )
        )


def last_call():
    with session.read() as s:
        return s.query(ModelCall).order_by(ModelCall.created_at.desc()).first()


# ── 용도별 예산 ──────────────────────────────────────────────


def test_phase_limits_add_up_to_the_development_budget():
    assert sum(guard.PHASE_LIMITS.values()) == 5_000_000 == int(get_config().budget_dev_test_usd * 1_000_000)
    assert guard.PHASE_LIMITS["a02"] == 200_000 and guard.PHASE_LIMITS["vision"] == 1_500_000


@pytest.mark.parametrize(
    ("model", "request_", "bucket"),
    [
        (HAIKU, {}, "haiku"),
        (SONNET, {}, "sonnet"),
        (OPUS, {}, "opus"),
        # 그림으로 보는 시험은 모델 몫이 아니라 이미지 시험 몫에만 한 번 적는다
        (SONNET, {"tools": [gui.TOOLSET]}, "vision"),
        (HAIKU, {"messages": [{"role": "user", "content": [{"type": "image", "_size": [28, 28]}]}]}, "vision"),
    ],
)
async def test_each_test_call_belongs_to_exactly_one_bucket(a02, model, request_, bucket):
    put("opus_consent", {"at": "x"})
    r = ModelRequest(
        model, "s", request_.get("messages", [{"role": "user", "content": "a"}]), request_.get("tools", [])
    )
    await gateway.invoke(Paid(), r, task_id=None, purpose="dev")
    assert last_call().bucket == bucket
    s = guard.summary()
    assert sum(p["used_micro"] for p in s["phase"]) == s["dev_micro"] == last_call().actual_micro


async def test_bucket_limit_blocks_only_that_bucket(a02):
    used("haiku", 0.49999)
    await blocked("BUDGET_PHASE", purpose="dev")
    p = Paid()
    await gateway.invoke(p, req(SONNET), task_id=None, purpose="dev")  # 다른 용도는 남아 있다
    await gateway.invoke(p, req(HAIKU), task_id=None)  # 평소 일은 개발 예산과 상관없다
    assert p.calls == 2


async def test_development_total_still_applies(a02, setenv):  # noqa: F811
    setenv(BUDGET_DEV_TEST_USD="0.3")
    used("vision", 0.29999)
    await blocked("BUDGET_DEV", purpose="dev")


async def test_first_check_comes_before_any_other_paid_test(env):
    await blocked("A02_FIRST", purpose="dev")
    put("claude_check", {"ok": True, "console": "waiting"})  # 불러 보기만 하고 금액은 아직 맞춰 보지 않았다
    await blocked("A02_FIRST", purpose="dev")
    p = Paid()
    await gateway.invoke(p, req(), task_id=None, purpose="dev", bucket="a02")
    assert p.calls == 1 and last_call().bucket == "a02"


async def test_dev_spending_is_remembered_after_the_database_is_wiped(a02, setenv, tmp_path):  # noqa: F811
    from app.db.migrate import upgrade

    big = {"input_tokens": 0, "output_tokens": 800_000}  # Haiku 로 $0.4
    p = Paid(usage=big)
    with session.write() as s:
        session.put_setting(s, "budget_hold", None)
    await gateway.invoke(p, req(max_tokens=900_000), task_id=None, purpose="dev")
    setenv(DATA_DIR=tmp_path / "new")  # 시험용 DB 로 바꾸거나 새로 설치한 상황
    upgrade()
    put("claude_check", {"ok": True, "console": "match"})
    await blocked("LEDGER_MISMATCH", purpose="dev")
    guard.carry_over()
    assert next(x for x in guard.summary()["phase"] if x["key"] == "haiku")["used_micro"] == 400_000
    await blocked("BUDGET_PHASE", request=req(max_tokens=300_000), purpose="dev")


async def test_a_new_database_does_not_refill_a_bucket(a02, setenv, tmp_path):  # noqa: F811
    """새 DB 에서 쓴 돈은 예전 기록에 더한다. 큰 쪽만 남기면 예전에 쓴 만큼 다시 쓸 수 있게 된다."""
    from app.db.migrate import upgrade

    big = lambda n: Paid(usage={"input_tokens": 0, "output_tokens": n})  # noqa: E731
    await gateway.invoke(big(800_000), req(max_tokens=900_000), task_id=None, purpose="dev")  # $0.4
    setenv(DATA_DIR=tmp_path / "new")
    upgrade()
    put("claude_check", {"ok": True, "console": "match"})
    guard.carry_over()
    haiku = lambda: next(x for x in guard.summary()["phase"] if x["key"] == "haiku")["used_micro"]  # noqa: E731
    for want in (445_000, 490_000):
        await gateway.invoke(big(90_000), req(max_tokens=90_000), task_id=None, purpose="dev")  # $0.045
        assert haiku() == want
    await blocked("BUDGET_PHASE", request=req(max_tokens=90_000), purpose="dev")


async def test_an_answer_without_a_known_price_is_not_used(a02):
    """부르지 않은 모델이 답했거나 모르는 요금이 붙으면 그 답으로 아무것도 하지 않는다."""

    class Other(Paid):
        async def invoke(self, request):
            r = await super().invoke(request)
            r.model = "claude-opus-5-5"
            return r

    async def thrown_away(p):
        with pytest.raises(BudgetBlocked) as e:
            await gateway.invoke(p, req(), task_id=None)
        assert e.value.code == "BUDGET_HOLD" and p.calls == 1

    await thrown_away(Other())
    assert last_call().status == "UNRECONCILED" and last_call().response_model == "claude-opus-5-5"
    odd = {"input_tokens": 1, "output_tokens": 1, "server_tool_use": {"web_search_requests": 1}}
    put("budget_hold", None)
    await thrown_away(Paid(usage=odd))


async def test_reconciling_down_gives_the_bucket_back(a02):
    with pytest.raises(ProviderError):
        await gateway.invoke(
            Paid(error=ProviderError("TIMEOUT", "x", billing="unknown")), req(max_tokens=800_000), task_id=None,
            purpose="dev",
        )  # fmt: skip
    haiku = lambda: next(x for x in guard.summary()["phase"] if x["key"] == "haiku")["used_micro"]  # noqa: E731
    assert haiku() == last_call().reserved_micro > 400_000
    guard.reconcile(last_call().id, 1_000)
    assert haiku() == 1_000


def test_two_processes_cannot_share_the_last_of_a_bucket(a02, setenv):  # noqa: F811
    setenv(MAX_CONCURRENT_MODEL_CALLS="8")
    used("a02", 0.1999)
    got = []

    def go():
        try:
            got.append(guard.reserve(task_id=None, model=HAIKU, provider="claude", est_input=10, max_output=100,
                                     purpose="dev", bucket="a02"))  # fmt: skip
        except BudgetBlocked as e:
            got.append(e.code)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert got.count("BUDGET_PHASE") == 5


async def test_exact_count_is_used_before_giving_up(env):
    """글자 수로 어림한 상한 때문에 막히면 무료 계산 API 로 정확히 센 뒤 다시 본다."""
    text = "가" * 12_000  # 36,000바이트. 실제로는 훨씬 적은 토큰이다
    from decimal import Decimal

    p = Paid(tokens=9_000)
    await gateway.invoke(p, req(SONNET, text, 100), task_id=make_task(), task_cap_usd=Decimal("0.05"))
    assert p.calls == 1 and last_call().est_input_tokens == 9_900
    await blocked("BUDGET_TASK", Paid(tokens=None), req(SONNET, text, 100), task_id=make_task(),
                  task_cap_usd=Decimal("0.05"))  # fmt: skip


async def test_an_answer_from_another_model_is_not_priced_by_guess(env):
    class Other(Paid):
        async def invoke(self, request):
            r = await super().invoke(request)
            return ModelResponse(r.content, r.stop_reason, r.usage, "claude-fable-5-2", "req")

    with pytest.raises(BudgetBlocked):
        await gateway.invoke(Other(), req(), task_id=None)
    assert last_call().status == "UNRECONCILED" and last_call().response_model == "claude-fable-5-2"
    await blocked("BUDGET_HOLD")


# ── Opus 보관 동의 ───────────────────────────────────────────


async def test_opus_needs_consent_to_thirty_day_retention(env):
    await blocked("RETENTION_CONSENT", request=req(OPUS))
    put("opus_consent", {"at": "2026-12-22"})
    p = Paid()
    await gateway.invoke(p, req(OPUS), task_id=None)
    put("opus_consent", None)
    await blocked("RETENTION_CONSENT", p, req(OPUS))
    assert p.calls == 1


# ── Claude 로 나가는 개인정보 ────────────────────────────────


async def talk(text, *script, **kw):
    p = FakeProvider(list(script), plays="claude")
    tid = make_task(text, kind="chat", caps=(), **kw)
    await drain(Worker(p))
    return p, get(tid)


async def test_personal_details_are_hidden_on_the_way_and_restored_here(env):
    said = "010-1234-5678 과 kim@example.com 으로 안내문을 써 줘. 카드는 4111 1111 1111 1111 이야"
    p, t = await talk(said, lambda r: "[전화번호 1], [이메일 1]로 연락 주세요.")
    body = json.dumps(p.requests[0].messages, ensure_ascii=False)
    assert not any(x in body for x in ("5678", "kim@example.com", "4111"))
    assert t.result["text"] == "010-1234-5678, kim@example.com로 연락 주세요."
    assert last_call().masked == {"전화번호": 1, "이메일": 1, "카드번호": 1}


async def test_home_folder_name_never_leaves(env):
    home = str(Path.home())
    p, t = await talk(rf"{home}\문서 를 정리하고 싶어", lambda r: r"[사용자 폴더 1]\문서 를 정리할게요.")
    assert Path.home().name not in json.dumps(p.requests[0].messages, ensure_ascii=False)
    assert t.result["text"] == rf"{home}\문서 를 정리할게요."


async def test_api_key_in_the_text_stops_the_call(both):  # noqa: F811
    p, t = await talk("열쇠는 test-key 야", model_choice=HAIKU)
    assert not p.requests and t.error_code == "PRIVACY_BLOCKED"


def test_thoughts_and_pictures_are_left_untouched():
    """생각 기록의 서명과 그림은 한 글자도 바뀌면 안 된다. 숫자가 이어져 개인정보처럼 보여도 그대로 둔다."""
    think = {"type": "thinking", "thinking": "", "signature": "9001011234567"}
    shot = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "01012345678"}}
    call = use("ask_user", question="?")
    result = {"type": "tool_result", "tool_use_id": call["id"], "content": [shot]}
    r = ModelRequest(
        SONNET, "s", [{"role": "assistant", "content": [think, call]}, {"role": "user", "content": [result]}]
    )
    out = outbound.prepare(r, strict=False)
    assert out.request.messages == r.messages and not out.masked
    assert out.restore([think]) == [think]


async def test_masked_history_stays_identical_between_calls(env):
    """앞서 보낸 글이 다음 호출에서 달라지면 5.6 이 요청을 거절한다."""
    p, _ = await talk(
        "010-1234-5678 기억해 줘",
        [use("memory_search", query="[전화번호 1]")],
        [use("memory_search", query="010-9999-8888")],
        "끝",
    )
    a, b, c = (r.messages for r in p.requests)
    assert b[: len(a)] == a and c[: len(b)] == b
    assert b[1]["content"][0]["input"] == {"query": "[전화번호 1]"}


async def test_claude_may_still_read_signed_in_sites(both):  # noqa: F811
    """K-EXAONE 에는 보내지 않는 로그인한 사이트의 내용도 사용자가 고른 Claude 에는 보낼 수 있다(docs/adr/0004)."""
    r = ModelRequest(HAIKU, "s", [{"role": "user", "content": "mail.naver.com 에서 읽은 글"}], private=True)
    put("login_sites", ["naver.com"])
    assert outbound.prepare(r, strict=False).request.messages == r.messages
    with pytest.raises(ProviderError):
        outbound.prepare(r)


# ── 첫 연결 시험(A02) ────────────────────────────────────────


class Seoul(Paid):
    async def invoke(self, request):
        self.request = request
        r = await super().invoke(request)
        return ModelResponse([{"type": "text", "text": "서울"}], "end_turn", r.usage, request.model, "req_a02")


@pytest.fixture
def ready(both, monkeypatch):  # noqa: F811
    p = Seoul()
    monkeypatch.setattr("app.api.system.claude_provider", lambda: p)
    return p


async def test_first_check_records_everything_and_waits_for_the_console(ready, api):  # noqa: F811
    r = (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]
    assert ready.request.messages == [{"role": "user", "content": "대한민국의 수도를 한 단어로 답하세요."}]
    assert (r["ok"], r["requested"], r["answered"], r["text"], r["console"]) == (True, HAIKU, HAIKU, "서울", "waiting")
    call = last_call()
    assert r["micro"] == call.actual_micro > 0 and call.bucket == "a02" and call.purpose == "dev"
    assert {"input_tokens", "output_tokens", "cache_tokens", "latency_ms", "request_id"} <= set(r)
    # 끝난 유료 시험을 되풀이하지 않는다
    await refused(await api.post("/api/models/claude/check"), 409, "CHECK_WAITING")
    assert ready.calls == 1
    await blocked("A02_FIRST", purpose="dev")
    r = await ok(await api.post("/api/models/claude/console", json={"result": "match"}))
    assert r["claude"]["first_check"]["console"] == "match"
    await gateway.invoke(Paid(), req(), task_id=None, purpose="dev")


async def test_a_wrong_bill_stops_every_paid_call(ready, api):  # noqa: F811
    await ok(await api.post("/api/models/claude/check"))
    await ok(await api.post("/api/models/claude/console", json={"result": "mismatch"}))
    await blocked("BUDGET_HOLD")
    await blocked("BUDGET_HOLD", purpose="dev", bucket="a02")


async def test_first_check_needs_every_condition(api, env):  # noqa: F811
    await refused(await api.post("/api/models/claude/check"), 409, "CLAUDE_PROVIDER")
    await refused(await api.post("/api/models/claude/console", json={"result": "match"}), 409, "NO_CHECK")


async def test_a_paid_check_is_not_repeated_even_when_the_answer_is_wrong(ready, api, monkeypatch):  # noqa: F811
    """답이 틀렸어도 돈은 나갔다. Console 과 맞춰 보기 전에는 다시 부르지 않는다."""
    monkeypatch.setattr("app.api.system.claude_provider", lambda: Paid())  # '서울'이라고 답하지 않는다
    r = (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]
    assert not r["ok"] and r["micro"] == last_call().actual_micro > 0
    await refused(await api.post("/api/models/claude/check"), 409, "CHECK_WAITING")
    await ok(await api.post("/api/models/claude/console", json={"result": "match"}))
    await blocked("A02_FIRST", purpose="dev")  # 금액은 맞지만 연결은 아직 확인하지 못했다
    monkeypatch.setattr("app.api.system.claude_provider", lambda: ready)
    assert (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]["ok"]


async def test_a_check_with_an_unknown_bill_is_not_repeated(ready, api, monkeypatch):  # noqa: F811
    lost = Paid(error=ProviderError("TIMEOUT", "답을 받지 못했습니다.", billing="unknown"))
    monkeypatch.setattr("app.api.system.claude_provider", lambda: lost)
    r = (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]
    assert not r["ok"] and last_call().status == "UNRECONCILED"
    await refused(await api.post("/api/models/claude/check"), 409, "CHECK_WAITING")
    guard.reconcile(last_call().id, 0)  # 비용 화면에서 Console 의 금액을 적었다
    monkeypatch.setattr("app.api.system.claude_provider", lambda: ready)
    assert (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]["ok"]


async def test_failed_check_may_be_tried_again(ready, api, monkeypatch):  # noqa: F811
    bad = Paid(error=ProviderError("NO_CREDIT", "크레딧이 부족합니다.", billing="none"))
    monkeypatch.setattr("app.api.system.claude_provider", lambda: bad)
    r = (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]
    assert not r["ok"] and "크레딧" in r["error"] and last_call().status == "RELEASED"
    monkeypatch.setattr("app.api.system.claude_provider", lambda: ready)
    assert (await ok(await api.post("/api/models/claude/check")))["claude"]["first_check"]["ok"]


# ── 화면에 보여 줄 것 ────────────────────────────────────────


async def test_model_list_tells_what_each_can_do(both, api):  # noqa: F811
    out = await ok(await api.get("/api/models"))
    m = {x["id"]: x for x in out["models"]}
    assert m["k-exaone"]["label"] == "K-EXAONE 2.5" and m["k-exaone"]["modes"] == ["accessibility"]
    assert m[SONNET]["best_for"] and m[SONNET]["efforts"] == ["low", "medium", "high"] and m[SONNET]["blocker"] is None
    assert m[OPUS]["blocker"]["code"] == "RETENTION_CONSENT" and m[OPUS]["retention_days"] == 30
    assert m["claude-sonnet-5-5"]["legacy"]
    assert m[HAIKU]["this_pc"] == {"accessibility": None, "vision": m[HAIKU]["this_pc"]["vision"]}
    assert "만들지 않았습니다" in m[HAIKU]["this_pc"]["vision"] and m["practice-rules"]["this_pc"]["accessibility"]
    await ok(await api.patch("/api/settings", json={"opus_consent": True}))
    m = {x["id"]: x for x in (await ok(await api.get("/api/models")))["models"]}
    assert m[OPUS]["blocker"] is None
    await ok(await api.patch("/api/settings", json={"opus_consent": False}))
    await blocked("RETENTION_CONSENT", request=req(OPUS))


async def test_task_options_are_checked_before_starting(both, api):  # noqa: F811
    async def new(**kw):
        return await api.post("/api/tasks", json={"goal": "계산기", "capabilities": ["gui"], **kw})

    r = await ok(await new(model=SONNET, screen_mode="accessibility", effort="low", purpose="dev"), 202)
    t = get(r["task_id"])
    assert (t.model_choice, t.screen_mode, t.effort, t.purpose) == (SONNET, "accessibility", "low", "dev")
    await refused(await new(model="k-exaone", screen_mode="vision"), 422, "MODEL_UNSUITABLE")
    await refused(await new(model="k-exaone", effort="medium"), 422, "BAD_EFFORT")
    r = await ok(await api.get(f"/api/tasks/{t.id}"))
    assert (r["screen_mode"], r["effort"], r["purpose"]) == ("accessibility", "low", "dev")
    assert r["progress"]["refused"] == 0 and r["progress"]["seconds"] == 0


async def test_this_pc_starts_free_even_if_claude_is_the_default(both, api, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.api.work.switched_on", lambda: True)
    monkeypatch.setattr(get_config(), "enable_host_control", True)
    put("model_choice", SONNET)
    body = {"goal": "계산기", "capabilities": ["gui"], "environment": "windows"}
    r = await ok(await api.post("/api/tasks", json=body), 202)
    assert get(r["task_id"]).model_choice == "auto"
    r = await ok(await api.post("/api/tasks", json={**body, "model": HAIKU}), 202)
    assert get(r["task_id"]).model_choice == HAIKU
    await refused(
        await api.post("/api/tasks", json={**body, "model": HAIKU, "screen_mode": "vision"}), 422, "MODEL_UNSUITABLE"
    )
