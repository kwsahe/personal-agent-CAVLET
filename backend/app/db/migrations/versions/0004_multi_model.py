"""작업마다 화면을 보는 방식과 사고 수준을, 호출마다 실제로 답한 모델과 시험 용도를 기록한다."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

CALLS = {"response_model": 64, "stop_reason": 40, "effort": 8, "bucket": 16}


def upgrade() -> None:
    op.add_column("tasks", sa.Column("screen_mode", sa.String(length=16), nullable=False, server_default=""))
    op.add_column("tasks", sa.Column("effort", sa.String(length=8), nullable=False, server_default=""))
    for name, length in CALLS.items():
        op.add_column("model_calls", sa.Column(name, sa.String(length=length), nullable=True))


def downgrade() -> None:
    for name in CALLS:
        op.drop_column("model_calls", name)
    op.drop_column("tasks", "effort")
    op.drop_column("tasks", "screen_mode")
