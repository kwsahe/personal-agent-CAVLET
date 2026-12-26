"""기억, 비용, 모델, 설정, 비상 정지, 로그인 창."""

import asyncio
import sys
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app.agents.backend import get_backend
from app.agents.harness import ACTIVE, TERMINAL, delete_screens
from app.api.work import problem
from app.budget import guard
from app.core.config import get_config, micro
from app.core.util import now_iso
from app.db.models import Artifact, Memory, Message, ModelCall, Task
from app.db.session import get_setting, put_setting, read, write
from app.memory import store
from app.providers import check, exaone_policy
from app.providers.base import ModelProvider
from app.providers.exaone import ExaoneProvider
from app.providers.models import MODELS, ModelInfo, label
from app.providers.router import auto_model, claude_blocker, claude_conditions, retention_agreed, unsuitable
from app.tools import gui, login, windows
from app.tools.browser import normalize_domain

router = APIRouter(prefix="/api")
health_router = APIRouter()
MemoryType = Literal["preference", "semantic", "episodic", "procedural"]


# ── 기억 ─────────────────────────────────────────────────────


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    type: MemoryType = "semantic"


class MemoryPatch(BaseModel):
    content: str | None = Field(None, min_length=1, max_length=500)
    type: MemoryType | None = None
    confirmed: Literal[True] | None = Field(None, description="비서가 추측한 후보를 사실로 확인")


def _with_source(rows: list[Memory]) -> list[dict[str, Any]]:
    """기억이 나온 대화를 함께 보여 준다."""
    ids = [m.source_id for m in rows if m.source_kind == "message" and m.source_id]
    with read() as s:
        found = {m.id: m for m in s.scalars(select(Message).where(Message.id.in_(ids)))}
    out = []
    for m in rows:
        src = found.get(m.source_id or "")
        source = src and {"conversation_id": src.conversation_id, "text": src.content[:200], "at": src.created_at}
        out.append({**store.as_dict(m), "source": source})
    return out


@router.get("/memories", summary="기억 찾기")
def memories(
    q: str = "", type: MemoryType | None = None, status: Literal["active", "candidate"] | None = None
) -> list[dict[str, Any]]:
    return _with_source(store.search(q, type=type, status=status, limit=300))


@router.get("/memories/export", summary="기억 내보내기")
def export_memories() -> JSONResponse:
    body = {"exported_at": now_iso(), "memories": _with_source(store.search(limit=100_000))}
    name = f"memories-{now_iso()[:10]}.json"
    return JSONResponse(body, headers={"content-disposition": f'attachment; filename="{name}"'})


@router.post("/memories", status_code=201, summary="기억 추가")
def add_memory(body: MemoryIn) -> dict[str, Any]:
    try:
        return store.as_dict(store.add(body.content, type=body.type))
    except ValueError as e:
        raise problem(422, "NOT_SAVED", str(e)) from e


@router.patch("/memories/{memory_id}", summary="기억 고치기·확인하기")
def patch_memory(memory_id: str, body: MemoryPatch) -> dict[str, Any]:
    try:
        return store.as_dict(store.update(memory_id, **body.model_dump(exclude_none=True)))
    except KeyError as e:
        raise problem(404, "NOT_FOUND", "기억을 찾을 수 없습니다.") from e
    except ValueError as e:
        raise problem(422, "NOT_SAVED", str(e)) from e


@router.delete("/memories/{memory_id}", status_code=204, summary="기억 지우기")
def delete_memory(memory_id: str) -> None:
    try:
        store.delete(memory_id)
    except KeyError as e:
        raise problem(404, "NOT_FOUND", "기억을 찾을 수 없습니다.") from e


# ── 비용 ─────────────────────────────────────────────────────


class ReconcileIn(BaseModel):
    actual_usd: Decimal = Field(ge=0, le=50, description="Claude Console 사용량 화면에서 확인한 금액")


@router.get("/budget", summary="비용·예약·잔여·미정산액")
def budget() -> dict[str, Any]:
    out = guard.summary()
    tokens = [func.coalesce(func.sum(ModelCall.usage[k].as_integer()), 0) for k in ("input_tokens", "output_tokens")]
    with read() as s:
        titles = {t.id: t for t in s.scalars(select(Task).where(Task.id.in_([x["task_id"] for x in out["by_task"]])))}
        for x in out["by_task"]:
            t = titles.get(x["task_id"])
            x["title"], x["kind"] = (t.title, t.kind) if t else ("", "")
        failed = func.sum((ModelCall.status.in_(("FAILED", "RELEASED"))).cast(ModelCall.reserved_micro.type))
        rows = s.execute(
            select(
                ModelCall.model, ModelCall.billable, func.count(), failed, func.avg(ModelCall.latency_ms),
                func.coalesce(func.sum(ModelCall.actual_micro), 0), *tokens,
            ).group_by(ModelCall.model, ModelCall.billable)
        ).all()  # fmt: skip
    out["by_model"] = [
        {
            "model": m,
            "label": label(m),
            "paid": paid,
            "calls": n,
            "failed": int(bad or 0),
            "avg_latency_ms": round(ms) if ms is not None else None,
            "micro": int(cost),
            "input_tokens": int(i),
            "output_tokens": int(o),
        }
        for m, paid, n, bad, ms, cost, i, o in rows
    ]
    return out


@router.post("/budget/calls/{call_id}/reconcile", summary="미정산 건을 실제 금액으로 닫기")
def reconcile(call_id: str, body: ReconcileIn) -> dict[str, Any]:
    try:
        guard.reconcile(call_id, micro(body.actual_usd))
    except ValueError as e:
        raise problem(409, "NOT_UNRECONCILED", str(e)) from e
    except guard.BudgetBlocked as e:
        raise problem(409, e.code, e.message) from e
    return guard.summary()


@router.delete("/budget/hold", summary="비용 확인 뒤 유료 호출 다시 허용")
def clear_hold() -> dict[str, Any]:
    with write() as s:
        put_setting(s, "budget_hold", None)
    return guard.summary()


# ── 모델 ─────────────────────────────────────────────────────


def _stop(b: exaone_policy.Blocker | None) -> dict[str, Any] | None:
    return {"code": b.code, "message": b.message, "setup": b.setup} if b else None


@router.get("/models", summary="모델 목록과 사용 가능 여부")
def models() -> dict[str, Any]:
    st = exaone_policy.state()
    stops = {"claude": claude_blocker(), "exaone": exaone_policy.blocker(), "fake": None}
    with read() as s:
        choice = get_setting(s, "model_choice", "auto")
        first = get_setting(s, "claude_check")
        trial = guard.trial_status(s)
    agreed = retention_agreed()

    def stop(m: ModelInfo) -> dict[str, Any] | None:
        b = stops[m.provider]
        if b is None and m.retention_days and not agreed:
            why = f"{m.retention_days}일 보관 조건에 아직 동의하지 않았습니다."
            b = exaone_policy.Blocker("RETENTION_CONSENT", why, True)
        return _stop(b)

    return {
        "choice": choice,
        "auto": auto_model(),
        "models": [
            {
                "id": m.id,
                "provider": m.provider,
                "label": m.label,
                "note": m.note,
                "paid": m.paid,
                "context_tokens": m.context_tokens,
                "vision": m.vision,
                "tools": m.tools,
                "structured_output": m.structured_output,
                "computer_use": m.computer_use,
                "best_for": m.best_for,
                "modes": m.modes,
                "efforts": m.efforts,
                "effort": m.effort,
                "retention_days": m.retention_days,
                "legacy": m.legacy,
                "this_pc": {way: unsuitable(m, "windows", way) for way in ("accessibility", "vision")},
                "blocker": stop(m),
            }
            for m in MODELS.values()
        ],
        "claude": {**claude_conditions(), "opus_consent": agreed, "first_check": first, "trial": trial},
        "exaone": {
            "usage_mode": get_config().usage_mode,
            "consent": st.get("consent"),
            "hold": st.get("hold"),
            "key": exaone_policy.key_status(),
            "limits": st.get("limits"),
            "cooldown_until": st.get("cooldown_until"),
            "docs": st.get("docs"),
            "check": st.get("check"),
            "verified": exaone_policy.verified(),
            "pages": exaone_policy.PAGES,
        },
    }


@router.post("/models/exaone/consent", summary="K-EXAONE 이용 조건 확인")
async def exaone_consent() -> dict[str, Any]:
    """공식 페이지에서 무료 제공과 약관을 지금 확인한 뒤에만 켠다."""
    await exaone_policy.check_docs()
    try:
        exaone_policy.consent()
    except ValueError as e:
        raise problem(409, "DOCS_UNVERIFIED", str(e)) from e
    return models()


@router.delete("/models/exaone/consent", summary="K-EXAONE 끄기")
def exaone_withdraw() -> dict[str, Any]:
    exaone_policy.update(consent=None)
    return models()


_checking = asyncio.Lock()


@router.post("/models/exaone/check", summary="K-EXAONE 연결 확인(무료 호출 최대 4번)")
async def exaone_check() -> dict[str, Any]:
    if _checking.locked():
        raise problem(409, "BUSY", "이미 확인하고 있습니다.")
    async with _checking:
        if b := exaone_policy.blocker():
            raise problem(409, b.code, b.message)
        await check.run(ExaoneProvider())
    return models()


def claude_provider() -> ModelProvider:
    from app.providers.claude import ClaudeProvider

    return ClaudeProvider()


class ConsoleIn(BaseModel):
    result: Literal["match", "mismatch", "waiting"] = Field(description="Claude Console 의 금액과 맞춰 본 결과")


@router.post("/models/claude/check", summary="Claude 첫 연결과 비용 확인(유료 호출 1번)")
async def claude_check() -> dict[str, Any]:
    if _checking.locked():
        raise problem(409, "BUSY", "이미 확인하고 있습니다.")
    async with _checking:
        if b := claude_blocker():
            raise problem(409, b.code, b.message)
        with read() as s:
            last = get_setting(s, "claude_check") or {}
            unknown = select(ModelCall.id).where(ModelCall.bucket == "a02", ModelCall.status == "UNRECONCILED")
            if s.scalar(unknown.limit(1)):
                why = "지난번 호출에 돈이 나갔는지 알 수 없습니다. 비용 화면에서 먼저 확인해 주세요."
                raise problem(409, "CHECK_WAITING", why)
        if last.get("micro") is not None and last["console"] == "waiting":  # 답이 틀렸어도 돈은 나갔다
            raise problem(409, "CHECK_WAITING", "이미 불러 봤습니다. Claude Console의 금액과 맞는지 먼저 알려 주세요.")
        await check.first_claude_call(claude_provider())
    return models()


@router.post("/models/claude/console", summary="첫 연결 시험의 금액을 Console 과 맞춰 본 결과")
def claude_console(body: ConsoleIn) -> dict[str, Any]:
    with write() as s:
        last = get_setting(s, "claude_check") or {}
        if last.get("micro") is None:
            raise problem(409, "NO_CHECK", "먼저 첫 연결 시험을 해 주세요.")
        put_setting(s, "claude_check", {**last, "console": body.result, "console_at": now_iso()})
        guard.end_trial(s, "Console과 맞춰 본 결과를 적었습니다.")
        if body.result == "mismatch":
            put_setting(s, "budget_hold", "첫 연결 시험의 요금이 Claude Console과 다릅니다. 유료 호출을 멈췄습니다.")
    return models()


@router.post("/models/claude/trial", summary="Haiku 비교 시험 임시 허락")
def trial_start() -> dict[str, Any]:
    """Console 금액을 맞춰 보기 전에, 가상 데스크톱의 글 방식 Haiku 비교 시험만 허락한다."""
    if b := claude_blocker():
        raise problem(409, b.code, b.message)
    try:
        with write() as s:
            guard.start_trial(s)
    except guard.BudgetBlocked as e:
        raise problem(409, e.code, e.message) from e
    return models()


@router.delete("/models/claude/trial", summary="Haiku 비교 시험 임시 허락 거두기")
def trial_end() -> dict[str, Any]:
    with write() as s:
        guard.end_trial(s, "허락을 거두었거나 시험이 끝났습니다.")
    return models()


# ── 설정 ─────────────────────────────────────────────────────


class SettingsPatch(BaseModel):
    assistant_name: str | None = Field(None, min_length=1, max_length=30)
    allowed_domains: list[str] | None = Field(None, max_length=100)
    memory_enabled: bool | None = None
    memory_suggest: bool | None = None
    model_choice: str | None = None
    live_consent: bool | None = Field(None, description="Claude 유료 사용 허락")
    opus_consent: bool | None = Field(None, description="Opus 5.6 의 30일 보관 조건에 동의")
    windows_control: bool | None = Field(None, description="이 PC 를 직접 다루기. 앱을 다시 켜면 꺼진다")
    windows_capture: bool | None = Field(None, description="비서가 다루는 창의 그림을 작업 화면에 보여 주기")


def hotkey_free() -> bool:
    from app.host import win32  # Windows 에만 있는 함수라 켤 때만 가져온다

    return win32.hotkey_free()


def _host_available() -> bool:
    return get_config().enable_host_control and sys.platform == "win32"


@router.get("/settings", summary="설정 보기")
def settings() -> dict[str, Any]:
    cfg = get_config()
    with read() as s:
        return {
            "assistant_name": get_setting(s, "assistant_name", "Personal Agent"),
            "allowed_domains": get_setting(s, "allowed_domains", []),
            "memory_enabled": get_setting(s, "memory_enabled", True),
            "memory_suggest": get_setting(s, "memory_suggest", True),
            "model_choice": get_setting(s, "model_choice", "auto"),
            "live_consent": bool(get_setting(s, "live_consent", False)),
            "login_sites": get_setting(s, "login_sites", []),
            "login_open": bool(get_setting(s, "login_session")),
            "timezone": cfg.app_timezone,
            "workspace": str(cfg.workspace_dir),
            "screens": {
                "count": s.scalar(select(func.count()).select_from(Artifact).where(Artifact.kind == "screen")),
                "days": cfg.screenshot_retention_days,
            },
            "capabilities": get_backend().capabilities(),
            "windows": {
                "available": _host_available(),
                "on": bool(get_setting(s, "windows_control")),
                "capture": bool(get_setting(s, "windows_capture", False)),
                "folder": str(windows.folder()),
                "hotkey": "Ctrl+Alt+F10",
            },
            "limits": {
                "model_calls": cfg.max_agent_model_calls,
                "gui_model_calls": cfg.max_gui_model_calls,
                "actions": cfg.max_tool_actions,
                "gui_actions": cfg.max_gui_actions,
                "minutes": cfg.max_task_seconds // 60,
                "gui_minutes": cfg.max_gui_task_seconds // 60,
                "windows_actions": cfg.max_windows_actions,
                "windows_minutes": cfg.max_windows_task_seconds // 60,
            },
        }


@router.patch("/settings", summary="설정 바꾸기")
def patch_settings(body: SettingsPatch) -> dict[str, Any]:
    new = body.model_dump(exclude_none=True)
    if "assistant_name" in new:
        new["assistant_name"] = " ".join(new["assistant_name"].split())
        if not new["assistant_name"]:
            raise problem(422, "BAD_NAME", "이름을 적어 주세요.")
    if "allowed_domains" in new:
        try:
            new["allowed_domains"] = list(dict.fromkeys(normalize_domain(d) for d in new["allowed_domains"]))
        except ValueError as e:
            raise problem(422, "BAD_SITE", str(e)) from e
    if new.get("model_choice", "auto") not in ("auto", *MODELS):
        raise problem(422, "MODEL_UNKNOWN", "모르는 모델입니다.")
    if new.get("live_consent"):
        c = claude_conditions()
        if not (c["api_key"] and c["allow_live_api"] and c["provider"]):
            raise problem(409, "CLAUDE_NOT_READY", "설정 파일에서 Claude API 키와 유료 호출을 먼저 켜야 합니다.")
    if "opus_consent" in new:
        new["opus_consent"] = {"at": now_iso()} if new["opus_consent"] else None
    if "windows_control" in new:
        new["windows_control"] = _switch_windows(new["windows_control"])
    with write() as s:
        for k, v in new.items():
            put_setting(s, k, v)
    return settings()


def _switch_windows(on: bool) -> dict[str, str] | None:
    """이 PC 를 다루는 기능은 사용자가 켜고, 비상 정지 단축키를 걸 수 있을 때만 켜진다."""
    if not on:
        return None
    with read() as s:
        now, stopped = get_setting(s, "windows_control"), get_setting(s, "emergency_stop", False)
    if now:
        return dict(now)
    if not _host_available():
        raise problem(409, "WINDOWS_LOCKED", "설정 파일에서 ENABLE_HOST_CONTROL=true 로 먼저 풀어야 합니다.")
    if stopped:
        raise problem(409, "EMERGENCY_STOP", "비상 정지를 먼저 해제해 주세요.")
    if not hotkey_free():
        raise problem(409, "HOTKEY_TAKEN", "비상 정지 단축키 Ctrl+Alt+F10을 다른 프로그램이 쓰고 있어 켜지 않았습니다.")
    return {"at": now_iso()}


# ── 로그인 창 ──────────────────────────────────────────────────


class LoginIn(BaseModel):
    url: str = Field(max_length=500, description="로그인할 사이트 주소")


@router.post("/system/login", status_code=202, summary="비서 전용 브라우저에서 직접 로그인하기")
async def open_login(body: LoginIn) -> dict[str, Any]:
    """이 PC 에 비서 전용 브라우저 창을 연다. 비밀번호는 사용자가 직접 입력하고 앱은 읽지 않는다."""
    url = body.url.strip() if "//" in body.url else f"https://{body.url.strip()}"
    try:
        site = normalize_domain(url)
    except ValueError as e:
        raise problem(422, "BAD_SITE", str(e)) from e
    _guard_profile()
    with write() as s:
        if get_setting(s, "login_session"):
            raise problem(409, "LOGIN_OPEN", "로그인 창이 이미 열려 있습니다.")
        put_setting(s, "login_session", {"site": site, "at": now_iso()})
    await login.spawn(url)
    return settings()


@router.delete("/system/login", summary="저장된 로그인 정보 모두 지우기")
async def clear_login() -> dict[str, Any]:
    _guard_profile()
    with write() as s:
        if get_setting(s, "login_session"):
            raise problem(409, "LOGIN_OPEN", "로그인 창을 먼저 닫아 주세요.")
        put_setting(s, "login_session", {"site": "", "at": now_iso()})
    try:
        await login.clear_profile()
    except OSError as e:
        raise problem(409, "PROFILE_BUSY", "브라우저가 아직 열려 있습니다. 잠시 뒤 다시 해 주세요.") from e
    finally:
        with write() as s:
            put_setting(s, "login_session", None)
    return settings()


@router.delete("/system/screens", summary="끝난 작업의 화면 그림 모두 지우기")
def clear_screens() -> dict[str, Any]:
    return {"deleted": delete_screens(), "settings": settings()}


def _guard_profile() -> None:
    with read() as s:
        if not get_config().enable_browser:
            raise problem(409, "CAPABILITY_OFF", "설정 파일에서 브라우저 기능이 꺼져 있습니다.")
        if get_setting(s, "emergency_stop", False):
            raise problem(409, "EMERGENCY_STOP", "비상 정지 상태입니다.")
        busy = s.scalars(select(Task).where(Task.status.in_(ACTIVE)))
        if any("web" in t.capabilities for t in busy):
            raise problem(409, "BROWSER_BUSY", "비서가 브라우저를 쓰고 있습니다. 작업이 끝난 뒤에 해 주세요.")


# ── 상태 ─────────────────────────────────────────────────────


class StopIn(BaseModel):
    active: bool = Field(True, description="true 면 멈추고, false 면 해제한다")


@router.post("/system/emergency-stop", summary="비상 정지")
def emergency_stop(body: StopIn) -> dict[str, Any]:
    """새 작업, 도구, 모델 호출을 모두 멈춘다. 앱을 껐다 켜도 해제할 때까지 유지된다."""
    with write() as s:
        put_setting(s, "emergency_stop", body.active)
        if body.active:
            put_setting(s, "windows_control", None)  # 해제한 뒤에도 사용자가 다시 켜야 움직인다
            guard.end_trial(s, "비상 정지를 눌렀습니다.")
    return status()


def _worker_alive() -> bool:
    with read() as s:
        w = get_setting(s, "worker")
    return bool(w and w["until"] > now_iso())


@router.get("/system/status", summary="비서의 지금 상태")
def status() -> dict[str, Any]:
    cl, ex = claude_blocker(), exaone_policy.blocker()
    key = exaone_policy.key_status()
    with read() as s:
        counts = {st: int(n) for st, n in s.execute(select(Task.status, func.count()).group_by(Task.status))}
        stop = bool(get_setting(s, "emergency_stop", False))
        name = get_setting(s, "assistant_name", "Personal Agent")
        warning = get_setting(s, "budget_warning")
        this_pc = bool(get_setting(s, "windows_control"))
        candidates = s.scalar(select(func.count()).select_from(Memory).where(Memory.status == "candidate"))
        last = s.scalar(
            select(Task.finished_at).where(Task.status == "COMPLETED").order_by(Task.finished_at.desc()).limit(1)
        )
    waiting = counts.get("WAITING_APPROVAL", 0)
    working = sum(counts.get(x, 0) for x in (*ACTIVE, "QUEUED", "RETRY_WAIT"))
    notices: list[dict[str, str]] = []
    if key and (key["invalid"] or key["expired"]):
        notices.append({"kind": "exaone_key", "text": "K-EXAONE API 키를 새로 발급받아 바꿔야 합니다."})
    elif key and key["warn"]:
        about = "" if key["exact"] else "(처음 쓴 날 기준으로 어림) "
        notices.append({"kind": "exaone_key", "text": f"K-EXAONE API 키가 {about}{key['days_left']}일 뒤 만료됩니다."})
    if ex and not ex.setup and ex.code not in ("KEY_INVALID", "KEY_EXPIRED"):
        notices.append({"kind": "exaone", "text": ex.message})
    if cl and not cl.setup and not stop:
        notices.append({"kind": "budget", "text": cl.message})
    elif warning:
        notices.append({"kind": "budget", "text": f"Claude 누적 비용이 ${warning['usd']}를 넘었습니다."})
    return {
        "assistant_name": name,
        "timezone": get_config().app_timezone,
        "state": "approval" if waiting else "working" if working else "done" if _recent(last) else "idle",
        "practice": bool(cl and cl.setup and ex and ex.setup),
        "emergency_stop": stop,
        "windows_control": this_pc,
        "worker_alive": _worker_alive(),
        "active_tasks": sum(n for st, n in counts.items() if st not in TERMINAL),
        "waiting_approval": waiting,
        "memory_candidates": candidates,
        "notices": notices,
    }


def _recent(at: str | None) -> bool:
    return bool(at and at > now_iso(-300))


@router.get("/system/desktop", summary="가상 데스크톱 준비 상태")
async def desktop_ready() -> dict[str, Any]:
    if not get_config().enable_computer_use:
        return {"ready": False, "message": "설정 파일에서 꺼져 있습니다(ENABLE_COMPUTER_USE)."}
    try:
        await gui.docker("image", "inspect", "--format", "{{.Id}}", gui.IMAGE, timeout=8)
    except gui.SandboxError as e:
        return {"ready": False, "message": e.message}
    except TimeoutError:
        return {"ready": False, "message": "Docker Desktop이 응답하지 않습니다."}
    return {"ready": True, "message": "준비되어 있습니다."}


@health_router.get("/health", summary="살아 있는지 확인")
def health() -> JSONResponse:
    try:
        with read() as s:
            s.execute(text("SELECT 1"))
        db = True
    except Exception:
        db = False
    worker = db and _worker_alive()
    return JSONResponse({"db": db, "worker": worker}, 200 if db and worker else 503)
