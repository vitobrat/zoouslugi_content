"""Exercise independent research, opt-in visual planning and manual recovery."""

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

from workbench.infrastructure import executor
from workbench_harness import API, HEADERS, Studio, command, get, ready_ideas, slide, uid, wait_for


def test_visual_planning_never_assigns_the_authors_a_story(monkeypatch, tmp_path):
    studio = Studio(tmp_path)
    studio.executor = executor.PiExecutor(studio.objects, tmp_path / "attempts")
    directions = ["Кто оказывает услугу", "Когда нужен выезд", "Что спросить при знакомстве"]
    styles = ["Цветная бумажная аппликация", "Предметное фото"]
    authors = []
    visual_plans, executions = [], []

    @asynccontextmanager
    async def open_session(**options):
        assert (options["model"], options["thinking"]) == ("gpt-6.2-sol", "medium")
        work = options["work_dir"]
        session_id = uid()

        async def ask(prompt):
            context = json.loads((work / "brief.json").read_text())
            original, = context["attachments"]
            assert (work / original["path"]).read_bytes() == b"reference"
            if context["idea"]:
                assert context["idea"]["title"] == directions[1] and "direction" not in context
                assert "example.org" not in prompt
                assert context["note"] == "Сохрани знак"
                if "visual_direction" not in context:
                    assert options["ideas_only"]
                    visual_plans.append(prompt)
                    return json.dumps({"directions": styles if len(visual_plans) == 2 else styles[:1] * 2})
                assert not options["ideas_only"]
                style = context["visual_direction"]
                assert [s for s in styles if s in prompt] == [style]
                executions.append(style)
                (work / "source/index.html").write_text(f"<main>{style}</main>")
                return json.dumps({"title": style, "description": "Подпись", "times": [0.5]})
            assert options["ideas_only"]
            assert "direction" not in context and not context["idea"]
            slot = options["research_slot"]
            own = directions[slot - 1]
            assert options["research_dir"].name == body["id"]
            compared = [{"source": f"https://example.org/{i}", "likes": i, "comments": 0} for i in range(1, 4)]
            with options["reference_log"].open("a") as log:
                log.write(json.dumps({"status": "purpose", "purpose": "editorial", "session_id": session_id}) + "\n")
                extra = {"roles": ["story", "visual"], "supporting": [
                    {"source": compared[0]["source"], "roles": ["language"], "observation": "Реплика"}]}
                log.write(json.dumps({"status": "selected", "session_id": session_id, **compared[slot - 1],
                                      "purpose": "editorial", **(extra if slot == 2 else {}),
                                      "compared": compared, "observation": "Деталь", "comparison": "Сравнение"}) + "\n")
                log.write(json.dumps({"status": "committed", "session_id": session_id, "concept": {"story": own}}) + "\n")
            assert not any(value in prompt for value in directions)
            authors.append(own)
            return json.dumps({"title": own, "description": "Описание", "adaptation": "Новая история",
                               "original_reference": {"source": "https://example.org/fake", "likes": 9000},
                               "steps": [{"visual": "Кадр", "text": "Текст"}]})

        yield SimpleNamespace(session_id=session_id, ask=ask)

    monkeypatch.setattr(executor, "open_pi_session", open_session)
    monkeypatch.setattr(executor, "_render_files", lambda source, ready, mode, times:
                        (ready / "01.png").write_bytes(slide("green")))
    with studio.open() as client:
        body = {"id": uid(), "mode": "carousel", "text": "Исходный бриф", "idea_count": 3, "plan_styles": "true",
                "model": "gpt-6.2-sol", "thinking": "medium"}
        path = f"/generations/{body['id']}"
        files = {"files": ("brief.txt", b"reference")}
        for _ in range(2):
            assert client.post(API + "/generations", data=body, files=files, headers=HEADERS).status_code == 202
            assert client.post(API + "/generations", data={**body, "plan_styles": "false"},
                               files=files, headers=HEADERS).status_code == 409
        assert client.post(API + "/generations", data={**body, "thinking": "high"},
                           files=files, headers=HEADERS).status_code == 409
        ideas = ready_ideas(client, body["id"])
        assert get(client, path)["idea_count"] == 3
        assert all(not idea["direction"] for idea in ideas)
        assert sorted(authors) == sorted(directions)
        assert not visual_plans and not executions
        idea_path = f"/ideas/{ideas[1]['id']}"
        reference = get(client, idea_path)["original_reference"]
        assert reference == {"source": "https://example.org/2", "likes": 2, "comments": 0, "inspected": 3,
                             "roles": ["story", "visual"], "supporting": [{"source": "https://example.org/1",
                             "likes": 1, "comments": 0, "roles": ["language"], "observation": "Реплика"}],
                             "observation": "Деталь", "comparison": "Сравнение", "adaptation": "Новая история"}
        order = {"id": uid(), "creative_count": 2, "expected_revision": 1, "note": "Сохрани знак"}
        for _ in range(2):
            command(client, idea_path + "/batches", order)
        failed_batch = wait_for(client, idea_path, lambda i: i["batches"][0]["creatives"][0]["status"] == "failed")
        planner, = failed_batch["batches"][0]["creatives"]
        assert planner["planning_count"] == 2 and not executions and len(visual_plans) == 1
        command(client, idea_path, {"title": "Новая редакция", "description": "Другая", "steps": ["Правка"]},
                method="PATCH")
        assert get(client, idea_path)["original_reference"] == reference
        retry = {"id": uid()}
        for _ in range(2):
            command(client, f"/creatives/{planner['id']}/retry", retry)
        complete = wait_for(client, idea_path, lambda i: len(i["batches"][0]["creatives"]) == 2 and
                            all(c["status"] == "ready" for c in i["batches"][0]["creatives"]))
        assert [c["direction"] for c in complete["batches"][0]["creatives"]] == styles
        assert sorted(executions) == sorted(styles) and len(visual_plans) == 2
    audit = tmp_path / "attempts/audit"
    receipts = [json.loads(file.read_text()) for file in audit.glob("*.json")]
    assert {(r["model"], r["thinking"]) for r in receipts} == {("gpt-6.2-sol", "medium")}
    plans = [r for r in receipts if r["kind"].startswith("plan_")]
    assert sorted(r["kind"] for r in plans) == ["plan_visuals"] * 2
    assert all((audit / r["instagram_reference_log"]).read_bytes() == b"" for r in plans)
    ideas = [r for r in receipts if r["kind"] == "idea"]
    assert len({r["idea_reference"]["source"] for r in ideas}) == 3
