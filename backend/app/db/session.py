"""SQLite 연결. 쓰기는 BEGIN IMMEDIATE 로 시작해 예산 검사와 예약이 한 덩어리로 묶인다."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session

from app.core.config import get_config
from app.db.models import Setting

_engines: dict[Path, Engine] = {}


def get_engine(path: Path | None = None) -> Engine:
    path = path or get_config().db_path
    if path not in _engines:
        path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 15})

        @event.listens_for(engine, "connect")
        def _connect(dbapi: Any, _: Any) -> None:
            dbapi.isolation_level = None  # BEGIN 을 직접 제어한다
            for pragma in (
                "journal_mode=WAL",
                "busy_timeout=15000",
                "foreign_keys=ON",
                "synchronous=FULL",
                "secure_delete=ON",
            ):
                dbapi.execute(f"PRAGMA {pragma}")

        @event.listens_for(engine, "begin")
        def _begin(conn: Any) -> None:
            mode = conn.get_execution_options().get("tx", "IMMEDIATE")
            conn.exec_driver_sql(f"BEGIN {mode}")

        _engines[path] = engine
    return _engines[path]


@contextmanager
def write() -> Iterator[Session]:
    with Session(get_engine(), expire_on_commit=False) as s, s.begin():
        yield s


@contextmanager
def read() -> Iterator[Session]:
    engine = get_engine().execution_options(tx="DEFERRED")
    with Session(engine, expire_on_commit=False) as s:
        yield s


def get_setting(s: Session, key: str, default: Any = None) -> Any:
    row = s.get(Setting, key)
    return default if row is None else row.value


def put_setting(s: Session, key: str, value: Any) -> None:
    row = s.get(Setting, key)
    if row is None:
        s.add(Setting(key=key, value=value))
    else:
        row.value = value
