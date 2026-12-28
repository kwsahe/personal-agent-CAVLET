"""이어 하는 비교 시험이 어느 시험의 결과를 물려받는지 기록한다."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("follows", sa.String(length=36), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "follows")
