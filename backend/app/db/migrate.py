"""`python -m app.db.migrate` — 최신 스키마로 올리고 기본 사용자를 만든다."""

import logging

from alembic import command
from alembic.config import Config as AlembicConfig

from app.core.config import ROOT
from app.db.models import User
from app.db.session import write

OWNER_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    logging.getLogger("alembic").setLevel(logging.WARNING)  # 켤 때마다 나오는 영어 안내를 숨긴다
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(ROOT / "backend" / "app" / "db" / "migrations"))
    command.upgrade(cfg, "head")
    with write() as s:
        if s.get(User, OWNER_ID) is None:
            s.add(User(id=OWNER_ID, name="사용자"))


if __name__ == "__main__":
    upgrade()
    print("DB 준비 완료")
