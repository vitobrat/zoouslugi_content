"""Short claim and completion transactions around an external attempt."""

from dataclasses import replace

from workbench.application.ports import Job, Transactions
from workbench.application.services import schedule_chat
from workbench.domain.model import Invalid, Missing, Version, text


class JobQueue:
    """Durably fence paid work before dispatch and reconcile it without replay."""

    def __init__(self, transactions: Transactions):
        self.tx = transactions

    async def claim(self, kinds: tuple[str, ...]) -> Job | None:
        """Bind the turn's branch and commit before calling Pi."""
        # An empty poll needs no writer reservation. Recheck under the real claim
        # transaction: the user may have hidden a slot since this read.
        if not await self.tx.run(lambda r: r.waiting(kinds) is not None, write=False):
            return None

        def claim(repo):
            job = repo.waiting(kinds)
            if not job:
                return None
            payload = {**job.payload}
            if job.creative_id:
                _, creative = repo.creative(job.creative_id)
                creative.start(job.id)
                epoch, base_id = creative.epoch, creative.current_id
                if job.message_id:
                    epoch, base_id = creative.start_turn(job.message_id)
                    base = repo.version(base_id, creative.id)
                    payload.update(base=base.result, messages=creative.history(job.message_id))
                repo.creative_save(creative)
                job = replace(job, epoch=epoch, base_id=base_id)
            else:
                _, idea = repo.idea(job.idea_id)
                idea.start(job.id)
                repo.idea_save(idea)
            job = replace(job, payload=payload, status="running")
            repo.start(job)
            return job

        return await self.tx.run(claim)

    async def completed(self, key: str, raw: dict) -> None:
        """Publish the complete delivery and release the next waiting turn."""
        def complete(repo):
            job = repo.job(key)
            if job.status != "running":
                return
            try:
                _, idea = repo.idea(job.idea_id)
                creative = repo.creative(job.creative_id)[1] if job.creative_id else None
            except Missing:
                repo.finish(key, "hidden", "", None)
                return
            if not isinstance(raw, dict):
                raise Invalid("Нет подтверждённого результата.")
            session = text(raw.get("session_id"), 512)
            if creative:
                creative.finish(key)
                if job.kind == "chat" and "reply" in raw and not any(k in raw for k in ("files", "source")):
                    creative.reply(job.message_id, text(raw["reply"]))
                else:
                    version = Version.from_delivery(
                        creative.id, job.base_id, creative.version_count + 1, job.payload["mode"], raw,
                    )
                    parent = repo.version(job.base_id, creative.id) if job.base_id is not None else None
                    selected = creative.accept(version, job.epoch, parent)
                    repo.version_add(version)
                    if job.message_id:
                        reply = raw.get("reply") or f"Сохранена версия {version.number}."
                        if not selected:
                            reply = f"Сохранена версия {version.number}. Текущей осталась выбранная вами версия."
                        creative.reply(job.message_id, reply)
                repo.creative_save(creative)
                schedule_chat(repo, job.idea_id, creative)
            else:
                idea.finish(key)
                idea.receive(raw, job.payload["mode"])
                repo.idea_save(idea)
            repo.finish(key, "ready", "", session)

        await self.tx.run(complete)

    @staticmethod
    def _fail(repo, job, reason, session=None):
        if job.status != "running":
            return
        try:
            if job.creative_id:
                _, creative = repo.creative(job.creative_id)
                creative.finish(job.id, reason)
                if job.message_id:
                    creative.message(job.message_id)["status"] = "failed"
                repo.creative_save(creative)
            else:
                _, idea = repo.idea(job.idea_id)
                idea.finish(job.id, reason)
                repo.idea_save(idea)
        except Missing:
            repo.finish(job.id, "hidden", "", session)
            return
        repo.finish(job.id, "failed", reason, session)

    async def failed(self, key: str, reason: str, session: str | None = None) -> None:
        """Record one error without undoing previous published versions."""
        await self.tx.run(lambda r: self._fail(r, r.job(key), reason, session))

    async def recover(self) -> None:
        """Settle only claimed work after exclusive worker ownership is proven."""
        def recover(repo):
            for job in repo.interrupted():
                self._fail(repo, job, "Исполнитель был остановлен. Исход попытки неизвестен. Повторите вручную.")

        await self.tx.run(recover)
