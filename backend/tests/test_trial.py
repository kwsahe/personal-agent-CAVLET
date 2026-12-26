"""Console 대조를 기다리는 동안 Haiku 비교 시험에만 주는 임시 허락. 서버가 범위와 금액을 지킨다."""

from uuid import uuid4

import pytest

from app.budget import gateway, guard
from app.db import session
from app.db.models import Task
from app.host.client import HostClient
from app.memory import store
from app.providers.base import ProviderError
from app.tools import desktop, files
from tests.test_api import api, ok, refused  # noqa: F401 준비물
from tests.test_budget import Paid, blocked, req
from tests.test_engine import make_task, play
from tests.test_exaone import both, exaone, setenv  # noqa: F401 준비물
from tests.test_phase5 import HAIKU, OPUS, SONNET, last_call, put, used

TRIAL = "/api/models/claude/trial"


@pytest.fixture
def waiting(both):  # noqa: F811
    """첫 연결은 성공했고 Console 금액은 아직 맞춰 보지 못한 상태."""
    put("claude_check", {"ok": True, "console": "waiting", "micro": 5})


def bench(**kw):
    """시험 도구가 맡긴 작업."""
    row = {"purpose": "dev", "environment": "docker", "screen_mode": "accessibility", "caps": ["gui"],
           "idempotency_key": f"bench-B01-{uuid4()}"} | kw  # fmt: skip
    return make_task("계산해 줘", **row)


def mine():
    with session.read() as s:
        return guard.trial(s)


async def paid(task, model=HAIKU, **kw):
    return await gateway.invoke(Paid(**kw), req(model=model), task_id=task, purpose="dev")


async def stopped(code, task, model=HAIKU):
    await blocked(code, request=req(model=model), purpose="dev", task_id=task)


async def test_only_the_haiku_benchmark_may_run_before_the_console_check(waiting, api):  # noqa: F811
    await stopped("A02_FIRST", bench())
    r = await ok(await api.post(TRIAL))
    assert r["claude"]["trial"]["active"] and r["claude"]["first_check"]["console"] == "waiting"
    await paid(bench())
    for model in (SONNET, OPUS):
        put("opus_consent", {"at": "2026-12-23"})
        await stopped("TRIAL_SCOPE", bench(), model)
    out = [{"environment": "windows"}, {"screen_mode": "vision"}, {"screen_mode": ""}, {"caps": ["web"]},
           {"idempotency_key": "x"}, {"purpose": "user"}]  # fmt: skip
    for other in out:
        await stopped("TRIAL_SCOPE", bench(**other))
    await stopped("TRIAL_SCOPE", None)


async def test_nothing_is_marked_as_checked(waiting, api):  # noqa: F811
    await ok(await api.post(TRIAL))
    await paid(bench())
    await ok(await api.delete(TRIAL))
    assert (await ok(await api.get("/api/models")))["claude"]["first_check"]["console"] == "waiting"
    await stopped("A02_FIRST", bench())
    await refused(await api.post("/api/models/claude/check"), 409, "CHECK_WAITING")


async def test_the_trial_needs_a_working_first_call(both, api):  # noqa: F811
    await refused(await api.post(TRIAL), 409, "A02_FIRST")
    put("claude_check", {"ok": False, "console": "waiting", "micro": 5})
    await refused(await api.post(TRIAL), 409, "A02_FIRST")
    put("claude_check", {"ok": True, "console": "match", "micro": 5})
    await refused(await api.post(TRIAL), 409, "TRIAL_NOT_NEEDED")
    put("live_consent", False)
    await refused(await api.post(TRIAL), 409, "CLAUDE_CONSENT")


async def test_the_trial_ends_by_itself(waiting, api, monkeypatch):  # noqa: F811
    await ok(await api.post(TRIAL))
    later = guard.now_iso(guard.TRIAL_HOURS * 3600 + 1)
    monkeypatch.setattr(guard, "now_iso", lambda *_a: later)
    assert mine() is None
    await stopped("A02_FIRST", bench())


async def test_cancelling_a_test_ends_the_trial(waiting, api):  # noqa: F811
    old = bench()
    await ok(await api.post(TRIAL))
    with session.write() as s:  # 허락하기 전에 남아 있던 작업을 치우는 것은 이번 시험의 취소가 아니다
        s.get_one(Task, old).created_at = "2026-12-01T00:00:00.000000Z"
    await ok(await api.post(f"/api/tasks/{old}/cancel"))
    assert mine()
    await ok(await api.post(f"/api/tasks/{make_task('메모')}/cancel"))
    assert mine()
    await ok(await api.post(f"/api/tasks/{bench()}/cancel"))
    assert mine() is None


async def test_the_emergency_stop_ends_the_trial(waiting, api):  # noqa: F811
    await ok(await api.post(TRIAL))
    await ok(await api.post("/api/system/emergency-stop", json={"active": True}))
    await ok(await api.post("/api/system/emergency-stop", json={"active": False}))
    assert mine() is None


async def test_the_stop_key_ends_the_trial_too(waiting, api):  # noqa: F811
    await ok(await api.post(TRIAL))
    HostClient()._event("stopped", "Ctrl+Alt+F10")
    await ok(await api.post("/api/system/emergency-stop", json={"active": False}))
    assert mine() is None


async def test_a_second_press_does_not_move_the_start(waiting, api):  # noqa: F811
    """시작한 때가 뒤로 밀리면 그 전에 만든 시험을 취소해도 허락이 남는다."""
    await ok(await api.post(TRIAL))
    first = mine()
    await ok(await api.post(TRIAL))
    assert mine() == first


async def test_a_wrong_bill_ends_the_trial_at_once(waiting, api):  # noqa: F811
    await ok(await api.post(TRIAL))
    await ok(await api.post("/api/models/claude/console", json={"result": "mismatch"}))
    assert mine() is None
    await stopped("BUDGET_HOLD", bench())


async def test_an_unknown_bill_ends_the_trial(waiting, api):  # noqa: F811
    await ok(await api.post(TRIAL))
    with pytest.raises(ProviderError):
        await paid(bench(), error=ProviderError("TIMEOUT", "답을 받지 못했습니다.", billing="unknown"))
    assert last_call().status == "UNRECONCILED" and mine() is None
    await refused(await api.post(TRIAL), 409, "TRIAL_UNKNOWN_BILL")
    guard.reconcile(last_call().id, 0)
    await ok(await api.post(TRIAL))


async def test_starting_again_does_not_refill_the_fifty_cents(waiting, api):  # noqa: F811
    used("haiku", 0.3)
    await ok(await api.post(TRIAL))
    await ok(await api.delete(TRIAL))
    r = (await ok(await api.post(TRIAL)))["claude"]["trial"]
    assert (r["used_micro"], r["limit_micro"]) == (300_000, 500_000)
    used("haiku", 0.199999)
    await stopped("BUDGET_PHASE", bench())
    await ok(await api.delete(TRIAL))
    await refused(await api.post(TRIAL), 409, "BUDGET_PHASE")


async def test_one_haiku_test_cannot_use_up_the_money_for_the_others(waiting, api):  # noqa: F811
    """작업 하나의 한도가 $0.50 이면 시험 하나가 이번에 허락한 돈을 다 쓸 수 있다."""
    await ok(await api.post(TRIAL))
    task = bench()
    used("haiku", guard.TASK_LIMITS["haiku"] / 1e6, task_id=task)
    await stopped("BUDGET_TASK", task)
    await paid(bench())
    phase = {p["key"]: p["task_limit_micro"] for p in (await ok(await api.get("/api/budget")))["phase"]}
    assert phase["haiku"] == guard.TASK_LIMITS["haiku"] < phase["sonnet"] == 500_000


async def test_tests_do_not_carry_the_users_memories(waiting, api):  # noqa: F811
    store.add("사용자는 계산을 좋아한다", type="preference")
    for kw, sent in (({}, True), ({"purpose": "dev"}, False)):
        _t, p = await play(["4,736입니다."] * 3, make_task("계산해 줘", **kw))
        assert ("좋아한다" in str(p.requests[0].messages)) is sent


def test_tests_and_the_users_work_do_not_see_each_others_files(waiting):
    """시험은 유료 모델로도 하므로 사용자의 글이 들어가면 안 된다. 시험 자료가 사용자의 일에 섞여도 안 된다."""
    files.save(make_task("일기 정리"), "일기.txt", "사용자만 아는 내용".encode())
    files.save(bench(), "CAVLET_소개.txt", "시험 글".encode())
    assert [n for n, *_ in desktop.earlier_results(bench())] == ["CAVLET_소개.txt"]
    assert [n for n, *_ in desktop.earlier_results(make_task("다른 일"))] == ["일기.txt"]
