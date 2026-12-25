"""Verify HTTP admission and byte-for-byte staging of workbench attachments."""

import hashlib
import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from workbench_harness import API, HEADERS, Studio, get, ready_ideas, uid


def _brief():
    return {"id": uid(), "text": "Используй оба файла", "mode": "video", "idea_count": "1",
            "plan_styles": "true", "model": "gpt-6.3-astra", "thinking": "high"}


def _files(*contents):
    return [("files", ("Пример.txt", content)) for content in contents]


def _state(studio):
    with closing(sqlite3.connect(studio.store / "requests.sqlite")) as db:
        return tuple(db.execute(f"SELECT count(*) FROM wb_{table}").fetchone()[0]
                     for table in ("commands", "generations", "ideas", "jobs"))


@pytest.mark.parametrize("cut", ["content", "close", "separator"])
def test_incomplete_brief_never_commits_partial_inputs(tmp_path, cut):
    """Reject an unfinished multipart message even at the declared HTTP length."""
    studio = Studio(tmp_path)
    brief = _brief()
    files = _files(b"first", b"second")
    endpoint = API + "/generations"
    request = httpx.Request("POST", endpoint, data=brief, files=files)
    complete = request.read()
    boundary = complete.split(b"\r\n", 1)[0]
    broken = {"content": complete[:complete.index(b"second") + 2],
              "close": complete[:-3], "separator": complete[:-4] + b"\r\n"}[cut]
    assert complete.endswith(boundary + b"--\r\n")
    headers = {**HEADERS, "Content-Type": request.headers["Content-Type"]}
    with studio.open() as client:
        first = client.post(endpoint, content=broken, headers=headers)
        state = _state(studio)
        replay = client.post(endpoint, content=complete, headers=headers)
        ready_ideas(client, brief["id"])
        names = get(client, f"/generations/{brief["id"]}")["attachments"]
        print(cut, first.status_code, state, replay.status_code, names, len(studio.executor.calls))
        assert first.status_code == 400
        assert state == (0, 0, 0, 0)
        assert replay.status_code == 202
        assert names == ["Пример.txt"] * 2 and len(studio.executor.calls) == 1


def test_input_limits_and_same_name(tmp_path):
    """Admit exactly eight files and 32 MiB without collapsing their names."""
    studio = Studio(tmp_path)
    brief = _brief()
    with studio.open() as client:
        def submit(*contents):
            return client.post(API + "/generations", data=brief, files=_files(*contents), headers=HEADERS)

        assert submit(*([b"x"] * 9)).status_code == 400
        data = [b"a" * ((32 << 20) - 7), *[bytes([n]) for n in range(7)]]
        assert submit(*data[:-1], b"xx").status_code == 413
        assert _state(studio) == (0, 0, 0, 0)
        assert submit(*data).status_code == 202
        ready_ideas(client, brief["id"])
        assert _state(studio) == (1, 1, 1, 1)
        job = studio.executor.calls[0].job
        assert len({a["key"] for a in job["attachments"]}) == 8
        assert [a["sha256"] for a in job["attachments"]] == [hashlib.sha256(d).hexdigest() for d in data]
        assert get(client, f"/generations/{brief["id"]}")["attachments"] == ["Пример.txt"] * 8


def test_failed_second_put_and_misdelivered_get(tmp_path, monkeypatch):
    """Do not start Pi with incomplete or swapped attachments."""
    from workbench.infrastructure.executor import PiExecutor
    from workbench.infrastructure.pi_instructions import instructions

    studio = Studio(tmp_path)
    brief = _brief()
    put = studio.objects.put

    def fail_second(path, key, name):
        if "/1/" in key:
            raise OSError("unavailable")
        return put(path, key, name)

    with studio.open() as client:
        def send():
            return client.post(API + "/generations", data=brief, files=_files(b"ab", b"cd"), headers=HEADERS)

        monkeypatch.setattr(studio.objects, "put", fail_second)
        assert send().status_code == 503
        assert _state(studio) == (0, 0, 0, 0)
        assert len([p for p in studio.objects.root.rglob("*") if p.is_file()]) == 1
        monkeypatch.setattr(studio.objects, "put", put)
        assert send().status_code == send().status_code == 202
        ready_ideas(client, brief["id"])
        assert _state(studio) == (1, 1, 1, 1)
        job = studio.executor.calls[0].job
    executor = PiExecutor(studio.objects, tmp_path / "pi")
    good = tmp_path / "good"
    good.mkdir()
    context, _, _ = executor._prepare(job, good, tmp_path)
    instructions(job, good, context)
    manifest = json.loads((good / "brief.json").read_text())["attachments"]
    assert [a["name"] for a in manifest] == ["Пример.txt"] * 2
    assert [(good / a["path"]).read_bytes() for a in manifest] == [b"ab", b"cd"]
    bad = tmp_path / "bad"
    bad.mkdir()
    monkeypatch.setattr(studio.objects, "fetch", lambda item, dest: dest.write_bytes(b"ab"))
    with pytest.raises(ValueError, match="Изменены байты"):
        executor._prepare(job, bad, tmp_path)
    assert not (bad / "brief.json").exists()
