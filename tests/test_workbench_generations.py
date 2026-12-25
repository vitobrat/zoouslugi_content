"""Verify admission, concurrent execution, isolation and frozen idea revisions."""

import hashlib
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from uuid import UUID

from workbench_harness import (
    API, BRIEF, HEADERS, ORIGIN, Studio, batch, command, creatives, download, generation, get,
    ready_ideas, uid, wait_for,
)


def test_codex_selection_is_validated_before_queueing(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        body = {"id": uid(), "mode": "video", "text": BRIEF, "idea_count": 1}
        default = get(client, "/codex-models")["default"]
        assert default == {"model": "gpt-6.3-astra", "thinking": "high"}
        for change in ({"thinking": "off"}, {"model": "other-provider"}, {"thinking": "minimal"}):
            rejected = client.post(API + "/generations", json={**body, **default, **change}, headers=HEADERS)
            assert rejected.status_code == 422
        assert get(client, "/generations") == []
        key = command(client, "/generations", body)
        assert get(client, f"/generations/{key}")["codex"] == default
        ready_ideas(client, key)
        assert studio.executor.calls_of("idea")[0].job["codex"] == default


def test_ten_independent_ideas_and_forty_complete_creatives_under_one_generation(tmp_path):
    studio = Studio(tmp_path)
    runner = studio.executor
    runner.hold.update({"idea", "creative"})
    with studio.open() as client:
        key = generation(client)
        path = f"/generations/{key}"
        calls = runner.barrier("idea", 10)
        assert len({c.job["id"] for c in calls}) == len({c.job["slot"] for c in calls}) == 10
        assert all(c.job["text"] == BRIEF and c.job["mode"] == "carousel" for c in calls)
        with closing(sqlite3.connect(studio.store / "requests.sqlite", timeout=2)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.rollback()
        first = calls[-1]
        first.release()
        partial = wait_for(client, path, lambda g: any(i["status"] == "ready" for i in g["ideas"]))
        assert [i["slot"] for i in partial["ideas"] if i["status"] == "ready"] == [first.job["slot"]]
        assert len(partial["ideas"]) == 10
        assert not runner.calls_of("creative") and not studio.executor.root.exists()
        for call in calls[:-1]:
            call.release()
        ideas = ready_ideas(client, key)
        assert [i["slot"] for i in ideas] == sorted(c.job["slot"] for c in calls)
        assert len({UUID(i["id"]) for i in ideas}) == len({i["title"] for i in ideas}) == 10
        assert all(i["description"] and len(i["steps"]) == 2 for i in ideas)

        seen_ids, seen_versions = set(), set()
        for index, idea in enumerate(ideas):
            bid = batch(client, idea["id"], "Оставь маскота")
            pending = creatives(client, idea["id"], bid)
            current = runner.barrier("creative", 4 * (index + 1))[-4:]
            assert {c.job["slot"] for c in current} == {row["slot"] for row in pending}
            assert len({row["id"] for row in pending}) == len({c.job["id"] for c in current}) == 4
            assert all(c.job["idea"]["title"] == idea["title"] and c.job["note"] == "Оставь маскота" for c in current)
            if index == 0:
                # All four are inside execute; return just one while holding the other three.
                current[-1].release()
                row = next(r for r in pending if r["slot"] == current[-1].job["slot"])
                wait_for(client, f"/creatives/{row["id"]}", lambda c: bool(c["original_id"]))
                assert sum(r["status"] == "ready" for r in creatives(client, idea["id"], bid)) == 1
                current = current[:-1]
            for call in current:
                call.release()
            for row in creatives(client, idea["id"], bid, ready=True):
                result = get(client, f"/creatives/{row["id"]}")
                assert result["idea_id"] == idea["id"] and result["original_id"] == result["current_id"]
                version, = result["versions"]
                assert version["number"] == 1 and version["id"] == result["current_id"]
                assert idea["title"] in version["description"] and version["files"].count("01.png") == 1
                assert f"Вариант {row["slot"]}" in version["description"].splitlines()
                assert download(client, version["id"], "Подпись.txt").decode() == version["description"]
                assert "private/" not in json.dumps(result)
                seen_ids.add(UUID(row["id"]))
                seen_versions.add(UUID(version["id"]))
        assert len(seen_ids) == len(seen_versions) == 40
        assert [g["id"] for g in get(client, "/generations")] == [key]
        assert len(runner.calls_of("idea")) == 10 and len(runner.calls_of("creative")) == 40

        runner.hold.remove("creative")
        more = batch(client, ideas[0]["id"])
        creatives(client, ideas[0]["id"], more, ready=True)
        assert len(get(client, f"/ideas/{ideas[0]["id"]}")["batches"]) == 2
        assert len(get(client, f"/ideas/{ideas[1]["id"]}")["batches"]) == 1
        assert len(get(client, "/generations")) == 1


def test_frozen_upload_and_script_survive_manual_edit_rewrite_and_slot_retry(tmp_path):
    studio = Studio(tmp_path)
    runner = studio.executor
    runner.hold.add("creative")
    key = uid()
    body = {"id": key, "text": BRIEF, "mode": "carousel"}
    upload = b"original asset"
    with studio.open() as client:
        def send(data):
            return client.post(API + "/generations", data=body, files=[("files", ("brand.txt", data))], headers=HEADERS)

        assert send(upload).json() == {"id": key}
        assert send(upload).json() == {"id": key}
        assert send(b"different asset").status_code == 409
        ideas = ready_ideas(client, key)
        original, neighbor, *others = ideas
        assert get(client, f"/generations/{key}")["attachments"] == ["brand.txt"]
        path = f"/ideas/{original["id"]}"
        bid = batch(client, original["id"], "Не убирать маскота")
        calls = runner.barrier("creative", 4)
        manual = {"title": "Другое название", "description": "Уточнение", "steps": ["Обложка", "Финал"]}
        command(client, path, manual, method="PATCH")
        changed = get(client, path)
        assert changed["id"] == original["id"] and changed["revision"] > original["revision"]
        assert all(changed[k] == value for k, value in manual.items())
        command(client, path + "/revisions", {"id": uid(), "note": "Сделай короче"})
        rewritten = wait_for(client, path, lambda i: i["revision"] > changed["revision"])
        assert rewritten["title"] != changed["title"] and rewritten["id"] == original["id"]
        assert runner.calls_of("revise_idea")[0].job["idea"]["steps"] == manual["steps"]
        command(client, f"/ideas/{neighbor["id"]}", method="DELETE")
        survivors = get(client, f"/generations/{key}")["ideas"]
        assert {i["id"] for i in survivors} == {original["id"], *(i["id"] for i in others)}
        assert [i for i in survivors if i["id"] != original["id"]] == others

        for call in calls[:-1]:
            call.release()
        calls[-1].release(fail=True)
        wait_for(client, path, lambda i: sorted(c["status"] for c in i["batches"][0]["creatives"]) ==
                 ["failed", "ready", "ready", "ready"])
        rows = creatives(client, original["id"], bid)
        failed, = (c for c in rows if c["status"] == "failed")
        assert failed["error"] and failed["slot"] == calls[-1].job["slot"]
        before = {c["id"]: get(client, f"/creatives/{c["id"]}") for c in rows if c["status"] == "ready"}
        retry = {"id": uid()}
        route = f"/creatives/{failed["id"]}/retry"
        command(client, route, retry)
        command(client, route, retry)
        retried = runner.barrier("creative", 5)[-1]
        assert retried.job["slot"] == failed["slot"]
        for call in [*calls, retried]:
            assert call.job["text"] == BRIEF and call.job["note"] == "Не убирать маскота"
            assert all(call.job["idea"][k] == original[k] for k in manual)
            descriptor, = call.job["attachments"]
            assert descriptor["name"] == "brand.txt" and descriptor["size"] == len(upload)
            assert descriptor["sha256"] == hashlib.sha256(upload).hexdigest()
            assert studio.objects.path(descriptor["key"]).read_bytes() == upload
        retried.release()
        creatives(client, original["id"], bid, ready=True)
        assert get(client, path)["batches"][0]["revision"] == original["revision"]
        assert before == {cid: get(client, f"/creatives/{cid}") for cid in before}
        assert len(runner.calls_of("creative")) == 5 and len(runner.calls_of("idea")) == 10


def test_lost_response_concurrent_click_and_conflicting_reuse(tmp_path):
    studio = Studio(tmp_path)
    studio.executor.hold.add("creative")
    with studio.open() as client:
        key = generation(client)
        one, two, *_ = ready_ideas(client, key)
        path = f"/ideas/{one["id"]}/batches"
        payload = {"id": uid(), "note": "Оригинал"}
        start = threading.Barrier(2)

        def click():
            start.wait(timeout=5)
            return command(client, path, payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            clicks = [pool.submit(click) for _ in range(2)]
            assert [f.result(timeout=10) for f in clicks] == [payload["id"]] * 2
        for target, body in [(path, {**payload, "note": "Новая команда"}), (f"/ideas/{two["id"]}/batches", payload)]:
            conflict = client.post(API + target, json=body, headers=HEADERS)
            assert conflict.status_code == 409 and conflict.json()["detail"]
        for call in studio.executor.barrier("creative", 4):
            call.release()
        rows = creatives(client, one["id"], payload["id"], ready=True)
        assert len(get(client, f"/ideas/{one["id"]}")["batches"]) == 1
        assert get(client, f"/ideas/{two["id"]}")["batches"] == []

    with studio.open() as client:
        assert command(client, path, payload) == payload["id"]
        assert creatives(client, one["id"], payload["id"]) == rows
        assert len(studio.executor.calls_of("creative")) == 4


def test_selected_counts_bound_dispatch_and_survive_replay_and_deletion(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        body = {"id": uid(), "text": BRIEF, "mode": "video", "idea_count": 1}
        for invalid in [0, 11, 1.5, True]:
            response = client.post(API + "/generations", json={**body, "idea_count": invalid}, headers=HEADERS)
            assert response.status_code == 422
        files = {"files": ("brief.txt", b"brief")}
        for count, status in [(1, 202), (1, 202), (2, 409)]:
            response = client.post(API + "/generations", data={**body, "idea_count": count}, files=files, headers=HEADERS)
            assert response.status_code == status
        idea, = ready_ideas(client, body["id"])
        path = f"/ideas/{idea["id"]}"
        batch_path = path + "/batches"
        for invalid in [0, 5, 1.5, True]:
            response = client.post(API + batch_path, json={"id": uid(), "creative_count": invalid}, headers=HEADERS)
            assert response.status_code == 422
        for count in (1, 3):
            payload = {"id": uid(), "creative_count": count}
            command(client, batch_path, payload)
            command(client, batch_path, payload)
            assert client.post(API + batch_path, json={**payload, "creative_count": 4}, headers=HEADERS).status_code == 409
        batches = wait_for(client, path, lambda i: all(
            c["status"] == "ready" for b in i["batches"] for c in b["creatives"]
        ))["batches"]
        assert [len(b["creatives"]) for b in batches] == [1, 3]
        assert len(studio.executor.calls_of("idea")) == 1
        assert len(studio.executor.calls_of("creative")) == 4
        command(client, path, method="DELETE")
        generation_view = get(client, f"/generations/{body["id"]}")
        assert generation_view["idea_count"] == 1 and not generation_view["ideas"]


def test_http_mutations_require_both_same_origin_and_ui_header(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        key = generation(client)
        idea = ready_ideas(client, key)[0]
        path = f"/ideas/{idea["id"]}"
        for headers in [{"Origin": ORIGIN}, {"Origin": "http://example.test", "X-Pi-UI": "1"}]:
            changes = {"title": "Другое имя", "description": "Описание", "steps": ["Обложка"]}
            for method, route, body in [
                ("POST", path + "/batches", {"id": uid(), "note": ""}),
                ("PATCH", path, changes),
                ("DELETE", path, None),
            ]:
                response = client.request(method, API + route, json=body, headers=headers)
                assert response.status_code == 403 and response.json()["detail"]
        row = get(client, path)
        assert not row["batches"] and row["revision"] == idea["revision"]
        assert not studio.executor.calls_of("creative")
