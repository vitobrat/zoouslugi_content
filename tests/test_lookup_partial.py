"""Check privacy and ordinal preservation on mixed catalog pages."""

import hashlib
from html import escape
from urllib.parse import urlencode

import pytest

from pi_runtime import product_lookup as probe
from test_product_lookup import CARD, LOADING, PATH, ZERO, page, transport


SAFE = "Услуга\u00a012 34 56"
RISK = "Пример 12 34 567"
BASE = "https://zoouslugi.com"


def path(index):
    return PATH.replace("555555555555", f"{index:012d}")


def card(index, title):
    return CARD.replace(PATH, path(index)).replace("Выгул", escape(title))


def observe(transport, fragment, query="кролик"):
    """Use the HTTP decoder and assert the complete public envelope."""
    body = page(LOADING + fragment)
    transport.reply(body, headers=f"Content-Type: text/html\r\nContent-Length: {len(body)}\r\n")
    result = probe.lookup(query)
    assert result.pop("query") == query
    assert result.pop("url") == BASE + "/services?" + urlencode({"query": query, "offset": 0})
    assert result.pop("at")
    if result["state"] != "error":
        assert result.pop("sha256") == hashlib.sha256(body).hexdigest()
    return result


@pytest.mark.parametrize(("query", "hidden"), [
    ("кролик", {7: RISK}),
    ("передержка", {3: "Пример 12–34–56–78"}),
    ("тест", {1: "тест@example.org", 2: "ул. Примерная", 11: RISK, 12: "сайт.рф"}),
    ("тест", {i: RISK for i in range(1, 13)}),
])
def test_original_positions_and_only_visible_fields(transport, query, hidden):
    fragment = "".join(card(i, hidden.get(i, SAFE)) for i in range(1, 13))
    expected = [{"position": i, "url": BASE + path(i), "title": SAFE}
                for i in range(1, 13) if i not in hidden]
    assert observe(transport, fragment, query) == {"state": "partial", "total": 12, "cards": expected}
    transport.wrap.return_value.sendall.assert_called_once()


@pytest.mark.parametrize("title", [
    "Пример １２３４５６７", "Пример ²²²²²²²", "тел. Пример", "пароль", "https://example.org",
    "почта", "сайт.рф", "Пример <адрес>", "а@б", "a" * 24,
])
def test_no_marker_or_link_even_when_nothing_visible(transport, title):
    assert observe(transport, card(1, title)) == {"state": "partial", "total": 1, "cards": []}


@pytest.mark.parametrize("fragment", [
    card(1, RISK) + card(1, SAFE), card(1, SAFE) + card(1, RISK), card(1, RISK) * 2,
    card(1, RISK).replace(RISK, SAFE, 1), card(1, RISK).replace(path(1), path(1) + "?x"),
    card(1, RISK).replace("</h3>", "</h3><h3>Другое</h3>"),
    card(1, RISK) + card(2, "а" * 241), card(1, RISK) + card(2, "Пример\u200b"),
    card(1, RISK) + card(2, " "), card(1, RISK) + ZERO,
    card(1, RISK) + f"<a href=\"{PATH}\"></a>", "".join(card(i, RISK) for i in range(13)),
])
def test_structural_errors_are_never_reclassified(transport, fragment):
    assert observe(transport, fragment) == {"state": "error"}


def test_full_zero_loading_keep_their_shapes(transport):
    assert observe(transport, card(1, SAFE)) == {"state": "page", "cards": [{"url": BASE + path(1), "title": SAFE}]}
    assert observe(transport, ZERO) == {"state": "zero", "cards": []}
    assert observe(transport, "") == {"state": "loading"}
