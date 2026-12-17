"""A09 기억 — 편집·삭제·출처·민감정보 차단."""

import sqlite3

import pytest

from app.core.config import get_config
from app.core.util import now_iso
from app.db.migrate import OWNER_ID
from app.db.models import Conversation, Message
from app.db.session import put_setting, read, write
from app.memory import store


def texts(ms):
    return [m.content for m in ms]


def test_finds_korean_words_with_different_particles():
    store.add("커피는 연하게 마신다")
    store.add("회의록은 표로 정리한다")
    assert texts(store.search("커피를 주문할까")) == ["커피는 연하게 마신다"]
    assert texts(store.search("회의")) == ["회의록은 표로 정리한다"]
    assert store.search("자동차") == []


@pytest.mark.parametrize("q", ['"', "a OR b", "NEAR(", "*", "커피*", "'; DROP TABLE memories;--", "🙂"])
def test_odd_queries_do_not_crash(q):
    store.add("커피는 연하게 마신다")
    store.search(q)
    store.recall(q)


def test_edit_and_delete_are_reflected_immediately():
    m = store.add("보고서는 표로 받고 싶다", type="preference")
    store.update(m.id, content="보고서는 줄글로 받고 싶다")
    assert texts(store.recall("보고서")) == ["보고서는 줄글로 받고 싶다"]
    store.delete(m.id)
    assert store.recall("보고서") == [] and store.search("보고서") == []
    con = sqlite3.connect(get_config().db_path)
    assert con.execute("SELECT count(*) FROM memories_fts").fetchone()[0] == 0
    con.close()


def test_deleting_hides_source_message_from_model():
    with write() as s:
        c = Conversation(user_id=OWNER_ID)
        s.add(c)
        s.flush()
        msg = Message(conversation_id=c.id, role="user", content="나는 표가 좋아")
        s.add(msg)
        s.flush()
        mid = msg.id
    m = store.add("표를 좋아한다", source_id=mid, source_kind="message")
    store.delete(m.id)
    with read() as s:
        assert s.get_one(Message, mid).excluded is True


def test_candidates_are_not_used_until_confirmed():
    m = store.add("아침형 인간인 것 같다", origin="inferred", confirmed=False, confidence=60)
    assert m.status == "candidate" and store.recall("아침") == []
    store.update(m.id, confirmed=True)
    assert texts(store.recall("아침")) == ["아침형 인간인 것 같다"]


def test_inference_cannot_override_confirmed_fact():
    m = store.add("서울에 산다")
    again = store.add("서울에 산다", origin="inferred", confirmed=False, confidence=40)
    assert (again.id, again.origin, again.confirmed, again.confidence) == (m.id, "user", True, 100)


@pytest.mark.parametrize(
    "bad",
    [
        "내 비밀번호는 hunter2",
        "주민번호 900101-1234567",
        "카드 4111 1111 1111 1111",
        "api key는 sk-ant-abcdefgh1234",
        "인증번호 482913",
    ],
)
def test_secrets_are_refused_even_when_asked(bad):
    with pytest.raises(store.SensitiveContent):
        store.add(bad)
    assert store.search("") == []


def test_private_topics_are_not_inferred_but_user_may_save():
    with pytest.raises(store.SensitiveContent):
        store.add("우울증 진단을 받았다", origin="inferred", confirmed=False)
    store.add("우울증 진단을 받았다")


def test_disabled_and_expired_memories_are_not_recalled():
    m = store.add("이번 주는 재택이다")
    store.update(m.id, expires_at=now_iso(-1))
    assert store.recall("재택") == []
    store.add("고양이를 키운다")
    with write() as s:
        put_setting(s, "memory_enabled", False)
    assert store.recall("고양이") == []
    with pytest.raises(ValueError):
        store.add("새 기억")
