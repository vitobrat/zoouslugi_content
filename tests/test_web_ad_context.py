"""Check what the reference author can read from a public landing page."""

import json

import pytest

refs = pytest.importorskip("pi_runtime.instagram_reference")


def read(monkeypatch, text):
    class Page:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        def iter_content(self, size):
            yield json.dumps({"data": {"text": text, "url": "https://example.org/ad"}}).encode()

    calls = []

    def get(url, **options):
        calls.append(url)
        return Page()

    monkeypatch.setattr(refs.requests, "get", get)
    result = refs.read_article("https://example.org/ad")
    assert calls == ["https://r.jina.ai/https://example.org/ad"]
    return result["excerpt"]


def test_short_copy_stays_with_its_offer(monkeypatch):
    offer = "Покажите владельцам, чем отличаются два варианта одной услуги. " * 4
    text = f"Menu\nFAQ\n  Что входит в визит? \n\n{offer.strip()}\n\nСравнить условия\nPrivacy"
    assert read(monkeypatch, text) == f"Что входит в визит?\n{offer.strip()}\nСравнить условия"
    with pytest.raises(ValueError, match="Недостаточно"):
        read(monkeypatch, "Подключиться\n" * 100)


def test_short_context_never_displaces_the_original_body(monkeypatch):
    body = "A" * 220
    text = ("Найти услугу рядом с домом\n" + body + "\n") * 40
    excerpt = read(monkeypatch, text)
    assert excerpt.count(body) == 40
    assert len(excerpt) <= len("\n".join([body] * 40)) + 600
    assert read(monkeypatch, "Try it now\n" + "B" * 10001) == "B" * 10000
    assert read(monkeypatch, f"mail@example.org\n{body}\nCall 000-000-00-00") == body
