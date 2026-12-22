"""A03 비용 차단 · A04 동시성 · A05 미정산 · A17 예산 지속."""

import asyncio
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import pytest

from app.budget import gateway, guard, pricing
from app.budget.guard import BudgetBlocked
from app.core.config import get_config
from app.db import session
from app.db.migrate import OWNER_ID, upgrade
from app.db.models import LedgerEntry, ModelCall, Task
from app.providers.base import ModelRequest, ModelResponse, ProviderError

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"


class Paid:
    """유료인 척하는 시험용 공급자. 외부 요청 대신 호출 횟수만 센다."""

    name, billable, restricted = "paid-stub", True, False

    def __init__(self, usage=None, error=None, delay=0.0, tokens=None):
        self.calls, self.error, self.delay, self.tokens = 0, error, delay, tokens
        self.usage = usage or {"input_tokens": 100, "output_tokens": 10}

    async def count_tokens(self, request):
        return self.tokens

    async def invoke(self, request):
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return ModelResponse([{"type": "text", "text": "ok"}], "end_turn", self.usage, request.model, "req_1")


def req(model=HAIKU, text="안녕", max_tokens=100):
    return ModelRequest(model, "", [{"role": "user", "content": text}], [], max_tokens)


def spend(usd, day="2026-01-01"):
    """장부에 이미 쓴 돈을 넣는다."""
    with session.write() as s:
        c = ModelCall(provider="x", model=HAIKU, billable=True, status="SETTLED", actual_micro=int(usd * 1e6))
        s.add(c)
        s.flush()
        s.add(LedgerEntry(model_call_id=c.id, purpose="user", entry="SETTLE", amount_micro=int(usd * 1e6), day=day))


async def blocked(code, provider=None, request=None, **kw):
    p = provider or Paid()
    before = p.calls
    with pytest.raises(BudgetBlocked) as e:
        await gateway.invoke(p, request or req(), task_id=kw.pop("task_id", None), **kw)
    assert (e.value.code, p.calls) == (code, before), "차단됐다면 외부 요청이 0회여야 한다"


def test_costs_match_spec_table():
    cost = pricing.actual_cost
    assert cost(HAIKU, {"input_tokens": 8000, "output_tokens": 1000}) == 1_300
    assert cost(SONNET, {"input_tokens": 12000, "output_tokens": 2000}) == 44_000
    cache = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 10**6,
        "cache_read_input_tokens": 10**6,
    }
    assert cost(SONNET, cache) == 2_500_000 + 100_000
    # 캐시를 포함한 입력이 10만 토큰을 넘으면 비싼 요금표를 쓴다
    assert cost(HAIKU, {"input_tokens": 1, "cache_read_input_tokens": 100_000, "output_tokens": 0}) == 5_001


async def test_settles_actual_cost():
    p = Paid()
    await gateway.invoke(p, req(), task_id=None)
    b = guard.summary()
    assert (p.calls, b["settled_micro"], b["reserved_micro"]) == (1, 15, 0)


async def test_unknown_or_premium_model_never_calls():
    await blocked("PRICE_UNKNOWN", request=req("gpt-x"))
    await blocked("MODEL_DISABLED", request=req("claude-opus-5-5"))
    await blocked("MODEL_DISABLED", request=req("claude-fable-5-2"))


async def test_stop_line_blocks():
    spend(45)
    await blocked("BUDGET_STOP")


async def test_daily_limit_counts_today_only():
    spend(1, "2026-01-01")
    await gateway.invoke(Paid(), req(), task_id=None)
    spend(0.9999, datetime.now(get_config().tz).strftime("%Y-%m-%d"))
    await blocked("BUDGET_DAILY", request=req(max_tokens=2000))


async def test_task_and_dev_caps(monkeypatch):
    with session.write() as s:
        t = Task(user_id=OWNER_ID, kind="work", title="t", goal="g")
        s.add(t)
        s.flush()
        tid = t.id
    # Sonnet 30,000 출력 = $0.30 > 작업당 $0.25
    await blocked("BUDGET_TASK", request=req(SONNET, max_tokens=30_000), task_id=tid)
    with session.write() as s:  # 첫 연결 시험을 마친 뒤에만 개발 검증 호출을 할 수 있다
        session.put_setting(s, "claude_check", {"ok": True, "console": "match"})
    monkeypatch.setattr(get_config(), "budget_dev_test_usd", 0)
    await blocked("BUDGET_DEV", purpose="dev")


async def test_too_long_input_is_counted_then_blocked():
    long = req(text="가" * 30_000)  # 바이트 상한 9만
    await blocked("INPUT_TOO_LARGE", Paid(tokens=39_000), long)
    p = Paid(tokens=20_000)
    await gateway.invoke(p, long, task_id=None)
    assert p.calls == 1


async def test_db_error_fails_closed():
    con = sqlite3.connect(get_config().db_path)
    con.execute("ALTER TABLE budget_ledger RENAME TO broken")
    con.commit()
    con.close()
    await blocked("BUDGET_DB_ERROR")


async def test_timeout_keeps_reservation_and_definite_failure_releases():
    for billing, held in (("unknown", True), ("none", False)):
        before = guard.summary()["unreconciled_micro"]
        with pytest.raises(ProviderError):
            await gateway.invoke(Paid(error=ProviderError("X", "x", billing=billing)), req(), task_id=None)
        assert (guard.summary()["unreconciled_micro"] > before) is held
    assert guard.summary()["settled_micro"] == 0
    guard.reconcile(guard.summary()["unreconciled"][0]["id"], 7)
    b = guard.summary()
    assert (b["settled_micro"], b["unreconciled_micro"], b["block"]) == (7, 0, None)


async def test_cancel_mid_call_is_unreconciled():
    t = asyncio.create_task(gateway.invoke(Paid(delay=5), req(), task_id=None))
    await asyncio.sleep(0.3)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert guard.summary()["unreconciled_micro"] > 0


def test_concurrent_reservations_cannot_exceed_limit(monkeypatch):
    """동시 실행 제한을 풀어도 트랜잭션만으로 상한이 지켜져야 한다."""
    monkeypatch.setattr(get_config(), "max_concurrent_model_calls", 1000)
    one = pricing.max_cost(SONNET, 1000, 5000)
    ok, refused = [], []

    def go():
        try:
            ok.append(guard.reserve(task_id=None, model=SONNET, provider="x", est_input=1000, max_output=5000))
        except BudgetBlocked as e:
            refused.append(e.code)

    threads = [threading.Thread(target=go) for _ in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(ok) == 1_000_000 // one
    assert set(refused) == {"BUDGET_DAILY"} and len(ok) + len(refused) == 40
    assert guard.summary()["reserved_micro"] <= 1_000_000


async def test_only_one_paid_call_at_a_time():
    first = asyncio.create_task(gateway.invoke(Paid(delay=0.6), req(), task_id=None))
    await asyncio.sleep(0.3)
    await blocked("CONCURRENCY")
    await first


async def test_total_survives_restart_and_wiped_db():
    await gateway.invoke(Paid(), req(), task_id=None)
    path = get_config().db_path
    session._engines.pop(path).dispose()  # 재시작
    assert guard.summary()["settled_micro"] == 15
    session._engines.pop(path).dispose()
    for f in path.parent.glob("agent.db*"):
        f.unlink()
    upgrade()
    await blocked("LEDGER_MISMATCH")


async def test_reconcile_does_not_hide_missing_spending():
    """장부가 최고 기록보다 적어 막혀 있을 때, 미정산 하나를 닫았다고 막힘이 풀리면 안 된다."""
    with pytest.raises(ProviderError):
        await gateway.invoke(Paid(error=ProviderError("TIMEOUT", "x", billing="unknown")), req(), task_id=None)
    held = guard.summary()["unreconciled"][0]
    f = get_config().budget_highwater_file
    f.write_text("40000000")
    guard.reconcile(held["id"], 0)
    assert guard.summary()["block"]["code"] == "LEDGER_MISMATCH"
    assert int(f.read_text()) == 40_000_000 - held["reserved_micro"]


async def test_busy_highwater_file_does_not_lose_a_paid_answer(monkeypatch):
    """다른 프로그램이 최고 기록 파일을 열고 있어도 이미 돈을 낸 답과 정산은 남는다."""
    monkeypatch.setattr(guard, "FILE_TRIES", 2)
    await gateway.invoke(Paid(), req(), task_id=None)
    f = get_config().budget_highwater_file
    f.with_suffix(".tmp").mkdir()  # 백신이 임시 파일을 잡고 있을 때처럼 쓸 수 없다
    await gateway.invoke(Paid(), req(), task_id=None)
    f.with_suffix(".tmp").rmdir()
    with f.open():
        await gateway.invoke(Paid(), req(), task_id=None)
    assert guard.summary()["settled_micro"] == 45 and guard.summary()["reserved_micro"] == 0
    await gateway.invoke(Paid(), req(), task_id=None)
    assert int(f.read_text()) == 60  # 다음 정산 때 따라잡는다


async def test_ledger_is_append_only():
    await gateway.invoke(Paid(), req(), task_id=None)
    con = sqlite3.connect(get_config().db_path)
    for sql in ("DELETE FROM budget_ledger", "UPDATE budget_ledger SET amount_micro=0"):
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(sql)
    con.close()


async def test_unexpected_charge_holds_future_calls():
    odd = {"input_tokens": 1, "output_tokens": 1, "server_tool_use": {"web_search_requests": 1}}
    with pytest.raises(BudgetBlocked):
        await gateway.invoke(Paid(usage=odd), req(), task_id=None)
    await blocked("BUDGET_HOLD")


async def test_crash_mid_call_recovers_as_unreconciled():
    guard.reserve(task_id=None, model=HAIKU, provider="x", est_input=100, max_output=100)
    assert len(guard.recover_in_flight()) == 1
    assert guard.summary()["unreconciled_micro"] > 0


def test_sdk_is_imported_in_one_place_only():
    app = Path(__file__).parents[1] / "app"
    pattern = re.compile(r"^\s*(import|from) anthropic", re.M)
    assert [p.name for p in app.rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))] == ["claude.py"]
