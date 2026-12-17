"""장기 기억. 사용자가 확인한 사실과 AI 추론을 구분하고, 지운 기억은 검색에서 완전히 뺀다."""

import re
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.util import now_iso
from app.db.migrate import OWNER_ID
from app.db.models import Memory, Message
from app.db.session import get_setting, read, write

TYPES = ("preference", "semantic", "episodic", "procedural")
MAX_RECALL = 8

_CREDENTIAL = re.compile(
    r"(비밀\s*번호|패스워드|password|passwd|passcode|otp|인증\s*번호|보안\s*코드|cvc|cvv|api[\s_-]*key|api\s*키"
    r"|공동\s*인증서|주민\s*등록\s*번호|여권\s*번호|계좌\s*번호|카드\s*번호|sk-[\w-]{8,})",
    re.I,
)
_RRN = re.compile(r"\b\d{6}\s*-?\s*[1-8]\d{6}\b")
_CARD = re.compile(r"(?:\d[ -]?){13,19}")
# 사용자가 직접 저장을 요청하지 않았다면 추측해서 남기지 않을 주제
_PRIVATE = re.compile(
    r"(진단|질병|병력|우울|임신|장애|종교|신앙|정치|지지\s*정당|성적\s*지향|노조|전과|연봉|월급|대출|빚)"
)


class SensitiveContent(ValueError):
    pass


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def check_sensitive(content: str, *, inferred: bool) -> None:
    cards = (re.sub(r"\D", "", m.group()) for m in _CARD.finditer(content))
    if _CREDENTIAL.search(content) or _RRN.search(content) or any(_luhn(c) for c in cards):
        raise SensitiveContent("비밀번호·인증번호·신분증·카드·계좌 정보는 기억하지 않습니다.")
    if inferred and _PRIVATE.search(content):
        raise SensitiveContent("민감한 개인 정보는 자동으로 기억하지 않습니다.")


def _index(s: Session, m: Memory) -> None:
    s.execute(text("DELETE FROM memories_fts WHERE id = :i"), {"i": m.id})
    s.execute(text("INSERT INTO memories_fts (id, content) VALUES (:i, :c)"), {"i": m.id, "c": m.content})


def add(
    content: str,
    *,
    type: str = "semantic",
    source_id: str | None = None,
    source_kind: str = "manual",
    origin: str = "user",
    confirmed: bool = True,
    confidence: int = 100,
    expires_at: str | None = None,
) -> Memory:
    content = " ".join(content.split())[:500]
    if not content:
        raise ValueError("내용이 비어 있습니다.")
    if type not in TYPES:
        raise ValueError("알 수 없는 기억 종류입니다.")
    check_sensitive(content, inferred=origin == "inferred")
    with write() as s:
        if not get_setting(s, "memory_enabled", True):
            raise ValueError("기억 저장이 꺼져 있습니다.")
        same = s.scalar(select(Memory).where(Memory.content == content))
        if same:
            # 같은 내용을 사용자가 확인하면 후보가 확정된다. 추론이 확정을 되돌리지는 못한다.
            if confirmed and not same.confirmed:
                same.confirmed, same.status, same.origin, same.confidence = True, "active", origin, confidence
            return same
        m = Memory(
            user_id=OWNER_ID,
            type=type,
            content=content,
            source_id=source_id,
            source_kind=source_kind,
            origin=origin,
            confirmed=confirmed,
            confidence=confidence,
            expires_at=expires_at,
            status="active" if confirmed else "candidate",
        )
        s.add(m)
        s.flush()
        _index(s, m)
        return m


def update(memory_id: str, **fields: Any) -> Memory:
    with write() as s:
        m = s.get(Memory, memory_id)
        if m is None:
            raise KeyError(memory_id)
        if (content := fields.get("content")) is not None:
            content = " ".join(content.split())[:500]
            if not content:
                raise ValueError("내용이 비어 있습니다.")
            check_sensitive(content, inferred=False)
            if content != m.content:
                # 고치기 전 문장이 남아 있는 원래 대화는 모델에 다시 보내지 않는다.
                _exclude_source(s, m)
            m.content = content
            # 사용자가 고친 문장은 사용자가 말한 사실이다.
            m.origin, m.confirmed, m.status, m.confidence = "user", True, "active", 100
        if fields.get("type") is not None:
            if fields["type"] not in TYPES:
                raise ValueError("알 수 없는 기억 종류입니다.")
            m.type = fields["type"]
        if "expires_at" in fields:
            m.expires_at = fields["expires_at"]
        if fields.get("confirmed"):
            m.confirmed, m.status, m.confidence = True, "active", 100
        s.flush()
        _index(s, m)
        return m


def _exclude_source(s: Session, m: Memory) -> None:
    if m.source_kind == "message" and m.source_id and (msg := s.get(Message, m.source_id)):
        msg.excluded = True


def delete(memory_id: str) -> None:
    with write() as s:
        m = s.get(Memory, memory_id)
        if m is None:
            raise KeyError(memory_id)
        _exclude_source(s, m)
        s.execute(text("DELETE FROM memories_fts WHERE id = :i"), {"i": memory_id})
        s.delete(m)


_WORD = re.compile(r"[0-9A-Za-z]+|[가-힣]+")


def _fts_query(q: str) -> str:
    """조사가 붙어도 찾도록 한글은 앞 두 글자로 시작하는 낱말을 찾는다.

    ponytail: 형태소 분석 없는 어림 검색. 기억이 수천 개가 되어 엉뚱한 결과가 많아지면 분석기를 검토한다.
    """
    terms = {w[:2] if "가" <= w[0] <= "힣" else w.lower() for w in _WORD.findall(q) if len(w) > 1}
    return " OR ".join(f'"{t}"*' for t in sorted(terms)[:30])


def _alive() -> Any:
    return or_(Memory.expires_at.is_(None), Memory.expires_at > now_iso())


def search(q: str = "", *, type: str | None = None, status: str | None = None, limit: int = 100) -> list[Memory]:
    with read() as s:
        stmt = select(Memory)
        if type:
            stmt = stmt.where(Memory.type == type)
        if status:
            stmt = stmt.where(Memory.status == status)
        if not q.strip():
            return list(s.scalars(stmt.order_by(Memory.updated_at.desc()).limit(limit)))
        query = _fts_query(q)
        if not query:
            return list(s.scalars(stmt.where(Memory.content.contains(q.strip())).limit(limit)))
        ids = s.scalars(
            text("SELECT id FROM memories_fts WHERE memories_fts MATCH :q ORDER BY rank LIMIT 200"), {"q": query}
        ).all()
        found = {m.id: m for m in s.scalars(stmt.where(Memory.id.in_(ids)))}
        return [found[i] for i in ids if i in found][:limit]


def recall(q: str) -> list[Memory]:
    """모델에 함께 보낼 기억. 확인된 것만, 최대 8개. 선호는 주제와 무관하게 먼저 넣는다."""
    with read() as s:
        if not get_setting(s, "memory_enabled", True):
            return []
        prefs = list(
            s.scalars(
                select(Memory)
                .where(Memory.status == "active", Memory.confirmed, Memory.type == "preference", _alive())
                .order_by(Memory.updated_at.desc())
                .limit(5)
            )
        )
    hits = [m for m in search(q, status="active") if m.confirmed and not (m.expires_at and m.expires_at <= now_iso())]
    return list({m.id: m for m in [*hits[:5], *prefs]}.values())[:MAX_RECALL]


def as_dict(m: Memory) -> dict[str, Any]:
    keys = (
        "id",
        "type",
        "content",
        "source_id",
        "source_kind",
        "origin",
        "confidence",
        "confirmed",
        "created_at",
        "updated_at",
        "expires_at",
        "status",
        "scope",
    )
    return {k: getattr(m, k) for k in keys}
