"""A07 PC 전용 · A09 기억 · A10 승인 · A16 비상정지 · A24 화면이 쓰는 API."""

import json

import httpx2
import pytest
from sqlalchemy import select

from app.api import system
from app.core import policy
from app.core.config import get_config
from app.core.policy import Decision
from app.core.util import now_iso
from app.db import session
from app.db.models import Artifact, Message, Task
from app.main import create_app
from app.memory import store
from app.providers import exaone_policy
from app.providers.fake import FakeProvider, use
from app.tools import files, login
from app.worker import Worker
from tests.test_budget import Paid
from tests.test_engine import drain, get, make_task
from tests.test_exaone import KEY, docs_site

BASE = "http://127.0.0.1:8321"


@pytest.fixture
async def api(env):
    transport = httpx2.ASGITransport(app=create_app(with_worker=False))
    async with httpx2.AsyncClient(transport=transport, base_url=BASE) as c:
        yield c


async def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


async def refused(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["error"]["code"] == code and body["error"]["message"]


def sse(text):
    out = []
    for part in text.split("\n\n"):
        data = [x[6:] for x in part.splitlines() if x.startswith("data: ")]
        if data and "event: end" not in part:
            out.append(json.loads(data[0]))
    return out


# ── PC 전용 ───────────────────────────────────────────────────


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1:9999", "192.168.0.5:8321", "evil.example:8321", ""])
async def test_other_hosts_are_refused(api, host):
    for path in ("/api/tasks", "/health", "/openapi.json", "/"):
        await refused(await api.get(path, headers={"host": host}), 403, "FORBIDDEN")


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"origin": "http://localhost:3000"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
    ],
)
async def test_other_sites_cannot_change_anything(api, headers):
    for method, path in (("POST", "/api/chat"), ("DELETE", "/api/memories/x"), ("PATCH", "/api/settings")):
        await refused(await api.request(method, path, json={"message": "hi"}, headers=headers), 403, "FORBIDDEN")
    with session.read() as s:
        assert s.scalar(select(Task)) is None


async def test_own_screen_is_allowed_and_headers_are_set(api):
    r = await api.post("/api/chat", json={"message": "안녕"}, headers={"origin": BASE, "sec-fetch-site": "same-origin"})
    assert r.status_code == 202
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "access-control-allow-origin" not in r.headers


def test_only_localhost_can_be_bound(monkeypatch):
    monkeypatch.setenv("APP_BIND_HOST", "0.0.0.0")  # noqa: S104
    get_config.cache_clear()
    with pytest.raises(ValueError):
        get_config()


# ── 대화와 작업 ────────────────────────────────────────────────


async def test_chat_round_trip(api):
    r = await ok(await api.post("/api/chat", json={"message": "나는 세 줄 요약을 좋아해. 기억해 줘"}), 202)
    await drain(Worker(FakeProvider()))
    c = await ok(await api.get(f"/api/conversations/{r['conversation_id']}"))
    assert [m["role"] for m in c["messages"]] == ["user", "assistant"] and "기억했어요" in c["messages"][1]["content"]
    assert c["messages"][0]["meta"]["task_id"] == r["task_id"]
    m = (await ok(await api.get("/api/memories")))[0]
    assert m["confirmed"] and m["source"]["conversation_id"] == r["conversation_id"]
    assert "세 줄 요약" in m["source"]["text"]
    assert (await ok(await api.get("/api/conversations")))[0]["id"] == r["conversation_id"]
    assert await ok(await api.get("/api/tasks")) == []
    assert len(await ok(await api.get("/api/tasks?kind=all"))) == 1


async def test_same_key_makes_one_task(api):
    h = {"idempotency-key": "k1"}
    a = await ok(await api.post("/api/chat", json={"message": "하나"}, headers=h), 202)
    b = await ok(await api.post("/api/chat", json={"message": "하나"}, headers=h), 202)
    assert a == b
    body = {"goal": "g", "capabilities": ["web"]}
    c = await ok(await api.post("/api/tasks", json=body, headers={"idempotency-key": "k2"}), 202)
    assert c == await ok(await api.post("/api/tasks", json=body, headers={"idempotency-key": "k2"}), 202)
    assert len(await ok(await api.get("/api/tasks?kind=all"))) == 2
    with session.read() as s:
        assert len(list(s.scalars(select(Message)))) == 2


async def test_bad_input_is_explained(api, monkeypatch):
    await refused(await api.post("/api/chat", json={"message": ""}), 422, "BAD_INPUT")
    await refused(await api.post("/api/chat", json={"message": "a", "model": "gpt"}), 422, "MODEL_UNKNOWN")
    await refused(await api.post("/api/chat", json={"message": "a", "conversation_id": "x"}), 404, "NOT_FOUND")
    await refused(await api.post("/api/tasks", json={"goal": "g", "capabilities": ["shell"]}), 422, "BAD_INPUT")
    for site in ("127.0.0.1", "co.kr", "http://[::1]/"):
        body = {"goal": "g", "capabilities": ["web"], "domains": [site]}
        await refused(await api.post("/api/tasks", json=body), 422, "BAD_SITE")
    for path in ("/api/tasks/x", "/api/tasks/x/events", "/api/conversations/x", "/api/artifacts/x"):
        await refused(await api.get(path), 404, "NOT_FOUND")
    monkeypatch.setenv("ENABLE_COMPUTER_USE", "false")
    get_config.cache_clear()
    await refused(await api.post("/api/tasks", json={"goal": "g", "capabilities": ["gui"]}), 409, "CAPABILITY_OFF")


async def test_task_detail_and_file_download(api):
    r = await ok(await api.post("/api/tasks", json={"goal": "메모", "capabilities": ["web"]}), 202)
    tid = r["task_id"]
    w = Worker(FakeProvider([[use("files_write", name="메모.md", content="안녕")], [use("ask_user", question="더?")]]))
    await drain(w)
    raw = await api.get(f"/api/tasks/{tid}")
    t = await ok(raw)
    assert t["status"] == "WAITING_USER" and t["status_detail"] == "더?" and t["progress"]["actions"] == 2
    assert t["calls"][0]["reason"] == "시험" and t["cost"]["settled_micro"] == 0
    assert str(get_config().workspace_dir) not in raw.text and "rel_path" not in raw.text
    f = await api.get(f"/api/artifacts/{t['files'][0]['id']}")
    assert f.text == "안녕" and "attachment" in f.headers["content-disposition"]
    files.safe_path(tid, "메모.md").unlink()
    await refused(await api.get(f"/api/artifacts/{t['files'][0]['id']}"), 404, "NOT_FOUND")


async def test_artifact_never_leaves_its_folder(api, tmp_path):
    (tmp_path / "secret.txt").write_text("비밀")
    tid = make_task()
    with session.write() as s:
        a = Artifact(task_id=tid, kind="file", name="a", rel_path="../secret.txt", size=1, sha256="", mime="text/plain")
        s.add(a)
        s.flush()
        aid = a.id
    await refused(await api.get(f"/api/artifacts/{aid}"), 404, "NOT_FOUND")


async def test_events_resume_after_last_id(api):
    tid = (await ok(await api.post("/api/chat", json={"message": "안녕"}), 202))["task_id"]
    await drain(Worker(FakeProvider(["네"])))
    r = await api.get(f"/api/tasks/{tid}/events")
    assert r.headers["content-type"].startswith("text/event-stream") and r.text.endswith("event: end\ndata: {}\n\n")
    all_events = sse(r.text)
    assert [e["seq"] for e in all_events] == list(range(1, len(all_events) + 1))
    assert all_events[-1]["payload"]["status"] == "COMPLETED"
    rest = sse((await api.get(f"/api/tasks/{tid}/events", headers={"last-event-id": "2"})).text)
    assert rest == all_events[2:]


async def test_cancel_pause_resume(api):
    tid = make_task()
    assert (await ok(await api.post(f"/api/tasks/{tid}/pause")))["status"] == "WAITING_USER"
    await refused(await api.post(f"/api/tasks/{tid}/pause"), 409, "NOT_RUNNING")
    w = Worker(FakeProvider([[use("ask_user", question="어디?")], [use("ask_user", question="또?")]]))
    await drain(w)
    assert get(tid).error_code == "USER_PAUSED"
    await ok(await api.post(f"/api/tasks/{tid}/resume", json={}))
    await drain(w)
    await ok(await api.post(f"/api/tasks/{tid}/resume", json={"message": "서울 sk-ant-api03-abcdefghijkl"}))
    await drain(w)
    sent = json.dumps(w.router.provider.requests[-1].messages, ensure_ascii=False)
    assert "[사용자의 답] 서울" in sent and "sk-ant" not in sent
    assert (await ok(await api.post(f"/api/tasks/{tid}/cancel")))["status"] == "CANCELLED"
    await refused(await api.post(f"/api/tasks/{tid}/cancel"), 409, "ALREADY_DONE")
    await refused(await api.post(f"/api/tasks/{tid}/resume", json={}), 409, "NOT_PAUSED")


async def test_approval_is_decided_once(api):
    tid = make_task()
    with session.write() as s:
        s.get_one(Task, tid).status = "WAITING_APPROVAL"
    aid = policy.request(tid, "browser_click", Decision("ask", "HIGH", "보냅니다", {"a": 1}, {"title": "보낼까요?"}))
    t = await ok(await api.get(f"/api/tasks/{tid}"))
    assert t["approval"]["id"] == aid and t["approval"]["summary"]["title"] == "보낼까요?"
    s1 = await ok(await api.get("/api/system/status"))
    assert s1["state"] == "approval" and s1["waiting_approval"] == 1
    r = await ok(await api.post(f"/api/approvals/{aid}/decision", json={"decision": "approve"}))
    assert r["status"] == "APPROVED" and get(tid).status == "QUEUED"
    await refused(
        await api.post(f"/api/approvals/{aid}/decision", json={"decision": "approve"}), 409, "ALREADY_DECIDED"
    )
    await refused(await api.post("/api/approvals/x/decision", json={"decision": "reject"}), 404, "NOT_FOUND")


async def test_cancel_voids_pending_approval(api):
    tid = make_task()
    with session.write() as s:
        s.get_one(Task, tid).status = "WAITING_APPROVAL"
    aid = policy.request(tid, "x", Decision("ask", "HIGH", "", {"a": 1}))
    await ok(await api.post(f"/api/tasks/{tid}/cancel"))
    assert (await ok(await api.post(f"/api/approvals/{aid}/decision", json={"decision": "approve"})))[
        "status"
    ] == "EXPIRED"
    assert get(tid).status == "CANCELLED"


async def test_desktop_control_needs_paused_task(api):
    tid = make_task(caps=("gui",))
    await refused(await api.post(f"/api/tasks/{tid}/desktop", json={"action": "screenshot"}), 409, "NOT_PAUSED")


# ── 기억 ─────────────────────────────────────────────────────


async def test_memory_crud(api):
    m = await ok(await api.post("/api/memories", json={"content": "커피를 좋아한다", "type": "preference"}), 201)
    await refused(await api.post("/api/memories", json={"content": "카드번호 4111 1111 1111 1111"}), 422, "NOT_SAVED")
    m = await ok(await api.patch(f"/api/memories/{m['id']}", json={"content": "홍차를 좋아한다"}))
    assert [x["content"] for x in await ok(await api.get("/api/memories", params={"q": "홍차"}))] == ["홍차를 좋아한다"]
    assert await ok(await api.get("/api/memories", params={"q": "커피"})) == []
    exported = await api.get("/api/memories/export")
    assert "attachment" in exported.headers["content-disposition"] and "홍차" in exported.text
    assert (await api.delete(f"/api/memories/{m['id']}")).status_code == 204
    assert await ok(await api.get("/api/memories")) == [] and store.recall("홍차") == []
    await refused(await api.delete(f"/api/memories/{m['id']}"), 404, "NOT_FOUND")


async def test_candidate_needs_confirmation(api):
    m = store.add("아침형 인간이다", origin="inferred", confirmed=False)
    assert (await ok(await api.get("/api/system/status")))["memory_candidates"] == 1 and not store.recall("아침형")
    await ok(await api.patch(f"/api/memories/{m.id}", json={"confirmed": True}))
    assert store.recall("아침형")
    await ok(await api.patch("/api/settings", json={"memory_enabled": False}))
    assert not store.recall("아침형")
    await refused(await api.post("/api/memories", json={"content": "x y"}), 422, "NOT_SAVED")


# ── 비용·비상정지·설정 ──────────────────────────────────────────


async def test_budget_screen(api, monkeypatch):
    b = await ok(await api.get("/api/budget"))
    assert (b["limit_micro"], b["stop_micro"], b["settled_micro"]) == (50_000_000, 45_000_000, 0)
    make_task("비용 작업")
    await drain(Worker(Paid(error="unknown")))
    b = await ok(await api.get("/api/budget"))
    held = b["unreconciled"][0]
    assert b["unreconciled_micro"] == held["reserved_micro"] > 0 and b["by_task"][0]["title"] == "비용 작업"
    b = await ok(await api.post(f"/api/budget/calls/{held['id']}/reconcile", json={"actual_usd": "0.001"}))
    assert b["settled_micro"] == 1000 and b["unreconciled"] == []
    await refused(
        await api.post(f"/api/budget/calls/{held['id']}/reconcile", json={"actual_usd": "1"}), 409, "NOT_UNRECONCILED"
    )


async def test_emergency_stop_blocks_everything(api):
    tid = make_task()
    assert (await ok(await api.post("/api/system/emergency-stop", json={})))["emergency_stop"]
    p = FakeProvider([])
    await drain(Worker(p))
    assert get(tid).status == "QUEUED" and not p.requests
    await refused(await api.post("/api/chat", json={"message": "a"}), 409, "EMERGENCY_STOP")
    await refused(await api.post("/api/tasks", json={"goal": "g", "capabilities": ["web"]}), 409, "EMERGENCY_STOP")
    await refused(await api.post("/api/system/login", json={"url": "example.com"}), 409, "EMERGENCY_STOP")
    assert (await ok(await api.get("/api/budget")))["block"]["code"] == "EMERGENCY_STOP"
    assert not (await ok(await api.post("/api/system/emergency-stop", json={"active": False})))["emergency_stop"]


async def test_settings(api):
    s = await ok(
        await api.patch(
            "/api/settings", json={"assistant_name": " 모리 ", "allowed_domains": ["https://www.kma.go.kr/x"]}
        )
    )
    assert s["assistant_name"] == "모리" and s["allowed_domains"] == ["kma.go.kr"]
    assert (await ok(await api.get("/api/system/status")))["assistant_name"] == "모리"
    await refused(await api.patch("/api/settings", json={"allowed_domains": ["localhost"]}), 422, "BAD_SITE")
    await refused(await api.patch("/api/settings", json={"model_choice": "x"}), 422, "MODEL_UNKNOWN")
    await refused(await api.patch("/api/settings", json={"live_consent": True}), 409, "CLAUDE_NOT_READY")


async def test_model_choice_is_fixed_when_task_is_made(api):
    await ok(await api.patch("/api/settings", json={"model_choice": "practice-rules"}))
    a = (await ok(await api.post("/api/chat", json={"message": "a"}), 202))["task_id"]
    b = (await ok(await api.post("/api/chat", json={"message": "b", "model": "auto"}), 202))["task_id"]
    await ok(await api.patch("/api/settings", json={"model_choice": "auto"}))
    assert (get(a).model_choice, get(b).model_choice) == ("practice-rules", "auto")


async def test_exaone_setup(api, monkeypatch):
    m = await ok(await api.get("/api/models"))
    assert m["exaone"]["key"] is None and {x["id"]: x["blocker"] for x in m["models"]}["k-exaone"]["code"] == "OFF"
    assert (await ok(await api.get("/api/system/status")))["practice"]
    monkeypatch.setenv("MODEL_PROVIDER", "auto")
    monkeypatch.setenv("EXAONE_API_KEY", KEY)
    get_config.cache_clear()
    await refused(await api.post("/api/models/exaone/check"), 409, "NO_CONSENT")

    real = exaone_policy.check_docs
    monkeypatch.setattr(system.exaone_policy, "check_docs", lambda: real(docs_site(changelog="이제 유료입니다")))
    await refused(await api.post("/api/models/exaone/consent"), 409, "DOCS_UNVERIFIED")
    monkeypatch.setattr(system.exaone_policy, "check_docs", lambda: real(docs_site()))
    raw = await api.post("/api/models/exaone/consent")
    m = await ok(raw)
    assert m["exaone"]["consent"] and not m["exaone"]["verified"] and KEY not in raw.text
    monkeypatch.setattr(system, "ExaoneProvider", lambda: FakeProvider(["확인", "도구를 못 써요", "x"], plays="exaone"))
    m = await ok(await api.post("/api/models/exaone/check"))
    assert [i["ok"] for i in m["exaone"]["check"]["items"]] == [True, False, False] and not m["exaone"]["verified"]
    m = await ok(await api.delete("/api/models/exaone/consent"))
    assert {x["id"]: x["blocker"] for x in m["models"]}["k-exaone"]["code"] == "NO_CONSENT"


async def test_key_notice_on_home(api, monkeypatch):
    monkeypatch.setenv("EXAONE_API_KEY", KEY)
    monkeypatch.setenv("EXAONE_KEY_ISSUED_ON", "2020-01-01")
    get_config.cache_clear()
    n = (await ok(await api.get("/api/system/status")))["notices"]
    assert n[0]["kind"] == "exaone_key" and "새로 발급" in n[0]["text"]


# ── 로그인 창 ──────────────────────────────────────────────────


async def test_login_window_guard(api, monkeypatch):
    opened = []

    async def spawn(url):
        opened.append(url)

    monkeypatch.setattr(login, "spawn", spawn)
    await refused(await api.post("/api/system/login", json={"url": "http://127.0.0.1/"}), 422, "BAD_SITE")
    tid = make_task()
    with session.write() as s:
        s.get_one(Task, tid).status = "RUNNING"
    await refused(await api.post("/api/system/login", json={"url": "example.com"}), 409, "BROWSER_BUSY")
    with session.write() as s:
        s.get_one(Task, tid).status = "QUEUED"
    assert (await ok(await api.post("/api/system/login", json={"url": "example.com"}), 202))["login_open"]
    assert opened == ["https://example.com"]
    await refused(await api.post("/api/system/login", json={"url": "example.com"}), 409, "LOGIN_OPEN")
    assert Worker(FakeProvider([])).claim() is None  # 로그인하는 동안 같은 프로필을 열지 않는다


async def test_clear_login(api):
    login.remember_site("www.example.com")
    p = login.profile_dir()
    p.mkdir(parents=True)
    (p / "Cookies").write_text("x")
    s = await ok(await api.request("DELETE", "/api/system/login"))
    assert s["login_sites"] == [] and not s["login_open"] and not p.exists()


async def test_delete_screens_keeps_running_task_and_results(api, env):
    """9절: 화면 그림을 사용자가 직접 지운다. 하던 일의 그림과 결과 파일은 남긴다."""
    done, busy = make_task(status="COMPLETED"), make_task(status="WAITING_USER")
    with session.write() as s:
        for tid, kind, rel in (
            (done, "screen", "screens/done.png"), (busy, "screen", "screens/busy.png"), (done, "file", "screens/r.png"),
        ):  # fmt: skip
            f = env.data_dir / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
            s.add(Artifact(task_id=tid, kind=kind, name=f.name, rel_path=rel, size=1, sha256="", mime="image/png"))
    assert (await ok(await api.get("/api/settings")))["screens"] == {"count": 2, "days": 7}
    r = await ok(await api.request("DELETE", "/api/system/screens"))
    assert r["deleted"] == 1 and r["settings"]["screens"]["count"] == 1
    assert sorted(f.name for f in (env.data_dir / "screens").iterdir()) == ["busy.png", "r.png"]
    assert (await ok(await api.get(f"/api/tasks/{done}")))["screen"] is None


# ── 상태·명세 ─────────────────────────────────────────────────


async def test_health_and_openapi(api):
    assert (await api.get("/health")).status_code == 503  # 일꾼이 없다
    with session.write() as s:
        session.put_setting(s, "worker", {"id": "w", "until": now_iso(10)})
    assert (await ok(await api.get("/health"))) == {"db": True, "worker": True}
    paths = (await ok(await api.get("/openapi.json")))["paths"]
    for p in (
        "/api/chat", "/api/tasks", "/api/tasks/{task_id}", "/api/tasks/{task_id}/events", "/api/tasks/{task_id}/cancel",
        "/api/approvals/{approval_id}/decision", "/api/memories", "/api/memories/{memory_id}", "/api/budget",
        "/api/artifacts/{artifact_id}", "/api/system/emergency-stop", "/health",
    ):  # fmt: skip
        assert p in paths
    assert not any("schedule" in p for p in paths)  # P2 기능은 노출하지 않는다


def test_env_example_is_valid_and_starts_in_practice_mode(monkeypatch):
    """예시 파일을 그대로 복사했을 때: 모르는 항목이 없고, 키가 없으니 아무 모델도 부르지 않는다."""
    from app.core.config import ROOT, Config

    path = ROOT / ".env.example"
    names = {line.split("=")[0].lower() for line in path.read_text("utf-8").splitlines() if line and line[0] != "#"}
    assert names <= set(Config.model_fields)
    cfg = Config(_env_file=path)
    assert (cfg.model_provider, cfg.usage_mode, cfg.allow_live_api, cfg.has_key()) == ("auto", "personal", False, False)
    assert not cfg.exaone_api_key.get_secret_value()
