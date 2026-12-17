"""모델 선택 사유, 응답 시간, 가린 개인정보 수를 기록한다."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_calls", sa.Column("latency_ms", sa.Integer(), nullable=True))
    op.add_column("model_calls", sa.Column("route_reason", sa.Text(), nullable=True))
    op.add_column("model_calls", sa.Column("masked", sa.JSON(), nullable=True))
    op.add_column(
        "tasks", sa.Column("model_choice", sa.String(length=64), nullable=False, server_default="auto")
    )


def downgrade() -> None:
    op.drop_column("tasks", "model_choice")
    for name in ("masked", "route_reason", "latency_ms"):
        op.drop_column("model_calls", name)
