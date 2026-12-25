"""Check revision ownership and replay for competing storyboard edits."""

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from workbench_harness import API, HEADERS, Studio, command, get, ready_ideas, uid, wait_for


def _idea(client):
    key = command(client, "/generations", {"id": uid(), "mode": "carousel", "text": "Выбор услуги", "idea_count": 1})
    idea, = ready_ideas(client, key)
    return f"/ideas/{idea["id"]}", idea


@pytest.mark.parametrize("manual_first", [False, True])
def test_only_first_editor_can_update_revision_and_replay_after_restart(tmp_path, manual_first):
    """Keep accepted receipts valid after the revision moves; reject stale commands."""
    studio = Studio(tmp_path)
    with studio.open() as client:
        path, idea = _idea(client)
        edit = ("PATCH", path, {**HEADERS, "Idempotency-Key": uid()}, {
            "title": "Свой заголовок", "description": idea["description"],
            "steps": idea["steps"], "expected_revision": 1,
        })
        revise = ("POST", path + "/revisions", HEADERS, {"id": uid(), "note": "Смени финал", "expected_revision": 1})
        first, stale = (edit, revise) if manual_first else (revise, edit)

        def send(client, request, **changes):
            method, route, headers, body = request
            return client.request(method, API + route, headers=headers, json={**body, **changes})

        for invalid in [True, "1", 0, 1.5]:
            assert send(client, first, expected_revision=invalid).status_code == 422
        ack = send(client, first)
        assert ack.is_success, ack.text
        before = wait_for(client, path, lambda i: i["revision"] == 2)

    with studio.open() as client:
        assert send(client, first).json() == ack.json()
        assert send(client, first, expected_revision=2).status_code == 409
        assert send(client, stale).status_code == 409
        assert get(client, path) == before
        assert len(studio.executor.calls_of("revise_idea")) == int(not manual_first)
        with closing(sqlite3.connect(studio.store / "requests.sqlite")) as db:
            assert db.execute("SELECT COUNT(*) FROM wb_commands").fetchone() == (2,)
            assert db.execute("SELECT COUNT(*) FROM wb_jobs").fetchone() == (1 + int(not manual_first),)
            state = json.loads(db.execute("SELECT state FROM wb_ideas").fetchone()[0])
            assert [r["title"] for r in state["revisions"]] == [idea["title"], before["title"]]


def test_simultaneous_drafts_and_identical_retries(tmp_path):
    """Commit one draft, replay it once and leave the other draft uncommitted."""
    with Studio(tmp_path).open() as client:
        path, idea = _idea(client)
        keys = [uid(), uid()]
        barrier = threading.Barrier(4, timeout=5)

        def save(index):
            barrier.wait()
            return client.patch(API + path, headers={**HEADERS, "Idempotency-Key": keys[index]}, json={
                "title": f"Правка {index}", "description": idea["description"],
                "steps": idea["steps"], "expected_revision": 1,
            }).status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            codes = list(pool.map(save, [0, 1, 0, 1], timeout=10))
        assert codes in ([200, 409, 200, 409], [409, 200, 409, 200])
        current = get(client, path)
        assert (current["revision"], current["title"]) == (2, f"Правка {codes.index(200)}")
