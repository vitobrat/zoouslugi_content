"""Check Reel discovery against a mixed public index and private view metadata."""

from types import SimpleNamespace

import pytest

refs = pytest.importorskip("pi_runtime.instagram_reference")

ROOT = "https://www.instagram.com/"
ANCHOR = {"url": ROOT + "reel/source/", "author": "sample", "duration": 12,
          "grid": ["source", "joint"]}


def test_search_from_a_view_finds_new_creators_and_correct_cover_positions(monkeypatch):
    rows = [
        ("source", "sample", 12), ("joint", "partner", 11), ("other", "Sample", 6),
        ("long", "slow", 80), ("short", "quick", 9), ("again", "quick", 12),
        ("missing", None, None), ("another", "third", 11),
    ]
    index = [{"href": ROOT + "reel/" + code + "/", "title": code} for code, _, _ in rows]
    monkeypatch.setattr(refs, "DDGS", lambda **kw: SimpleNamespace(text=lambda *a, **k: index))
    seen = []

    def preview(row):
        code = row["title"]
        seen.append(code)
        _, author, duration = next(item for item in rows if item[0] == code)
        if not author:
            return row
        post = SimpleNamespace(_node={"media_type": 2, "user": {"username": author},
                                      "video_duration": duration})
        return {**refs.post_summary(post, row), "_cover": code}

    monkeypatch.setattr(refs, "preview_counts", preview)
    monkeypatch.setattr(refs, "cover_preview", lambda pair: pair)
    result = refs.search("my dog again", "reel", compare=True, covers=True, anchor=ANCHOR)
    assert "source" not in seen and "joint" not in seen
    assert len(seen) == 6
    assert result["like"] == ANCHOR["url"]
    assert result["index_urls"] == [[1, row["href"]] for row in index]
    assert result["authors"] == ["quick", "third", "slow"]
    assert [row["title"] for row in result["results"]] == ["short", "another", "long", "again", "missing"]
    assert result["frames"] == [(1, "short"), (2, "another"), (3, "long"), (4, "again"), (5, None)]
    assert all("_cover" not in row for row in result["results"])
    normal = refs.search("my dog again", "reel", compare=True)
    assert [row["title"] for row in normal["results"]] == [row["title"] for row in index[:6]]
    assert "like" not in normal


def test_wide_index_requires_video_evidence_for_post_aliases(monkeypatch):
    pages = iter([[], [{"href": ROOT + "p/" + key + "/", "title": key}
                       for key in ("source", "photo", "unknown", "video")]])
    monkeypatch.setattr(refs, "DDGS", lambda **kw: SimpleNamespace(text=lambda *a, **k: next(pages)))
    monkeypatch.setattr(refs.time, "sleep", lambda delay: None)
    monkeypatch.setattr(refs, "preview_counts", lambda row: {
        **row, "media": {"photo": "photo", "video": "video"}.get(row["title"]), "author": "elsewhere"})
    result = refs.search("ответ", "reel", compare=True, anchor=ANCHOR)
    assert result["queries"] == ["site:instagram.com/reel/ ответ", "site:instagram.com ответ"]
    assert [row["url"] for row in result["results"]] == [ROOT + "p/video/"]


def test_mixed_index_keeps_post_video_but_not_its_duplicate_or_photo(monkeypatch):
    rows = [{"href": ROOT + path + "?hl=en", "title": path}
            for path in ["p/other/", "reel/other/", "p/clip/", "p/still/"]]
    monkeypatch.setattr(refs, "DDGS", lambda **kw: SimpleNamespace(text=lambda *a, **k: rows))
    monkeypatch.setattr(refs, "preview_counts", lambda row: {
        **row, "media": "photo" if "still" in row["url"] else "video",
        "author": "sample" if "other" in row["url"] else "independent"})
    result = refs.search("reaction", "reel", compare=True, anchor=ANCHOR)
    assert [row["url"] for row in result["results"]] == [ROOT + "p/clip/"]
    assert result["attempts"] == 1


def test_like_needs_a_group_reel_search():
    for kind, compare in (("web", True), ("p", True), ("reel", False)):
        with pytest.raises(ValueError):
            refs.search("test", kind, compare=compare, anchor=ANCHOR)
