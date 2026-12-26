"""A01 기본 실행 · A06 재시작 · A08 유휴 비용 · A10 승인 · A15 결과 검증 · A16 비상정지 · A20 대화 기억 · A23 장치 경계."""

import asyncio
import json

import pytest
from sqlalchemy import func, select

from app.agents import harness, verifier
from app.agents.backend import get_backend
from app.core import policy
from app.core.config import get_config
from app.core.util import now_iso
from app.db import session
from app.db.migrate import OWNER_ID
from app.db.models import Approval, Artifact, Conversation, Memory, Message, ModelCall, Task, TaskEvent, ToolRun
from app.memory import store
from app.providers.base import ModelResponse, ProviderError
from app.providers.fake import FakeProvider, use
from app.tools import browser, files, gui, registry
from app.tools.base import ToolResult
from app.worker import Worker
from tests.test_budget import Paid


def make_task(goal="g", *, kind="work", caps=("web",), **kw):
    with session.write() as s:
        t = Task(user_id=OWNER_ID, kind=kind, title=goal[:40], goal=goal, capabilities=list(caps), **kw)
        s.add(t)
        s.flush()
        return t.id


def get(tid):
    with session.read() as s:
        return s.get_one(Task, tid)


def events(tid, type=None):
    with session.read() as s:
        q = select(TaskEvent).where(TaskEvent.task_id == tid).order_by(TaskEvent.seq)
        return [e for e in s.scalars(q) if type in (None, e.type)]


async def drain(worker):
    while t := worker.claim():
        await worker.run_one(t)


async def play(script, tid):
    p = FakeProvider(script)
    w = Worker(p)
    await drain(w)
    for rt in w.runtimes.values():
        await rt.close()
    return get(tid), p


def pending():
    with session.read() as s:
        return s.scalar(select(Approval).where(Approval.status == "PENDING"))


def resume(tid, text=None):
    with session.write() as s:
        t = s.get_one(Task, tid)
        if text:
            t.checkpoint = {**t.checkpoint, "notes": [f"[사용자의 답] {text}"]}
        t.status = "QUEUED"


# ── 결과 검증과 승격 ─────────────────────────────────────────


@pytest.mark.browser
async def test_web_task_completes_with_evidence(site):
    tid = make_task(f"{site.url}/ 영업시간을 확인해 영업시간.md 로 저장", domains=[])
    url = f"{site.url}/"
    t, p = await play(
        [
            [use("browser_open_url", url=url)],
            [use("files_write", name="영업시간.md", content="10시~20시")],
            f"평일 10시부터 20시까지입니다. 근거: {url}",
        ],
        tid,
    )
    assert t.status == "COMPLETED", t.status_detail
    assert all(c["ok"] for c in t.result["checks"]) and t.result["pages"][0]["url"] == url
    report = files.safe_path(tid, "결과 보고.md").read_text("utf-8")
    assert url in report and "SHA-256" in report and "통과: 근거 주소" in report
    assert {a["name"] for a in get_backend().artifact_manifest(tid)} == {"영업시간.md", "결과 보고.md"}
    assert events(tid, "screen")  # 실제 화면이 남는다
    assert [e.payload["status"] for e in events(tid, "status")] == ["RUNNING", "VERIFYING", "COMPLETED"]


@pytest.mark.browser
async def test_allowing_a_site_once_is_enough(site, monkeypatch):
    """시험용 사이트는 원래 자동으로 허용된다. 그 예외를 끄고, 한 번 허락하면 다시 묻지 않고 열리는지 본다."""
    monkeypatch.setattr(browser, "domain_allowed", lambda url, ds: browser.host_of(url) in ds)
    url = f"{site.url}/"
    tid = make_task(f"{url} 확인", domains=[])
    t, _ = await play([[use("browser_open_url", url=url)]], tid)
    assert t.status == "WAITING_APPROVAL" and not t.domains
    policy.decide(pending().id, True)
    t, _ = await play([f"평일 10시부터 20시까지입니다. 근거: {url}"], tid)
    assert t.status == "COMPLETED", t.status_detail
    assert t.domains == [site.host] and len(events(tid, "approval_requested")) == 1


async def test_claiming_success_without_work_fails():
    tid = make_task("https://example.com 확인")
    t, p = await play(["다 했습니다!", "정말 다 했습니다!"], tid)
    assert (t.status, t.error_code) == ("FAILED", "VERIFY_FAILED") and t.escalated
    cfg = get_config()
    # 한 번만 다시 맡기고 더 비싼 모델로 바꾸지 않는다
    assert [r.model for r in p.requests] == [cfg.claude_model_default] * 2
    assert "부족한 점" in json.dumps(p.requests[1].messages, ensure_ascii=False)


def test_verifier_rejects_unvisited_source():
    ev = [{"kind": "page", "url": "https://a.com/x/", "title": "", "accessed_at": "", "sha256": ""}]
    ok = verifier.verify("g", ["web"], "근거: https://www.a.com/x", ev, [])
    bad = verifier.verify("g", ["web"], "근거: https://a.com/made-up", ev, [])
    assert all(c["ok"] for c in ok) and not all(c["ok"] for c in bad)


def test_wanted_files():
    assert verifier.wanted_files("https://a.com/b.pdf 를 읽고 요약.md 와 '표.csv'로 저장") == ["표.csv", "요약.md"]
    assert verifier.wanted_files("“우유 사기”를 '장보기 목록.txt'로") == ["장보기 목록.txt"]
    assert verifier.wanted_files("장보기 목록.txt로 저장") == ["목록.txt"]
    assert verifier.wanted_files("장보기 목록.txt로 저장", ["장보기 목록.txt", "새 목록.txt"]) == ["장보기 목록.txt"]


# ── 승인 ────────────────────────────────────────────────────


def form_script(site, body="재고 문의"):
    """문의 양식을 채우고 보낸다. ref 는 그때그때 화면에서 찾는다."""

    def ref(r, name):
        text = r.messages[-1]["content"][0]["content"][0]["text"]
        return next(e["ref"] for e in json.loads(text)["elements"] if e["name"] == name)

    return [
        [use("browser_open_url", url=f"{site.url}/contact")],
        [use("browser_get_elements")],
        lambda r: [use("browser_fill", ref=ref(r, "내용"), text=body), use("browser_click", ref=ref(r, "보내기"))],
    ]


@pytest.mark.browser
async def test_submit_waits_for_user_then_runs_once(site):
    tid = make_task("문의 보내기")
    w = Worker(FakeProvider([*form_script(site), f"보냈습니다. {site.url}/contact"]))
    await drain(w)
    a = pending()
    assert get(tid).status == "WAITING_APPROVAL" and site.posts == []
    assert a.summary["details"] == {"name": "", "body": "재고 문의"}
    await drain(w)
    assert site.posts == []  # 승인 전에는 몇 번을 돌아도 0회
    policy.decide(a.id, True)
    await drain(w)
    assert get(tid).status == "COMPLETED" and len(site.posts) == 1
    assert w.runtimes == {}


@pytest.mark.browser
async def test_rejected_submit_never_runs(site):
    tid = make_task("문의 보내기")
    w = Worker(FakeProvider([*form_script(site), f"보내지 않았습니다. {site.url}/contact"]))
    await drain(w)
    policy.decide(pending().id, False)
    await drain(w)
    assert get(tid).status == "COMPLETED" and site.posts == []
    assert events(tid, "action_failed")[-1].payload["code"] == "USER_REJECTED"


@pytest.mark.browser
async def test_page_changed_while_waiting_needs_new_approval(site):
    make_task("문의 보내기")
    w = Worker(FakeProvider([*form_script(site), "x"]))
    await drain(w)
    first = pending()
    b = await next(iter(w.runtimes.values())).browser()
    await b.page.fill("textarea", "몰래 바뀐 내용")
    policy.decide(first.id, True)
    await drain(w)
    second = pending()
    assert second.id != first.id and second.summary["details"]["body"] == "몰래 바뀐 내용" and site.posts == []
    await next(iter(w.runtimes.values())).close()


async def test_new_site_needs_permission_first():
    tid = make_task("https://example.com 확인")
    t, _ = await play([[use("browser_open_url", url="https://example.com/")]], tid)
    assert t.status == "WAITING_APPROVAL" and pending().summary["title"].startswith("example.com")
    with session.read() as s:
        assert s.scalar(select(func.count()).select_from(ToolRun)) == 0  # 실행 기록 없음


# ── 재시작 복구 ─────────────────────────────────────────────


@pytest.mark.browser
async def test_restart_resumes_from_checkpoint(site):
    """첫 단계를 끝낸 뒤 일꾼이 사라진 상황. 새 일꾼은 이미 한 단계를 되풀이하지 않는다."""
    tid = make_task(f"{site.url}/ 확인")
    gate = asyncio.Event()

    class Dies(FakeProvider):
        async def invoke(self, r):
            if len(self.requests) == 1:
                gate.set()
                await asyncio.sleep(60)
            return await super().invoke(r)

    w = Worker(Dies([[use("browser_open_url", url=f"{site.url}/")]]))
    job = asyncio.create_task(w.run_one(w.claim()))
    await gate.wait()
    job.cancel()  # 상태 정리 없이 사라진다
    for rt in w.runtimes.values():
        await rt.close()
    await asyncio.gather(job, return_exceptions=True)
    with session.write() as s:
        s.get_one(Task, tid).status = "RUNNING"

    w2 = Worker(FakeProvider([f"오전 10시에 엽니다. {site.url}/"]))
    w2.recover()
    await drain(w2)
    t = get(tid)
    assert t.status == "COMPLETED"
    assert [g for g in site.gets if g == "/"] == ["/"]  # 페이지를 다시 열지 않았다
    assert t.checkpoint["model_calls"] == 3  # 끊긴 호출도 횟수에 넣는다


async def test_interrupted_side_effect_is_not_repeated(site):
    """제출 버튼을 누르는 중에 꺼졌다면 다시 누르지 않고 사용자에게 묻는다."""
    tid = make_task("문의 보내기", status="RUNNING")
    block = use("browser_click", ref="e3")
    cp = {
        "messages": [{"role": "user", "content": "x"}, {"role": "assistant", "content": [block]}],
        "pending": [block], "results": [], "notes": [], "answer": None, "model_calls": 1, "actions": 1, "recent": [],
        "evidence": [], "retries": 0, "verify_fails": 0, "memories": [], "last_url": None, "desktop": False,
        "gui_failed": False,
    }  # fmt: skip
    with session.write() as s:
        s.get_one(Task, tid).checkpoint = cp
        s.add(ToolRun(task_id=tid, tool_use_id=block["id"], tool="browser_click", args={"ref": "e3"}))
    w = Worker(FakeProvider([]))
    w.recover()
    await drain(w)
    t = get(tid)
    assert (t.status, t.error_code) == ("WAITING_USER", "SIDE_EFFECT_UNKNOWN") and site.posts == []
    assert t.checkpoint["messages"][-1]["content"][0]["is_error"]  # 모델도 알 수 있게 결과를 남긴다


async def test_paid_call_cut_by_crash_is_not_retried():
    tid = make_task(status="RUNNING")
    with session.write() as s:
        s.add(
            ModelCall(task_id=tid, provider="claude", model="claude-haiku-5-5", billable=True, status="RESERVED",
                      reserved_micro=500)
        )  # fmt: skip
    w = Worker(FakeProvider([]))
    w.recover()
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("WAITING_USER", "MODEL_CALL_UNCERTAIN")


async def test_only_one_worker_at_a_time():
    a, b = Worker(FakeProvider([])), Worker(FakeProvider([]))
    assert await a.acquire() and not await b.acquire(wait=0.1)
    a._release()
    assert await b.acquire(wait=0.1)


async def test_claim_is_exclusive():
    make_task()
    a, b = Worker(FakeProvider([])), Worker(FakeProvider([]))
    assert a.claim() and b.claim() is None


# ── 취소·비상 정지·일시 정지 ──────────────────────────────────


def stuck(started):
    class Slow(FakeProvider):
        async def invoke(self, r):
            started.set()
            await asyncio.sleep(60)

    return Slow()


async def test_cancel_stops_within_a_second():
    tid, started = make_task(), asyncio.Event()
    w = Worker(stuck(started))
    job = asyncio.create_task(w.run_one(w.claim()))
    await started.wait()
    w.backend.cancel(tid)
    await asyncio.wait_for(job, 2)
    assert get(tid).status == "CANCELLED"


async def test_emergency_stop_halts_running_and_queued():
    tid, started = make_task(), asyncio.Event()
    queued = make_task("다음 일")
    w = Worker(stuck(started))
    job = asyncio.create_task(w.run_one(w.claim()))
    await started.wait()
    with session.write() as s:
        session.put_setting(s, "emergency_stop", True)
    await asyncio.wait_for(job, 2)
    assert (get(tid).status, get(tid).error_code) == ("PAUSED_POLICY", "EMERGENCY_STOP")
    assert w.claim() is None and get(queued).status == "QUEUED"


@pytest.mark.parametrize("status", ["RETRY_WAIT", "QUEUED"])
async def test_a_started_task_does_not_go_on_by_itself_after_the_stop_is_released(status):
    """서버가 붐벼 쉬거나 앱이 꺼져 밀려난 작업도, 비상 정지를 풀었다고 저절로 이어지지 않는다."""
    tid, fresh = make_task(), make_task("아직 시작하지 않은 일")
    with session.write() as s:
        t = s.get_one(Task, tid)
        t.status, t.started_at, t.not_before = status, "2026-12-22T00:00:00.000000Z", "2026-12-22T00:00:01.000000Z"
        session.put_setting(s, "emergency_stop", True)
    w = Worker(FakeProvider([]))
    assert w.claim() is None
    assert (get(tid).status, get(tid).error_code) == ("PAUSED_POLICY", "EMERGENCY_STOP")
    with session.write() as s:
        session.put_setting(s, "emergency_stop", False)
    assert w.claim().id == fresh and get(tid).status == "PAUSED_POLICY"


async def test_pause_takes_effect_before_next_step(site):
    tid = make_task()
    w = Worker(FakeProvider([lambda r: (_pause(tid), [use("ask_user", question="?")])[1]]))
    await drain(w)
    assert (get(tid).status, get(tid).error_code) == ("WAITING_USER", "USER_PAUSED")
    with session.read() as s:
        assert s.scalar(select(func.count()).select_from(ToolRun)) == 0


def _pause(tid):
    with session.write() as s:
        s.get_one(Task, tid).control = "PAUSE"


# ── 한도와 오류 ─────────────────────────────────────────────


async def test_loop_detected():
    t, p = await play([[use("files_read", name="없음.txt")] for _ in range(10)], make_task())
    assert (t.status, t.error_code) == ("FAILED", "LOOP_DETECTED") and len(p.requests) == 4


async def test_model_call_limit(monkeypatch):
    script = [[use("files_read", name=f"{i}.txt")] for i in range(20)]
    t, p = await play(script, make_task())
    assert (t.status, t.error_code) == ("FAILED", "LIMIT_MODEL_CALLS") and len(p.requests) == 12
    assert t.result["partial"]
    # 2026-12-17 실제 작업은 파일까지 다 만들고 답을 쓰기 직전에 한도에 닿았다. 끝이 다가오면 알린다.
    said = [str(r.messages[-1]) for r in p.requests]
    assert not any("남았습니다" in s or "마지막" in s for s in said[:10])
    assert "2번 남았습니다" in said[10] and "마지막 모델 호출" in said[11]


async def test_the_model_is_told_the_call_limit_that_is_really_set(monkeypatch):
    """안내문에 12번이 글자로 박혀 있어, 설정을 바꿔도 모델에게는 12번이라고 알렸다."""
    _, p = await play([[use("ask_user", question="?")]], make_task())
    assert "모델 호출은 최대 12번이다" in p.requests[0].system
    monkeypatch.setattr(get_config(), "max_agent_model_calls", 20)
    _, p = await play([[use("ask_user", question="?")]], make_task())
    assert "모델 호출은 최대 20번이다" in p.requests[0].system


async def test_action_limit():
    script = [[use("files_read", name=f"{i}_{j}.txt") for j in range(11)] for i in range(5)]
    t, _ = await play(script, make_task())
    assert t.error_code == "LIMIT_ACTIONS" and t.checkpoint["actions"] == 30


async def test_time_limit():
    t, p = await play([], make_task(elapsed_ms=301_000))
    assert t.error_code == "LIMIT_TIME" and p.requests == []


async def play_late(monkeypatch, script, tid):
    """답 하나가 제한 시간(5분)을 넘겨 도착한다."""
    now = [0.0]
    monkeypatch.setattr(harness, "awake_seconds", lambda: now[0])

    class Late(FakeProvider):
        async def invoke(self, request):
            now[0] += 301
            return await super().invoke(request)

    p = Late(script)
    await drain(Worker(p))
    return get(tid), p


@pytest.mark.parametrize("kind", ["work", "chat"])
async def test_a_finished_answer_that_comes_late_is_still_a_result(monkeypatch, kind):
    """2026-12-24와 26일의 실제 시험에서 다섯 곳을 모두 맞힌 답이 8분을 넘겨 왔다고 실패로 끝났다."""
    t, p = await play_late(monkeypatch, ["다섯 곳을 찾았습니다."], make_task(kind=kind, caps=()))
    assert (t.status, t.error_code) == ("COMPLETED", None), t.status_detail
    assert t.result["text"] == "다섯 곳을 찾았습니다." and len(p.requests) == 1


async def test_a_late_answer_that_fails_the_check_is_kept_but_not_asked_again(monkeypatch):
    t, p = await play_late(monkeypatch, ["다 했습니다!", "정말 다 했습니다!"], make_task("https://example.com 확인"))
    assert (t.status, t.error_code) == ("FAILED", "VERIFY_FAILED") and len(p.requests) == 1
    assert t.result["partial"] and t.result["text"] == "다 했습니다!"
    assert "점검을 통과하지 못했습니다" in t.status_detail and "제한 시간 5분이 지나" in t.status_detail


async def test_nothing_new_is_started_after_the_time_limit(monkeypatch):
    script = [[use("files_write", name="늦음.md", content="x")], "저장했습니다."]
    t, p = await play_late(monkeypatch, script, make_task(caps=()))
    assert (t.status, t.error_code) == ("FAILED", "LIMIT_TIME") and len(p.requests) == 1
    with session.read() as s:
        assert s.scalar(select(func.count()).select_from(ToolRun)) == 0


async def test_a_server_that_does_not_answer_does_not_use_up_the_task(monkeypatch):
    """답을 기다리다 버린 시간까지 세면, 서버가 멈춘 것이 '제한 시간을 넘긴 실패'로 끝나 이어서 할 수 없다."""
    now = [0.0]
    monkeypatch.setattr(harness, "awake_seconds", lambda: now[0])

    class Slow(FakeProvider):
        async def invoke(self, request):
            now[0] += 290
            return await super().invoke(request)

    tid = make_task()
    w = Worker(Slow([ProviderError("TIMEOUT", "답이 없음", billing="none"), [use("ask_user", question="?")]]))
    await drain(w)
    assert (get(tid).status, get(tid).elapsed_ms) == ("RETRY_WAIT", 0)
    with session.write() as s:
        s.get_one(Task, tid).not_before = now_iso(-1)
    await drain(w)
    assert (get(tid).error_code, get(tid).elapsed_ms) == ("QUESTION", 290_000)  # 답을 받은 시간은 센다


async def test_sleep_does_not_count_as_work(monkeypatch):
    """노트북을 덮어 둔 동안은 제한 시간에 넣지 않는다. 일꾼이 3초마다 시계를 보므로 큰 간격은 멈춰 있던 시간이다."""
    from app.core import util

    now = [1000.0]
    monkeypatch.setattr(util.time, "monotonic", lambda: now[0])
    util.awake_seconds()
    start = util.awake_seconds()
    for step in (3, 3, 8 * 3600, 3):
        now[0] += step
        last = util.awake_seconds()
    assert last - start == 9


@pytest.mark.browser
async def test_failure_tells_the_real_reason():
    t, _ = await play(
        [
            [use("browser_open_url", url="https://no-such-site.invalid/")],
            "열지 못했습니다.",
            "역시 열지 못했습니다.",
        ],
        make_task(domains=["no-such-site.invalid"]),
    )
    assert t.status == "FAILED" and "인터넷 연결" in t.status_detail


async def test_bad_tool_input_is_returned_to_model():
    t, p = await play(
        [
            [use("browser_open_url", link="x"), use("run_shell", cmd="dir"), use("desktop_open_app", app="editor")],
            ModelResponse([{"type": "text", "text": ""}], "refusal", {}, "m"),
        ],
        make_task(),
    )
    codes = [json.loads(b["content"][0]["text"])["error_code"] for b in p.requests[1].messages[-1]["content"]]
    assert codes == ["BAD_INPUT", "UNKNOWN_TOOL", "UNKNOWN_TOOL"]  # gui 를 허락하지 않은 작업에는 gui 도구가 없다
    assert t.error_code == "REFUSED"


async def test_truncated_tool_call_is_not_run():
    cut = ModelResponse([{**use("files_write", name="a.md", content="반쪽"), "id": "c1"}], "max_tokens", {}, "m")
    tid = make_task()
    await play([cut, [use("ask_user", question="?")]], tid)
    assert not files.safe_path(tid, "a.md").exists()


async def test_rate_limit_waits_then_retries():
    tid = make_task()
    w = Worker(
        FakeProvider(
            [ProviderError("RATE_LIMIT", "몰림", billing="none", retry_after=30), [use("ask_user", question="?")]]
        )
    )
    await drain(w)
    t = get(tid)
    assert t.status == "RETRY_WAIT" and t.not_before > now_iso(25)
    with session.write() as s:
        s.get_one(Task, tid).not_before = now_iso(-1)
    await drain(w)
    assert get(tid).error_code == "QUESTION"


async def test_unknown_billing_stops_and_waits():
    tid = make_task()
    p = Paid(error=ProviderError("TIMEOUT", "시간 초과", billing="unknown"))
    w = Worker(p)
    await drain(w)
    await drain(w)
    assert get(tid).error_code == "MODEL_CALL_UNCERTAIN" and p.calls == 1


async def test_budget_block_pauses_task(monkeypatch):
    monkeypatch.setenv("BUDGET_TASK_USD", "0")
    get_config.cache_clear()
    tid = make_task()
    p = Paid()
    await drain(Worker(p))
    assert (get(tid).status, get(tid).error_code) == ("PAUSED_BUDGET", "BUDGET_TASK") and p.calls == 0


async def test_question_and_answer():
    tid = make_task()
    w = Worker(FakeProvider([[use("ask_user", question="어느 사이트요?")], "x", "y"]))
    await drain(w)
    assert get(tid).status == "WAITING_USER" and get(tid).status_detail == "어느 사이트요?"
    resume(tid, "example.com 이요")
    await drain(w)
    last = w.router.provider.requests[1].messages[-1]["content"]
    assert last[0]["type"] == "tool_result" and "example.com 이요" in last[1]["text"]


async def test_idle_worker_makes_no_calls():
    """A08: 할 일이 없으면 모델을 부르지 않는다."""
    p = Paid()
    w = Worker(p)
    job = asyncio.create_task(w.serve())
    await asyncio.sleep(2)
    w.stopping.set()
    await asyncio.wait_for(job, 10)
    assert p.calls == 0
    with session.read() as s:
        assert s.scalar(select(func.count()).select_from(ModelCall)) == 0


# ── 대화와 기억 (연습 모드 규칙 그대로) ──────────────────────────


def say(text, conv=None):
    with session.write() as s:
        if conv is None:
            c = Conversation(user_id=OWNER_ID)
            s.add(c)
            s.flush()
            conv = c.id
        t = Task(user_id=OWNER_ID, conversation_id=conv, kind="chat", title=text[:40], goal=text)
        s.add(t)
        s.flush()
        s.add(Message(conversation_id=conv, role="user", content=text, meta={"task_id": t.id}))
        return conv, t.id


def reply(conv):
    with session.read() as s:
        q = select(Message).where(Message.conversation_id == conv, Message.role == "assistant")
        return s.scalar(q.order_by(Message.created_at.desc()).limit(1))


async def test_preference_used_in_new_chat_and_gone_after_delete():
    p = FakeProvider()
    w = Worker(p)
    conv, _ = say("나는 짧은 답을 좋아해. 기억해 줘")
    await drain(w)
    with session.read() as s:
        m = s.scalar(select(Memory))
        source = s.scalar(select(Message).where(Message.role == "user"))
    assert m.confirmed and m.type == "preference" and m.source_id == source.id and "짧은 답" in m.content

    say("오늘 기분이 좋네")  # 새 대화
    await drain(w)
    assert "짧은 답" in p.requests[-1].messages[-1]["content"]

    store.delete(m.id)
    for c in (None, conv):  # 새 대화에서도, 원래 대화에서도
        say("오늘 기분이 좋네", c)
        await drain(w)
        assert "짧은 답" not in json.dumps(p.requests[-1].messages, ensure_ascii=False)


async def test_edited_memory_replaces_old_everywhere():
    p = FakeProvider()
    w = Worker(p)
    conv, _ = say("나는 커피를 좋아해. 기억해 줘")
    await drain(w)
    with session.read() as s:
        i = s.scalar(select(Memory.id))
    store.update(i, content="나는 홍차를 좋아해")
    say("마실 것 추천해 줘", conv)
    await drain(w)
    sent = json.dumps(p.requests[-1].messages, ensure_ascii=False)
    assert "홍차" in sent and "커피" not in sent


async def test_model_guess_is_only_a_candidate():
    conv, _ = say("요즘 등산 다녀")
    await drain(Worker(FakeProvider([[use("memory_remember", content="등산을 좋아함")], "그렇군요"])))
    with session.read() as s:
        m = s.scalar(select(Memory))
    assert (m.status, m.confirmed, m.origin) == ("candidate", False, "inferred")


@pytest.mark.parametrize("change", ["delete", "edit"])
async def test_answers_built_on_old_memory_are_not_resent(change):
    """지우거나 고친 기억은 그것으로 쓴 예전 답에도, 기억했다는 답에도 남아 있다. 다음 요청에 섞이면 안 된다."""
    remember = [use("memory_remember", content="나는 매운 음식을 좋아한다", type="preference")]
    script = ["안녕하세요", remember, "매운 음식을 좋아하신다고 기억했어요", "그럼 떡볶이 어때요?", "네", "네"]
    p = FakeProvider(script)
    w = Worker(p)
    conv, _ = say("안녕")
    for text in ("나는 매운 음식을 좋아해. 기억해 줘", "점심 추천해 줘", "또 있어?"):
        await drain(w)
        say(text, conv)
    await drain(w)
    sent = json.dumps(p.requests[-1].messages, ensure_ascii=False)
    assert "떡볶이" in sent and "기억했어요" in sent
    with session.read() as s:
        i = s.scalar(select(Memory.id))
    if change == "delete":
        store.delete(i)
    else:
        store.update(i, content="나는 순한 음식을 좋아한다")
    say("저녁은?", conv)
    await drain(w)
    sent = json.dumps(p.requests[-1].messages, ensure_ascii=False)
    assert "매운" not in sent and "떡볶이" not in sent and "안녕" in sent


async def test_forgetting_in_chat_needs_approval():
    store.add("나는 커피를 좋아해")
    conv, tid = say("커피 기억 지워 줘")
    w = Worker(FakeProvider())
    await drain(w)
    assert get(tid).status == "WAITING_APPROVAL" and pending().summary["target"] == "나는 커피를 좋아해"
    policy.decide(pending().id, True)
    await drain(w)
    assert store.search("커피") == [] and "지웠어요" in reply(conv).content


async def test_chat_proposes_work_but_does_not_start_it():
    conv, _ = say("https://example.com 내용을 확인해서 정리해 줘")
    await drain(Worker(FakeProvider()))
    prop = reply(conv).meta["proposal"]
    assert prop["domains"] == ["example.com"] and prop["capabilities"] == ["web"]
    with session.read() as s:
        assert s.scalar(select(func.count()).select_from(Task)) == 1


async def test_cancel_pressed_as_a_step_ends_is_kept():
    """모델이 답하는 순간 누른 취소가 승인 요청에 묻히면 안 된다."""
    from app.api import work

    tid = make_task(caps=())
    files.save(tid, "a.md", b"old")

    def reply(_):
        work.cancel(tid)
        return [use("files_write", name="a.md", content="new")]

    await drain(Worker(FakeProvider([reply])))
    assert get(tid).status == "CANCELLED" and pending() is None


async def test_approval_faster_than_status_is_not_lost(monkeypatch):
    """승인 카드가 뜨자마자 누르면 작업이 아직 '승인 필요'로 바뀌기 전이다."""
    tid = make_task(caps=())
    files.save(tid, "a.md", b"old")
    ask = policy.request

    def ask_and_approve(*a):
        i = ask(*a)
        policy.decide(i, True)
        return i

    monkeypatch.setattr(policy, "request", ask_and_approve)
    await drain(Worker(FakeProvider([[use("files_write", name="a.md", content="new")], "a.md 를 고쳤습니다."])))
    assert get(tid).status == "COMPLETED" and files.safe_path(tid, "a.md").read_text("utf-8") == "new"


@pytest.mark.parametrize("change", ["delete", "edit"])
async def test_paused_task_forgets_changed_memory(change):
    """멈춰 둔 사이 지우거나 고친 기억은 이어서 할 때 모델에게 가지 않는다."""
    from app.api import work

    m = store.add('나는 "땅콩" 알레르기가 있다', type="preference")
    tid = make_task("저녁 메뉴", caps=(), kind="chat")

    def pause(_):
        work.pause(tid)
        blocks = [{"type": "thinking", "thinking": "", "signature": "s"}, use("memory_search", query="취향")]
        return ModelResponse(blocks, "tool_use", {}, "")

    p = FakeProvider([[use("memory_search", query="알레르기")], pause, "네"])
    w = Worker(p)
    await drain(w)
    assert json.dumps(get(tid).checkpoint["messages"], ensure_ascii=False).count("땅콩") == 2
    if change == "delete":
        store.delete(m.id)
    else:
        store.update(m.id, content="나는 못 먹는 것이 없다")
    resume(tid, "두 명")
    await drain(w)
    sent = json.dumps(p.requests[-1].messages, ensure_ascii=False)
    assert get(tid).status == "COMPLETED" and "땅콩" not in sent and "두 명" in sent
    assert ("못 먹는 것이 없다" in sent) == (change == "edit")
    assert "signature" not in sent  # 앞 글을 고치면 거기에 묶인 생각 기록은 쓸 수 없다


async def test_broken_characters_do_not_kill_the_task():
    tid = make_task(caps=())
    script = [[use("files_write", name="a.md ", content="가\ud83d나")], "a.md 를 저장했습니다."]
    t, _ = await play(script, tid)
    assert t.status == "COMPLETED", t.status_detail
    assert files.safe_path(tid, "a.md").read_text("utf-8") == "가?나"


async def test_tool_preparation_error_is_reported_to_model(monkeypatch):
    """실행 전 판정에서 난 오류도 작업을 죽이지 않고 모델에게 돌려준다."""
    tid = make_task(caps=())

    def boom(*_):
        raise RuntimeError("고장")

    monkeypatch.setattr(files, "safe_path", boom)
    t, p = await play([[use("files_write", name="a.md", content="x")], [use("ask_user", question="?")]], tid)
    assert t.error_code == "QUESTION" and "고장" in json.dumps(p.requests[1].messages, ensure_ascii=False)


class FakeDesktop:
    """컨테이너 대신 쓴다. 일꾼이 다시 켜져도 안의 파일은 남는다."""

    def __init__(self, task_id):
        self.task_id, self.started, self.fresh = task_id, False, False

    async def start(self):
        self.started = True

    async def stop(self):
        self.started = False

    async def list_files(self, deep=False):
        return [("메모.txt", 1)] if self.typed else []

    async def xdo(self, *_):
        """시험용 act 가 쓰지 않는다."""

    async def exec(self, *args, **_):
        """넣어 준 파일은 없고, 저장을 마친 편집기 하나가 열려 있으며 본문에 커서가 있다."""
        win = {"application": "mousepad", "title": "메모.txt"}
        state = {"active_window": win, "windows": [win], "elements": [], "signature": "x"}
        state |= {"role": "text", "application": "mousepad", "window_kind": "frame", "window": "", "name": ""}
        state |= {"menu_open": False, "protected": False}
        return json.dumps({} if args[0] == "cat" else state).encode()

    async def read_file(self, _):
        return "".join(self.typed).encode()


@pytest.fixture
def desk(monkeypatch):
    async def act(d, name, a, xdo):
        await d.start()
        d.fresh = not d.typed
        if name == "type":
            d.typed.append(a.text)
        return ToolResult(True, image=("aGk=", 1, 1) if name == "screenshot" else None, side_effect_status="done")

    monkeypatch.setattr(FakeDesktop, "typed", [], raising=False)
    monkeypatch.setattr("app.agents.backend.Desktop", FakeDesktop)
    monkeypatch.setattr(gui, "act", act)
    return FakeDesktop


async def test_cancel_while_collecting_files_really_stops(desk, monkeypatch):
    from app.api import work

    tid = make_task("메모를 써 줘", caps=("gui",))

    async def cancelled(*_, **_k):
        work.cancel(tid)
        return []

    monkeypatch.setattr(desk, "list_files", cancelled)
    t, p = await play([[use("type", text="안녕")], "다 했습니다.", [use("type", text="더")]], tid)
    assert t.status == "CANCELLED" and len(p.requests) == 2 and desk.typed == ["안녕"]


async def test_desktop_files_survive_restart(desk):
    tid = make_task("메모를 써 줘", caps=("gui",))
    await play([[use("type", text="안녕"), use("screenshot")], [use("ask_user", question="끝낼까요?")]], tid)
    resume(tid)
    t, p = await play(["메모.txt 에 적었습니다."], tid)  # 새 일꾼. 화면 도구를 더 쓰지 않고 끝낸다
    assert t.status == "COMPLETED" and files.safe_path(tid, "메모.txt").read_text("utf-8") == "안녕"


async def test_finished_action_is_not_repeated_after_crash(desk, monkeypatch):
    """도구 기록은 남고 체크포인트를 쓰기 전에 꺼진 경우."""
    tid = make_task("메모를 써 줘", caps=("gui",))
    step = harness.Runner._step

    def crash(self, kind, *a):
        if kind == "tool":
            raise asyncio.CancelledError
        step(self, kind, *a)

    monkeypatch.setattr(harness.Runner, "_step", crash)
    w = Worker(FakeProvider([[use("type", text="안녕")]]))
    await w.run_one(w.claim())
    monkeypatch.setattr(harness.Runner, "_step", step)
    _, p = await play([[use("ask_user", question="?")]], tid)
    assert desk.typed == ["안녕"] and "끊겼습니다" in json.dumps(p.requests[0].messages, ensure_ascii=False)


@pytest.mark.parametrize(
    "where, side_effect, code",
    [("assess", True, "QUESTION"), ("execute", False, "QUESTION"), ("execute", True, "SIDE_EFFECT_UNKNOWN")],
)
async def test_frozen_tool_does_not_freeze_the_assistant(monkeypatch, where, side_effect, code):
    """페이지가 멈추면 판정도 실행도 끝나지 않는다. 일꾼이 하나라 도구 하나가 붙잡으면 모든 일이 멈춘다."""

    async def forever(*_):
        await asyncio.sleep(60)

    tool = registry.ALL["files_read"]
    monkeypatch.setattr(harness, "TOOL_SECONDS", 0.2)
    monkeypatch.setattr(tool, where, forever)
    monkeypatch.setattr(tool, "side_effect", side_effect)
    t, p = await play([[use("files_read", name="a.md")], [use("ask_user", question="?")]], make_task(caps=()))
    assert (t.status, t.error_code) == ("WAITING_USER", code)
    assert code != "QUESTION" or "TOOL_TIMEOUT" in json.dumps(p.requests[1].messages)


# ── 장치 경계 ───────────────────────────────────────────────


def test_remote_worker_is_refused(monkeypatch):
    assert get_backend().name == "local_gram"
    for k, v in (("EXECUTION_BACKEND", "remote_worker"), ("ENABLE_REMOTE_WORKER", "true")):
        monkeypatch.setenv(k, v)
        get_config.cache_clear()
        with pytest.raises(RuntimeError):
            get_backend()


async def test_old_screens_are_removed(env):
    tid = make_task(status="COMPLETED")
    f = env.data_dir / "screens" / "old.png"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    with session.write() as s:
        s.add(
            Artifact(task_id=tid, kind="screen", name="old.png", rel_path="screens/old.png", size=1, sha256="",
                     mime="image/png", created_at=now_iso(-8 * 86400))
        )  # fmt: skip
    await Worker(FakeProvider([])).sweep()
    assert not f.exists()


async def test_broken_csv_goes_back_to_the_model():
    """2026-12-17 실제 작업에서 쉼표가 든 제목을 감싸지 않아 칸이 밀렸다. Excel 에서 한글이 깨지지 않게 BOM 도 붙인다."""
    tid = make_task("책.csv 로 저장")
    good = '제목,가격\n"1,000 Places","£26.08"\n'
    script = [
        [use("files_write", name="책.csv", content="제목,가격\n1,000 Places,£26.08\n")],
        [use("files_write", name="책.csv", content=good)],
        [use("files_write", name="책.csv", content=good)],  # 같은 내용이면 덮어쓰기를 묻지 않는다
        [use("files_read", name="책.csv")],
        "책.csv 를 저장했습니다.",
    ]
    t, p = await play(script, tid)
    assert t.status != "WAITING_APPROVAL" and "2번째 줄" in str(p.requests[1].messages[-1])
    assert files.safe_path(tid, "책.csv").read_bytes() == b"\xef\xbb\xbf" + good.encode()
    assert "\ufeff" not in str(p.requests[4].messages[-1]) and "ufeff" not in str(p.requests[4].messages[-1])


async def test_proposal_keeps_the_file_name_the_user_said():
    """2026-12-17 실제 대화에서 파이썬버전.md 를 python버전.md 로 바꿔 제안했다."""
    with session.write() as s:
        c = Conversation(user_id=OWNER_ID, title="t")
        s.add(c)
        s.flush()
        s.add(Message(conversation_id=c.id, role="user", content="최신 버전을 파이썬버전.md 로 정리해 줘"))
        conv = c.id
    tid = make_task("최신 버전을 파이썬버전.md 로 정리해 줘", kind="chat", caps=(), conversation_id=conv)
    wrong, right = (
        use("propose_task", title="t", goal=f"{n}.md 로 저장", needs_web=True) for n in ("python버전", "파이썬버전")
    )
    _, p = await play([[wrong], [right], "제안했어요."], tid)
    assert "파이썬버전.md" in str(p.requests[1].messages[-1])
    assert "파이썬버전.md" in reply(conv).meta["proposal"]["goal"]


async def test_file_name_the_goal_did_not_ask_for_is_sent_back():
    """2026-12-17 실제 작업에서 여행책.csv 를 travelbook.csv 로 저장했다가 다시 저장하느라 호출을 더 썼다."""
    tid = make_task("가격을 여행책.csv 로 저장해 줘")
    script = [
        [use("files_write", name="travelbook.csv", content="제목,가격\n")],
        [use("files_write", name="여행책.csv", content="제목,가격\n")],
        "여행책.csv 를 저장했습니다.",
    ]
    t, p = await play(script, tid)
    assert "여행책.csv" in str(p.requests[1].messages[-1]) and "FILE_NAME" in str(p.requests[1].messages[-1])
    assert [f.name for f in files.task_dir(tid).iterdir() if f.suffix == ".csv"] == ["여행책.csv"]
    # 목표에 글 파일이 아닌 이름만 있으면 글 파일 저장을 막지 않는다
    t, _ = await play(
        [[use("files_write", name="요약.md", content="x")], "요약.md 를 만들었습니다."], make_task("보고서.pdf 를 요약")
    )
    assert files.safe_path(t.id, "요약.md").exists()
