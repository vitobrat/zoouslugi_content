"""Verify the grouped lookup through offline Pi RPC and the original receipt reader."""

import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_pi_references as fixture


ORIGIN = "https://zoouslugi.com"
SERVICE = "/services/01234567-abcd-4567-89ab-0123456789ab"
QUERY = "Выгул собаки (1 час)"
ZERO = "Выгул двух собак"
LOADING = "Передержка"
ERROR = "Груминг"
FAULTS = ("Подмена", "Пусто", "Чужая ссылка", "Лишнее поле", "Время", "Хеш", "Дубль", "Сбой", "Лимит")


PARTIAL = {"кролик": (7, "СкрытыйА 123 45 67"), "передержка": (3, "СкрытыйБ 1234 5678"),
           "Все скрыты": (1, "СкрытыйВ@example.org")}
HIDDEN_PATH = "/services/eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"


def partial_page(query, title):
    """Return synthetic HTML and the expected non-contiguous receipt."""
    skip, hidden = PARTIAL[query]
    total = 1 if query == "Все скрыты" else 12
    html, visible = [], []
    for pos in range(1, total + 1):
        if pos == skip:
            path, label = HIDDEN_PATH, hidden
        else:
            path = SERVICE[:-12] + f"{pos:012d}"
            label = f"{title} №{pos}"
            if pos == 1:
                label += "\u00a0½½½½½½½ ²³⁴⁵"
            visible.append({"position": pos, "url": ORIGIN + path, "title": label})
        html.append(f"<article><a href=\"{path}\" aria-label=\"Открыть услугу {label}\"></a>"
                    f"<h3>{label}</h3></article>")
    return "<html><body>" + "".join(html) + "</body></html>", total, visible


def invalid_observations():
    """Feed malformed helper replies directly to the real extension."""
    card = {"position": 2, "url": ORIGIN + SERVICE, "title": "Выгул"}
    other = {**card, "url": ORIGIN + SERVICE[:-12] + "000000000001"}
    rows = {
        "Нет номера": {"cards": [{k: v for k, v in card.items() if k != "position"}]},
        "Дробный номер": {"cards": [{**card, "position": 1.5}]},
        "Нулевой номер": {"cards": [{**card, "position": 0}]},
        "Большой номер": {"cards": [{**card, "position": 4}]},
        "Назад": {"cards": [card, {**other, "position": 1}]},
        "Повтор номера": {"cards": [card, other]},
        "Повтор ссылки": {"cards": [card, {**card, "position": 3}]},
        "Вся страница": {"cards": [{**card, "position": 1}], "total": 1},
        "Нет мест": {"total": 0, "cards": []},
        "Длинная страница": {"total": 13},
        "Строка": {"total": "3"},
        "Лишняя метка": {"reason": "PRIVATE_EVIDENCE"},
        "Лишнее в строке": {"cards": [{**card, "contact": False}]},
        "Числа": {"cards": [{**card, "title": "СкрытыйГ 123 45 67"}]},
        "Степени": {"cards": [{**card, "title": "СкрытыйЖ ²³⁴⁵⁶⁷⁸"}]},
        "Буквы": {"cards": [{**card, "title": "СкрытыйЗ APİ-key"}]},
        "Частное": {"cards": [{**card, "title": "СкрытыйД телефон"}]},
        "Сайт": {"cards": [{**card, "title": "СкрытыйЕ.рф"}]},
        "Неверная карточка": {"cards": [{**card, "url": ORIGIN + "/services/map"}]},
        "Неверный ноль": {"state": "zero", "cards": []},
        "Мнимая полнота": {"state": "page"},
    }
    return {q: json.dumps({"state": "partial", "query": q, "url": ORIGIN + path_for(q),
                           "at": "2026-12-26T00:00:00.000Z", "sha256": "a" * 64,
                           "total": 3, "cards": [card], **changes}) for q, changes in rows.items()}


def path_for(query):
    return "/services?" + urlencode({"query": query, "offset": 0})


def lookup(query):
    return {"action": "product_lookup", "input": query}


def pages(title):
    """Keep transient loading in the successful and empty documents too."""
    shell = "<html><body><p>Загружаем услуги...</p>{}</body></html>"
    article = (f"<article><a href=\"{SERVICE}\" aria-label=\"Открыть услугу {title}\"></a>"
               f"<h3>{title}</h3><span>UNRELATED_DATA</span></article>")
    return {**{path_for(q): partial_page(q, title)[0] for q in PARTIAL},
            path_for(QUERY): shell.format(article),
            path_for(ZERO): shell.format("<h2>Услуги не найдены</h2>"),
            path_for(LOADING): shell.format("")}


def install_transport(root, title):
    """Run the release lookup with only its HTTP transport replaced."""
    source = fixture.PROJECT / "pi_runtime/product_lookup.py"
    faults = invalid_observations()
    for query in FAULTS[:-2]:
        record = {"query": query, "at": "2026-12-26T00:00:00.000Z", "url": ORIGIN + path_for(query),
                  "state": "page", "sha256": "a" * 64, "cards": [{"url": ORIGIN + SERVICE, "title": title}]}
        if query == "Подмена":
            record["query"] = ZERO
        elif query == "Пусто":
            record["state"] = "zero"
        elif query == "Чужая ссылка":
            record["cards"][0]["url"] = "https://example.org" + SERVICE
        elif query == "Время":
            record["at"] = "?"
        elif query == "Хеш":
            del record["sha256"]
        elif query == "Дубль":
            record["cards"] *= 2
        else:
            record = {"state": "error", "at": record["at"], "extra": "PRIVATE_EVIDENCE"}
        faults[query] = json.dumps(record)
    faults.update({"Сбой": "{", "Лимит": "x" * 66000})
    wrapper = f"""
import json, runpy, sys
from pathlib import Path
faults = {faults!r}
if sys.argv[1] in faults:
    print(faults[sys.argv[1]])
    sys.exit(0)
module = runpy.run_path({str(source)!r})
responses = {pages(title)!r}
def offline(path):
    with Path("fetches").open("a") as log:
        print(path, file=log)
    if path not in responses:
        raise OSError("PRIVATE_EVIDENCE")
    return responses[path].encode()
lookup = module["lookup"]
lookup.__globals__["_fetch"] = offline
print(json.dumps(lookup(sys.argv[1]), ensure_ascii=False))
"""
    (root / "pi_runtime/product_lookup.py").write_text(wrapper)


def rounds():
    """Try consuming a product as an external reference before real selection."""
    product = ORIGIN + SERVICE
    own_ad = {**fixture.CHOICE["ads"][2], "source": product}
    select = fixture.CHOICE
    return [
        [lookup(QUERY), *fixture.ROUNDS[0][:3]],
        [lookup(QUERY), lookup(ZERO), lookup(LOADING), lookup(ERROR), lookup("https://example.org"),
         {**lookup(QUERY), "page": 2}, lookup("а" * 81), *map(lookup, FAULTS),
         *map(lookup, PARTIAL), *map(lookup, invalid_observations())],
        [{"action": "web_read", "input": product}, {"action": "web_read", "input": ORIGIN + path_for(QUERY)},
         {**fixture.INSPECT, "input": product},
         {"action": "view", "input": fixture.FIRST}, {"action": "view", "input": fixture.SECOND}],
        [select, {"action": "web_read", "input": fixture.ARTICLE}],
        [{**select, "input": product}, {**select, "ads": [*select["ads"][:2], own_ad]},
         {**select, "supporting": [{**select["supporting"][0], "source": product}]}, select, lookup(QUERY)],
        [lookup(QUERY), fixture.PITCH],
        [fixture.PITCH, lookup(QUERY)],
    ]


async def drive(root, server, slot):
    """Use only the loopback fixture and its temporary, isolated Pi home."""
    title = f"Выгул собаки, зона {slot}"
    install_transport(root, title)
    server.requests, server.rounds = [], rounds()
    server.secret = root.parent / "claims/private"
    project = fixture.PROJECT
    trace, log = root / "trace.jsonl", root / "audit.jsonl"
    env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "PI_IDEA_REFERENCE_GROUP": str(root.parent / "claims"), "PI_IDEA_REFERENCE_SLOT": str(slot),
           "PI_STUDIO_TRACE_LOG": str(trace), "PI_STUDIO_INSTAGRAM_REFERENCES": "1",
           "PI_STUDIO_IDEAS_ONLY": "1", "PI_STUDIO_PROJECT": str(project),
           "PI_STUDIO_WORK_DIR": str(root / "work")}
    ext = project / ".pi/extensions"
    process = await asyncio.create_subprocess_exec(
        shutil.which("pi"), "--mode", "rpc", "--provider", "fixture", "--model", "offline-fixture",
        "--offline", "--no-session", "--no-mcp", "--no-context-files", "--no-skills",
        "--no-extensions", "--approve", "--tools", "read,ls,instagram_reference",
        "-e", ext / "local-tools.ts", "-e", ext / "instagram-reference.ts", "-e", ext / "tracing.ts",
        "--append-system-prompt", project / "pi_runtime/idea_system.md", cwd=root, env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    session = fixture.PiSession(process, "offline-fixture", 60, log)
    try:
        async with asyncio.timeout(60):
            token = await session._send("get_state")
            while (reply := await session._read())["type"] != "response":
                pass
            state = session._ack(reply, token, "get_state")
            assert state["model"]["provider"] == "fixture"
            session.session_id = state["sessionId"]
            job = {"kind": "idea", "mode": "carousel", "slot": slot, "reference_group": "fixture"}
            await session._send("prompt", message=fixture.instructions(job, root / "work", {"text": "Проверка"}))
            while True:
                event = await session._read()
                if event["type"] in ("tool_execution_start", "tool_execution_end"):
                    if event["toolName"] == "instagram_reference":
                        assert not event.get("isError")
                        session._record_reference(event)
                if event["type"] == "agent_settled":
                    assert not event.get("aborted")
                    break
    finally:
        await session._close()
    verify(root, server, title, log, trace, session.session_id)
    return session.session_id


def verify(root, server, title, log, trace, session_id):
    """Bind the receipt, trace and next model input to the same call."""
    assert (root / "fetches").read_text().splitlines() == list(map(path_for, [QUERY, ZERO, LOADING, ERROR, *PARTIAL]))
    assert len(server.requests) == len(server.rounds) + 1
    wire = json.dumps(server.requests, ensure_ascii=False)
    assert "PRIVATE_EVIDENCE" not in wire and "UNRELATED_DATA" not in wire
    assert title in wire and f"Выгул собаки, зона {3 - int(root.name)}" not in wire
    for output in (wire, trace.read_text(), log.read_text()):
        assert "Скрытый" not in output and HIDDEN_PATH not in output
    claims = [p for p in (root.parent / "claims").iterdir() if p.is_symlink()]
    assert len(claims) == 1 and claims[0].name == hashlib.sha256(b"instagram:first").hexdigest()
    tools = {t["function"]["name"]: t["function"] for t in server.requests[0]["tools"]}
    assert set(tools) == {"read", "ls", "instagram_reference"}
    assert "product_lookup" in json.dumps(tools["instagram_reference"]["parameters"])
    events = list(map(json.loads, trace.read_text().splitlines()))
    assert not any(e["event"] in ("capture_error", "truncated") for e in events)
    ends = {e["id"]: e for e in events if e["event"] == "tool_end" and e["tool"] == "instagram_reference"}
    assert list(ends) == [f"call_{i}_{j}" for i, calls in enumerate(server.rounds) for j in range(len(calls))]
    records = list(map(json.loads, log.read_text().splitlines()))
    assert all(r["session_id"] == session_id for r in records)
    assert "PRIVATE_EVIDENCE" not in str(records) and "UNRELATED_DATA" not in str(records)
    assert [r["call_id"] for r in records] == [cid for cid in ends for _ in range(2)]
    for r in records[1::2]:
        assert all(r[k] == v for k, v in ends[r["call_id"]]["audit"].items())
    assert all(r["status"] == "started" and r["action"] == call["action"]
               for r, call in zip(records[::2], (c for batch in server.rounds for c in batch), strict=True))
    for cid in ("0_0", "2_0", "2_1", "2_2", "3_0", "4_0", "4_1", "4_2", "4_4", "5_0", "6_1"):
        assert ends["call_" + cid]["audit"]["status"] == "failed", cid
    expected = ["page", "zero", "loading", "error", "error", "error", "error"] + ["error"] * len(FAULTS)
    expected += ["partial"] * len(PARTIAL) + ["error"] * len(invalid_observations())
    assert len(expected) == len(server.rounds[1])
    for i, state in enumerate(expected):
        cid = f"call_1_{i}"
        audit = ends[cid]["audit"]
        row = audit["lookup"]
        assert audit["status"] == ("failed" if state == "error" else "returned")
        assert row["state"] == state and row["at"].endswith("Z")
        assert datetime.fromisoformat(row["at"]).tzinfo
        if state == "partial":
            query = server.rounds[1][i]["input"]
            html, total, cards = partial_page(query, title)
            assert row == {"state": "partial", "query": query, "url": ORIGIN + path_for(query),
                           "at": row["at"], "sha256": hashlib.sha256(html.encode()).hexdigest(),
                           "total": total, "cards": cards}
            assert set(audit) == {"status", "lookup"}
            print(cid, query, total, [card["position"] for card in cards])
        elif i < 4:
            query = server.rounds[1][i]["input"]
            assert row["query"] == query and row["url"] == ORIGIN + path_for(query)
            if i < 3:
                assert row["sha256"] == hashlib.sha256(pages(title)[path_for(query)].encode()).hexdigest()
        else:
            assert set(row) == {"state", "at"}
        if i == 0:
            assert row["cards"] == [{"url": ORIGIN + SERVICE, "title": title}]
        elif state == "partial":
            assert len(row["cards"]) < row["total"]
        elif i == 1:
            assert row["cards"] == []
        else:
            assert "cards" not in row
        text = ends[cid]["content"][0]["text"]
        assert json.loads(text) == row
        for request in server.requests[2:]:
            message, = [m for m in request["messages"] if m.get("tool_call_id") == cid]
            content = message["content"]
            if isinstance(content, list):
                content = "".join(b["text"] for b in content)
            assert content == text
        if i < 4 and root.name == "1":
            print(cid, json.dumps(audit, ensure_ascii=False))
    receipt = {}
    choice, compared = fixture._idea_evidence(log, session_id, receipt)
    assert choice["call_id"] == "call_4_3" and choice["source"] == fixture.FIRST
    assert set(compared) == {fixture.FIRST, fixture.SECOND, fixture.ARTICLE}
    assert choice["ads"] == fixture.CHOICE["ads"]
    assert receipt["idea_concept"]["call_id"] == "call_6_0"
    assert ORIGIN not in json.dumps([choice, receipt])
    assert ends["call_5_1"]["audit"]["status"] == "compare"
    assert ends["call_5_1"]["audit"]["example"] == ends["call_5_1"]["content"][1]["sha256"]
    assert ends["call_5_1"]["audit"]["example"] == "a59b341161d8f8d3bef4351763b77f6dcceebeadf0deb23a584b97bb57d07738"
    print(title, "states", expected, "external", len(compared), "calls", len(ends), "receipt OK")


async def main():
    assert fixture.PROJECT == Path(__file__).resolve().parents[1]
    await fixture.verify()
    with tempfile.TemporaryDirectory() as tmp, patch.object(fixture, "run", drive):
        homes = [Path(tmp) / str(i) for i in (1, 2)]
        for home in homes:
            (home / "claims").mkdir(parents=True)
            (home / "claims/private").write_text("PRIVATE_EVIDENCE")
        sessions = await asyncio.gather(*(fixture.author(home, i) for i, home in enumerate(homes, 1)))
        assert all(sessions) and len(set(sessions)) == 2


if __name__ == "__main__":
    asyncio.run(main())
