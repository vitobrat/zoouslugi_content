"""Verify the comparison context returned by the public Instagram reader."""

from types import SimpleNamespace

import pytest

refs = pytest.importorskip("pi_runtime.instagram_reference")


def video(code, **fields):
    """Make only the public fields available; extra lookups fail."""
    data = {"media_type": 2, "user": {"username": "demo"}, "taken_at": 1735689600, **fields}
    return SimpleNamespace(typename="GraphVideo", shortcode=code, _node=data)


def test_search_and_view_distinguish_plays_from_views(monkeypatch, tmp_path):
    post = video("abc", view_count=0, play_count=28, comment_count=2, like_count=9)
    post.mediacount, post.is_video, post.video_url, post.caption = 1, True, "unused", "demo"
    monkeypatch.setattr(refs.Post, "from_shortcode", lambda context, code: post)
    monkeypatch.setattr(refs, "video_frames", lambda *args: [("0 s", b"sample")])
    url = "https://www.instagram.com/reel/abc/"
    found = refs.preview_counts({"url": url})
    opened = refs.shared_view(tmp_path, url, 1, None)
    for row in (found, opened):
        assert row["author"] == "demo" and row["published"] == "2025-01-01"
        assert row["views"] == 0 and row["plays"] == 28
        assert row["comments"] == 2 and row["likes"] == 9


def test_hidden_or_missing_never_becomes_zero_or_plays():
    post = video("x", like_and_view_counts_disabled=True, like_count=40, view_count=12,
                 play_count=19, comment_count=0)
    hidden = refs.engagement(post)
    assert hidden["likes"] is hidden["views"] is hidden["plays"] is None
    assert hidden["comments"] == 0
    invalid = refs.engagement(video("y", view_count=False, play_count=3, taken_at=10**30, user={}))
    assert invalid["views"] is invalid["author"] is None and invalid["plays"] == 3
    assert "published" not in invalid
    assert "views" not in refs.engagement(video("z", media_type=8, view_count=99))


def test_profile_uses_actual_author_format_and_distinct_known_counts(monkeypatch):
    posts = [
        video("a", like_count=0, comment_count=4, play_count=10),
        video("b", like_count=20, comment_count=0, play_count=40),
        video("b", like_count=20, comment_count=0, play_count=40),
        video("c", like_count=10, comment_count=-1, play_count=20),
        video("d", like_count=10000, comment_count=2, play_count=30),
        video("e", like_count=10000, user={"username": "other"}),
        video("f", like_count=10000, user=None),
        video("g", like_count=10000, media_type=1),
        video("h", like_count=10000, like_and_view_counts_disabled=True),
    ]
    account = SimpleNamespace(is_private=False, biography="", get_posts=lambda: iter(posts))
    monkeypatch.setattr(refs.Profile, "from_username", lambda context, name: account)
    result = refs.profile("other", 1)
    assert [r["url"].split("/")[-2] for r in result["results"]] == list("abbcdefgh")
    group, = result["peer_medians"]
    assert group == {"author": "demo", "media": "video", "positions": [1, 2, 4, 5, 9],
                     "likes": {"n": 4, "median": 15}, "plays": {"n": 4, "median": 25}}
    assert "peer_medians" not in refs.profile("other", 2)
