"""예산 문지기. 유료 호출은 예약 → 호출 → 정산 순서로만 진행된다."""

import json
import logging
import time
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.budget import pricing
from app.core.config import Config, get_config, micro
from app.core.util import new_id, now_iso
from app.db.models import LedgerEntry, ModelCall, Task
from app.db.session import get_setting, put_setting, read, write
from app.providers.models import MODELS

log = logging.getLogger("budget")
WARN_AT_USD = (25, 35, 40, 45)
# Phase 5 개발 검증(purpose="dev")의 용도별 상한(micro-USD). 합계는 BUDGET_DEV_TEST_USD 의 $5 와 같다.
# 호출 하나는 한 용도에만 적는다. 그림으로 보는 시험은 어느 모델이든 vision 이다.
PHASE_LIMITS = {"a02": 200_000, "haiku": 500_000, "sonnet": 1_500_000, "opus": 1_300_000, "vision": 1_500_000}
PHASE_LABEL = {
    "a02": "첫 연결과 비용 확인", "haiku": "Haiku 시험", "sonnet": "Sonnet 시험", "opus": "Opus 시험",
    "vision": "화면 그림 시험",
}  # fmt: skip
# 시험 하나가 용도별 상한을 혼자 다 쓰지 못하게 하는 작업별 상한. 적지 않은 용도는 BUDGET_GUI_TASK_USD 를 따른다.
TASK_LIMITS = {"haiku": 50_000}
# Console 금액을 맞춰 보기 전에 사용자가 따로 허락한 시험(ADR 0011). 이 모델의 가상 데스크톱 글 방식 비교 시험에만 쓴다.
TRIAL_MODEL, TRIAL_BUCKET, TRIAL_HOURS = "claude-haiku-5-5", "haiku", 2
FILE_TRIES = 20


class BudgetBlocked(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def usd(amount: int) -> str:
    return f"${amount / 1_000_000:.4f}"


def _today(cfg: Config) -> str:
    return datetime.now(cfg.tz).strftime("%Y-%m-%d")


def _sum(s: Session, *where: Any) -> int:
    return int(s.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_micro), 0)).where(*where)) or 0)


def _held(s: Session, status: str) -> int:
    q = select(func.coalesce(func.sum(ModelCall.reserved_micro), 0)).where(
        ModelCall.status == status, ModelCall.billable
    )
    return int(s.scalar(q) or 0)


def _patiently[T](work: Callable[[], T]) -> T:
    """Windows 에서는 다른 프로그램이 파일을 열고 있는 짧은 순간에 읽거나 바꿀 수 없다. 잠깐 기다렸다 다시 한다."""
    for left in reversed(range(FILE_TRIES)):
        try:
            return work()
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)
    raise AssertionError("unreachable")


def _read_highwater(cfg: Config) -> int:
    f = cfg.budget_highwater_file
    if not f.exists():
        return 0
    try:
        return int(_patiently(f.read_text).strip())
    except (ValueError, OSError) as e:
        raise BudgetBlocked("LEDGER_MISMATCH", "누적 지출 기록 파일을 읽을 수 없어 유료 호출을 막았습니다.") from e


def _put_file(f: Path, text: str) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    try:
        _patiently(lambda: tmp.write_text(text))
        _patiently(lambda: tmp.replace(f))
    except OSError as e:
        raise BudgetBlocked("LEDGER_BUSY", "누적 지출 기록 파일을 쓸 수 없습니다. 잠시 뒤 다시 해 주세요.") from e


def _write_highwater(cfg: Config, total: int, *, force: bool = False) -> None:
    f = cfg.budget_highwater_file
    if force or not f.exists() or total > _read_highwater(cfg):
        _put_file(f, str(total))


def _follow_highwater(cfg: Config, total: int) -> None:
    """이미 나간 돈을 적는 일이 파일 때문에 실패하면 안 된다. 못 쓴 만큼은 다음 정산 때 따라잡는다."""
    try:
        _write_highwater(cfg, total)
    except BudgetBlocked as e:
        log.warning("%s", e.message)


# ── 개발 검증 예산 ───────────────────────────────────────────


def bucket_of(model: str, sees: bool) -> str:
    """개발 검증 호출이 들어갈 용도 하나."""
    return "vision" if sees else next((b for b in ("haiku", "sonnet", "opus") if f"-{b}-" in model), "opus")


def _dev_used(s: Session, bucket: str, *status: str) -> int:
    """이 DB 에서 이 용도로 쓴 돈. 진행 중이거나 확인하지 못한 호출은 예약액으로 센다."""
    held = ModelCall.status.in_(("RESERVED", "UNRECONCILED"))
    amount = case((held, ModelCall.reserved_micro), else_=func.coalesce(ModelCall.actual_micro, 0))
    q = select(func.coalesce(func.sum(amount), 0)).where(ModelCall.purpose == "dev", ModelCall.bucket == bucket)
    if status:
        q = q.where(ModelCall.status.in_(status))
    return int(s.scalar(q.where(ModelCall.billable)) or 0)


def _marks_file(cfg: Config) -> Path:
    return cfg.budget_highwater_file.with_name(f"{cfg.budget_highwater_file.name}-dev.json")


def _marks(cfg: Config) -> dict[str, int]:
    """용도별 개발 지출의 누적. DB 를 지우거나 시험용 DB 로 바꿔도 한도가 새로 생기지 않게 한다."""
    f = _marks_file(cfg)
    if not f.exists():
        return {}
    try:
        return {str(k): int(v) for k, v in json.loads(_patiently(f.read_text)).items()}
    except (ValueError, AttributeError, OSError) as e:
        raise BudgetBlocked("LEDGER_MISMATCH", "개발 지출 기록 파일을 읽을 수 없어 유료 시험을 막았습니다.") from e


def _follow_marks(cfg: Config, s: Session, call: ModelCall, change: int) -> None:
    """change 는 이번에 늘거나(정산) 줄어든(사용자 확인) 금액이다. 예전 DB 에서 쓴 돈에 더한다."""
    if call.purpose != "dev" or not call.bucket:
        return
    try:
        marks = _marks(cfg)
        # 전에 파일을 쓰지 못한 때가 있었다면 이 DB 의 기록이 더 크다
        closed = _dev_used(s, call.bucket, "SETTLED", "UNRECONCILED")
        marks[call.bucket] = max(closed, marks.get(call.bucket, 0) + change)
        _put_file(_marks_file(cfg), json.dumps(marks))
    except BudgetBlocked as e:
        log.warning("%s", e.message)


def _phase(cfg: Config, s: Session) -> dict[str, int]:
    marks = _marks(cfg)
    return {b: max(_dev_used(s, b), marks.get(b, 0) + _dev_used(s, b, "RESERVED")) for b in PHASE_LIMITS}


# ── 임시 허락 ────────────────────────────────────────────────


def trial(s: Session) -> dict[str, Any] | None:
    """지금 살아 있는 임시 허락. 시간이 지나면 저절로 끝난다."""
    t: dict[str, Any] = get_setting(s, "haiku_trial") or {}
    return t if t and not t["ended_at"] and t["until"] > now_iso() else None


def _unknown_bill(s: Session) -> bool:
    return bool(s.scalar(select(ModelCall.id).where(ModelCall.status == "UNRECONCILED", ModelCall.billable).limit(1)))


def start_trial(s: Session) -> None:
    """쓴 돈은 용도별 장부에 남아 있으므로 다시 허락해도 $0.50 이 새로 생기지 않는다."""
    cfg = get_config()
    first = get_setting(s, "claude_check") or {}
    if first.get("ok") and first["console"] == "match":
        raise BudgetBlocked("TRIAL_NOT_NEEDED", "Claude Console의 금액을 이미 확인해 임시 허락이 필요 없습니다.")
    if not first.get("ok") or first["console"] != "waiting":
        raise BudgetBlocked("A02_FIRST", "먼저 Claude 첫 연결 시험을 마쳐야 합니다.")
    if _unknown_bill(s):
        why = "요금이 나갔는지 알 수 없는 호출이 있습니다. 비용 화면에서 먼저 확인해 주세요."
        raise BudgetBlocked("TRIAL_UNKNOWN_BILL", why)
    if _phase(cfg, s)[TRIAL_BUCKET] + TASK_LIMITS[TRIAL_BUCKET] > PHASE_LIMITS[TRIAL_BUCKET]:
        raise BudgetBlocked("BUDGET_PHASE", f"{PHASE_LABEL[TRIAL_BUCKET]}에 쓸 수 있는 돈이 거의 남지 않았습니다.")
    if trial(s):
        return  # 두 번 눌러도 시작한 때와 끝나는 때는 그대로다
    until = now_iso(TRIAL_HOURS * 3600)
    put_setting(s, "haiku_trial", {"at": now_iso(), "until": until, "ended_at": None, "why": None})


def end_trial(s: Session, why: str) -> None:
    if t := trial(s):
        put_setting(s, "haiku_trial", {**t, "ended_at": now_iso(), "why": why})


def trial_status(s: Session) -> dict[str, Any]:
    """화면과 시험 도구에 보여 줄 임시 허락의 상태. 쓴 돈은 허락한 횟수와 상관없이 처음부터 센 값이다."""
    try:
        used = _phase(get_config(), s)[TRIAL_BUCKET]
    except BudgetBlocked:  # 기록 파일을 읽지 못하면 남은 돈이 없는 것으로 본다
        used = PHASE_LIMITS[TRIAL_BUCKET]
    last: dict[str, Any] = get_setting(s, "haiku_trial") or {}
    return {
        "active": trial(s) is not None,
        "until": last.get("until"),
        "ended_at": last.get("ended_at"),
        "why": last.get("why"),
        "used_micro": used,
        "limit_micro": PHASE_LIMITS[TRIAL_BUCKET],
        "task_limit_micro": TASK_LIMITS[TRIAL_BUCKET],
    }


def _on_trial(s: Session, task_id: str | None, model: str, bucket: str) -> None:
    """임시 허락으로 할 수 있는 호출이 아니면 막는다."""
    if not trial(s):
        raise BudgetBlocked(
            "A02_FIRST",
            "유료 시험을 하려면 설정에서 Claude 첫 연결 시험을 마치고 Claude Console의 금액과 맞는지 "
            "먼저 확인해 주세요. Haiku 비교 시험만은 같은 화면에서 임시로 허락할 수 있습니다.",
        )
    t = s.get(Task, task_id) if task_id else None
    if not (
        t
        and (model, bucket) == (TRIAL_MODEL, TRIAL_BUCKET)
        and is_benchmark(t)
        and (t.environment, t.screen_mode) == ("docker", "accessibility")
        and "gui" in t.capabilities
    ):
        why = "임시 허락은 Haiku 5.5가 가상 데스크톱을 글로 읽는 비교 시험에만 쓸 수 있습니다."
        raise BudgetBlocked("TRIAL_SCOPE", why)


def is_benchmark(t: Task) -> bool:
    """비교 시험 도구(demo/benchmark)가 맡긴 작업."""
    return t.purpose == "dev" and (t.idempotency_key or "").startswith("bench-")


def _spent(s: Session) -> int:
    """확정 지출과 미정산액. 진행 중인 예약은 뺀다."""
    return _sum(s, LedgerEntry.entry == "SETTLE") + _held(s, "UNRECONCILED")


def check_open(s: Session, cfg: Config) -> None:
    """금액과 무관하게 유료 호출을 막는 조건."""
    if get_setting(s, "emergency_stop", False):
        raise BudgetBlocked("EMERGENCY_STOP", "비상 정지 상태입니다.")
    if hold := get_setting(s, "budget_hold"):
        raise BudgetBlocked("BUDGET_HOLD", f"비용 확인이 필요해 유료 호출을 멈췄습니다: {hold}")
    if _spent(s) < _read_highwater(cfg):
        raise BudgetBlocked(
            "LEDGER_MISMATCH",
            "DB의 누적 지출이 이전 기록보다 적습니다. 기록이 지워졌을 수 있어 유료 호출을 막았습니다. "
            "scripts\\backup.ps1 -CarryOver 를 실행하면 이전 지출을 이어 적고 다시 쓸 수 있습니다.",
        )
    if _sum(s) >= micro(cfg.budget_stop_usd):
        raise BudgetBlocked("BUDGET_STOP", f"누적 지출이 정지선 ${cfg.budget_stop_usd}에 닿았습니다.")


def reserve(
    *,
    task_id: str | None,
    model: str,
    provider: str,
    est_input: int,
    max_output: int,
    purpose: str = "user",
    task_cap_usd: Decimal | None = None,
    route_reason: str | None = None,
    bucket: str | None = None,
    effort: str | None = None,
) -> str:
    """검사와 예약을 한 트랜잭션에서 처리하고 model_calls.id 를 돌려준다."""
    cfg = get_config()
    if model in pricing.PREMIUM and not cfg.allow_premium_models:
        raise BudgetBlocked("MODEL_DISABLED", f"{model} 모델은 꺼져 있습니다.")
    try:
        cost = pricing.max_cost(model, est_input, max_output)
    except pricing.UnknownPrice as e:
        raise BudgetBlocked("PRICE_UNKNOWN", str(e)) from e
    try:
        with write() as s:
            check_open(s, cfg)
            if (info := MODELS.get(model)) and info.retention_days and not get_setting(s, "opus_consent"):
                raise BudgetBlocked(
                    "RETENTION_CONSENT",
                    f"{info.label}은 Anthropic이 주고받은 내용을 {info.retention_days}일 동안 보관합니다. "
                    "설정에서 이 조건에 동의한 뒤에 쓸 수 있습니다.",
                )
            in_flight = s.scalar(select(func.count()).where(ModelCall.status == "RESERVED", ModelCall.billable))
            if int(in_flight or 0) >= cfg.max_concurrent_model_calls:
                raise BudgetBlocked("CONCURRENCY", "다른 유료 요청이 진행 중입니다.")
            day = _today(cfg)
            total_cap = micro(min(cfg.budget_stop_usd, cfg.budget_limit_usd))
            limits: list[tuple[str, int, int, str]] = [
                ("BUDGET_STOP", _sum(s), total_cap, "누적 예산"),
                ("BUDGET_DAILY", _sum(s, LedgerEntry.day == day), micro(cfg.budget_daily_usd), "오늘 예산"),
            ]
            if task_id:
                cap = micro(task_cap_usd if task_cap_usd is not None else cfg.budget_task_usd)
                limits.append(("BUDGET_TASK", _sum(s, LedgerEntry.task_id == task_id), cap, "이 작업의 예산"))
            if purpose == "dev":
                bucket = bucket or bucket_of(model, False)
                first = get_setting(s, "claude_check") or {}
                if bucket != "a02" and not (first.get("ok") and first.get("console") == "match"):
                    _on_trial(s, task_id, model, bucket)
                if task_id and (less := TASK_LIMITS.get(bucket)):
                    limits.append(("BUDGET_TASK", _sum(s, LedgerEntry.task_id == task_id), less, "이 시험의 예산"))
                phase = _phase(cfg, s)
                dev = max(_sum(s, LedgerEntry.purpose == "dev"), sum(phase.values()))
                limits.append(("BUDGET_DEV", dev, micro(cfg.budget_dev_test_usd), "개발 검증 예산"))
                limits.append(("BUDGET_PHASE", phase[bucket], PHASE_LIMITS[bucket], f"{PHASE_LABEL[bucket]} 예산"))
            for code, used, cap, label in limits:
                if used + cost > cap:
                    raise BudgetBlocked(
                        code,
                        f"{label} 한도를 넘을 수 있어 호출하지 않았습니다. "
                        f"사용 {usd(used)} + 예상 최대 {usd(cost)} > 한도 {usd(cap)}",
                    )
            call = ModelCall(
                task_id=task_id,
                purpose=purpose,
                provider=provider,
                model=model,
                billable=True,
                status="RESERVED",
                est_input_tokens=est_input,
                max_output_tokens=max_output,
                reserved_micro=cost,
                price_version=pricing.PRICE_VERSION,
                route_reason=route_reason,
                bucket=bucket if purpose == "dev" else None,
                effort=effort,
            )
            s.add(call)
            s.flush()
            s.add(
                LedgerEntry(
                    model_call_id=call.id,
                    task_id=task_id,
                    purpose=purpose,
                    entry="RESERVE",
                    amount_micro=cost,
                    day=day,
                )
            )
            return call.id
    except BudgetBlocked:
        raise
    except Exception as e:  # 장부를 믿을 수 없으면 부르지 않는다
        raise BudgetBlocked("BUDGET_DB_ERROR", "예산 기록에 문제가 있어 유료 호출을 막았습니다.") from e


def _close(s: Session, call: ModelCall, *entries: tuple[str, int]) -> None:
    day = s.scalar(select(LedgerEntry.day).where(LedgerEntry.model_call_id == call.id).limit(1))
    for entry, amount in entries:
        s.add(
            LedgerEntry(
                model_call_id=call.id,
                task_id=call.task_id,
                purpose=call.purpose,
                entry=entry,
                amount_micro=amount,
                day=day,
            )
        )


def settle(call_id: str, usage: dict[str, Any], request_id: str | None, answered_by: str | None = None) -> int | None:
    """실제 비용으로 정산한다. 계산할 수 없으면 예약을 유지하고 이후 호출을 막는다."""
    cfg = get_config()
    with write() as s:
        call = s.get_one(ModelCall, call_id)
        call.usage, call.request_id, call.response_model = usage, request_id, answered_by
        before = _spent(s)
        try:
            if answered_by and not answered_by.startswith(call.model):
                raise pricing.UnknownPrice(f"부른 모델은 {call.model}인데 {answered_by}이(가) 답했습니다.")
            cost = pricing.actual_cost(call.model, usage)
        except pricing.UnknownPrice as e:
            call.status, call.error = "UNRECONCILED", str(e)
            put_setting(s, "budget_hold", str(e))
            end_trial(s, "요금을 계산할 수 없는 답을 받았습니다.")
            s.flush()
            _follow_highwater(cfg, _spent(s))
            _follow_marks(cfg, s, call, call.reserved_micro)
            return None
        _close(s, call, ("RELEASE", -call.reserved_micro), ("SETTLE", cost))
        if cost > call.reserved_micro:
            put_setting(
                s,
                "budget_hold",
                f"실제 비용 {usd(cost)}이 예상 최대 {usd(call.reserved_micro)}을 넘었습니다.",
            )
        call.status, call.actual_micro = "SETTLED", cost
        s.flush()
        total = _spent(s)
        crossed = [w for w in WARN_AT_USD if before < w * 1_000_000 <= total]
        if crossed:
            put_setting(s, "budget_warning", {"usd": crossed[-1], "at": now_iso()})
        _follow_highwater(cfg, total)
        _follow_marks(cfg, s, call, cost)
        return cost


def release(call_id: str, reason: str) -> None:
    """요청이 처리되지 않은 것이 확실할 때만 예약을 푼다."""
    with write() as s:
        call = s.get_one(ModelCall, call_id)
        if call.status != "RESERVED":
            return
        _close(s, call, ("RELEASE", -call.reserved_micro))
        call.status, call.error = "RELEASED", reason


def mark_unreconciled(call_id: str, reason: str) -> None:
    """과금 여부를 모르면 예약액을 그대로 붙잡아 둔다."""
    with write() as s:
        call = s.get_one(ModelCall, call_id)
        if call.status != "RESERVED":
            return
        call.status, call.error = "UNRECONCILED", reason
        end_trial(s, "요금이 나갔는지 알 수 없는 호출이 생겼습니다.")
        s.flush()
        _follow_highwater(get_config(), _spent(s))
        _follow_marks(get_config(), s, call, call.reserved_micro)


def recover_in_flight() -> list[str]:
    """worker 시작 시 호출. 이전 실행에서 끊긴 유료 요청을 미정산으로 돌린다."""
    with read() as s:
        ids = list(s.scalars(select(ModelCall.id).where(ModelCall.status == "RESERVED", ModelCall.billable)))
    for i in ids:
        mark_unreconciled(i, "요청 중에 프로그램이 종료되어 과금 여부를 알 수 없습니다.")
    return ids


def reconcile(call_id: str, actual_micro: int) -> None:
    """사용자가 Claude Console 에서 확인한 금액으로 미정산 건을 닫는다."""
    if actual_micro < 0:
        raise ValueError("금액은 0 이상이어야 합니다.")
    cfg = get_config()
    with write() as s:
        call = s.get(ModelCall, call_id)
        if call is None or call.status != "UNRECONCILED":
            raise ValueError("미정산 상태가 아닙니다.")
        before = _spent(s)
        _close(s, call, ("RELEASE", -call.reserved_micro), ("SETTLE", actual_micro))
        call.status, call.actual_micro = "SETTLED", actual_micro
        s.flush()
        # 최고 기록이 장부보다 컸다면 그 차이는 남겨 둔다. 빠진 지출이 정산 한 번으로 사라지면 안 된다.
        _write_highwater(cfg, max(_read_highwater(cfg), before) + _spent(s) - before, force=True)
        _follow_marks(cfg, s, call, actual_micro - call.reserved_micro)


def carry_over() -> int:
    """장부가 최고 기록보다 적으면(옛 백업으로 되돌렸거나 DB 를 새로 만들었을 때) 모자란 만큼을 쓴 돈으로 적는다."""
    cfg = get_config()
    with write() as s:
        missing = _read_highwater(cfg) - _spent(s)
        if missing <= 0:
            return 0
        call = ModelCall(
            id=new_id(), provider="claude", model="이전 기록에서 옮긴 금액", billable=True, status="SETTLED",
            reserved_micro=0, actual_micro=missing, error="백업을 되돌리면서 빠진 지출을 채워 적음",
        )  # fmt: skip
        s.add(call)
        s.flush()
        s.add(LedgerEntry(model_call_id=call.id, purpose="user", entry="SETTLE", amount_micro=missing, day=_today(cfg)))
        return missing


def summary() -> dict[str, Any]:
    cfg = get_config()
    with read() as s:
        total = _sum(s)
        block = None
        try:
            check_open(s, cfg)
        except BudgetBlocked as e:
            block = {"code": e.code, "message": e.message}
        by_model = s.execute(
            select(ModelCall.model, func.count(), func.coalesce(func.sum(ModelCall.actual_micro), 0))
            .where(ModelCall.billable)
            .group_by(ModelCall.model)
        ).all()
        amount = func.sum(LedgerEntry.amount_micro)
        by_task = s.execute(
            select(LedgerEntry.task_id, amount)
            .where(LedgerEntry.task_id.is_not(None))
            .group_by(LedgerEntry.task_id)
            .order_by(amount.desc())
            .limit(10)
        ).all()
        pending = s.scalars(select(ModelCall).where(ModelCall.status == "UNRECONCILED")).all()
        free = select(func.count()).where(ModelCall.billable.is_(False), ModelCall.provider != "fake")
        try:
            phase = _phase(cfg, s)
        except BudgetBlocked as e:
            phase, block = dict(PHASE_LIMITS), block or {"code": e.code, "message": e.message}
        return {
            "limit_micro": micro(cfg.budget_limit_usd),
            "stop_micro": micro(cfg.budget_stop_usd),
            "settled_micro": _sum(s, LedgerEntry.entry == "SETTLE"),
            "reserved_micro": _held(s, "RESERVED"),
            "unreconciled_micro": _held(s, "UNRECONCILED"),
            "remaining_micro": max(0, micro(cfg.budget_stop_usd) - total),
            "today_micro": (today := _sum(s, LedgerEntry.day == _today(cfg))),
            "today_left_micro": max(0, micro(cfg.budget_daily_usd) - today),
            "daily_limit_micro": micro(cfg.budget_daily_usd),
            "task_limit_micro": micro(cfg.budget_task_usd),
            "gui_task_limit_micro": micro(cfg.budget_gui_task_usd),
            "dev_micro": _sum(s, LedgerEntry.purpose == "dev"),
            "dev_limit_micro": micro(cfg.budget_dev_test_usd),
            "phase": [
                {
                    "key": k,
                    "label": PHASE_LABEL[k],
                    "used_micro": phase[k],
                    "limit_micro": v,
                    "task_limit_micro": min(micro(cfg.budget_gui_task_usd), TASK_LIMITS.get(k, v)),
                }
                for k, v in PHASE_LIMITS.items()
            ],
            "free_calls": int(s.scalar(free) or 0),
            "free_failed": int(s.scalar(free.where(ModelCall.status == "FAILED")) or 0),
            "by_model": [{"model": m, "calls": c, "micro": int(a)} for m, c, a in by_model],
            "by_task": [{"task_id": t, "micro": int(a)} for t, a in by_task],
            "unreconciled": [
                {
                    "id": c.id,
                    "model": c.model,
                    "reserved_micro": c.reserved_micro,
                    "reason": c.error,
                    "at": c.created_at,
                }
                for c in pending
            ],
            "warning": get_setting(s, "budget_warning"),
            "block": block,
            "price_version": pricing.PRICE_VERSION,
        }
