import re
import time
import uuid
from datetime import UTC, datetime, timedelta


def new_id() -> str:
    return str(uuid.uuid4())


def now_iso(plus_seconds: float = 0) -> str:
    """고정 폭 UTC 문자열. 글자 순서가 곧 시간 순서다."""
    t = datetime.now(UTC) + timedelta(seconds=plus_seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


_last_look = time.monotonic()
_frozen = 0.0


def awake_seconds() -> float:
    """절전한 시간을 뺀 시계. 일꾼이 3초마다 보므로 간격이 크게 벌어졌다면 그동안 PC 가 멈춰 있던 것이다."""
    global _last_look, _frozen
    now = time.monotonic()
    if now - _last_look > 15:
        _frozen += now - _last_look
    _last_look = now
    return now - _frozen


_SECRET = re.compile(
    r"(sk-ant-[\w-]{8,}|sk-[A-Za-z0-9_-]{20,}|gh[pousr]_\w{20,}|AKIA[0-9A-Z]{16}"
    r"|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]+|(?i:bearer)\s+[\w.~+/-]{16,}=*)"
)


def redact(text: str) -> str:
    """로그·이벤트에 남기기 전에 키와 토큰을 지운다."""
    return _SECRET.sub("[비밀 값 제거됨]", whole_characters(text))


def whole_characters[T](o: T) -> T:
    """반쪽짜리 글자(짝 없는 서로게이트)를 물음표로 바꾼다. 웹페이지와 모델 답에 섞여 오면 저장하다 멈춘다."""
    if isinstance(o, str):
        return o.encode("utf-8", "replace").decode()  # type: ignore[return-value]
    if isinstance(o, dict):
        return {k: whole_characters(v) for k, v in o.items()}  # type: ignore[return-value]
    return [whole_characters(v) for v in o] if isinstance(o, list) else o  # type: ignore[return-value]
