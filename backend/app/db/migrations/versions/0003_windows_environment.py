"""작업을 어디에서(가상 데스크톱 또는 이 PC) 어떤 방식으로 조작하며 하는지 기록한다."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("environment", sa.String(length=8), nullable=False, server_default="docker"))
    op.add_column("tasks", sa.Column("input_mode", sa.String(length=16), nullable=False, server_default="visible"))


def downgrade() -> None:
    op.drop_column("tasks", "input_mode")
    op.drop_column("tasks", "environment")
