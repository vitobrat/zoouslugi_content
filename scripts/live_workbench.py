"""Verify an explicitly requested real run, including edits and byte-exact rollback."""

import argparse
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from uuid import uuid4

BRIEF = ("есть раздел специалистов и надо привлечь специалистов для животных, "
         "чтобы они регистрировались и находили клиентов себе")


class LiveCheck:
    """Keep immutable receipts outside the application store; never retry a POST."""

    def __init__(self, base: str, folder: Path, timeout: int):
        self.base = base.rstrip("/")
        self.folder = folder
        self.deadline = time.monotonic() + timeout
        folder.mkdir(parents=True, exist_ok=False)

    def call(self, path: str, body: dict | None = None) -> dict:
        """Send a single command or observational query."""
        request = urllib.request.Request(
            self.base + "/api/v1/" + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Origin": self.base, "Content-Type": "application/json", "X-Pi-UI": "1"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"{request.method} {path}: {error.code} {error.read()[:500]!r}") from error

    def save(self, name: str, data: dict) -> None:
        """Write evidence once; separate invocations always use a fresh folder."""
        with (self.folder / f"{name}.json").open("x") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)

    def watch(self, path: str, observe):
        """Wait for a state transition without submitting another job."""
        previous = None
        while time.monotonic() < self.deadline:
            obj = self.call(path)
            done, label = observe(obj)
            if label != previous:
                print(time.strftime("%H:%M:%S"), path, label, flush=True)
                previous = label
            if done:
                return obj
            time.sleep(2)
        raise TimeoutError(path)

    def files(self, version: dict, label: str) -> dict:
        """Read each downloadable artifact from the API, preserving its exact bytes."""
        folder = self.folder / label
        folder.mkdir()
        hashes = {}
        for name in version["files"]:
            if Path(name).name != name or name in {".", ".."}:
                raise ValueError(name)
            url = f"{self.base}/api/v1/versions/{version['id']}/files/{urllib.parse.quote(name)}"
            with urllib.request.urlopen(url, timeout=120) as reply, (folder / name).open("xb") as dest:
                digest = hashlib.sha256()
                while chunk := reply.read(1024 * 1024):
                    dest.write(chunk)
                    digest.update(chunk)
                hashes[name] = digest.hexdigest()
        return hashes

    def run(self, mode: str) -> None:
        """Exercise ten ideas, four creatives and a correction queued before v1."""
        generation, batch, message = (str(uuid4()) for _ in range(3))
        constraints = ("Карусель из двух карточек с подписью." if mode == "carousel" else
                       "Короткий вертикальный ролик на 5–7 секунд, без диктора, с описанием.")
        text = f"{BRIEF}. {constraints} Используй готовый бренд-кит, новые иллюстрации не заказывай."
        self.save("input", {"id": generation, "batch": batch, "message": message, "mode": mode, "text": text})
        self.call("generations", {"id": generation, "mode": mode, "text": text})

        def all_settled(items):
            statuses = sorted(item["status"] for item in items)
            return bool(items) and all(s in {"ready", "failed"} for s in statuses), str(statuses)

        gen = self.watch(f"generations/{generation}", lambda row: all_settled(row["ideas"]))
        self.save("ideas", gen)
        ideas = [i for i in gen["ideas"] if i["status"] == "ready"]
        if not ideas:
            raise RuntimeError("Ни одна идея не готова. См. ideas.json.")
        idea = ideas[0]["id"]
        self.call(f"ideas/{idea}/batches", {"id": batch, "note": constraints,
                                           "expected_revision": ideas[0]["revision"]})
        row = self.call(f"ideas/{idea}")
        slots = next(b["creatives"] for b in row["batches"] if b["id"] == batch)
        assert len(slots) == 4
        target = slots[1]["id"]
        self.call(f"creatives/{target}/messages", {
            "id": message, "text": "Замени только финальный призыв на «Расскажите о своей услуге».",
        })
        results = self.watch(
            f"ideas/{idea}", lambda r: all_settled(next(b["creatives"] for b in r["batches"] if b["id"] == batch)),
        )
        self.save("results", results)
        actual = []
        for slot in slots:
            detail = self.call(f"creatives/{slot['id']}")
            self.save(f"creative-{slot['slot']}", detail)
            if detail["original_id"]:
                v1 = next(v for v in detail["versions"] if v["id"] == detail["original_id"])
                actual.append(self.files(v1, f"original-{slot['slot']}"))
            else:
                actual.append(None)
        if not actual[1]:
            raise RuntimeError("Не создан оригинал второго исполнения.")
        changed = self.watch(f"creatives/{target}", lambda d: (
            len(d["versions"]) >= 2 or any(m["status"] == "failed" for m in d["messages"]),
            f"versions={len(d['versions'])}, messages={[(m['role'], m['status']) for m in d['messages']]}",
        ))
        self.save("edited", changed)
        assert len(changed["versions"]) >= 2, "Правка не создала версию."
        v2 = next(v for v in changed["versions"] if v["id"] == changed["current_id"])
        hashes = self.files(v2, "corrected")
        assert v2["parent_id"] == changed["original_id"] and hashes != actual[1]
        self.call(f"creatives/{target}/restore", {"id": str(uuid4())})
        restored = self.call(f"creatives/{target}")
        assert restored["current_id"] == restored["original_id"] and len(restored["versions"]) >= 2
        original = next(v for v in restored["versions"] if v["id"] == restored["current_id"])
        assert self.files(original, "restored") == actual[1]
        self.save("proof", {"ready_ideas": len(ideas), "ready_creatives": sum(bool(a) for a in actual),
                            "originals": actual, "corrected": hashes, "rollback": "identical"})
        assert len(ideas) == 10 and all(actual), "Частичное исполнение; см. сохранённые результаты."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--mode", choices=["carousel", "video"], required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--execute", action="store_true", required=True, help="Submit real model jobs.")
    args = parser.parse_args()
    LiveCheck(args.url, args.evidence_dir, args.timeout).run(args.mode)
