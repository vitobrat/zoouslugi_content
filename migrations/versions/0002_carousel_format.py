"""Allow explicit carousel requests while preserving previous briefs."""

import sqlalchemy as sa
from alembic import op

revision = "0002_carousel_format"
down_revision = "0001_content_requests"
branch_labels = None
depends_on = None


def _set_modes(condition: str) -> None:
    name = op.f("ck_content_requests_valid_mode")
    with op.batch_alter_table("content_requests") as batch:
        batch.drop_constraint(name, type_="check")
        batch.create_check_constraint(name, condition)


def upgrade() -> None:
    """Expand the accepted formats without relabeling historical requests."""
    _set_modes("mode IN ('auto', 'carousel', 'video')")


def downgrade() -> None:
    """Keep accepted briefs intact when a downgrade cannot represent them."""
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM content_requests WHERE mode='carousel'")):
        raise RuntimeError("Нельзя откатить схему с сохранёнными каруселями.")
    _set_modes("mode IN ('auto', 'video')")
