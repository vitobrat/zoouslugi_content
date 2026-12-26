"""Verify the boundary between a service and adjacent offers without a network."""

import json
from unittest.mock import MagicMock

import pytest

from pi_runtime import instagram_reference as reader
from pi_runtime import product_lookup as catalog


PATH = "/services/10000000-1111-2222-3333-444444444444"
URL = catalog.ORIGIN + PATH
NEXT = URL[:-1] + "5"
TITLE = "Занятие"
BY = "в Москве от студии «Пример»"
TERM = "Хозяин пробует сам под наблюдением мастера."
OTHER = "Занятие с практикой"


def respond(monkeypatch, text, **fields):
    """Provide the fixed reader's response and record outgoing URLs."""
    data = {"url": URL, "title": TITLE + " в Москве", "text": text, **fields}
    request = MagicMock()
    request.return_value.__enter__.return_value.iter_content.return_value = [json.dumps({"data": data}).encode()]
    monkeypatch.setattr(reader.requests, "get", request)
    return request


def rows(first, second):
    """Parse two similar service titles with different descriptions."""
    def row(path, title, description):
        return (f"<article><a href=\"{path}\" aria-label=\"Открыть услугу {title}\"></a>"
                f"<h3>{title}</h3><p>{description}</p></article>")

    text = row(PATH, TITLE, first) + row(NEXT[len(catalog.ORIGIN):], OTHER, second)
    return catalog._parse(f"<html><body>{text}</body></html>".encode())["cards"]


def test_short_heading_and_claim_belong_to_same_id(monkeypatch):
    first, second = rows(TERM + " Адрес: скрыт.", "В цену входит второе занятие.")
    text = f"Услуги\n{TITLE}\n{TITLE}\n{BY}\n{TERM}\n{OTHER}\n{BY}\nВ цену входит второе занятие."
    request = respond(monkeypatch, text)
    expected = {"title": TITLE, "source": URL, "provider": BY}
    assert reader.read_product(URL, TITLE, first["conditionSha"]) == {**expected, "condition": TERM}
    assert request.call_args.args[0] == "https://r.jina.ai/" + URL
    assert not request.call_args.kwargs["allow_redirects"]
    assert reader.read_product(URL, TITLE, second["conditionSha"]) == expected


@pytest.mark.parametrize("changes", [
    {"url": NEXT}, {"finalUrl": NEXT}, {"finalUrl": URL + "?new=1"},
    {"title": OTHER}, {"httpStatus": 404},
])
def test_wrong_page_is_not_evidence(monkeypatch, changes):
    respond(monkeypatch, f"{TITLE}\n{BY}\n{TERM}", **changes)
    with pytest.raises(ValueError):
        reader.read_product(URL, TITLE)


@pytest.mark.parametrize("prefix", [OTHER, f"{TITLE}\nДругое", f"{OTHER}\n{BY}", "Условия других услуг"])
def test_matching_heading_in_tail_is_not_evidence(monkeypatch, prefix):
    respond(monkeypatch, f"{prefix}\n{TITLE}\n{BY}\n{TERM}")
    with pytest.raises(ValueError):
        reader.read_product(URL, TITLE)


@pytest.mark.parametrize("fragment", ["Хозяин пробует сам...", "", "Другое условие.", "Развернуть"])
def test_incomplete_or_different_terms_are_unknown(monkeypatch, fragment):
    card, _ = rows(TERM, "")
    respond(monkeypatch, f"{TITLE}\n{BY}\n{fragment}\n{OTHER}\n{BY}\n{TERM}")
    assert reader.read_product(URL, TITLE, card["conditionSha"]) == {
        "title": TITLE, "source": URL, "provider": BY}


def test_private_and_truncated_descriptions_are_not_used():
    cards = rows("Пишите нам на почту или звоните по телефону.", "Занятие начинается с игры...")
    assert all("conditionSha" not in card for card in cards)


def test_other_readers_keep_their_own_excerpt(monkeypatch):
    text = f"{TITLE}\n{BY}\n" + "\n".join([TERM] * 6)
    respond(monkeypatch, text)
    assert reader.read_article(URL)["excerpt"] == "\n".join([TERM] * 6)
    assert "excerpt" not in reader.read_product(URL, TITLE)
