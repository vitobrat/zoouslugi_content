"""Verify retry boundaries, crash-time SQLite snapshots and legacy migration."""

import json
import shutil
import sqlite3
from contextlib import closing

from alembic import command as migrations
from alembic.config import Config

from main import ROOT
from workbench_harness import (
    API, BRIEF, HEADERS, Studio, archive, batch, command, creatives, download,
    generation, get, message, ready_ideas, uid, wait_for,
)


def backup_database(source, destination):
    """Capture committed rows including WAL pages, without shutdown cleanup."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source)) as live, closing(sqlite3.connect(destination)) as copy:
        live.backup(copy)


def test_partial_idea_retry_is_addressed_and_idempotent_even_after_completion(tmp_path):
    studio = Studio(tmp_path)
    runner = studio.executor
    runner.hold.add("idea")
    with studio.open() as client:
        key = generation(client)
        path = f"/generations/{key}"
        calls = runner.barrier("idea", 10)
        for call in calls[1:]:
            call.release()
        calls[0].release(fail=True)
        data = wait_for(client, path, lambda g: g["status"] == "partial" and all(
            i["status"] in {"ready", "failed"} for i in g["ideas"]
        ))
        failed, = (i for i in data["ideas"] if i["status"] == "failed")
        others = [i for i in data["ideas"] if i["status"] == "ready"]
        assert len(others) == 9 and failed["error"] and failed["slot"] == calls[0].job["slot"]
        retry = {"id": uid()}
        route = f"/ideas/{failed["id"]}/retry"
        command(client, route, retry)
        retried = runner.barrier("idea", 11)[-1]
        command(client, route, retry)
        assert retried.job["slot"] == failed["slot"]
        retried.release()
        result = ready_ideas(client, key)
        command(client, route, retry)
        assert len(result) == 10 and [i for i in result if i["id"] != failed["id"]] == others
        assert all(i["status"] == "ready" for i in result)
        assert get(client, f"/ideas/{failed["id"]}")["title"]
        assert len(runner.calls_of("idea")) == 11 and not runner.calls_of("creative")


def test_crash_snapshot_does_not_repeat_unknown_work_and_preserves_pending_message(tmp_path):
    first = Studio(tmp_path / "live")
    recovered = Studio(tmp_path / "restarted")
    first.executor.hold.add("creative")
    with first.open() as client:
        key = generation(client)
        idea = ready_ideas(client, key)[0]["id"]
        bid = batch(client, idea, "Исходное замечание")
        rows = creatives(client, idea, bid)
        last = rows[-1]
        cid = last["id"]
        path = f"/creatives/{cid}"
        calls = first.executor.barrier("creative", 4)
        for call in calls:
            if call.job["slot"] != last["slot"]:
                call.release()
        siblings = {}
        for row in rows[:-1]:
            siblings[row["id"]] = wait_for(client, f"/creatives/{row["id"]}", lambda c: c["status"] == "ready")
        note = "После готовности замени заголовок"
        mid = message(client, cid, note)
        assert get(client, path)["current_id"] is None

        # Snapshot before closing lifespan so graceful cleanup cannot conceal broken recovery.
        backup_database(first.store / "requests.sqlite", recovered.store / "requests.sqlite")
        shutil.copytree(first.objects.root, recovered.objects.root)
        for call in calls:
            if call.job["slot"] == last["slot"]:
                call.release(fail=True)

    with recovered.open() as client:
        interrupted = wait_for(client, path, lambda c: c["status"] == "failed")
        assert interrupted["error"] and not interrupted["versions"] and interrupted["original_id"] is None
        assert any(m["id"] == mid and m["text"] == note for m in interrupted["messages"])
        assert not recovered.executor.calls
        command(client, "/generations", {"id": key, "text": BRIEF, "mode": "carousel"})
        command(client, f"/ideas/{idea}/batches", {"id": bid, "note": "Исходное замечание"})
        assert not recovered.executor.calls
        assert all(get(client, f"/creatives/{k}") == state for k, state in siblings.items())

        recovered.executor.hold.add("chat")
        retry = {"id": uid()}
        command(client, path + "/retry", retry)
        chat, = recovered.executor.barrier("chat", 1)
        state = get(client, path)
        original, = state["versions"]
        assert state["original_id"] == state["current_id"] == original["id"]
        assert note not in original["description"] and "Исходное замечание" in original["description"]
        assert chat.job["base"]["description"] == original["description"] and chat.job["note"] == note
        chat.release()
        edited = wait_for(client, path, lambda c: len(c["versions"]) == 2)
        command(client, path + "/retry", retry)
        assert edited["current_id"] != original["id"] and any(note in v["description"] for v in edited["versions"])
        assert [c.job["kind"] for c in recovered.executor.calls] == ["creative", "chat"]
        assert all(get(client, f"/creatives/{k}") == state for k, state in siblings.items())
        one = next(iter(siblings.values()))["versions"][0]
        assert download(client, one["id"], "Подпись.txt").decode() == one["description"]


def test_fresh_event_loop_on_same_store_keeps_history_and_accepts_new_jobs(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        key = generation(client)
        original_ideas = ready_ideas(client, key)
        first_loop = studio.executor.calls[0].loop
    with studio.open() as client:
        assert ready_ideas(client, key) == original_ideas
        command(client, "/generations", {"id": key, "mode": "carousel", "text": BRIEF})
        second = generation(client, mode="video", text="Отдельный бриф")
        assert len(ready_ideas(client, second)) == 10
        assert first_loop is not studio.executor.calls[-1].loop
        assert len(studio.executor.calls_of("idea")) == 20
        assert [g["id"] for g in get(client, "/generations")] == [second, key]


def test_migration_of_0002_copy_keeps_legacy_urls_and_exact_download(tmp_path):
    studio = Studio(tmp_path)
    legacy = tmp_path / "pre-workbench"
    legacy.mkdir()
    db = legacy / "requests.sqlite"
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    migrations.upgrade(config, "0002_carousel_format")
    key = uid()
    output = legacy / key / "output"
    output.mkdir(parents=True)
    caption = "Сохранённое описание до миграции"
    package = archive({"Подпись.txt": caption.encode()})
    (output / "Подпись.txt").write_text(caption, encoding="utf-8")
    (output / "Материалы.zip").write_bytes(package)
    with closing(sqlite3.connect(db)) as old:
        old.execute(
            "INSERT INTO content_requests (id, text, mode, attachments, started, finished, status, answer, files)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, "Старый бриф", "auto", "[]", 1600000000, 1600000042, "done", "Готово",
             json.dumps(["Подпись.txt", "Материалы.zip"])),
        )
        old.commit()
    shutil.copytree(legacy, studio.store)
    with studio.open() as client:
        assert get(client, "/generations") == []
        assert [row["id"] for row in get(client, "/requests")] == [key]
        state = get(client, f"/requests/{key}")
        assert state["caption"] == caption and state["status"] == "done"
        old_file = client.get(f"{API}/requests/{key}/files/Материалы.zip")
        assert old_file.status_code == 200 and old_file.content == package
        assert client.get(f"{API}/generations/{key}").status_code == 404
        assert not studio.executor.calls and not studio.legacy_calls
    with closing(sqlite3.connect(studio.store / "requests.sqlite")) as migrated:
        assert migrated.execute("SELECT version_num FROM alembic_version").fetchone()[0] != "0002_carousel_format"


def test_reused_message_id_never_applies_a_different_edit_or_moves_between_creatives(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]["id"]
        a, b, *_ = creatives(client, idea, batch(client, idea), ready=True)
        cid = a["id"]
        text = "Поменяй обложку"
        mid = message(client, cid, text)
        wait_for(client, f"/creatives/{cid}", lambda c: len(c["versions"]) == 2)
        message(client, cid, text, mid)
        for target, wrong_text in [(cid, "Другая правка"), (b["id"], text)]:
            response = client.post(f"{API}/creatives/{target}/messages",
                                   json={"id": mid, "text": wrong_text}, headers=HEADERS)
            assert response.status_code == 409 and response.json()["detail"]
        state = get(client, f"/creatives/{cid}")
        assert len(state["versions"]) == 2 and sum(m["id"] == mid for m in state["messages"]) == 1
        other = get(client, f"/creatives/{b["id"]}")
        assert len(other["versions"]) == 1 and not other["messages"]
        assert len(studio.executor.calls_of("chat")) == 1
