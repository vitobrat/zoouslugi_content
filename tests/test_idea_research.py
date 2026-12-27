"""Verify public source boundaries and concurrent author decisions offline."""

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from pi_runtime.concept_board import submit
from workbench.infrastructure.executor import _idea_evidence


def test_advertising_distinguishes_the_original_from_optional_research(tmp_path):
    log = tmp_path / "references.jsonl"
    sources = [{"source": f"https://example.org/{i}"} for i in range(4)]
    start = {"status": "purpose", "purpose": "advertising", "skill": "hash"}
    ads = [{**s, "offer": "Занятие", "evidence": "Показ упражнения", "action": "Записаться"}
           for s in sources[:3]]
    choice = {"status": "selected", "purpose": "advertising", "compared": sources, "comparison": "Видно действие",
              "observation": "Второй показ раскрывает ошибку", **sources[3], "roles": ["story"]}
    commit = {"status": "committed", "concept": {"story": "Свой сюжет"}, "checked": 1, "difference": "Иная задача"}

    def evidence(*events):
        log.write_text("".join(json.dumps({"session_id": "mine", **row}) + "\n" for row in events))
        return _idea_evidence(log, "mine", {})

    for extra in ({}, {"ads": [], "supporting": []}, {"ads": ads[:1]}, {"ads": ads},
                  {"ads": ads, "supporting": [{**sources[0], "roles": ["marketing"], "observation": "Показ"}]}):
        selected, compared = evidence(start, {**choice, **extra}, commit)
        assert selected == {"session_id": "mine", **choice, **extra} and len(compared) == 4
    for invalid in ([ads[0]] * 2, [{**ads[0], "source": "https://example.org/unseen"}],
                    [{**ads[0], "action": " "}], [*ads, {**ads[0], **sources[3]}]):
        with pytest.raises(ValueError):
            evidence(start, {**choice, "ads": invalid}, commit)
    for bad in ([start, choice, {**commit, "session_id": "other"}], [start, commit, choice],
                [{**start, "skill": ""}, choice, commit], [start, choice, {**commit, "difference": ""}],
                [start, {**choice, "observation": " "}, commit], [start, {**choice, "compared": sources[:3]}, commit],
                [start, {**choice, "compared": [sources[3], sources[3], sources[1]]}, commit]):
        with pytest.raises(ValueError):
            evidence(*bad)


def pitch(story, image, mechanism="Вопрос зрителю"):
    return {"story": story, "image": image, "mechanism": mechanism, "argument": "Один бриф"}


def test_concurrent_authors_must_review_new_concepts_before_committing(tmp_path):
    a = pitch("Героиня опоздала на поезд", "Часы")
    b = pitch("Чем удивить друга", "Сюрприз")
    c = pitch("Два способа решить задачу", "Таблица")
    assert submit(tmp_path, "1", a, "")["checked"] == 0
    revision = submit(tmp_path, "2", b, "")["version"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda item: submit(tmp_path, *item, revision), [("2", b), ("3", c)]))
    assert sorted(result["status"] for result in results) == ["committed", "compare"]
    for index, result in enumerate(results):
        if result["status"] == "compare":
            assert len(result["others"]) == 2 and a in result["others"]
            assert submit(tmp_path, str(index + 2), [b, c][index], result["version"])["checked"] == 2
    assert len(submit(tmp_path, "4", a, "")["others"]) == 3


def test_discarded_proposal_never_reserves_a_story(tmp_path):
    discarded = pitch("Первый черновик", "Подушка")
    updated = pitch("Перерыв на работе", "Ноутбук")
    assert submit(tmp_path, "1", discarded, "", preview=True)["others"] == []
    assert submit(tmp_path, "2", discarded, "", preview=True)["others"] == []
    assert submit(tmp_path, "1", updated, "")["status"] == "committed"
    assert submit(tmp_path, "2", discarded, "")["others"] == [updated]


def test_duplicate_is_blocked_even_after_comparison_and_own_slot_can_retry(tmp_path):
    original = pitch("Где спрятался кот?", "Диван")
    submit(tmp_path, "1", original, "")
    assert submit(tmp_path, "1", original, "")["status"] == "committed"
    for copy in (pitch("ГДЕ спрятался кот!", "Кровать"), pitch("Ищи пса", "Диван")):
        review = submit(tmp_path, "2", copy, "")
        assert review["duplicate"]
        assert submit(tmp_path, "2", copy, review["version"])["status"] == "compare"
    assert submit(tmp_path, "2", pitch("Новый знакомый", "Портрет"), review["version"])["status"] == "committed"


def test_profile_uses_only_public_account_names_and_a_bounded_window(monkeypatch):
    refs = pytest.importorskip("pi_runtime.instagram_reference")
    for value in ("https://www.instagram.com/gavs.app/?hl=ru", "GAVS.app", "@gavs.app"):
        assert refs.profile_name(value) == "gavs.app"
    for value in ("https://example.org/account/", "../gavs.app", "a..b", "instagram.com/p/abc/", "a?url=file"):
        with pytest.raises(ValueError):
            refs.profile_name(value)
    posts = [SimpleNamespace(typename="GraphVideo", shortcode=f"post{i}",
                             _node={"media_type": 2, "user": {"username": "collaborator"},
                                    "caption": {"text": "Public"}, "like_count": 45}) for i in range(50)]
    account = SimpleNamespace(is_private=False, biography="public", get_posts=lambda: iter(posts))
    monkeypatch.setattr(refs.Profile, "from_username", lambda context, name: account)
    result = refs.profile("gavs.app", 2)
    assert len(result["results"]) == 12
    first = result["results"][0]
    assert first["url"] == "https://www.instagram.com/reel/post12/"
    assert first["author"] == "collaborator" and first["likes"] == 45 and first["comments"] is None
    account.is_private = True
    with pytest.raises(ValueError):
        refs.profile("closed", 1)


def test_public_preview_cache_coalesces_only_same_page_and_brief(tmp_path):
    refs = pytest.importorskip("pi_runtime.instagram_reference")
    calls = []

    def load():
        calls.append(True)
        return {"results": [{"url": "https://www.instagram.com/p/first/"}]}

    for folder in (tmp_path / "a", tmp_path / "b"):
        folder.mkdir()
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda page: refs.shared_read(folder, ("profile", "sample", page), load),
                                    [1, 1, 2]))
        assert sum(bool(row.get("cached")) for row in results) == 1
    assert len(calls) == 4


def test_view_aliases_share_only_the_same_shortcode_page_and_time(tmp_path, monkeypatch):
    """Keep the caller's URL while sharing the physical read across aliases."""
    refs = pytest.importorskip("pi_runtime.instagram_reference")
    first = "https://www.instagram.com/p/Abc/"
    alias = "https://instagram.com/reel/Abc"
    calls = []

    def inspect(url, start, at):
        calls.append((url, start, at))
        return {"source": url, "frames": [{"label": str(start)}]}

    monkeypatch.setattr(refs, "inspect_post", inspect)
    urls = [first, alias] * 5
    with ThreadPoolExecutor(10) as pool:
        rows = list(pool.map(lambda url: refs.shared_view(tmp_path, url, 1, None), urls))
    assert [row["source"] for row in rows] == urls
    assert len(calls) == 1 and sum(bool(row.get("cached")) for row in rows) == 9
    for url, start, at in ((first, 2, None), (alias, 1, 0), (alias.lower(), 1, None)):
        assert not refs.shared_view(tmp_path, url, start, at).get("cached")
    with pytest.raises(ValueError):
        refs.shared_view(tmp_path, first + "?invalid", 1, None)
    assert len(calls) == 4
