"""Check what the reference author can read from a public landing page."""

import pytest

refs = pytest.importorskip("pi_runtime.instagram_reference")


def test_short_copy_stays_with_its_offer():
    offer = "Покажите владельцам, чем отличаются два варианта одной услуги. " * 4
    text = f"Menu\nFAQ\n  Что входит в визит? \n\n{offer.strip()}\n\nСравнить условия\nPrivacy"
    assert refs.article_excerpt(text) == f"Что входит в визит?\n{offer.strip()}\nСравнить условия"
    with pytest.raises(ValueError, match="Недостаточно"):
        refs.article_excerpt("Подключиться\n" * 100)


def test_short_context_never_displaces_the_original_body():
    body = "A" * 220
    text = ("Найти услугу рядом с домом\n" + body + "\n") * 40
    excerpt = refs.article_excerpt(text)
    assert excerpt.count(body) == 40
    assert len(excerpt) <= len("\n".join([body] * 40)) + 600
    assert refs.article_excerpt("Try it now\n" + "B" * 10001) == "B" * 10000
    assert refs.article_excerpt(f"mail@example.org\n{body}\nCall 000-000-00-00") == body
