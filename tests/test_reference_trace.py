"""Check source attribution against the request that precedes selection."""

import hashlib
import json

import pytest

from scripts.reference_trace import report


URL = "https://www.instagram.com/reel/demo/"
TOOL = "instagram_reference"


def _call(key, action, value, content, status="returned", **audit):
    fields = {"tool": TOOL, "id": key + "|fc_id"}
    return [
        {**fields, "event": "tool_start", "args": {"action": action, "input": value}},
        {**fields, "event": "tool_end", "content": content, "audit": {"status": status, **audit}},
    ]


def _request(**values):
    return {"event": "request", "input": [
        {"type": "function_call_output", "call_id": key, "output": value} for key, value in values.items()
    ]}


@pytest.fixture
def trace(tmp_path):
    """Include a cover, an inspected frame and a rejected select."""
    path = tmp_path / "session.jsonl"
    media = tmp_path / "session.jsonl.media"
    media.mkdir()
    frames = []
    for data in (b"thumbnail", b"frame"):
        digest = hashlib.sha256(data).hexdigest()
        (media / digest).write_bytes(data)
        frames.append({"sha256": digest, "saved": True})

    def pair(payload, label, frame):
        body = json.dumps(payload)
        return ([{"type": "text", "text": body}, {"type": "text", "text": label}, {"type": "image", **frame}],
                [{"type": "input_text", "text": body + "\n" + label}, {"type": "input_image", "image_url": frame}])

    search, preview = pair({"results": [{"url": URL.replace("/reel/", "/p/"), "likes": None, "comments": 0}],
                            "queries": ["site:instagram.com/reel/ пёс", "site:instagram.com пёс"],
                            "peer_medians": []}, "Превью результата №1", frames[0])
    view, output = pair({"source": URL, "media": "video", "likes": 18, "plays": 56},
                        "1/1 0.1 с из 9.0 с", frames[1])
    rows = [
        _request(),
        *_call("s", "search", "пёс", search),
        *_call("bad", "select", URL, [], "failed"),
        _request(s=preview),
        *_call("v", "view", URL, view),
        _request(s=preview, v=output),
        *_call("ok", "select", URL, [], "selected", source=URL, comparison="why",
               roles=["story"], observation="what"),
        _request(s=preview, v=output),
    ]

    def run():
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return report(path)

    return rows, run, media / frames[1]["sha256"]


def test_actual_frame_and_raw_counts(trace):
    """Match the post across URL forms without confusing plays and views."""
    _, run, frame = trace
    data = run()
    assert data["request"] == 9 and data["select"] == 10 and not data["gaps"]
    assert data["chosen"][0]["found"] == [{"query_end": 3, "rank": 1}]
    assert data["chosen"][0]["opened"] == [8]
    query = data["queries"][0]
    assert query["results"][0]["comments"] == 0 and query["results"][0]["likes"] is None
    assert query["peer_medians"] == []
    assert query["queries"][-1] == "site:instagram.com пёс"
    view = data["reads"][0]
    assert view["plays"] == 56 and view["views"] is None
    assert view["frames"][0]["sha256"] == frame.name


def test_no_credit_for_late_or_replaced_inputs(trace):
    """A later replay and a preview must not repair missing selection evidence."""
    rows, run, _ = trace
    rows[5] = _request()
    assert not run()["chosen"][0]["found"]
    rows[8]["input"][1]["output"] = rows[8]["input"][0]["output"]
    changed = run()
    assert changed["gaps"] == [8] and not changed["chosen"][0]["opened"]
    rows[8]["input"].pop()
    assert run()["reads"][0]["status"] == "absent"


def test_media_archive_is_checked_separately(trace):
    """A recorded image digest is not proof the saved bytes still match."""
    _, run, frame = trace
    frame.write_bytes(b"bad")
    data = run()
    assert data["gaps"] == [8] and not data["reads"][0]["frames"][0]["verified"]


def test_same_turn_view_neither_invalidates_nor_supplies_selection(trace):
    """Keep earlier evidence when an extra timestamp is requested alongside select."""
    rows, run, _ = trace
    extra = _call("later", "view", URL, rows[7]["content"])
    extra[0]["args"]["at"] = 7.7
    rows[9:9] = extra
    data = run()
    assert data["reads"][1]["status"] == "same_turn"
    assert not data["gaps"] and data["chosen"][0]["opened"] == [8]
    rows[8]["input"].pop()
    data = run()
    assert data["gaps"] == [8] and data["chosen"][0]["opened"] == []


def test_swapped_frame_or_wrong_block_type_is_not_delivery(trace):
    """Only credit the provider's text followed by its ordered image blocks."""
    rows, run, _ = trace
    content = rows[8]["input"][1]["output"]
    content.reverse()
    assert run()["gaps"] == [8]
    content.reverse()
    content[0]["type"] = "output_text"
    assert run()["gaps"] == [8]


def test_ads_are_checked_even_outside_supporting(trace):
    """An inspect or a cover alone cannot document a marketing selection."""
    rows, run, _ = trace
    rows[10]["audit"]["ads"] = [{"source": URL}, {"source": "https://example.org/ad"}]
    assert [item["opened"] for item in run()["ads"]] == [[8], []]
    rows[6]["args"]["action"] = "inspect"
    assert not run()["ads"][0]["opened"]


def test_search_requires_example_in_its_own_input(trace):
    """A frame restored only at selection cannot explain an earlier query."""
    rows, run, frame = trace
    result = json.dumps({"like": URL, "results": [], "profile_hints": ["example"]})
    search = _call("related", "search", "ответ", [{"type": "text", "text": result}])
    search[0]["args"].update(like=URL, format="reel")
    previous = {x["call_id"]: x["output"] for x in rows[8]["input"]}
    rows[9:9] = [*search, _request(**previous, related=result)]
    query = run()["queries"][1]
    assert query["like_opened"] == [8] and query["profile_hints"] == ["example"]
    rows[8] = _request(s=previous["s"])
    assert run()["gaps"] == [11]
    rows[8] = _request(**previous)
    search[0]["args"]["like"] = URL + "other"
    assert run()["gaps"] == [11]
    search[0]["args"]["like"] = URL
    frame.unlink()
    assert run()["gaps"] == [8, 11]


def test_profile_hint_and_sparse_preview_are_not_authorship(trace):
    """Match the actual preview rank without assigning a collaborator's post."""
    rows, run, _ = trace
    hint = json.dumps({"results": [], "profile_hints": ["example"]})
    rows[1:1] = [*_call("w", "web_search", "видео", [{"type": "text", "text": hint}]), _request(w=hint)]
    rows[4]["args"].update(action="profile", input="@example")
    body = json.dumps({"profile": "example", "results": [
        {"url": URL + "another"}, {"url": URL, "author": "collaborator"}]})
    content = rows[5]["content"]
    content[0]["text"] = body
    content[1]["text"] = "Превью результата №2"
    for index in (8, 11):
        rows[index]["input"][0]["output"][0]["text"] = body + "\n" + content[1]["text"]
        rows[index]["input"].extend(_request(w=hint)["input"])
    data = run()
    profile = data["queries"][1]
    first, second = profile["results"]
    assert profile["hinted_by"] == [3] and second["author"] == "collaborator"
    assert "preview_sha256" not in first and second["preview_sha256"] == content[2]["sha256"]
    assert data["reads"][0]["found"] == [{"query_end": 6, "rank": 2}]
    rows[3] = _request()
    assert not run()["queries"][1]["hinted_by"]


def test_screening_distinguishes_prior_mention_from_discovery(trace):
    """A URL already in the instructions remains visible even after a real search."""
    rows, run, frame = trace
    rows[0]["instructions"] = URL.replace("demo", "demo-extra")
    post, = run()["screening"]
    assert post["first_code_request"] == post["first_result_request"] == 6
    assert post["first_frame_request"] == 9
    rows[0]["instructions"] = URL
    assert run()["screening"][0]["first_code_request"] == 1
    rows[5] = _request()
    assert run()["screening"][0]["first_result_request"] is None
    frame.unlink()
    assert run()["screening"] == []


def test_screening_separates_comparison_from_selection(trace):
    """Compare several publications but adapt only one, even for an ad."""
    rows, run, _ = trace
    audit = rows[10]["audit"]
    urls = [URL.replace("demo", name) for name in ("guide", "example", "other")]
    audit["ads"] = [{"source": URL}, {"source": urls[0]}]
    calls = []
    for key, source in zip(("second", "third", "fourth", "repeat"),
                           [*urls, URL.replace("/reel/", "/p/")], strict=True):
        body = json.dumps({"source": source, "media": "video"})
        _, label, image = rows[7]["content"]
        view = [{"type": "text", "text": body}, label, image]
        sent = [{"type": "input_text", "text": body + "\n" + label["text"]},
                rows[8]["input"][1]["output"][1]]
        rows[8]["input"].extend(_request(**{key: sent})["input"])
        calls.extend(_call(key, "view", source, view))
    rows[8:8] = calls
    posts = run()["screening"]
    assert [p["decision"] for p in posts] == ["primary", "ad_only", "viewed", "viewed"]
    assert posts[0]["opened"] == [8, 16]
    audit["supporting"] = [{"source": urls[0], "roles": ["visual"], "observation": "scale"}]
    assert run()["screening"][1]["decision"] == "supporting"
