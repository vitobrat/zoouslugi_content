"""Create a durable workbench alongside the historical request archive."""

from alembic import op

revision = "0003_workbench"
down_revision = "0002_carousel_format"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Keep immutable production snapshots and attempt admission in SQLite."""
    for sql in (
        """CREATE TABLE wb_generations (
            id TEXT PRIMARY KEY NOT NULL, created REAL NOT NULL, mode TEXT NOT NULL,
            text TEXT NOT NULL, attachments TEXT NOT NULL)""",
        """CREATE TABLE wb_ideas (
            id TEXT PRIMARY KEY NOT NULL, generation_id TEXT NOT NULL REFERENCES wb_generations(id),
            slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 10), state TEXT NOT NULL,
            deleted INTEGER NOT NULL DEFAULT 0, UNIQUE(generation_id,slot))""",
        """CREATE TABLE wb_batches (
            id TEXT PRIMARY KEY NOT NULL, idea_id TEXT NOT NULL REFERENCES wb_ideas(id),
            revision INTEGER NOT NULL, draft TEXT NOT NULL, note TEXT NOT NULL)""",
        "CREATE INDEX wb_batches_idea ON wb_batches(idea_id)",
        """CREATE TABLE wb_creatives (
            id TEXT PRIMARY KEY NOT NULL, batch_id TEXT NOT NULL REFERENCES wb_batches(id),
            slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 4), state TEXT NOT NULL,
            deleted INTEGER NOT NULL DEFAULT 0, UNIQUE(batch_id,slot))""",
        """CREATE TABLE wb_versions (
            id TEXT PRIMARY KEY NOT NULL, creative_id TEXT NOT NULL REFERENCES wb_creatives(id),
            number INTEGER NOT NULL, parent_id TEXT,
            result TEXT NOT NULL, UNIQUE(creative_id,number), UNIQUE(id,creative_id),
            FOREIGN KEY(parent_id,creative_id) REFERENCES wb_versions(id,creative_id))""",
        """CREATE TABLE wb_commands (
            id TEXT PRIMARY KEY NOT NULL, fingerprint TEXT NOT NULL)""",
        """CREATE TABLE wb_jobs (
            id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, idea_id TEXT NOT NULL REFERENCES wb_ideas(id),
            creative_id TEXT REFERENCES wb_creatives(id), message_id TEXT,
            payload TEXT NOT NULL, status TEXT NOT NULL, epoch INTEGER, base_id TEXT REFERENCES wb_versions(id),
            created REAL NOT NULL, started REAL, finished REAL, error TEXT, session_id TEXT)""",
        "CREATE INDEX wb_jobs_queue ON wb_jobs(status,kind)",
        "CREATE INDEX wb_jobs_idea ON wb_jobs(idea_id,status)",
        "CREATE INDEX wb_jobs_creative ON wb_jobs(creative_id,status)",
    ):
        op.execute(sql)


def downgrade() -> None:
    """Require a backup instead of erasing accepted user work."""
    if op.get_bind().exec_driver_sql("SELECT 1 FROM wb_generations LIMIT 1").first():
        raise RuntimeError("Нельзя откатить схему с сохранёнными генерациями.")
    for table in ("jobs", "commands", "versions", "creatives", "batches", "ideas", "generations"):
        op.drop_table(f"wb_{table}")
