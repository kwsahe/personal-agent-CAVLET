"""`python -m app.backup` — 기록을 백업 파일 하나로 묶는다. `restore <파일>` 이면 그 백업으로 되돌린다.

담는 것: 대화·기억·작업·비용 기록(agent.db), 만든 파일(workspace), 작업 화면(screens).
담지 않는 것: API 키(.env)와 비서 브라우저의 로그인. 백업 파일이 새어 나가도 계정이 열리지 않게 한다.
"""

import json
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from app.budget import guard
from app.core.config import ROOT, get_config
from app.core.util import now_iso
from app.db import session
from app.db.migrate import upgrade

# 되돌린 뒤 저절로 다시 움직이면 이미 한 일을 또 할 수 있다.
_PAUSE = """UPDATE tasks SET status='WAITING_USER', error_code='RESTORED', lease_owner=NULL,
status_detail='백업에서 되돌린 작업입니다. 그 뒤에 이미 끝낸 일일 수 있으니 확인하고 이어서 하기를 눌러 주세요.'
WHERE status IN ('QUEUED','PLANNING','RUNNING','VERIFYING','RETRY_WAIT','WAITING_APPROVAL')"""


class BackupError(Exception):
    pass


def _folders() -> dict[str, Path]:
    cfg = get_config()
    return {"workspace": cfg.workspace_dir, "screens": cfg.data_dir / "screens"}


def _stamp() -> str:
    return datetime.now(get_config().tz).strftime("%Y%m%d-%H%M%S")


def create(folder: Path = ROOT / "backups") -> Path:
    db = get_config().db_path
    if not db.exists():
        raise BackupError("아직 기록이 없습니다.")
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"personal-agent-{_stamp()}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "agent.db"
        src, dst = sqlite3.connect(db), sqlite3.connect(copy)
        try:
            src.backup(dst)  # 쓰는 중이어도 한 시점의 온전한 사본을 만든다
        finally:
            src.close()
            dst.close()
        with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "agent.db")
            for name, root in _folders().items():
                for f in sorted(root.rglob("*")):
                    if f.is_file():
                        z.write(f, f"{name}/{f.relative_to(root).as_posix()}")
    return out


def _setting(db: Path, key: str) -> Any:
    """켜져 있지 않은 비서의 설정 하나. DB 나 표가 없으면 None."""
    if not db.exists():
        return None
    c = sqlite3.connect(db)
    try:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        c.close()
    return json.loads(row[0]) if row else None


def _running(db: Path) -> bool:
    worker = _setting(db, "worker")
    return bool(worker and worker["until"] > now_iso())


def restore(file: Path) -> Path:
    """지금 기록은 지우지 않고 옆으로 옮겨 둔다. 옮겨 둔 폴더를 돌려준다."""
    cfg = get_config()
    if _running(cfg.db_path):
        raise BackupError("비서가 켜져 있습니다. 끄고 15초 뒤에 다시 해 주세요.")
    with tempfile.TemporaryDirectory() as tmp:
        new = Path(tmp)
        try:
            with zipfile.ZipFile(file) as z:
                bad = z.testzip()
                tops = {n.split("/")[0] for n in z.namelist()}
                if bad or "agent.db" not in tops or not tops <= {"agent.db", *_folders()}:
                    raise BackupError("이 프로그램이 만든 백업 파일이 아니거나 파일이 깨졌습니다.")
                z.extractall(new)  # noqa: S202 위에서 최상위 이름을 검사했고 zipfile 이 ".." 를 걷어 낸다
        except zipfile.BadZipFile as e:
            raise BackupError("백업 파일을 읽을 수 없습니다.") from e
        c = sqlite3.connect(new / "agent.db")
        try:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("백업 안의 기록이 깨졌습니다.")
            c.execute(_PAUSE)
            c.execute("UPDATE approvals SET status='EXPIRED' WHERE status IN ('PENDING','APPROVED')")
            # 유료 사용과 외부 전송 허락은 옛 상태로 되살리지 않고 다시 묻는다.
            c.execute("DELETE FROM settings WHERE key IN ('worker','login_session','login_sites','live_consent')")
            c.execute("UPDATE settings SET value=json_remove(value,'$.consent','$.check') WHERE key='exaone'")
            if _setting(cfg.db_path, "emergency_stop"):  # 되돌리기로 비상 정지가 풀리면 안 된다
                c.execute(
                    "INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('emergency_stop','true',?)",
                    (now_iso(),),
                )
            c.commit()
        except sqlite3.DatabaseError as e:
            raise BackupError("백업 안의 기록을 읽을 수 없습니다.") from e
        finally:
            c.close()

        for engine in session._engines.values():
            engine.dispose()
        session._engines.clear()
        old = cfg.data_dir / f"before-restore-{_stamp()}"
        old.mkdir(parents=True)
        # 로그인은 백업에 없다. 로그인해 둔 사이트 목록과 어긋나지 않게 함께 옮겨 둔다.
        names = ("browser-profile", "agent.db", "agent.db-wal", "agent.db-shm")
        now = {**_folders(), **{n: cfg.data_dir / n for n in names}}
        moved: list[str] = []
        try:
            for name, path in now.items():
                if path.exists():
                    path.rename(old / name)
                    moved.append(name)
        except OSError as e:
            for name in moved:
                (old / name).rename(now[name])
            old.rmdir()
            raise BackupError(
                f"{now[name]} 을 옮길 수 없어 아무것도 바꾸지 않았습니다. "
                "결과 파일이나 로그인 창이 열려 있으면 닫고 다시 해 주세요."
            ) from e
        for name in ("agent.db", *_folders()):
            if (new / name).exists():
                shutil.move(new / name, now[name])  # 임시 폴더가 다른 드라이브여도 된다
    upgrade()
    guard.carry_over()
    return old


def main() -> None:
    try:
        if sys.argv[1:2] == ["restore"] and len(sys.argv) == 3:
            old = restore(Path(sys.argv[2]))
            print(f"백업으로 되돌렸습니다. 되돌리기 전 기록은 {old} 에 그대로 있습니다.")
            print("사이트 로그인과 모델 사용 허락은 초기화했습니다. 필요하면 설정 화면에서 다시 해 주세요.")
            print("Claude 누적 지출은 줄어들지 않습니다. 백업 뒤에 쓴 금액도 장부에 옮겨 적었습니다.")
        elif sys.argv[1:] == ["carry-over"]:
            upgrade()
            print(f"이전에 쓴 {guard.usd(guard.carry_over())}를 장부에 이어 적었습니다.")
        elif len(sys.argv) == 1:
            print(f"백업했습니다: {create()}")
            print("대화와 기억이 그대로 들어 있으니 다른 사람에게 주지 마세요. API 키와 로그인은 들어 있지 않습니다.")
            print("나중에 지운 기억도 이 파일에는 남습니다. 완전히 없애려면 오래된 백업도 지워 주세요.")
        else:
            sys.exit("쓰는 법: python -m app.backup [restore <백업 파일> | carry-over]")
    except BackupError as e:
        sys.exit(f"하지 못했습니다: {e}")


if __name__ == "__main__":
    main()
