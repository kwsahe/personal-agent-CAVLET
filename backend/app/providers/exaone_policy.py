"""K-EXAONE 을 써도 되는지 판단한다. 하나라도 확신할 수 없으면 쓰지 않는다.

- 약관: 개인의 비상업 용도에서만 (2.1), 키는 발급일부터 30일 (3.4), 유료 전환은 홈페이지에 게시 (9.2)
- 무료라는 안내와 약관을 하루 한 번 공식 페이지에서 다시 확인한다. 달라지면 사용자가 다시 확인할 때까지 멈춘다.
- 상태는 settings 표의 `exaone` 한 줄에 모은다. 키 값은 저장하지 않고 지문만 남긴다.
"""

import hashlib
import html
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import httpx2

from app.core.config import get_config
from app.core.util import now_iso
from app.db.session import get_setting, put_setting, read, write
from app.providers.models import EXAONE

KEY_DAYS = 30
WARN_DAYS = 7
SHORT_WAIT = 60
GAP = 1.2  # 1초에 1번 한도(2026-12-17 응답 머리글로 확인). 도착 시각이 흔들려도 넘지 않게 0.2초를 더 둔다
DOCS_EVERY_HOURS = 24
DOCS_MAX_AGE_DAYS = 7
PAGES = {
    "changelog": "https://docs.exaone.ai/ko/docs/changelog",
    "terms": "https://docs.exaone.ai/ko/terms/terms-of-service",
}
FREE_PHRASE = "현재 무료로 제공"
PAID_WORDS = re.compile(r"유료|과금|결제|요금|billing|payment", re.I)


@dataclass(frozen=True)
class Blocker:
    code: str
    message: str
    setup: bool = False  # True 면 아직 켜지 않은 것, False 면 켰지만 지금 쓸 수 없는 것


def state() -> dict[str, Any]:
    with read() as s:
        return dict(get_setting(s, "exaone") or {})


def update(**changes: Any) -> dict[str, Any]:
    with write() as s:
        new = {**(get_setting(s, "exaone") or {}), **changes}
        put_setting(s, "exaone", new)
        return new


def hold(code: str, reason: str) -> None:
    """사용자가 다시 확인할 때까지 호출을 막는다."""
    update(hold={"code": code, "reason": reason, "at": now_iso()})


def _today() -> date:
    return datetime.now(get_config().tz).date()


# ── 키 ──────────────────────────────────────────────────────


def _key() -> str:
    return get_config().exaone_api_key.get_secret_value().strip()


def key_status() -> dict[str, Any] | None:
    """키의 만료 예정일. 발급일을 모르면 이 앱이 키를 처음 본 날로 센다."""
    key = _key()
    if not key:
        return None
    issued = get_config().exaone_key_issued_on
    fp = hashlib.sha256(key.encode()).hexdigest()[:16]
    saved = state().get("key")
    if not saved or saved["fp"] != fp:
        saved = {"fp": fp, "since": _today().isoformat(), "invalid": False}
        update(key=saved)
    start = issued or date.fromisoformat(saved["since"])
    end = start + timedelta(days=KEY_DAYS)
    left = (end - _today()).days
    return {
        "expires_on": end.isoformat(),
        "days_left": left,
        "exact": issued is not None,
        "expired": left <= 0,
        "warn": left <= WARN_DAYS,
        "invalid": bool(saved["invalid"]),
    }


def mark_key_invalid() -> None:
    if key_status():  # 처음 보는 키라면 먼저 등록한다
        update(key={**state()["key"], "invalid": True})


# ── 호출 한도 ─────────────────────────────────────────────────


def record_limits(headers: Mapping[str, str]) -> dict[str, Any]:
    """x-{second,minute,day}-rate-limit 과 -remaining 헤더를 저장한다."""
    found: dict[str, Any] = {}
    for window in ("second", "minute", "day"):
        pair = [headers.get(f"x-{window}-rate-limit{tail}", "") for tail in ("", "-remaining")]
        if all(v.strip().isdigit() for v in pair):
            found[window] = {"limit": int(pair[0]), "remaining": int(pair[1])}
    if found:
        update(limits={**found, "at": now_iso()})
    return found


def turn() -> float:
    """다음 호출 차례를 잡고 그때까지 기다릴 초를 준다. 서버와 일꾼이 한도를 나눠 쓰므로 차례를 DB 에 적는다."""
    with write() as s:
        now = time.time()
        st = get_setting(s, "exaone") or {}
        per_second = max(1, ((st.get("limits") or {}).get("second") or {}).get("limit", 1))
        at: float = max(now, min(st.get("next_at", 0), now + 5))  # PC 시계가 뒤로 가도 오래 멈추지 않는다
        put_setting(s, "exaone", {**st, "next_at": at + GAP / per_second})
    return at - now


def retry_after(headers: Mapping[str, str]) -> float | None:
    for name, unit in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        try:
            return max(0.5, min(float(headers[name]) / unit, 86_400))
        except (KeyError, ValueError):
            continue
    return None


def cool_down(seconds: float) -> None:
    """오래 기다려야 할 때만 쉰다. 짧은 대기는 그 작업만 잠깐 기다리면 된다."""
    if seconds > SHORT_WAIT:
        update(cooldown_until=now_iso(seconds))


def rest(seconds: float) -> None:
    """잇달아 거절당한 뒤 모든 작업이 잠깐 쉰다."""
    update(cooldown_until=max(state().get("cooldown_until") or "", now_iso(seconds)))


# ── 무료·약관 확인 ─────────────────────────────────────────────


def _page_text(raw: str) -> str:
    raw = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", raw, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


async def check_docs(transport: httpx2.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """공식 페이지를 읽어 무료 안내와 약관이 그대로인지 본다. 개인 정보는 보내지 않는다."""
    texts = {}
    try:
        async with httpx2.AsyncClient(timeout=20, transport=transport, follow_redirects=False) as c:
            for name, url in PAGES.items():
                r = await c.get(url)
                r.raise_for_status()
                texts[name] = _page_text(r.text)
    except httpx2.HTTPError as e:
        return update(docs={**(state().get("docs") or {}), "tried_at": now_iso(), "error": type(e).__name__})
    if len(texts["terms"]) < 1000:  # 빈 화면이나 점검 안내를 약관으로 착각하지 않는다
        return update(docs={**(state().get("docs") or {}), "tried_at": now_iso(), "error": "EMPTY_PAGE"})

    sha = {n: hashlib.sha256(t.encode()).hexdigest()[:16] for n, t in texts.items()}
    st = state()
    free = FREE_PHRASE in texts["changelog"] and not PAID_WORDS.search(texts["changelog"])
    docs = {"at": now_iso(), "tried_at": now_iso(), "free": free, "error": None, **sha}
    if not free:
        hold("PAID", "공식 변경 기록에서 무료 제공 안내를 확인하지 못했습니다. 유료로 바뀌었을 수 있습니다.")
    elif (consent := st.get("consent")) and consent["terms"] != sha["terms"]:
        hold("TERMS_CHANGED", "K-EXAONE 이용약관이 바뀌었습니다. 새 약관을 읽고 다시 확인해 주세요.")
    changes: dict[str, Any] = {"docs": docs}
    if (check := st.get("check")) and check.get("changelog") != sha["changelog"]:
        changes["check"] = None  # 모델이 바뀌었을 수 있으니 도구 호출을 다시 확인한다
    return update(**changes)


def docs_due() -> bool:
    st = state()
    docs = st.get("docs") or {}
    hours = 1 if docs.get("error") else DOCS_EVERY_HOURS
    return bool(st.get("consent")) and docs.get("tried_at", "") < now_iso(-hours * 3600)


def consent() -> None:
    """사용자가 약관과 전송 범위를 확인했다. 방금 공식 페이지를 확인한 상태여야 한다."""
    docs = state().get("docs") or {}
    if docs.get("error") or docs.get("at", "") < now_iso(-600):
        raise ValueError("공식 약관 페이지를 확인하지 못했습니다. 인터넷 연결을 확인하고 다시 해 주세요.")
    if not docs["free"]:
        raise ValueError("무료 제공 안내를 확인할 수 없어 켜지 않았습니다.")
    update(consent={"at": now_iso(), "terms": docs["terms"]}, hold=None)


# ── 판단 ─────────────────────────────────────────────────────


def blocker() -> Blocker | None:
    """지금 K-EXAONE 을 부르면 안 되는 이유. 없으면 None."""
    cfg, st = get_config(), state()
    if cfg.model_provider not in ("exaone", "auto"):
        return Blocker("OFF", "설정 파일의 MODEL_PROVIDER가 K-EXAONE을 쓰지 않도록 되어 있습니다.", True)
    if cfg.usage_mode != "personal":
        return Blocker("USAGE_MODE", "K-EXAONE은 개인의 비상업 용도에서만 쓸 수 있습니다.", True)
    key = key_status()
    if key is None:
        return Blocker("NO_KEY", "EXAONE_API_KEY가 설정되지 않았습니다.", True)
    if not st.get("consent"):
        return Blocker("NO_CONSENT", "K-EXAONE 이용 조건을 아직 확인하지 않았습니다.", True)
    if h := st.get("hold"):
        return Blocker(h["code"], h["reason"])
    if key["invalid"]:
        return Blocker("KEY_INVALID", "K-EXAONE이 API 키를 거절했습니다. 새 키로 바꿔 주세요.")
    if key["expired"]:
        return Blocker("KEY_EXPIRED", f"K-EXAONE API 키가 {key['expires_on']}에 만료되었습니다. 새로 발급해 주세요.")
    if (st.get("docs") or {}).get("at", "") < now_iso(-DOCS_MAX_AGE_DAYS * 86_400):
        return Blocker("DOCS_STALE", f"무료 제공 여부를 {DOCS_MAX_AGE_DAYS}일 넘게 확인하지 못했습니다.")
    if st.get("cooldown_until", "") > now_iso():
        return Blocker("COOLDOWN", "K-EXAONE이 붐비거나 호출 한도를 다 써서 잠시 쉬고 있습니다.")
    return None


def verified() -> bool:
    """실제 도구 호출과 구조화 출력이 확인되었는지. 이것이 참이어야 자동 선택이 K-EXAONE 을 쓴다."""
    check = state().get("check") or {}
    return bool(check.get("tools") and check.get("structured") and check.get("model") == EXAONE)
