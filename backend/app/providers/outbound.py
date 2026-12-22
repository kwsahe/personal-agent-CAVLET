"""외부 모델로 나가는 글을 검사한다. K-EXAONE 약관 7.8(타인의 개인정보 입력 금지)과 사용자의 지시를 코드로 지킨다.

1) 가리기: 비밀 값·신분증·카드·계좌는 지우고, 연락처·주소·이름은 [전화번호 1] 같은 이름표로 바꾼다.
2) 확인: 보낼 내용 전체를 다시 훑어 하나라도 남아 있으면 보내지 않는다.
3) 되돌리기: 이름표로 바꾼 값은 답을 받은 뒤 이 PC 안에서만 원래대로 되돌린다.

Claude 에도 같은 가리기를 쓴다(strict=False). 다른 점은 로그인한 사이트의 내용, 민감한 주제, 화면 그림을 막지 않고,
비밀 값이나 신분증·카드 번호가 남았을 때만 보내지 않는다는 것이다.

ponytail: 정규식 어림. 호칭 없이 적힌 사람 이름과 그림 속의 글은 알아보지 못한다.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import select

from app.core.config import get_config
from app.core.util import redact
from app.db.models import Memory
from app.db.session import get_setting, read
from app.memory.store import MAX_RECALL, _luhn
from app.providers.base import Block, ModelRequest, ProviderError

REMOVED = "[비밀 값 제거됨]"  # redact() 와 같은 문구. 되돌리지 않는다.
NO_IMAGE = "[화면 그림은 보내지 않았습니다. 글로 읽는 도구를 쓰세요.]"

_HIDDEN = dict.fromkeys(map(ord, "​‌‍⁠﻿­"))
_WIDE = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}  # 전각 숫자·영문

_DASH = r"\-‐‑‒–—―−"
_SEP = rf"[\s.·/_)({_DASH}]{{0,3}}"
_GAP = rf"[\s.{_DASH}]{{1,3}}"
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_NAMED_SECRET = re.compile(
    r"((?:비밀\s*번호|패스워드|비번|password|passwd|passcode|otp|인증\s*번호|보안\s*코드|cvc|cvv|api[\s_-]*key|api\s*키"
    r"|secret|access[\s_-]*token)[\"'”’]?\s*(?:은|는|이|가)?\s*[:=]?\s*[\"'“‘]?)([A-Za-z0-9!@#$%^&*_+./~-]{4,})",
    re.I,
)
_RRN = re.compile(rf"(?<!\d)\d{{2}}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]){_SEP}[1-8]\d{{6}}(?!\d)")
_CARD = re.compile(rf"(?<!\d)(?:\d{{4}}(?:{_GAP}\d{{4}}){{3}}|\d{{4}}{_GAP}\d{{6}}{_GAP}\d{{5}}|\d{{15,16}})(?!\d)")
_ACCOUNT = re.compile(rf"((?:계좌|account\s*(?:no|number))[^\d\n]{{0,20}})(\d[\d \t{_DASH}]{{7,}}\d)", re.I)
_PASSPORT = re.compile(r"((?:여권|passport)[^\n]{0,15}?)([A-Z]\d{3}[A-Z0-9]\d{4})(?!\d)", re.I)
_LICENSE = re.compile(rf"(?<!\d)\d{{2}}{_GAP}\d{{2}}{_GAP}\d{{6}}{_GAP}\d{{2}}(?!\d)")

# 사용자 이름이 든 홈 폴더. 공용 폴더는 아니다.
_HOME = re.compile(r"[A-Z]:[\\/]+Users[\\/]+(?!(?:Public|Default|All)\b)[^\\/:*?\"<>|\s]+", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+\s?(?:@|[(\[]at[)\]])\s?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", re.I)
_PHONE = re.compile(
    rf"(?<![\d.])(?:\(?(?:\+?82{_SEP}\(?0?\)?|0)1[016789]{_SEP}\d{{3,4}}{_SEP}\d{{4}}"
    rf"|\(?(?:\+82{_SEP}|0)(?:2|[3-6][1-5]|70|50\d)\)?{_SEP}\d{{3,4}}{_SEP}\d{{4}})(?!\d)"
)
_ADDRESS = re.compile(
    r"(?:[가-힣]{1,10}(?:특별시|광역시|특별자치시|특별자치도|시|도|구|군|읍|면|동)\s+){1,4}"
    r"[가-힣0-9]{1,15}(?:로|길)\s?\d{1,5}(?:-\d{1,4})?(?:번길\s?\d{1,4})?(?:,?\s*\d{1,4}동)?(?:,?\s*\d{1,5}호)?"
)
_UNIT = re.compile(r"(?<!\d)\d{1,4}동\s?\d{2,5}호")
_SURNAME = (
    "김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설"
    "마길연위표명기반왕금옥육인맹제모탁국"
)
_NAME = re.compile(
    rf"(?<![가-힣])(?:[{_SURNAME}][가-힣]{{2}}|남궁[가-힣]{{1,2}}|황보[가-힣]{{1,2}}|선우[가-힣]{{1,2}})"
    r"(?=\s?(?:씨|님|군|양)(?:(?![가-힣]{2})|(?:에게|한테|께서|께는|께도|이랑|하고|보다|처럼|까지|부터|마다|으로))|\s(?:선생님|교수|대표|부장|과장|차장|대리|사원|팀장|이사|원장|박사|변호사|기자))"
)
_NAME_LABEL = re.compile(
    r"((?:이름|성명|수신자|받는\s?(?:사람|분)|보호자|환자명?)\s*[:：]\s*)([가-힣]{2,4})(?![가-힣])"
)
# 두 글자 이름은 다른 낱말의 앞부분일 수 있어 뒤에 조사나 빈칸이 올 때만 이름으로 본다
_AFTER_NAME = r"(?=(?:은|는|이|가|을|를|의|께|와|과|도|에게|한테|이랑|하고)?(?![가-힣]))"
_NOT_NAME = {
    "이용자",
    "고객사",
    "소비자",
    "구매자",
    "신청자",
    "지원자",
    "전문가",
    "이웃님",
    "고객분",
    "한국인",
    "주인공",
    "선생님",
}

_PERSON = (
    r"(?:나는|나도|내가|나의|내\s|저는|제가|제\s|우리\s|엄마|아빠|어머니|아버지|남편|아내|아들|딸|친구|동료|상사"
    r"|\[이름 \d+\])"
)
_TOPIC = (
    r"(?:진단(?:을|받|서)|병력|투병|우울증|공황|암에|암이|임신(?:했|중|한)|유산(?:했|을)|장애\s?등급|정신과|에이즈|HIV"
    r"|신앙|교회에|성당에|절에|지지\s?정당|당원|성적\s?지향|동성애|노조\s?(?:활동|가입)|전과|구속|수감)"
)
_SENSITIVE = re.compile(rf"{_PERSON}[^.\n?!]{{0,40}}{_TOPIC}|{_TOPIC}[^.\n?!]{{0,20}}{_PERSON}", re.I)


def _is_card(text: str) -> bool:
    return _luhn(re.sub(r"\D", "", text))


def _is_name(text: str) -> bool:
    return text not in _NOT_NAME


# (종류, 정규식, 가릴 묶음 번호, 추가 조건, 되돌릴 수 있는지)
_RULES: list[tuple[str, re.Pattern[str], int, Callable[[str], bool] | None, bool]] = [
    ("비밀 값", _PEM, 0, None, False),
    ("비밀 값", _NAMED_SECRET, 2, None, False),
    ("주민등록번호", _RRN, 0, None, False),
    ("카드번호", _CARD, 0, _is_card, False),
    ("계좌번호", _ACCOUNT, 2, None, False),
    ("여권번호", _PASSPORT, 2, None, False),
    ("면허번호", _LICENSE, 0, None, False),
    ("사용자 폴더", _HOME, 0, None, True),
    ("이메일", _EMAIL, 0, None, True),
    ("전화번호", _PHONE, 0, None, True),
    ("주소", _ADDRESS, 0, None, True),
    ("주소", _UNIT, 0, None, True),
    ("이름", _NAME_LABEL, 2, _is_name, True),
    ("이름", _NAME, 0, _is_name, True),
]


_THOUGHTS = ("reasoning", "thinking", "redacted_thinking")  # 받은 그대로 돌려보내야 하는 기록
_SIGNED = ("thinking", "redacted_thinking", "image")  # 서명과 그림. 글로 읽지 않는다


@dataclass
class Outbound:
    request: ModelRequest
    masked: dict[str, int] = field(default_factory=dict)
    originals: dict[str, str] = field(default_factory=dict)  # 이름표 → 원래 값

    def restore(self, blocks: list[Block]) -> list[Block]:
        def walk(o: Any) -> Any:
            if isinstance(o, str):
                for tag, value in self.originals.items():
                    o = o.replace(tag, value)
                return o
            if isinstance(o, dict):
                return {k: walk(v) for k, v in o.items()}
            return [walk(v) for v in o] if isinstance(o, list) else o

        return [b if b["type"] in _THOUGHTS else walk(b) for b in blocks]


def _site(host: str) -> str:
    """로그인이 함께 이어지는 범위. nid.naver.com 과 mail.naver.com 은 같은 naver.com 이다."""
    parts = host.split(":")[0].split(".")
    wide = len(parts) > 2 and len(parts[-1]) == 2 and (len(parts[-2]) == 2 or parts[-2] in ("com", "net", "org", "gov"))
    return ".".join(parts[-3:] if wide else parts[-2:])


def signed_in_site(messages: list[Any]) -> str | None:
    """로그인해 둔 사이트 이름이 보이는지. 남의 개인정보가 섞인 화면일 수 있어 이름만 보여도 그렇다고 본다."""
    with read() as s:
        sites = get_setting(s, "login_sites", [])
    body = "\n".join(_strings(messages)).lower()
    return next((x for x in map(_site, sites) if x in body), None)


def _parsed(text: str) -> Any:
    """도구 결과는 JSON 글이다. 줄바꿈 표시(\\n) 같은 것이 내용에 섞이지 않게 풀어서 다룬다."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _blocked(what: str, to: str = "K-EXAONE으로") -> ProviderError:
    return ProviderError("PRIVACY_BLOCKED", f"{what} {to} 보내지 않았습니다.", billing="none")


class _Masker:
    def __init__(self) -> None:
        self.masked: dict[str, int] = {}
        self.tags: dict[tuple[str, str], str] = {}

    def text(self, raw: str) -> str:
        t = raw.translate(_HIDDEN).translate(_WIDE)
        clean = redact(t)
        if clean != t:
            self._count("비밀 값", clean.count(REMOVED) - t.count(REMOVED))
        for kind, pattern, group, test, reversible in _RULES:
            clean = pattern.sub(lambda m, a=(kind, group, test, reversible): self._one(m, *a), clean)  # type: ignore[misc]
        # 이름은 호칭이 있어야 알아본다. 한 번 가린 이름은 그 뒤로 호칭이 없어도 가린다. 앞서 보낸 글은 고치지 않는다.
        for (kind, value), tag in self.tags.items():
            if kind == "이름" and value in clean:
                end = "" if len(value) > 2 else _AFTER_NAME
                clean, n = re.subn(rf"(?<![가-힣]){value}{end}", tag, clean)
                self._count(kind, n)
        return clean

    def _count(self, kind: str, n: int = 1) -> None:
        self.masked[kind] = self.masked.get(kind, 0) + n

    def _one(
        self, m: re.Match[str], kind: str, group: int, test: Callable[[str], bool] | None, reversible: bool
    ) -> str:
        value = m.group(group)
        if value.startswith("[") or (test and not test(value)):
            return m.group(0)
        self._count(kind)
        if reversible:
            n = sum(k == kind for k, _ in self.tags) + 1
            tag = self.tags.setdefault((kind, value), f"[{kind} {n}]")
        else:
            tag = REMOVED if kind == "비밀 값" else f"[{kind} 제거됨]"
        whole, start = m.group(0), m.start(group) - m.start()
        return whole[:start] + tag + whole[start + len(value) :]


def _leftovers(text: str, strict: bool = True) -> str | None:
    if redact(text) != text:
        return "비밀 값"
    for kind, pattern, group, test, reversible in _RULES:
        if reversible and not strict:
            continue
        for m in pattern.finditer(text):
            value = m.group(group)
            if not value.startswith("[") and (test is None or test(value)):
                return kind
    return None


def private(text: str) -> bool:
    """가려야 할 개인정보가 든 글인지. 화면 그림에서 그 자리를 칠할 때 쓴다."""
    m = _Masker()
    m.text(text)
    return bool(m.masked)


def _strings(o: Any) -> list[str]:
    if isinstance(o, str):
        return [o]
    if isinstance(o, dict) and o.get("type") in _SIGNED:
        return []
    if isinstance(o, dict) and o.get("type") == "tool_result" and isinstance(o.get("content"), list):
        inner = [_parsed(b["text"]) if b.get("type") == "text" else None for b in o["content"]]
        return [s for b, data in zip(o["content"], inner, strict=True) for s in _strings(b if data is None else data)]
    values = o.values() if isinstance(o, dict) else o if isinstance(o, list) else []
    return [s for v in values for s in _strings(v)]


def _own_words(messages: list[dict[str, Any]]) -> list[str]:
    """사용자가 쓴 글과 기억. 웹페이지 같은 도구 결과는 뺀다."""
    out = []
    for m in messages:
        if m["role"] == "user":
            c = m["content"]
            out += [c] if isinstance(c, str) else [b["text"] for b in c if b.get("type") == "text"]
    return out


def prepare(request: ModelRequest, *, strict: bool = True) -> Outbound:
    """보내도 되는 모양으로 바꾼다. 안전하다고 확인하지 못하면 ProviderError 로 막는다.

    strict 는 K-EXAONE 의 약관을 지키는 검사다. 끄면 Claude 로 보낼 때의 검사만 한다.
    """
    to = "K-EXAONE으로" if strict else "Claude로"
    if strict and request.private:
        raise _blocked("로그인한 사이트에서 읽은 내용이 이 대화에 있어")
    masker = _Masker()

    def walk(o: Any, in_result: bool = False) -> Any:
        if isinstance(o, str):
            return masker.text(o)
        if isinstance(o, dict):
            if o.get("type") in _SIGNED:
                return {"type": "text", "text": NO_IMAGE} if strict and o["type"] == "image" else o
            if in_result and o.get("type") == "text" and (data := _parsed(o["text"])) is not None:
                return {"type": "text", "text": json.dumps(walk(data), ensure_ascii=False)}
            if o.get("type") == "tool_result" and isinstance(o.get("content"), list):
                return {**o, "content": [walk(b, True) for b in o["content"]]}
            # 구조를 나타내는 값은 그대로 두고 내용만 가린다.
            keep = ("type", "role", "id", "tool_use_id", "name") if o.get("type") or o.get("role") else ()
            return {k: v if k in keep else walk(v) for k, v in o.items()}
        return [walk(v) for v in o] if isinstance(o, list) else o

    # 지시문에는 시험 폴더의 경로가 들어간다. 번호가 늘 같도록 글보다 먼저 가린다.
    system = _HOME.sub(lambda m: masker._one(m, "사용자 폴더", 0, None, True), request.system)
    messages = walk(request.messages)
    if strict and any(_SENSITIVE.search(t) for t in _own_words(messages)):
        raise _blocked("건강·신념 같은 민감한 개인 정보가 들어 있어")
    for text in _strings(messages):
        if kind := _leftovers(text, strict):
            raise _blocked(f"{kind}를 완전히 가리지 못해", to)
    body = "\n".join([request.system, *_strings(request.messages)])
    cfg = get_config()
    for key in (cfg.exaone_api_key, cfg.anthropic_api_key):
        if (v := key.get_secret_value().strip()) and any(v in t for t in _strings(messages)):
            raise _blocked("API 키가 들어 있어", to)
    with read() as s:
        shared = sum(c in body for c in s.scalars(select(Memory.content)))
    if strict and (found := signed_in_site(request.messages)):
        raise _blocked(f"로그인해 둔 사이트({found})가 들어 있어")
    if shared > MAX_RECALL:
        raise _blocked(f"저장된 기억 {shared}개가 한꺼번에 들어 있어", to)
    return Outbound(
        replace(request, system=system, messages=messages),
        masker.masked,
        {tag: value for (_, value), tag in masker.tags.items()},
    )
