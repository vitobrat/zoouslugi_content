"""Idea revisions, independent execution slots and creative version selection."""

import re
from dataclasses import dataclass, field
from pathlib import PurePath
from uuid import uuid4


MAX_IDEAS = 10
MAX_CREATIVES = 4

# Public authoring choices for the pinned Pi openai-codex provider.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
CODEX_MODELS = {
    "gpt-6.3-astra": EFFORTS,
    "gpt-6.2-astra": EFFORTS,
    "gpt-6.2-sol": EFFORTS,
    "gpt-6.1-sol": EFFORTS,
    "gpt-6.1-terra": ("off", *EFFORTS),
    "gpt-6-astra": EFFORTS,
    "gpt-6-sol": ("off", *EFFORTS),
    "gpt-6-luna": ("off", *EFFORTS),
    "gpt-5.6-sol": EFFORTS,
    "gpt-5.6-luna": EFFORTS,
    "gpt-5.6-terra": EFFORTS,
}


class Invalid(ValueError):
    """The proposed content does not meet the workbench contract."""


class Conflict(Invalid):
    """The command is incompatible with the current state."""


class Missing(Invalid):
    """The requested resource is absent or hidden."""


def new_id() -> str:
    """Allocate a permanent entity or attempt identifier."""
    return str(uuid4())


def slots(count: int, maximum: int) -> range:
    """Allocate one independent slot per requested result."""
    if type(count) is not int or not 1 <= count <= maximum:
        raise Invalid(f"Выберите целое число от 1 до {maximum}.")
    return range(1, count + 1)


def text(value: object, limit: int = 32000) -> str:
    """Require non-empty, bounded human-readable content."""
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Invalid("Текст отсутствует или слишком длинный.")
    return value.strip()


def filename(value: object) -> str:
    """Require a single portable filename."""
    name = text(value, 255)
    if (
        name.startswith(".") or "\\" in name or "/" in name
        or not name.isprintable() or name != value
    ):
        raise Invalid("Недопустимое имя файла.")
    return name


def descriptor(value: object) -> dict:
    """Validate an immutable, verified object receipt."""
    if not isinstance(value, dict):
        raise Invalid("Нет квитанции файла.")
    name = filename(value.get("name"))
    key = text(value.get("key"), 1024)
    size = value.get("size")
    digest = value.get("sha256")
    if (
        type(size) is not int or size < 0 or not isinstance(digest, str)
        or not re.fullmatch("[0-9a-f]{64}", digest)
    ):
        raise Invalid("Нет размера или контрольной суммы файла.")
    return {"name": name, "key": key, "size": size, "sha256": digest}


@dataclass(frozen=True, slots=True)
class Draft:
    """The ordered storyboard of one idea revision."""

    title: str
    description: str
    steps: tuple[str, ...]

    @staticmethod
    def step_limit(mode: str) -> int:
        """Return the largest storyboard the selected format can produce."""
        if mode == "carousel":
            return 48
        if mode == "video":
            return 100
        raise Invalid("Неизвестный формат сценария.")

    @classmethod
    def parse(cls, raw: dict, mode: str) -> "Draft":
        """Validate both manually edited and machine-authored ideas."""
        steps = raw.get("steps")
        limit = cls.step_limit(mode)
        if not isinstance(steps, (list, tuple)) or not 1 <= len(steps) <= limit:
            raise Invalid(f"Для выбранного формата нужен сценарий от 1 до {limit} пунктов.")
        return cls(text(raw.get("title"), 512), text(raw.get("description")), tuple(text(s) for s in steps))

    def snapshot(self) -> dict:
        """Freeze only the editorial content for the selected batch."""
        return {"title": self.title, "description": self.description, "steps": list(self.steps)}


@dataclass(frozen=True, slots=True)
class CodexSelection:
    """Keep the same supported author and effort throughout a brief."""

    model: str = "gpt-6.3-astra"
    thinking: str = "high"

    def __post_init__(self) -> None:
        if self.thinking not in CODEX_MODELS.get(self.model, ()):
            raise Invalid("Выберите доступную модель Codex и подходящий уровень рассуждения.")


DEFAULT_CODEX = CodexSelection()
LEGACY_CODEX = CodexSelection("gpt-6.2-astra", "high")


@dataclass(frozen=True, slots=True)
class Generation:
    """A brief for independent idea slots."""

    id: str
    mode: str
    text: str
    attachments: list
    codex: CodexSelection = DEFAULT_CODEX

    def __post_init__(self) -> None:
        if self.mode not in {"carousel", "video"}:
            raise Invalid("Выберите формат карусели или видео.")
        text(self.text)
        if len(self.attachments) > 8 or sum(descriptor(f)["size"] for f in self.attachments) > 32 << 20:
            raise Invalid("Можно приложить до восьми файлов общим размером до 32 МиБ.")

    def slots(self, count: int = MAX_IDEAS) -> range:
        """Allocate the requested idea lineup once."""
        return slots(count, MAX_IDEAS)

    @staticmethod
    def status(states: list[str]) -> str:
        """Describe progress across the surviving idea slots."""
        if not states:
            return "ready"
        distinct = set(states)
        if len(distinct) == 1:
            return states[0]
        if distinct & {"queued", "running"}:
            return "running"
        return "partial"


@dataclass(kw_only=True)
class Slot:
    """An independent attempt owner with an explicit retry boundary."""

    id: str
    slot: int
    status: str = "queued"
    error: str = ""
    attempt: str | None = None
    direction: str = ""
    planning_count: int = 0

    def queue(self) -> str:
        """Bind a fresh attempt, fencing all previous completions."""
        if self.attempt and self.status in {"running", "queued"}:
            raise Conflict("Уже есть незавершённое задание.")
        self.attempt, self.status, self.error = new_id(), "queued", ""
        return self.attempt

    def start(self, attempt: str) -> None:
        """Claim only the currently admitted attempt."""
        if self.attempt != attempt or self.status != "queued":
            raise Conflict("Задание уже недействительно.")
        self.status = "running"

    def finish(self, attempt: str, error: str = "") -> None:
        """Only the running owner may settle this slot."""
        if self.attempt != attempt or self.status != "running":
            raise Conflict("Задание больше не владеет результатом.")
        self.status, self.error = ("failed" if error else "ready"), error

    def require_retry(self) -> None:
        """Permit only explicit replacement of a failed attempt."""
        if self.status != "failed" or not self.attempt:
            raise Conflict("Повтор доступен только для неудавшейся попытки.")


    def accept_directions(self, raw: object) -> list[str]:
        """Validate the entire requested lineup before releasing any author."""
        if not self.planning_count or not isinstance(raw, list) or len(raw) != self.planning_count:
            raise Invalid("Планировщик не вернул подсказку для каждой заказанной позиции.")
        directions = [text(value, 1200) for value in raw]
        if len({" ".join(value.casefold().split()) for value in directions}) != len(directions):
            raise Invalid("Планировщик повторил одну и ту же подсказку.")
        self.planning_count = 0
        return directions


@dataclass(kw_only=True)
class Idea(Slot):
    """An editable, append-only series of storyboards under one identity."""

    revisions: list[dict] = field(default_factory=list)
    last_result: dict | None = None
    plan_visuals: bool = False
    original_reference: dict | None = None

    @property
    def needs_visual_plan(self) -> bool:
        """Honor the explicit choice and earlier briefs with planned directions."""
        return self.plan_visuals or bool(self.direction)

    def receive(self, result: dict, mode: str) -> None:
        """Append a completed Pi revision and retain its exact private receipt."""
        draft = Draft.parse(result, mode).snapshot()
        text(result.get("session_id"), 512)
        if not self.revisions:
            self.original_reference = result.get("original_reference")
        self.revisions.append(draft)
        self.last_result = result

    def selected(self, expected_revision: int | None = None) -> dict:
        """Return the snapshot eligible for production."""
        if expected_revision is not None and expected_revision != len(self.revisions):
            raise Conflict("Редакция идеи изменилась. Откройте актуальный черновик и сверьте правку.")
        if not self.revisions or self.status in {"queued", "running"}:
            raise Conflict("Дождитесь готовой редакции идеи.")
        return self.revisions[-1]

    def edit(self, draft: Draft, expected_revision: int | None = None) -> None:
        """Append a manual revision without changing previous commissions."""
        previous = self.selected(expected_revision)
        if previous != draft.snapshot():
            self.revisions.append(draft.snapshot())
        self.status, self.error = "ready", ""

    def commission(self, expected_revision: int | None, mode: str, count: int = MAX_CREATIVES) -> tuple[int, dict, range]:
        """Freeze one revision for the requested executions."""
        revision = len(self.revisions)
        if expected_revision is not None and revision != expected_revision:
            raise Conflict("Редакция идеи изменилась. Обновите черновик перед заказом креативов.")
        return revision, Draft.parse(self.selected(), mode).snapshot(), slots(count, MAX_CREATIVES)


@dataclass(frozen=True, slots=True)
class Version:
    """An immutable material revision belonging to exactly one creative."""

    id: str
    creative_id: str
    parent_id: str | None
    number: int
    result: dict

    @classmethod
    def from_delivery(cls, creative_id: str, parent: str | None, number: int, mode: str, raw: dict) -> "Version":
        """Accept complete deliverables only; the executor verifies their bytes."""
        files = raw.get("files")
        if not isinstance(files, list) or not files:
            raise Invalid("Исполнитель не сохранил готовые файлы.")
        files = [descriptor(item) for item in files]
        names = {item["name"] for item in files}
        suffixes = {PurePath(name).suffix.lower() for name in names}
        required = {".mp4"} if mode == "video" else {".png", ".zip"}
        if (
            len(names) != len(files) or not required <= suffixes
            or suffixes - {".mp4", ".png", ".txt", ".zip", ".md"}
            or any(not item["size"] for item in files)
        ):
            raise Invalid("Неполный комплект, недопустимые или повторяющиеся файлы.")
        source = descriptor(raw.get("source"))
        if not source["size"] or source["key"] in {item["key"] for item in files}:
            raise Invalid("Редактируемые исходники не сохранены отдельно.")
        result = {**raw, "title": text(raw.get("title"), 512), "description": text(raw.get("description")),
                  "session_id": text(raw.get("session_id"), 512), "files": files, "source": source}
        return cls(new_id(), creative_id, parent, number, result)


@dataclass(kw_only=True)
class Creative(Slot):
    """One execution, its original, active branch, and ordered conversation."""

    title: str
    renamed: bool = False
    favorite: bool = False
    original_id: str | None = None
    current_id: str | None = None
    epoch: int = 0
    version_count: int = 0
    messages: list[dict] = field(default_factory=list)
    turn_bases: dict[str, tuple[int, str | None]] = field(default_factory=dict)

    def restore(self, original: Version | None) -> None:
        """Select the original without moving any admitted turns to its branch."""
        if original is None:
            raise Conflict("Оригинал ещё не готов.")
        if original.id != self.original_id or original.creative_id != self.id:
            raise Conflict("Версия не является оригиналом этого креатива.")
        # Older persisted turns have no branch binding. Pin them before switching.
        for turn in self.messages:
            if turn["role"] == "user" and turn["status"] != "ready":
                self.turn_bases.setdefault(turn["id"], (self.epoch, self.current_id))
        self.current_id = self.original_id
        if not self.renamed:
            self.title = original.result["title"]
        self.epoch += 1

    def accept(self, version: Version, epoch: int, parent: Version | None) -> bool:
        """Retain a late branch without overriding a newer user selection."""
        if version.creative_id != self.id or version.number != self.version_count + 1:
            raise Conflict("Версия не принадлежит этому креативу.")
        if parent and (parent.creative_id != self.id or parent.id != version.parent_id):
            raise Conflict("Основа правки принадлежит другому результату.")
        if (parent is None) != (version.parent_id is None):
            raise Conflict("Не найдена зафиксированная основа правки.")
        if self.original_id is None:
            if version.parent_id is not None:
                raise Conflict("У оригинала не может быть родителя.")
            self.original_id = version.id
        elif version.parent_id is None or (epoch == self.epoch and version.parent_id != self.current_id):
            raise Conflict("Основа правки больше не актуальна.")
        self.version_count = version.number
        # Buffered turns compose in arrival order, even after their branch is no longer selected.
        for key, (turn_epoch, _) in self.turn_bases.items():
            if turn_epoch == epoch:
                self.turn_bases[key] = (epoch, version.id)
        if self.epoch != epoch:
            return False
        self.current_id = version.id
        if not self.renamed:
            self.title = version.result["title"]
        return True

    def post(self, key: str, note: str, expected_version_id: str | None = None) -> None:
        """Save user intent even when the original has not been produced."""
        if expected_version_id is not None and expected_version_id != self.current_id:
            raise Conflict("Текущая версия изменилась. Сверьте результат и отправьте сообщение ещё раз.")
        self.messages.append({"id": key, "role": "user", "text": text(note), "status": "queued"})
        self.turn_bases[key] = (self.epoch, self.current_id)

    def start_turn(self, key: str) -> tuple[int, str]:
        """Claim the next turn against its own branch's latest successful material."""
        turn = self.message(key)
        epoch, base = self.turn_bases.setdefault(key, (self.epoch, self.current_id))
        if base is None or turn["status"] != "queued":
            raise Conflict("Сообщение ещё не готово к обработке.")
        turn["status"] = "running"
        return epoch, base

    def pending(self) -> dict | None:
        """Do not overtake failed or active turns."""
        if not self.current_id or self.status != "ready":
            return None
        return next((m for m in self.messages if m["role"] == "user" and m["status"] == "queued"), None)

    def history(self, until: str) -> list:
        """Expose only completed preceding turns, never later queued requests."""
        ready = []
        for m in self.messages:
            if m["id"] == until:
                break
            if m["status"] == "ready":
                ready.append({"role": m["role"], "text": m["text"]})
        return ready

    def message(self, key: str) -> dict:
        """Resolve the user turn only inside its owning creative."""
        for message in self.messages:
            if message["id"] == key and message["role"] == "user":
                return message
        raise Missing("Сообщение не найдено.")

    def reply(self, key: str, content: str) -> None:
        """Persist the answer adjacent to its turn, including buffered turns."""
        message = self.message(key)
        message["status"] = "ready"
        self.turn_bases.pop(key, None)
        self.messages.insert(self.messages.index(message) + 1, {
            "id": new_id(), "role": "assistant", "text": text(content), "status": "ready",
        })

    def metadata(self, title: str | None, favorite: bool | None) -> None:
        """Keep a user rename stable across subsequent authoring."""
        if title is not None:
            self.title, self.renamed = text(title, 512), True
        if favorite is not None:
            self.favorite = favorite
