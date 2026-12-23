"""백업과 되돌리기. 누적 지출은 되돌아가지 않고, 되돌린 작업은 저절로 움직이지 않는다."""

import sqlite3
import zipfile

import pytest

from app import backup
from app.budget import guard
from app.core import policy
from app.core.config import get_config
from app.core.util import now_iso
from app.db.migrate import OWNER_ID, upgrade
from app.db.models import Approval, Conversation, Memory, Task
from app.db.session import get_setting, put_setting, read, write
from app.providers.fake import FakeProvider, use
from app.tools import files
from app.worker import Worker
from tests.test_budget import spend
from tests.test_engine import drain, get, make_task


def remember(text):
    with write() as s:
        s.add(Memory(user_id=OWNER_ID, type="semantic", content=text, confirmed=True))


def memories():
    with read() as s:
        return sorted(m.content for m in s.query(Memory))


def test_backup_then_restore(tmp_path):
    cfg = get_config()
    remember("백업 전 기억")
    spend(1.5)
    with write() as s:
        c = Conversation(user_id=OWNER_ID, title="하던 일")
        s.add(c)
        s.flush()
        s.add(
            Task(user_id=OWNER_ID, conversation_id=c.id, kind="work", goal="하던 일", title="하던 일", status="RUNNING")
        )
        s.add(
            Task(
                user_id=OWNER_ID, conversation_id=c.id, kind="work", goal="끝낸 일", title="끝낸 일", status="COMPLETED"
            )
        )
    (cfg.workspace_dir / "a").mkdir(parents=True)
    (cfg.workspace_dir / "a" / "결과.md").write_text("내용", "utf-8")
    (cfg.data_dir / "browser-profile").mkdir()
    (cfg.data_dir / "browser-profile" / "Cookies").write_text("로그인")
    with write() as s:
        put_setting(s, "live_consent", True)
        put_setting(s, "login_sites", [])
        put_setting(
            s, "exaone", {"consent": {"at": now_iso(), "terms": "x"}, "check": {"tools": True}, "key": {"fp": "k"}}
        )
    file = backup.create(tmp_path / "b")

    # 열쇠가 되는 것은 담지 않는다
    with zipfile.ZipFile(file) as z:
        assert set(z.namelist()) == {"agent.db", "workspace/a/결과.md"}

    with write() as s:
        put_setting(s, "login_sites", ["mail.example.com"])
    remember("백업 뒤 기억")
    spend(2.0)
    guard._write_highwater(cfg, 3_500_000)
    (cfg.workspace_dir / "a" / "결과.md").write_text("바뀜", "utf-8")

    # 켜져 있으면 되돌리지 않는다
    with write() as s:
        put_setting(s, "worker", {"id": "w", "until": now_iso(60)})
    with pytest.raises(backup.BackupError, match="켜져"):
        backup.restore(file)
    with write() as s:
        put_setting(s, "worker", None)

    old = backup.restore(file)
    assert memories() == ["백업 전 기억"]
    assert (cfg.workspace_dir / "a" / "결과.md").read_text("utf-8") == "내용"
    # 로그인 목록만 옛것으로 돌아가면 로그인한 화면이 K-EXAONE 으로 나갈 수 있다. 로그인도 함께 비운다.
    assert not (cfg.data_dir / "browser-profile").exists() and (old / "browser-profile" / "Cookies").exists()
    with read() as s:
        assert {t.goal: (t.status, t.error_code) for t in s.query(Task)} == {
            "하던 일": ("WAITING_USER", "RESTORED"),
            "끝낸 일": ("COMPLETED", None),
        }
        assert get_setting(s, "worker") is None
        # 유료 사용과 외부 전송은 다시 물어본다
        assert not get_setting(s, "live_consent") and not get_setting(s, "login_sites")
        assert get_setting(s, "exaone") == {"key": {"fp": "k"}}

    # 되돌리기 전 기록은 남아 있다
    kept = sqlite3.connect(old / "agent.db")
    assert kept.execute("SELECT count(*) FROM memories").fetchone() == (2,)
    kept.close()
    assert (old / "workspace" / "a" / "결과.md").read_text("utf-8") == "바뀜"

    # A17 쓴 돈은 그대로이고, 유료 호출이 영영 막히지도 않는다
    b = guard.summary()
    assert b["settled_micro"] == 3_500_000 and b["block"] is None
    assert guard.carry_over() == 0


def test_restoring_does_not_release_the_emergency_stop(tmp_path):
    """멈추기 전에 만든 백업으로 되돌려도 멈춘 채로 있다. 푸는 것은 사용자가 화면에서 한다."""
    file = backup.create(tmp_path / "b")
    with write() as s:
        put_setting(s, "emergency_stop", True)
    backup.restore(file)
    with read() as s:
        assert get_setting(s, "emergency_stop") is True


async def test_restored_approvals_are_asked_again(tmp_path):
    """기다리던 승인도, 막 승인한 것도 되살리지 않는다. 작업은 이어서 할 수 있는 상태로 멈춰 둔다."""
    waiting, approved = (make_task("덮어쓰기", caps=()) for _ in range(2))
    for tid in (waiting, approved):
        files.save(tid, "a.md", b"old")
    await drain(Worker(FakeProvider([[use("files_write", name="a.md", content="new")]] * 2)))
    with read() as s:
        ids = {a.task_id: a.id for a in s.query(Approval)}
    policy.decide(ids[approved], True)
    backup.restore(backup.create(tmp_path / "b"))
    with read() as s:
        assert {a.status for a in s.query(Approval)} == {"EXPIRED"}
    for tid in (waiting, approved):
        assert (get(tid).status, get(tid).error_code) == ("WAITING_USER", "RESTORED")


def test_bad_files_change_nothing(tmp_path):
    remember("그대로")
    junk, other, broken = tmp_path / "a.zip", tmp_path / "b.zip", tmp_path / "c.zip"
    junk.write_text("zip 아님")
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("agent.db", "x")
        z.writestr("../evil.txt", "x")
    with zipfile.ZipFile(broken, "w") as z:
        z.writestr("agent.db", "DB 아님" * 100)
    for f in (junk, other, broken):
        with pytest.raises(backup.BackupError):
            backup.restore(f)
    assert memories() == ["그대로"] and not list(get_config().data_dir.glob("before-restore-*"))


def test_file_in_use_puts_everything_back(tmp_path):
    cfg = get_config()
    remember("그대로")
    (cfg.workspace_dir / "a").mkdir(parents=True)
    (cfg.workspace_dir / "a" / "표.csv").write_text("1", "utf-8")
    file = backup.create(tmp_path)
    with (cfg.workspace_dir / "a" / "표.csv").open():  # 결과 파일을 다른 프로그램으로 열어 둔 상황
        with pytest.raises(backup.BackupError, match="열려"):
            backup.restore(file)
    assert memories() == ["그대로"] and (cfg.workspace_dir / "a" / "표.csv").read_text("utf-8") == "1"
    assert not list(cfg.data_dir.glob("before-restore-*"))
    backup.restore(file)


def test_wiped_db_keeps_spending_after_carry_over():
    spend(4.0)
    guard._write_highwater(get_config(), 4_000_000)
    from app.db import session

    for e in session._engines.values():
        e.dispose()
    session._engines.clear()
    for f in get_config().data_dir.glob("agent.db*"):
        f.unlink()
    upgrade()
    assert guard.summary()["block"]["code"] == "LEDGER_MISMATCH"
    assert guard.carry_over() == 4_000_000
    assert guard.summary()["settled_micro"] == 4_000_000 and guard.summary()["block"] is None
