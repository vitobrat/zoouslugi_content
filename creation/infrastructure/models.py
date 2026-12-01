"""SQLAlchemy storage models, separate from the creation domain."""

from sqlalchemy import JSON, CheckConstraint, Float, Index, MetaData, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Metadata for the single creation context."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class ContentRequestModel(Base):
    """A complete request aggregate, with immutable value objects stored as JSON."""

    __tablename__ = "content_requests"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'done', 'failed')", name="valid_status"),
        CheckConstraint("mode IN ('auto', 'carousel', 'video')", name="valid_mode"),
        CheckConstraint(
            "(status = 'running' AND finished IS NULL) OR "
            "(status <> 'running' AND finished IS NOT NULL)",
            name="terminal_time",
        ),
        Index(
            "uq_content_requests_one_running",
            "status",
            unique=True,
            sqlite_where=text("status = 'running'"),
        ),
        Index("ix_content_requests_started", "started"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    attachments: Mapped[list[dict[str, str | int]]] = mapped_column(JSON, nullable=False)
    started: Mapped[float] = mapped_column(Float, nullable=False)
    finished: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    files: Mapped[list[str]] = mapped_column(JSON, nullable=False)
