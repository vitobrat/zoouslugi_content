"""Persist the author selection without relabelling existing work."""

from alembic import op

revision = "0004_codex_selection"
down_revision = "0003_workbench"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Leave old briefs without a recorded selection."""
    op.execute("ALTER TABLE wb_generations ADD COLUMN codex TEXT")


def downgrade() -> None:
    """Remove only the author selection."""
    op.execute("ALTER TABLE wb_generations DROP COLUMN codex")
