"""SQLite repository with atomic claims and read-only public projections."""

import asyncio
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing, nullcontext
from dataclasses import asdict
from pathlib import Path
from weakref import WeakValueDictionary

from workbench.application.io import offload
from workbench.application.ports import Job, Repository
from workbench.domain.model import LEGACY_CODEX, CodexSelection, Creative, Generation, Idea, Missing, Version

LOG = logging.getLogger(__name__)
WRITERS = WeakValueDictionary()
WRITERS_GUARD = threading.Lock()
BUSY_TIMEOUT = 0.75
BUSY_ATTEMPTS = 6
_RETRY = object()


def _writer_for(path: Path):
    """Share one mutex across adapter instances, threads and event loops."""
    with WRITERS_GUARD:
        lock = WRITERS.get(path)
        if lock is None:
            lock = threading.Lock()
            WRITERS[path] = lock
        return lock


def _busy(error: sqlite3.OperationalError) -> bool:
    """Match only SQLite contention, including extended BUSY and LOCKED codes."""
    code = getattr(error, "sqlite_errorcode", None)
    return code is not None and (code & 0xFF) in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}


def dump(value: object) -> str:
    """Encode snapshots without ASCII-escaping editorial copy."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class SQLite:
    """One connection per transaction; no transaction spans external I/O."""

    def __init__(self, store: Path, *, worker: bool = False):
        self.path = (store / "requests.sqlite").resolve()
        self._writer = _writer_for(self.path)
        self._worker = worker

    async def run[T](self, fn: Callable[[Repository], T], *, write: bool = True) -> T:
        """Keep worker results in their slots while waiting for SQLite."""
        attempts = 0
        delay = 0.02
        while True:
            result = await offload(self._run, fn, write)
            if result is not _RETRY:
                return result
            attempts += 1
            if attempts == BUSY_ATTEMPTS:
                LOG.warning("SQLite занята. Исполнитель ждёт освобождения базы.")
            # Release the connection, writer mutex and thread between attempts.
            await asyncio.sleep(delay)
            delay = min(delay * 2, 0.2)

    def _run(self, fn, write):
        with self._writer if write else nullcontext():
            for attempt in range(BUSY_ATTEMPTS):
                with closing(sqlite3.connect(self.path, isolation_level=None, timeout=BUSY_TIMEOUT)) as db:
                    began = False
                    try:
                        db.row_factory = sqlite3.Row
                        db.execute("PRAGMA foreign_keys=ON")
                        if not write:
                            db.execute("PRAGMA query_only=ON")
                        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                        began = True
                        result = fn(SQLiteRepository(db))
                        db.commit()
                        return result
                    except sqlite3.OperationalError as error:
                        if not _busy(error) or (began and not db.in_transaction):
                            raise
                        # Nothing began, or the database-only callback is fully rolled back.
                        # Never retry a commit with an uncertain outcome.
                        if db.in_transaction:
                            db.rollback()
                        if self._worker:
                            return _RETRY
                        if attempt + 1 == BUSY_ATTEMPTS:
                            raise
                        LOG.debug("SQLite contention in %s, retry %d", fn.__qualname__, attempt + 1)
                time.sleep(min(0.02 * 2 ** attempt, 0.2))


class SQLiteRepository:
    """Persist entities and derive public views without exposing object keys."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        if row is None:
            raise Missing("Объект не найден.")
        return row

    def receipt(self, key):
        row = self.db.execute("SELECT fingerprint FROM wb_commands WHERE id=?", (key,)).fetchone()
        return row[0] if row else None

    def receipt_add(self, key, fingerprint):
        self.db.execute("INSERT INTO wb_commands VALUES (?,?)", (key, fingerprint))

    def generation_add(self, generation):
        self.db.execute("INSERT INTO wb_generations (id,created,mode,text,attachments,codex) VALUES (?,?,?,?,?,?)", (
            generation.id, time.time(), generation.mode, generation.text, dump(generation.attachments),
            dump(asdict(generation.codex)),
        ))

    def generation(self, key):
        row = self.one("SELECT * FROM wb_generations WHERE id=?", key)
        codex = CodexSelection(**json.loads(row["codex"])) if row["codex"] is not None else LEGACY_CODEX
        return Generation(key, row["mode"], row["text"], json.loads(row["attachments"]), codex)

    def idea_add(self, generation_id, idea):
        self.db.execute("INSERT INTO wb_ideas(id,generation_id,slot,state) VALUES (?,?,?,?)", (
            idea.id, generation_id, idea.slot, dump(asdict(idea)),
        ))

    def idea(self, key):
        row = self.one("SELECT generation_id,state FROM wb_ideas WHERE id=? AND deleted=0", key)
        return row[0], Idea(**json.loads(row[1]))

    def idea_save(self, idea):
        self.db.execute("UPDATE wb_ideas SET state=? WHERE id=? AND deleted=0", (dump(asdict(idea)), idea.id))

    def batch_add(self, key, idea_id, revision, draft, note):
        self.db.execute("INSERT INTO wb_batches VALUES (?,?,?,?,?)", (key, idea_id, revision, dump(draft), note))

    def creative_add(self, batch_id, creative):
        self.db.execute("INSERT INTO wb_creatives(id,batch_id,slot,state) VALUES (?,?,?,?)", (
            creative.id, batch_id, creative.slot, dump(asdict(creative)),
        ))

    def creative(self, key):
        row = self.one(
            """SELECT i.id,c.state FROM wb_creatives c JOIN wb_batches b ON b.id=c.batch_id
               JOIN wb_ideas i ON i.id=b.idea_id WHERE c.id=? AND c.deleted=0 AND i.deleted=0""", key,
        )
        return row[0], Creative(**json.loads(row[1]))

    def creative_save(self, creative):
        self.db.execute(
            "UPDATE wb_creatives SET state=? WHERE id=? AND deleted=0", (dump(asdict(creative)), creative.id),
        )

    def version_add(self, version):
        self.db.execute("INSERT INTO wb_versions VALUES (?,?,?,?,?)", (
            version.id, version.creative_id, version.number, version.parent_id, dump(version.result),
        ))

    def version(self, key, owner=None):
        row = self.one(
            """SELECT v.* FROM wb_versions v JOIN wb_creatives c ON c.id=v.creative_id
               JOIN wb_batches b ON b.id=c.batch_id JOIN wb_ideas i ON i.id=b.idea_id
               WHERE v.id=? AND c.deleted=0 AND i.deleted=0 AND (? IS NULL OR c.id=?)""", key, owner, owner,
        )
        return Version(key, row["creative_id"], row["parent_id"], row["number"], json.loads(row["result"]))

    def hide(self, kind, key):
        table, owner = {"idea": ("wb_ideas", "idea_id"), "creative": ("wb_creatives", "creative_id")}[kind]
        self.db.execute(f"UPDATE {table} SET deleted=1 WHERE id=?", (key,))
        self.db.execute(
            f"UPDATE wb_jobs SET status=?, finished=? WHERE {owner}=? AND status=?",
            ("hidden", time.time(), key, "queued"),
        )

    def enqueue(self, job):
        self.db.execute(
            """INSERT INTO wb_jobs(id,kind,idea_id,creative_id,message_id,payload,status,created)
               VALUES (?,?,?,?,?,?,?,?)""",
            (job.id, job.kind, job.idea_id, job.creative_id, job.message_id, dump(job.payload), "queued", time.time()),
        )

    @staticmethod
    def _job(row):
        return Job(row["id"], row["kind"], row["idea_id"], row["creative_id"], row["message_id"],
                   json.loads(row["payload"]), row["status"], row["epoch"], row["base_id"])

    def job(self, key):
        return self._job(self.one("SELECT * FROM wb_jobs WHERE id=?", key))

    def waiting(self, kinds):
        marks = ",".join("?" for _ in kinds)
        row = self.db.execute(
            f"SELECT * FROM wb_jobs WHERE status=? AND kind IN ({marks}) ORDER BY rowid LIMIT 1", ("queued", *kinds),
        ).fetchone()
        return self._job(row) if row else None

    def interrupted(self):
        return [self._job(r) for r in self.db.execute("SELECT * FROM wb_jobs WHERE status=?", ("running",))]

    def start(self, job):
        self.db.execute(
            "UPDATE wb_jobs SET status=?,started=?,payload=?,epoch=?,base_id=? WHERE id=? AND status=?",
            ("running", time.time(), dump(job.payload), job.epoch, job.base_id, job.id, "queued"),
        )

    def finish(self, key, status, error, session):
        self.db.execute(
            "UPDATE wb_jobs SET status=?,finished=?,error=?,session_id=? WHERE id=? AND status=?",
            (status, time.time(), error, session, key, "running"),
        )

    @staticmethod
    def _idea(state):
        revisions = state["revisions"]
        draft = revisions[-1] if revisions else {"title": "", "description": "", "steps": []}
        return {**{k: state[k] for k in ("id", "slot", "status", "error")}, "revision": len(revisions),
                "direction": state.get("direction", ""), "planning_count": state.get("planning_count", 0), **draft}

    @staticmethod
    def _creative(state):
        return {**{k: state[k] for k in ("id", "slot", "title", "status", "error", "favorite")},
                "current_id": state.get("current_id"),
                "direction": state.get("direction", ""), "planning_count": state.get("planning_count", 0)}

    def _generation(self, row, detail):
        states = self.db.execute(
            "SELECT state FROM wb_ideas WHERE generation_id=? AND deleted=0 ORDER BY slot", (row["id"],),
        )
        ideas = [self._idea(json.loads(r[0])) for r in states]
        view = {k: row[k] for k in ("id", "text", "mode", "created")}
        view["status"] = Generation.status([i["status"] for i in ideas])
        if detail:
            if row["codex"] is not None:
                view["codex"] = json.loads(row["codex"])
            # Hidden slots still count toward the originally requested lineup.
            total = self.one("SELECT max(count(*), coalesce(max(json_extract(state, '$.planning_count')), 0)) "
                             "FROM wb_ideas WHERE generation_id=?", row["id"])[0]
            view.update(ideas=ideas, idea_count=total, attachments=[a["name"] for a in json.loads(row["attachments"])])
        return view

    def view(self, kind, key):
        if kind == "generations":
            return [self._generation(r, False) for r in self.db.execute("SELECT * FROM wb_generations ORDER BY created DESC")]
        if kind == "generation":
            return self._generation(self.one("SELECT * FROM wb_generations WHERE id=?", key), True)
        if kind == "idea":
            generation_id, idea = self.idea(key)
            batches = []
            for row in self.db.execute("SELECT id,note,revision FROM wb_batches WHERE idea_id=? ORDER BY rowid", (key,)):
                children = self.db.execute(
                    "SELECT state FROM wb_creatives WHERE batch_id=? AND deleted=0 ORDER BY slot", (row["id"],),
                )
                batches.append({**dict(row), "creatives": [self._creative(json.loads(r[0])) for r in children]})
            return {**self._idea(asdict(idea)), "mode": self.generation(generation_id).mode,
                    "generation_id": generation_id, "batches": batches, "original_reference": idea.original_reference}
        if kind == "creative":
            idea_id, creative = self.creative(key)
            generation_id, _ = self.idea(idea_id)
            versions = []
            for r in self.db.execute("SELECT * FROM wb_versions WHERE creative_id=? ORDER BY number", (key,)):
                result = json.loads(r["result"])
                versions.append({"id": r["id"], "parent_id": r["parent_id"], "number": r["number"],
                                 "description": result["description"], "files": [f["name"] for f in result["files"]]})
            return {**self._creative(asdict(creative)), "mode": self.generation(generation_id).mode,
                    "idea_id": idea_id, "versions": versions, "messages": creative.messages,
                    "original_id": creative.original_id}
        raise Missing("Объект не найден.")
