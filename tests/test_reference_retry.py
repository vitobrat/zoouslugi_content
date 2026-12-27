"""Verify bounded retries without making public network requests."""

import pytest

refs = pytest.importorskip("pi_runtime.instagram_reference")


def test_search_can_recover_once_but_does_not_retry_rate_limits(monkeypatch):
    calls = []

    class Index:
        def text(self, phrase, **options):
            calls.append(options["backend"])
            if len(calls) == 1:
                raise refs.DDGSException("offline")
            if len(calls) > 2:
                raise refs.RatelimitException("busy")
            return [{"href": "https://www.instagram.com/p/demo/", "title": "sample"}]

    monkeypatch.setattr(refs, "DDGS", lambda **options: Index())
    assert refs.search("пример", "p")["results"][0]["title"] == "sample"
    with pytest.raises(refs.RatelimitException):
        refs.search("пример", "p")
    assert calls == ["brave", "duckduckgo", "brave"]


@pytest.mark.parametrize("first", ["empty", "error", "timeout"])
def test_instagram_retry_broadens_index_scope_but_preserves_requested_format(monkeypatch, first):
    """Keep actual permalinks in rank order, never index redirects or profile links."""
    searches = []
    prefix = "https://www.instagram.com/"

    class Index:
        def text(self, phrase, **options):
            searches.append((phrase, options["region"], options["page"]))
            if len(searches) == 1:
                if first == "error":
                    raise refs.DDGSException("unavailable")
                if first == "timeout":
                    raise refs.requests.Timeout
                return [{"href": prefix + "p/wrong/", "title": "wrong format"}]
            return [{"href": prefix + path, "title": str(i)} for i, path in enumerate([
                "reel9/reel/Ab-12345678/?hl=en", "reel/Ab-12345678/", "p/wrong/", "share/reel/Ab-12345678/",
                "accounts/login/?next=/reel/abc/", "reels/C_d12345678#part", "user/", "reel/item/embed/",
                "reels/audio/", "reels/videos/",
            ])] + [{"href": "https://instagram.com.example.org/reel/fake/", "title": "wrong site"}]

    monkeypatch.setattr(refs, "DDGS", lambda **options: Index())
    monkeypatch.setattr(refs, "preview_counts", lambda row: row)
    monkeypatch.setattr(refs.time, "sleep", lambda _: None)
    got = refs.search("pet sitter", "reel", compare=True, page=2)
    assert searches == [("site:instagram.com/reel/ pet sitter", "us-en", 2),
                        ("site:instagram.com pet sitter", "us-en", 2)]
    assert got["queries"] == [s[0] for s in searches] and got["attempts"] == 2
    assert [(r["url"], r["title"]) for r in got["results"]] == [
        (prefix + "reel/Ab-12345678/", "0"), (prefix + "reel/C_d12345678/", "5")]


def test_slow_index_failure_leaves_time_for_another_source(monkeypatch):
    """Do not spend the remaining tool budget retrying a stalled index."""
    clock = iter([0, 13])

    class Index:
        def text(self, phrase, **options):
            assert options["backend"] == "brave"
            raise refs.DDGSException("slow")

    monkeypatch.setattr(refs, "DDGS", lambda **options: Index())
    monkeypatch.setattr(refs.time, "monotonic", lambda: next(clock))
    with pytest.raises(refs.DDGSException):
        refs.search("собака", "reel", compare=True)


def test_instagram_search_stops_on_empty_second_attempt_or_limit(monkeypatch):
    """An empty page and a rate limit have distinct outcomes."""
    calls = []

    class Index:
        def text(self, phrase, **options):
            calls.append(phrase)
            if len(calls) > 2:
                raise refs.RatelimitException("busy")
            return []

    monkeypatch.setattr(refs, "DDGS", lambda **options: Index())
    monkeypatch.setattr(refs.time, "sleep", lambda _: None)
    assert refs.search("запись", "p", compare=True)["results"] == []
    with pytest.raises(refs.RatelimitException):
        refs.search("запись", "p", compare=True)
    assert len(calls) == 3


def test_view_timeout_retries_only_once(monkeypatch):
    calls = []

    def unavailable(*args):
        calls.append(args)
        raise refs.requests.ReadTimeout

    monkeypatch.setattr(refs, "view", unavailable)
    with pytest.raises(refs.requests.ReadTimeout):
        refs.inspect_post("https://www.instagram.com/p/demo/", 1)
    assert len(calls) == 2


def test_compare_preserves_relevance_and_keeps_unavailable_hits(monkeypatch):
    class Index:
        def text(self, phrase, **options):
            return [{"href": f"https://www.instagram.com/p/{code}/", "title": code}
                    for code in ["error", "hidden", "empty", "high", "missing", "low"]]

    def post(context, code):
        if code == "error":
            raise refs.requests.Timeout
        data = {
            "hidden": {"like_and_view_counts_disabled": True, "like_count": 123, "comment_count": 4},
            "empty": {"like_count": 0, "comment_count": 0},
            "high": {"like_count": 6000, "comment_count": 120},
            "missing": {"edge_media_preview_like": {"count": 0}, "comment_count": -1},
            "low": {"like_count": 15, "comment_count": 4},
        }
        return refs.Post(context, {"shortcode": code, **data[code]})

    monkeypatch.setattr(refs, "DDGS", lambda **options: Index())
    monkeypatch.setattr(refs.Post, "from_shortcode", post)
    hits = refs.search("поделитесь фотографией", "p", compare=True)["results"]
    assert [(h["title"], h["likes"], h["comments"]) for h in hits] == [
        ("error", None, None), ("hidden", None, 4), ("empty", 0, 0),
        ("high", 6000, 120), ("missing", None, None), ("low", 15, 4),
    ]


def test_idea_search_routes_languages_and_keeps_signed_covers_private(monkeypatch):
    import io
    from PIL import Image

    queries = []

    class Index:
        def text(self, phrase, **options):
            queries.append((phrase, options["region"], options["page"]))
            if options["region"] == "ru-ru" and phrase.startswith("site:"):
                return [{"href": "https://www.instagram.com/p/foo/", "title": "Title"},
                        {"href": "https://instagram.com/demo/p/Ab_12345678/", "title": "Alias"}]
            return [{"href": "https://www.instagram.com/p/foo/" if phrase.startswith("site:") else "https://example.org/a",
                     "title": "Title", "body": "Snippet"}]

    monkeypatch.setattr(refs, "DDGS", lambda **options: Index())
    cover = {"image_versions2": {"candidates": [{"url": "https://static.cdninstagram.com/x?private"}]}}
    monkeypatch.setattr(refs.Post, "from_shortcode", lambda context, code: refs.Post(context, {
        "shortcode": code, "media_type": 8, "carousel_media": [cover, {}], "caption": {"text": "Test"}}))
    buf = io.BytesIO()
    Image.new("RGB", (410, 512), "red").save(buf, "JPEG")
    monkeypatch.setattr(refs, "fetch_media", lambda *args, **kwargs: buf.getvalue())
    got = refs.search("story", "p", compare=True, page=2, covers=True)
    assert got["results"][0]["total_items"] == 2 and got["results"][0]["media"] == "carousel"
    assert got["results"][0]["caption"] == "Test" and "private" not in str(got)
    image = Image.open(io.BytesIO(refs.base64.b64decode(got["frames"][0]["jpeg"])))
    assert image.width <= 180 and image.height <= 220
    assert refs.search("истории", "web", compare=True)["results"][0]["snippet"] == "Snippet"
    refs.search("story", "web", compare=True, region="ru-ru")
    legacy = refs.search("story", "p")
    assert legacy == {"attempts": 1, "results": [{"url": "https://www.instagram.com/p/foo/", "title": "Title"}]}
    assert queries == [("site:instagram.com/p/ story", "us-en", 2), ("истории", "ru-ru", 1),
                       ("story", "ru-ru", 1), ("site:instagram.com/p/ story", "ru-ru", 1)]


def test_browser_coalesces_public_results_but_not_across_briefs(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from pi_runtime import reference_browser as browser

    calls = []

    def opened(url):
        calls.append(url)
        return {"source": url, "browser": {"outcome": "partial", "opened": True}, "excerpt": "public"}

    monkeypatch.setattr(browser, "_open", opened)
    url = "https://example.org/article"
    for group in (tmp_path / "a", tmp_path / "b"):
        group.mkdir()
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(lambda _: browser.inspect(url, group), range(5)))
        assert sum(r["browser"]["opened"] for r in results) == 1
        assert sum(r["browser"]["cached"] for r in results) == 4
    assert calls == [url, url]


def test_browser_challenge_pauses_only_the_affected_site(monkeypatch, tmp_path):
    from pi_runtime import reference_browser as browser

    def blocked(url):
        return {"error": "limit", "browser": {"outcome": "blocked", "opened": True}}

    monkeypatch.setattr(browser, "_open", blocked)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert browser.inspect("https://www.instagram.com/p/abc/", a)["browser"]["outcome"] == "blocked"
    assert browser.inspect("https://instagram.com/reel/def/", b)["browser"]["outcome"] == "paused"
    assert browser.inspect("https://example.org/a", a)["browser"]["outcome"] == "blocked"
    with pytest.raises(ValueError):
        browser.inspect("https://www.instagram.com/accounts/", b)


def test_unavailable_browser_read_is_not_repeated_for_tracking_aliases(monkeypatch, tmp_path):
    from pi_runtime import reference_browser as browser

    calls = []

    def failed(url):
        calls.append(url)
        return {"error": "empty", "browser": {"outcome": "unavailable", "opened": True}}

    monkeypatch.setattr(browser, "_open", failed)
    brief = tmp_path / "brief"
    brief.mkdir()
    url = "https://example.org/article"
    assert browser.inspect(url, brief)["error"] == "empty"
    copy = browser.inspect(url + "?utm_source=test#anchor", brief)
    assert copy["error"] == "empty" and copy["browser"]["cached"] and not copy["browser"]["opened"]
    assert calls == [url]
