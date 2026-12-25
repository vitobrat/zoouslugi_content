"""Admission, editorial commands, read projections and artifact retrieval."""

import hashlib
import json
from dataclasses import asdict
from collections.abc import Callable
from pathlib import Path

from workbench.application.io import offload
from workbench.application.ports import Job, Objects, Repository, Transactions
from workbench.domain.model import (
    DEFAULT_CODEX, CodexSelection,
    MAX_CREATIVES, MAX_IDEAS, Conflict, Creative, Draft, Generation, Idea, Invalid, Missing, descriptor, filename, new_id, text,
)


def fingerprint(*parts) -> str:
    """Bind a command identifier to its action, owner and exact intent."""
    data = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


class StorageUnavailable(Exception):
    """Verified object I/O could not be completed."""


def replay(repo: Repository, key: str, signature: str) -> bool:
    """Reject reuse across resources or with a different payload."""
    found = repo.receipt(key)
    if found is not None and found != signature:
        raise Conflict("Этот идентификатор уже использован для другой команды.")
    return found is not None


def arguments(generation: Generation, slot: int, note: str = "", **kwargs) -> dict:
    """Create the immutable source context for an authoring attempt."""
    return {"text": generation.text, "mode": generation.mode, "attachments": generation.attachments,
            "slot": slot, "note": note, "codex": asdict(generation.codex), **kwargs}


def enqueue(repo: Repository, slot, kind: str, idea_id: str, context: dict, message: str | None = None,
            *, manual_retry: bool = False) -> None:
    """Atomically bind the next attempt to its slot and queue record."""
    creative = isinstance(slot, Creative)
    key = slot.queue()
    if manual_retry:
        context = {**context, "retry_attempt_id": key}
    repo.enqueue(Job(key, kind, idea_id, slot.id if creative else None, message,
                     {**context, "id": key, "kind": kind}, "queued"))
    if creative:
        repo.creative_save(slot)
    else:
        repo.idea_save(slot)


def schedule_chat(repo: Repository, idea_id: str, creative: Creative) -> None:
    """Activate at most the first buffered user turn once the result exists."""
    turn = creative.pending()
    if turn:
        previous = repo.job(creative.attempt)
        context = {k: v for k, v in previous.payload.items()
                   if k not in {"messages", "base", "id", "kind", "retry_diagnostic", "retry_attempt_id", "retry_parent"}}
        enqueue(repo, creative, "chat", idea_id, {**context, "note": turn["text"]}, turn["id"])


class Workbench:
    """The HTTP-facing application service; all mutations commit before return."""

    def __init__(self, transactions: Transactions, objects: Objects):
        self.tx = transactions
        self.objects = objects

    async def command(self, key: str, signature: str, action: Callable[[Repository], None]) -> None:
        """Commit a receipt and its effects in the same writer transaction."""
        def accepted(repo):
            if not replay(repo, key, signature):
                action(repo)
                repo.receipt_add(key, signature)

        await self.tx.run(accepted)

    async def create(self, key: str, mode: str, brief: str, inputs: list[tuple[Path, dict]], idea_count: int = MAX_IDEAS,
                     plan_styles: bool = False, codex: CodexSelection | None = None) -> None:
        """Stage originals first, then atomically admit the requested slots."""
        summary = [item for _, item in inputs]
        brief = text(brief)
        anticipated = Generation(key, mode, brief, summary, codex or DEFAULT_CODEX)
        positions = anticipated.slots(idea_count)
        intent = ("generation", mode, brief, [
            [f["name"], f["size"], f["sha256"]] for f in summary
        ])
        # Default counts retain receipts created before counts were selectable.
        signature = fingerprint(*intent) if idea_count == MAX_IDEAS else fingerprint(*intent, idea_count)
        if plan_styles:
            signature = fingerprint(*intent, idea_count, "plan_styles")
        if codex is not None:
            signature = fingerprint(signature, asdict(codex))
        if await self.tx.run(lambda r: replay(r, key, signature), write=False):
            return
        uploads = []
        for path, expected in inputs:
            try:
                uploaded = await offload(self.objects.put, path, expected["key"], expected["name"])
            except Exception as error:
                raise StorageUnavailable("Не удалось сохранить вложение в хранилище.") from error
            receipt = descriptor(uploaded)
            if any(receipt[k] != expected[k] for k in ("name", "size", "sha256")):
                raise Invalid("Хранилище не подтвердило исходное вложение.")
            uploads.append(receipt)
        generation = Generation(key, mode, anticipated.text, uploads, anticipated.codex)

        def admit(repo):
            repo.generation_add(generation)
            for position in positions:
                idea = Idea(id=new_id(), slot=position, plan_visuals=plan_styles)
                repo.idea_add(key, idea)
                enqueue(repo, idea, "idea", idea.id, arguments(generation, position, reference_group=generation.id))

        await self.command(key, signature, admit)

    async def _change(self, token: str | None, signature: str, action) -> None:
        if token:
            await self.command(token, signature, action)
        else:
            await self.tx.run(action)

    async def edit_idea(self, key: str, raw: dict, token: str | None = None,
                        *, expected_revision: int | None = None) -> None:
        """Append a manual draft outside active authoring."""
        def edit(repo):
            generation_id, idea = repo.idea(key)
            idea.edit(Draft.parse(raw, repo.generation(generation_id).mode), expected_revision)
            repo.idea_save(idea)

        intent = ("edit", key, raw)
        if expected_revision is not None:
            intent += (expected_revision,)
        await self._change(token, fingerprint(*intent), edit)

    async def revise(self, key: str, idea_id: str, note: str, *, expected_revision: int | None = None) -> None:
        """Commission a text-only revision of the current draft."""
        note = text(note)

        def admit(repo):
            generation_id, idea = repo.idea(idea_id)
            context = arguments(repo.generation(generation_id), idea.slot, note,
                                idea=idea.selected(expected_revision), base=idea.last_result)
            enqueue(repo, idea, "revise_idea", idea_id, {**context, "direction": idea.direction})

        intent = ("revise", idea_id, note)
        if expected_revision is not None:
            intent += (expected_revision,)
        await self.command(key, fingerprint(*intent), admit)

    async def batch(self, key: str, idea_id: str, note: str, expected_revision: int | None = None,
                    creative_count: int = MAX_CREATIVES) -> None:
        """Commission a new batch without altering previous commissions."""
        def admit(repo):
            generation_id, idea = repo.idea(idea_id)
            generation = repo.generation(generation_id)
            revision, draft, positions = idea.commission(expected_revision, generation.mode, creative_count)
            repo.batch_add(key, idea_id, revision, draft, note)
            if idea.needs_visual_plan:
                first = Creative(id=new_id(), slot=1, title="Вариант 1", planning_count=creative_count)
                repo.creative_add(key, first)
                enqueue(repo, first, "plan_visuals", idea_id, arguments(
                    generation, 1, note, idea=draft, batch_id=key, creative_count=creative_count,
                ))
                return
            for position in positions:
                creative = Creative(id=new_id(), slot=position, title=f"Вариант {position}")
                repo.creative_add(key, creative)
                enqueue(repo, creative, "creative", idea_id,
                        arguments(generation, position, note, idea=draft, direction=idea.direction))

        # Keep the original receipt signature for clients that did not send a revision.
        intent = ("batch", idea_id, note)
        if expected_revision is not None:
            intent += (expected_revision,)
        if creative_count != MAX_CREATIVES:
            intent += ({"creative_count": creative_count},)
        await self.command(key, fingerprint(*intent), admit)

    async def retry(self, key: str, kind: str, owner: str) -> None:
        """Create a new attempt only for the selected failed slot."""
        def admit(repo):
            slot = repo.idea(owner)[1] if kind == "idea" else repo.creative(owner)[1]
            slot.require_retry()
            old = repo.job(slot.attempt)
            if old.message_id:
                slot.message(old.message_id)["status"] = "queued"
            enqueue(repo, slot, old.kind, old.idea_id,
                    {**old.payload, "retry_diagnostic": slot.error, "retry_parent": old.id},
                    old.message_id, manual_retry=True)

        await self.command(key, fingerprint("retry", kind, owner), admit)

    async def message(self, key: str, creative_id: str, note: str, *, expected_version_id: str | None = None) -> None:
        """Buffer the turn even while the original is being created."""
        def admit(repo):
            idea_id, creative = repo.creative(creative_id)
            creative.post(key, note, expected_version_id)
            repo.creative_save(creative)
            schedule_chat(repo, idea_id, creative)

        intent = ("message", creative_id, note)
        if expected_version_id is not None:
            intent += (expected_version_id,)
        await self.command(key, fingerprint(*intent), admit)

    async def restore(self, key: str, creative_id: str) -> None:
        """Select version one without scheduling external work."""
        def select(repo):
            _, creative = repo.creative(creative_id)
            original = repo.version(creative.original_id, creative.id) if creative.original_id else None
            creative.restore(original)
            repo.creative_save(creative)

        await self.command(key, fingerprint("restore", creative_id), select)

    async def metadata(self, key: str, title: str | None, favorite: bool | None, token: str | None = None) -> None:
        """Change metadata independently of material and authoring."""
        def edit(repo):
            _, creative = repo.creative(key)
            creative.metadata(title, favorite)
            repo.creative_save(creative)

        await self._change(token, fingerprint("metadata", key, title, favorite), edit)

    async def hide(self, kind: str, key: str, token: str | None = None) -> None:
        """Hide this subtree without modifying a sibling or deleting objects."""
        def hide(repo):
            if kind == "idea":
                repo.idea(key)
            else:
                repo.creative(key)
            repo.hide(kind, key)

        await self._change(token, fingerprint("delete", kind, key), hide)

    async def view(self, kind: str, key: str | None = None):
        """Return a consistent, read-only view."""
        return await self.tx.run(lambda r: r.view(kind, key), write=False)

    async def fetch(self, version_id: str, name: str, path: Path) -> str:
        """Fetch only an exact public file listed in a visible version."""
        def lookup(repo):
            version = repo.version(version_id)
            for item in version.result["files"]:
                if item["name"] == name:
                    return item
            raise Missing("Файл не найден.")

        filename(name)
        item = await self.tx.run(lookup, write=False)
        try:
            await offload(self.objects.fetch, item, path)
        except Exception as error:
            raise StorageUnavailable("Не удалось получить проверенный файл из хранилища.") from error
        return item["sha256"]
