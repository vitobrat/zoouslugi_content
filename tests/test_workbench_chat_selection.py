"""Verify creative selection at chat admission and after returning to the original."""

import pytest

from workbench_harness import API, HEADERS, Studio, command, get, message, ready_ideas, uid, wait_for


def _create(client):
    key = command(client, "/generations", {"id": uid(), "text": "Прогулка", "mode": "carousel", "idea_count": 1})
    idea, = ready_ideas(client, key)
    path = f"/ideas/{idea["id"]}"
    command(client, path + "/batches", {"id": uid(), "creative_count": 1})
    cid = get(client, path)["batches"][0]["creatives"][0]["id"]
    route = f"/creatives/{cid}"
    original = wait_for(client, route, lambda c: c["status"] == "ready")
    return path, route, original


@pytest.mark.parametrize("renamed", [False, True])
def test_restore_selects_original_title_and_download_unless_renamed(tmp_path, renamed):
    """Keep the idea tile and the creative page consistent after restore."""
    studio = Studio(tmp_path)
    deliver = studio.executor._material

    def titled(job, session):
        return {**deliver(job, session), "title": "Двор" if job["kind"] == "creative" else "Парк"}

    studio.executor._material = titled
    with studio.open() as client:
        path, route, original = _create(client)
        message(client, original["id"], "Перенеси действие в парк")
        edited = wait_for(client, route, lambda c: len(c["versions"]) == 2)
        assert edited["title"] == "Парк"
        if renamed:
            command(client, route, {"title": "Мой вариант"}, method="PATCH")
        command(client, route + "/restore", {"id": uid()})
        page = get(client, route)
        tile = get(client, path)["batches"][0]["creatives"][0]
        assert page["title"] == tile["title"] == ("Мой вариант" if renamed else "Двор")
        assert page["current_id"] == tile["current_id"] == original["current_id"]
        assert page["versions"] == edited["versions"]
        assert len(studio.executor.calls_of("chat")) == 1


def test_stale_chat_conflict_and_replay_after_restore(tmp_path):
    """Reject the stale intent but replay a committed receipt across changes."""
    studio = Studio(tmp_path)
    with studio.open() as client:
        _, route, original = _create(client)
        endpoint = route + "/messages"
        first = {"id": uid(), "text": "Добавь финал", "expected_version_id": original["current_id"]}
        command(client, endpoint, first)
        edited = wait_for(client, route, lambda c: len(c["versions"]) == 2)
        stale = {"id": uid(), "text": "Замени последнюю строку", "expected_version_id": edited["current_id"]}
        command(client, route + "/restore", {"id": uid()})
        restored = get(client, route)
        for request in (stale, {**first, "expected_version_id": edited["current_id"]}):
            rejected = client.post(API + endpoint, headers=HEADERS, json=request)
            assert rejected.status_code == 409
        assert get(client, route) == restored
        assert len(studio.executor.calls_of("chat")) == 1
        fresh = {**stale, "id": uid(), "expected_version_id": restored["current_id"]}
        command(client, endpoint, fresh)
        done = wait_for(client, route, lambda c: len(c["versions"]) == 3)
        command(client, endpoint, fresh)
        command(client, endpoint, first)
        assert done["versions"][2]["parent_id"] == original["current_id"]
        assert get(client, route) == done
        assert len(studio.executor.calls_of("chat")) == 2
