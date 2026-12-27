"""Check discovery of profile leads without granting them article or post status."""

from unittest.mock import Mock

from pi_runtime import instagram_reference as refs


def test_web_search_keeps_leads_separate_from_articles(monkeypatch):
    """A missing article must not prompt another request or automatic profile reads."""
    urls = [
        "https://instagram.com/WalkDogRu",
        "https://www.instagram.com/walkdogru/reel/Example1234/",
        "https://www.instagram.com/paws.app/reels/",
        "https://instagram.com/qpawsapp?hl=en",
        "https://instagram.com/petsee.ru/p/Example1235/#part",
        "https://instagram.com/other/reels/Example1236/?igsh=private",
        "https://instagram.com/demo_user/reel/Example1237/",
        "https://www.instagram.com/extra/",
    ]
    index = Mock()
    rows = [{"href": url, "title": "@not_evidence"} for url in urls]
    index.text.return_value = rows
    monkeypatch.setattr(refs, "DDGS", lambda **kwargs: index)
    monkeypatch.setattr(refs, "Instaloader", Mock(side_effect=AssertionError))
    expected = ["walkdogru", "paws.app", "qpawsapp", "petsee.ru", "other", "demo_user"]
    response = refs.search("site:instagram.com пример", "web", compare=True)
    index.text.assert_called_once()
    assert response["results"] == []
    assert response["profile_hints"] == expected
    assert all(refs.profile_name(name) == name for name in expected)
    assert "private" not in str(response)
    article = {"href": "https://example.org/article", "title": "Article"}
    rows.insert(0, article)
    mixed = refs.search("example", "web", compare=True)
    assert mixed["results"] == [{"url": article["href"], "title": "Article", "snippet": ""}]
    assert mixed["profile_hints"] == expected
    index.text.return_value = [article]
    assert "profile_hints" not in refs.search("article", "web", compare=True)


def test_ignore_routes_redirects_and_ambiguous_names():
    """Only direct HTTPS paths with a valid account component can suggest a profile."""
    paths = [
        "p/", "reel/", "reels/", "reels/audio/", "share/reel/DhDI0XcIDYG/", "stories/",
        "explore/", "accounts/login/?next=/pet/", "DIRECT/", "reel/DhDI0XcIDYG/", "p/DhDI0XcIDYG/",
        "download/", "channels/", "popular/", "popular/dog-mom-memes", "dog/reel/bad/", "dog/reels/audio/",
        "dog/tagged", ".hidden", "name.", "dog..cat",
        "a" * 31, "a%2fb", "Kat", "dog\\@hidden", "one/\n", "?next=/dog/",
    ]
    assert refs.profile_hints(["https://instagram.com/" + path for path in paths] + [
        "http://instagram.com/dog/", "https://instagram.com.example.org/dog/",
        "https://www.instagram.com@other.org/dog/", "https://instagram.com:443/dog/",
        "https://example.org/?url=https://instagram.com/dog/", "https://l.instagram.com/dog/",
    ]) == []


def test_plain_search_keeps_only_url_leads_when_wider_search_fails(monkeypatch):
    """An incomplete result can suggest a profile but cannot prove a viewed story."""
    index = Mock()
    index.text.side_effect = [
        [{"href": "https://instagram.com/quiet_walks/", "title": "@wrong", "body": "not evidence"},
         {"href": "https://instagram.com/popular/", "title": "@another"}],
        refs.DDGSException("private"),
    ]
    monkeypatch.setattr(refs, "DDGS", lambda **kwargs: index)
    monkeypatch.setattr(refs.time, "sleep", lambda _: None)
    monkeypatch.setattr(refs, "Instaloader", Mock(side_effect=AssertionError))
    reply = refs.search("почему он несет поводок к двери", "reel", compare=True, covers=True)
    assert reply["profile_hints"] == ["quiet_walks"]
    assert reply["results"] == reply["frames"] == []
    assert "DDGSException" in reply["partial"] and "private" not in str(reply)
    assert "authors" not in reply and "like" not in reply
    assert reply["attempts"] == index.text.call_count == 2


def test_like_keeps_other_profiles_by_exact_handle_beside_a_video(monkeypatch):
    """The anchor must not occupy a lead slot or hide a similarly named account."""
    index = Mock()
    names = ["walk", "walk.by", "walk_uk", "walks", "open", "maps", "local"]
    rows = [{"href": "https://instagram.com/" + name, "title": name} for name in names]
    url = "https://instagram.com/reel/Example1234/"
    index.text.return_value = rows + [{"href": url, "title": "route"}]
    monkeypatch.setattr(refs, "DDGS", lambda **kwargs: index)
    monkeypatch.setattr(refs, "preview_counts", lambda row: {**row, "author": "guide", "media": "video"})
    anchor = {"url": "https://instagram.com/reel/source/", "author": "Walk"}
    reply = refs.search("сравни два маршрута на одной карте", "reel", compare=True, anchor=anchor)
    assert reply["profile_hints"] == names[1:]
    assert reply["authors"] == ["guide"] and len(reply["results"]) == 1
    assert "partial" not in reply and "next" not in reply
    index.text.assert_called_once()


def test_wider_search_failure_with_no_new_lead_remains_an_error(monkeypatch):
    """Never turn an outage or a rate limit into a successful empty search."""
    import pytest

    index = Mock()
    monkeypatch.setattr(refs, "DDGS", lambda **kwargs: index)
    monkeypatch.setattr(refs.time, "sleep", lambda _: None)
    anchor = {"url": "https://instagram.com/reel/source/", "author": "sample"}
    for name, error in (("sample", refs.DDGSException), ("another", refs.RatelimitException)):
        index.text.side_effect = [[{"href": "https://instagram.com/" + name, "title": ""}], error("offline")]
        with pytest.raises(error):
            refs.search("why my dog waits by the door", "reel", compare=True, anchor=anchor)
