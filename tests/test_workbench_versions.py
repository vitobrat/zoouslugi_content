"""Verify durable chat, version ancestry, media downloads and stale completions."""

import shutil
from io import BytesIO
from zipfile import ZipFile

from workbench_harness import (
    API, Studio, batch, command, creatives, download, generation, get, message,
    ready_ideas, uid, video_bytes, wait_for,
)


def version_count(client, path, count):
    return wait_for(client, path, lambda c: len(c["versions"]) == count)


def select(state, version_id):
    return next(v for v in state["versions"] if v["id"] == version_id)


def test_queued_message_does_not_change_original_and_question_does_not_edit(tmp_path):
    studio = Studio(tmp_path)
    runner = studio.executor
    runner.hold.update({"creative", "chat"})
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]["id"]
        bid = batch(client, idea, "Оставь маскота")
        rows = creatives(client, idea, bid)
        target = rows[1]
        cid = target["id"]
        path = f"/creatives/{cid}"
        calls = runner.barrier("creative", 4)
        edit = "Замени заголовок обложки"
        mid = message(client, cid, edit)
        message(client, cid, edit, mid)
        state = get(client, path)
        assert [(m["id"], m["text"]) for m in state["messages"] if m["role"] == "user"] == [(mid, edit)]
        assert state["original_id"] is None and not state["versions"] and not runner.calls_of("chat")
        for call in calls:
            call.release()
        chat, = runner.barrier("chat", 1)
        state = version_count(client, path, 1)
        v1 = select(state, state["original_id"])
        assert state["current_id"] == v1["id"] and v1["parent_id"] is None
        assert "Оставь маскота" in v1["description"] and edit not in v1["description"]
        assert chat.job["base"]["description"] == v1["description"] and chat.job["note"] == edit
        exported = {name: download(client, v1["id"], name) for name in v1["files"]}
        assert [name for name in exported if name.endswith(".png")] == ["01.png", "02.png"]
        with ZipFile(BytesIO(exported["Материалы.zip"])) as package:
            assert package.namelist() == ["01.png", "02.png", "Подпись.txt"]
            assert all(package.read(name) == exported[name] for name in package.namelist())
            assert package.read("Подпись.txt").decode() == v1["description"]

        # A question arriving during this edit must see the newly committed material.
        question = "Какой заголовок?"
        qid = message(client, cid, question)
        chat.release()
        question_call = runner.barrier("chat", 2)[1]
        assert edit in [m["text"] for m in question_call.job["messages"] if m["role"] == "user"]
        state = version_count(client, path, 2)
        v2 = select(state, state["current_id"])
        assert v2["parent_id"] == v1["id"] and v2["number"] == 2 and edit in v2["description"]
        assert question_call.job["base"]["description"] == v2["description"]
        question_call.release()
        reply = f"Ответ: {question}"
        state = wait_for(client, path, lambda c: any(m["text"] == reply for m in c["messages"]))
        assert len(state["versions"]) == 2 and state["current_id"] == v2["id"]
        assert [m["id"] for m in state["messages"] if m["role"] == "user"] == [mid, qid]
        assert any(m["role"] == "assistant" and m["text"] == reply for m in state["messages"])
        assert download(client, v2["id"], "Подпись.txt").decode() == v2["description"]
        for row in rows:
            if row["id"] != cid:
                sibling = version_count(client, f"/creatives/{row["id"]}", 1)
                assert not sibling["messages"]

        command(client, path, {"title": "Выбранный вариант", "favorite": True}, method="PATCH")
        changed = get(client, path)
        assert changed["favorite"] and changed["title"] == "Выбранный вариант"
        assert changed["versions"] == state["versions"]
        calls_before = len(runner.calls)
        restore = {"id": uid()}
        command(client, path + "/restore", restore)
        restored = get(client, path)
        assert restored["current_id"] == restored["original_id"] == v1["id"]
        assert restored["versions"] == changed["versions"] and restored["messages"] == changed["messages"]
        assert {n: download(client, restored["current_id"], n) for n in exported} == exported
        assert len(runner.calls) == calls_before

        # No local attempt (including the original's editable file) survives this point.
        shutil.rmtree(runner.root)
        message(client, cid, "Добавь финальную карточку")
        third = runner.barrier("chat", 3)[2]
        assert third.job["base"]["description"] == v1["description"]
        third.release()
        state = version_count(client, path, 3)
        v3 = select(state, state["current_id"])
        assert v3["parent_id"] == v1["id"] and v3["number"] == 3
        assert "Оставь маскота" in v3["description"] and edit not in v3["description"]
        assert "Добавь финальную карточку" in v3["description"]
        assert download(client, v2["id"], "Подпись.txt").decode() == v2["description"]
        command(client, path + "/restore", restore)
        assert get(client, path)["current_id"] == v3["id"]
        assert len(runner.calls_of("chat")) == 3


def test_restore_wins_over_an_already_dispatched_edit(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]["id"]
        cid = creatives(client, idea, batch(client, idea), ready=True)[0]["id"]
        path = f"/creatives/{cid}"
        message(client, cid, "Первая правка")
        state = version_count(client, path, 2)
        original, edited = state["original_id"], state["current_id"]
        assert original != edited
        runner = studio.executor
        runner.hold.add("chat")
        message(client, cid, "Медленная правка")
        slow = runner.barrier("chat", 2)[-1]
        assert slow.job["base"]["description"] == select(state, edited)["description"]
        command(client, path + "/restore", {"id": uid()})
        assert get(client, path)["current_id"] == original
        runner.hold.remove("chat")
        slow.release()
        # A serial follow-up reply is a persisted fence after handling the late result.
        question = "Какой вариант выбран?"
        message(client, cid, question)
        state = wait_for(client, path, lambda c: any(m["text"] == f"Ответ: {question}" for m in c["messages"]))
        assert state["current_id"] == original and select(state, edited)["number"] == 2
        assert runner.calls_of("chat")[-1].job["base"]["description"] == select(state, original)["description"]
        assert len(runner.calls_of("chat")) == 3


def test_partial_object_upload_does_not_publish_incomplete_edit(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]["id"]
        cid = creatives(client, idea, batch(client, idea), ready=True)[0]["id"]
        path = f"/creatives/{cid}"
        before = get(client, path)
        original = before["original_id"]
        package = download(client, original, "Материалы.zip")
        studio.objects.reject_source = True
        mid = message(client, cid, "Правка при недоступном хранилище")
        # The package upload succeeds; only the final source upload fails.
        failed = wait_for(client, path, lambda c: c.get("error") or c["status"] == "failed" or
                          any(m["id"] == mid and m["status"] == "failed" for m in c["messages"]))
        assert failed["versions"] == before["versions"] and failed["current_id"] == original
        assert any(m["id"] == mid for m in failed["messages"])
        assert download(client, original, "Материалы.zip") == package
        rejected, = studio.objects.rejected_keys
        missing_source = studio.objects.path(rejected)
        assert not missing_source.exists() and missing_source.with_name("Материалы.zip").is_file()
    with studio.open() as client:
        assert get(client, path)["current_id"] == original
        assert len(studio.executor.calls_of("chat")) == 1
        assert download(client, original, "Материалы.zip") == package
        studio.objects.reject_source = False
        retry = {"id": uid()}
        command(client, path + "/retry", retry)
        command(client, path + "/retry", retry)
        edited = version_count(client, path, 2)
        assert select(edited, edited["current_id"])["parent_id"] == original
        retried = studio.executor.calls_of("chat")[-1].job
        assert retried["retry_attempt_id"] == retried["id"] and retried["retry_diagnostic"]
        assert sum(m["id"] == mid for m in edited["messages"]) == 1
        assert len(studio.executor.calls_of("chat")) == 2 and len(studio.executor.calls_of("creative")) == 4


def test_delete_during_original_does_not_resurrect_row_or_hide_siblings(tmp_path):
    studio = Studio(tmp_path)
    studio.executor.hold.add("creative")
    with studio.open() as client:
        idea = ready_ideas(client, generation(client))[0]["id"]
        bid = batch(client, idea)
        rows = creatives(client, idea, bid)
        calls = studio.executor.barrier("creative", 4)
        cid = rows[0]["id"]
        command(client, f"/creatives/{cid}", method="DELETE")
        for call in calls:
            call.release()
        visible = wait_for(client, f"/ideas/{idea}", lambda i: len(i["batches"][0]["creatives"]) == 3
                           and all(c["status"] == "ready" for c in i["batches"][0]["creatives"]))
        assert {r["id"] for r in visible["batches"][0]["creatives"]} == {r["id"] for r in rows[1:]}
    with studio.open() as client:
        assert cid not in [r["id"] for r in get(client, f"/ideas/{idea}")["batches"][0]["creatives"]]
        assert len(studio.executor.calls_of("creative")) == 4


def test_video_range_download_and_separate_generation_history(tmp_path):
    studio = Studio(tmp_path)
    with studio.open() as client:
        first = generation(client)
        carousel = ready_ideas(client, first)
        second = generation(client, mode="video", text="Отдельный видеобриф")
        video = ready_ideas(client, second)
        assert {i["id"] for i in carousel}.isdisjoint(i["id"] for i in video)
        assert [i["steps"] for i in carousel] != [i["steps"] for i in video]
        home = get(client, "/generations")
        assert [(g["id"], g["mode"]) for g in home] == [(second, "video"), (first, "carousel")]
        assert home[0]["created"] >= home[1]["created"] > 0
        idea = video[0]["id"]
        assert get(client, f"/ideas/{idea}")["generation_id"] == second
        expected = video_bytes()
        row = creatives(client, idea, batch(client, idea), ready=True)[0]
        result = get(client, f"/creatives/{row["id"]}")
        version, = result["versions"]
        assert result["mode"] == "video" and version["description"]
        name, = (n for n in version["files"] if n.endswith(".mp4"))
        full = download(client, version["id"], name)
        assert b"ftyp" == full[4:8] and full == expected
        part = client.get(f"{API}/versions/{version["id"]}/files/{name}", headers={"Range": "bytes=32-63"})
        assert part.status_code == 206 and part.content == full[32:64]
        assert part.headers["Content-Range"] == f"bytes 32-63/{len(full)}"
    with studio.open() as client:
        assert get(client, "/generations") == home
        assert download(client, version["id"], name) == full
