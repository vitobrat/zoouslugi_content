"""Create request persistence and enforce one running attempt per store."""

import sqlalchemy as sa
from alembic import op

revision = "0001_content_requests"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the complete creation aggregate storage."""
    op.create_table(
        "content_requests",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("attachments", sa.JSON(), nullable=False),
        sa.Column("started", sa.Float(), nullable=False),
        sa.Column("finished", sa.Float(), nullable=True),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'done', 'failed')",
            name=op.f("ck_content_requests_valid_status"),
        ),
        sa.CheckConstraint(
            "mode IN ('auto', 'video')",
            name=op.f("ck_content_requests_valid_mode"),
        ),
        sa.CheckConstraint(
            "(status = 'running' AND finished IS NULL) OR "
            "(status <> 'running' AND finished IS NOT NULL)",
            name=op.f("ck_content_requests_terminal_time"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_requests")),
    )
    op.create_index("ix_content_requests_started", "content_requests", ["started"])
    op.create_index(
        "uq_content_requests_one_running",
        "content_requests",
        ["status"],
        unique=True,
        sqlite_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    """Remove only the creation context's schema."""
    op.drop_index("uq_content_requests_one_running", table_name="content_requests")
    op.drop_index("ix_content_requests_started", table_name="content_requests")
    op.drop_table("content_requests")
