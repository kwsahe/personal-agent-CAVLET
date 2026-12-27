"""돈을 쓰는 비교 시험의 승인. 첫 호출의 금액을 Console 과 맞춰 본 것 말고는 문을 여는 길이 없다(ADR 0011 폐기)."""

import asyncio
import threading
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.budget import gateway, guard
from app.budget.guard import BudgetBlocked
from app.core.config import get_config
from app.db import session
from app.db.models import LedgerEntry, ModelCall
from app.memory import store
from app.providers.base import ProviderError
from app.worker import Worker
from tests.test_api import api, ok, refused  # noqa: F401 준비물
from tests.test_budget import Paid, blocked, req
from tests.test_engine import drain, get, make_task, play
from tests.test_exaone import both, exaone, setenv, team  # noqa: F401 준비물
from tests.test_phase5 import HAIKU, OPUS, SONNET, last_call, put, used

TRIAL = "/api/models/claude/trial"
LATER = "2099-01-01T00:00:00.000000Z"
ALIVE = {"at": "2026-12-23T00:00:00.000000Z", "until": LATER, "ended_at": None, "why": None}


@pytest.fixture
def checked(both):  # noqa: F811
    """첫 연결 시험의 금액이 Console 과 같다고 사용자가 확인한 상태."""
    put("claude_check", {"ok": True, "console": "match", "micro": 5})


def bench(**kw):
    """시험 도구가 맡긴 것과 똑같은 모양의 작업. 용도와 이름은 요청하는 쪽이 적는 값이라 아무나 만들 수 있다."""
    row = {"purpose": "dev", "environment": "docker", "screen_mode": "accessibility", "caps": ["gui"],
           "idempotency_key": f"bench-B01-{uuid4()}"} | kw  # fmt: skip
    return make_task("계산해 줘", **row)


async def paid(task, model=HAIKU, **kw):
    return await gateway.invoke(Paid(**kw), req(model=model), task_id=task, purpose="dev")


async def stopped(code, task, model=HAIKU):
    await blocked(code, request=req(model=model), purpose="dev", task_id=task)


def bills():
    """돈이 드는 호출의 상태와 장부에 적힌 금액."""
    with session.read() as s:
        calls = list(s.scalars(select(ModelCall.status).where(ModelCall.billable)))
        return calls, int(s.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_micro), 0))) or 0)


# ── 문을 여는 길은 하나다 ────────────────────────────────────


@pytest.mark.parametrize("first", [None, {"ok": False, "console": "waiting", "micro": 5}, {"ok": True, "console": "waiting", "micro": 5}])  # fmt: skip
async def test_no_name_opens_the_door_before_the_bill_is_checked(both, first):  # noqa: F811
    """전에는 용도와 'bench-' 이름이 맞으면 임시 허락으로 나갔다. 살아 있는 허락이 DB 에 남아 있어도 읽지 않는다."""
    put("claude_check", first)
    put("haiku_trial", ALIVE)
    put("opus_consent", {"at": "2026-12-23"})
    for model in (HAIKU, SONNET, OPUS):
        await stopped("A02_FIRST", bench(), model)
    assert bills() == ([], 0)


async def test_the_trial_is_gone(both, api):  # noqa: F811
    put("claude_check", {"ok": True, "console": "waiting", "micro": 5})
    put("haiku_trial", ALIVE)
    assert (await api.post(TRIAL)).status_code in (404, 405)
    assert (await api.delete(TRIAL)).status_code in (404, 405)
    assert "trial" not in (await ok(await api.get("/api/models")))["claude"]
    assert not [n for n in dir(guard) if "trial" in n.lower() or "benchmark" in n]
    with session.read() as s:  # 지난 기록은 지우지 않는다
        assert session.get_setting(s, "haiku_trial") == ALIVE


async def test_a_checked_bill_opens_the_paid_tests(checked):
    put("opus_consent", {"at": "2026-12-23"})
    for model in (HAIKU, SONNET, OPUS):
        await paid(bench(), model)
    assert bills()[0] == ["SETTLED"] * 3


async def test_a_wrong_bill_closes_it_at_once(checked, api):  # noqa: F811
    await ok(await api.post("/api/models/claude/console", json={"result": "mismatch"}))
    await stopped("BUDGET_HOLD", bench())


async def test_taking_back_the_consent_stops_the_next_call(checked, api):  # noqa: F811
    """유료 사용 허락을 끄거나 비상 정지를 누르면 하던 시험의 다음 호출도 나가지 않는다."""
    await ok(await api.post("/api/system/emergency-stop", json={"active": True}))
    await stopped("EMERGENCY_STOP", bench())
    await ok(await api.post("/api/system/emergency-stop", json={"active": False}))
    task = bench(model_choice=HAIKU)
    await ok(await api.patch("/api/settings", json={"live_consent": False}))
    ex, cl, w = team(ex=["됐습니다."] * 9, cl=["됐습니다."] * 9)  # 앞의 시험도 대기열에 있어 무료 모델은 불릴 수 있다
    await drain(w)
    assert get(task).status != "COMPLETED" and cl.requests == [] and bills() == ([], 0)


# ── 요금을 모르면 멈춘다 ─────────────────────────────────────


async def test_an_unknown_bill_stops_every_paid_test(checked):
    """임시 허락이 하던 일이다. 확인할 때까지 어느 모델의 시험도 부르지 않는다. 사용자의 일은 막지 않는다."""
    with pytest.raises(ProviderError):
        await paid(bench(), error=ProviderError("TIMEOUT", "답을 받지 못했습니다.", billing="unknown"))
    lost = last_call()
    assert lost.status == "UNRECONCILED"
    for model in (HAIKU, SONNET):
        await stopped("DEV_UNKNOWN_BILL", bench(), model)
    await gateway.invoke(Paid(), req(), task_id=make_task("메모"))
    guard.reconcile(lost.id, 0)
    await paid(bench())


async def test_a_call_cut_by_a_crash_stops_the_tests_too(checked):
    """비서가 호출 도중에 꺼졌다. 다시 켰을 때 돈이 안 든 것으로 치거나 곧바로 다시 부르지 않는다."""
    task = bench()
    held = guard.reserve(task_id=task, model=HAIKU, provider="claude", est_input=100, max_output=100, purpose="dev")
    assert guard.recover_in_flight() == [held]
    assert bills()[0] == ["UNRECONCILED"] and bills()[1] > 0
    await stopped("DEV_UNKNOWN_BILL", task)


# ── 금액 ─────────────────────────────────────────────────────


async def test_the_fifty_cents_are_counted_from_the_first_call(checked, api):  # noqa: F811
    used("haiku", 0.499999)
    await stopped("BUDGET_PHASE", bench())
    phase = {p["key"]: p for p in (await ok(await api.get("/api/budget")))["phase"]}
    assert (phase["haiku"]["used_micro"], phase["haiku"]["limit_micro"]) == (499_999, 500_000)


async def test_one_haiku_test_cannot_use_up_the_money_for_the_others(checked, api):  # noqa: F811
    task = bench()
    used("haiku", guard.TASK_LIMITS["haiku"] / 1e6, task_id=task)
    await stopped("BUDGET_TASK", task)
    await paid(bench())
    phase = {p["key"]: p["task_limit_micro"] for p in (await ok(await api.get("/api/budget")))["phase"]}
    assert phase["haiku"] == guard.TASK_LIMITS["haiku"] < phase["sonnet"] == 500_000


def test_two_tests_at_once_cannot_pass_the_limit_together(checked, monkeypatch):
    """동시 실행 제한이 풀려 있어도 예약이 한 트랜잭션이라 용도별 상한을 함께 넘지 못한다."""
    monkeypatch.setattr(get_config(), "max_concurrent_model_calls", 1000)
    used("haiku", 0.4995)
    one = guard.pricing.max_cost(HAIKU, 1000, 200)
    done, refused_ = [], []

    def go():
        try:
            done.append(guard.reserve(task_id=None, model=HAIKU, provider="x", est_input=1000, max_output=200, purpose="dev"))  # fmt: skip
        except BudgetBlocked as e:
            refused_.append(e.code)

    threads = [threading.Thread(target=go) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert 0 < len(done) == 500 // one < 12 and set(refused_) == {"BUDGET_PHASE"}


async def test_the_same_request_twice_is_paid_once(checked, api):  # noqa: F811
    """대답을 받지 못해 같은 요청을 다시 보내도, 동시에 보내도 작업은 하나다."""
    body = {"goal": "계산해 줘", "capabilities": ["gui"], "environment": "docker", "screen_mode": "accessibility",
            "model": HAIKU, "purpose": "dev"}  # fmt: skip
    h = {"idempotency-key": "bench-B01-twice"}
    first = await asyncio.gather(*(api.post("/api/tasks", json=body, headers=h) for _ in range(4)))
    again = await api.post("/api/tasks", json=body, headers=h)
    assert len({(await ok(r, 202))["task_id"] for r in [*first, again]}) == 1
    p = Paid(error=ProviderError("TIMEOUT", "답을 받지 못했습니다.", billing="unknown"))
    for _ in range(3):
        await drain(Worker(p))
    assert p.calls == 1 and bills()[0] == ["UNRECONCILED"]


# ── 섞이면 안 되는 것 ────────────────────────────────────────


async def test_tests_do_not_carry_the_users_memories(checked):
    store.add("사용자는 계산을 좋아한다", type="preference")
    for kw, sent in (({}, True), ({"purpose": "dev"}, False)):
        _t, p = await play(["4,736입니다."] * 3, make_task("계산해 줘", **kw))
        assert ("좋아한다" in str(p.requests[0].messages)) is sent
