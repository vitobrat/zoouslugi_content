"""Verify branch and revision fences across distinct admission and execution times."""

import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from main import create_app
from workbench_harness import (
    API, HEADERS, ORIGIN, Studio, batch, command, creatives, generation, get, message, ready_ideas, uid, wait_for,
)


def test_queued_turns_continue_the_old_branch_without_undoing_restore(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]["id"]
        cid = creatives(client, idea, batch(client, idea), ready=True)[0]["id"]
        path = f"/creatives/{cid}"
        message(client, cid, "Заголовок второй версии")
        edited = wait_for(client, path, lambda c: len(c["versions"]) == 2)
        original = edited["original_id"]

    # Admit all turns without a worker, so even the first claim is strictly after restore.
    web = create_app(store=studio.store, objects=studio.objects, author=studio)
    with TestClient(web, base_url=ORIGIN) as client:
        first_edit = message(client, cid, "Старая ветка: изменить обложку")
        question = message(client, cid, "Какая теперь обложка?")
        next_edit = message(client, cid, "Старая ветка: изменить финал")
        command(client, path + "/restore", {"id": uid()})
        new_edit = message(client, cid, "Новая ветка: изменить подпись")
        state = get(client, path)
        assert state["current_id"] == original
        assert [m["id"] for m in state["messages"] if m["status"] == "queued"] == [
            first_edit, question, next_edit, new_edit,
        ]

    studio.executor.hold.add("chat")
    with studio.open() as client:
        for index, parent_number in enumerate((2, 3, 3, 1), start=2):
            call = studio.executor.barrier("chat", index)[-1]
            state = get(client, path)
            assert state["current_id"] == original
            base = next(v for v in state["versions"] if v["number"] == parent_number)
            assert call.job["base"]["description"] == base["description"]
            call.release()
        done = wait_for(client, path, lambda c: c["status"] == "ready" and len(c["versions"]) == 5)
        v1, v2, v3, v4, v5 = done["versions"]
        assert [v["parent_id"] for v in (v3, v4, v5)] == [v2["id"], v3["id"], v1["id"]]
        assert done["current_id"] == v5["id"] and all(m["status"] == "ready" for m in done["messages"])


def test_batch_requires_shown_revision_but_replays_exact_accepted_command(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]
        path = f"/ideas/{idea["id"]}"
        order = path + "/batches"
        accepted = {"id": uid(), "expected_revision": idea["revision"], "note": "Сохранить обложку"}
        command(client, order, accepted)
        command(client, path, {"title": "Другая подача", "description": idea["description"],
                               "steps": idea["steps"]}, method="PATCH")
        current = get(client, path)["revision"]
        assert current == idea["revision"] + 1
        assert command(client, order, accepted) == accepted["id"]
        for rejected in ({**accepted, "id": uid()}, {**accepted, "expected_revision": current}):
            response = client.post(API + order, json=rejected, headers=HEADERS)
            assert response.status_code == 409, response.text
        with closing(sqlite3.connect(studio.store / "requests.sqlite")) as db:
            assert db.execute("SELECT COUNT(*) FROM wb_jobs WHERE kind = ?", ("creative",)).fetchone() == (4,)
        legacy = batch(client, idea["id"])
        assert [(b["id"], b["revision"]) for b in get(client, path)["batches"]] == [
            (accepted["id"], idea["revision"]), (legacy, current),
        ]
