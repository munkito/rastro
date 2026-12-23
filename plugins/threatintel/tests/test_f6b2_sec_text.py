"""Escaneo de F6b-2 (F3, F5): textos y URL de las fuentes sin marcas bidi ni de anchura cero."""

from types import ModuleType

import pytest
from threatintel_tests_helpers import spec


def common() -> ModuleType:
    """El `_common` que ven los transforms cargados (el cargador no lo deja importar)."""
    g = spec("threatintel.urlhaus.url").func.__globals__["text"].__globals__
    mod = ModuleType("threatintel_common")
    mod.__dict__.update(g)
    return mod


HIDDEN = ["\u202e", "\u2066", "\u200b", "\u200f", "\u061c", "\ufeff", "\u2028", "\x85", "\x9b"]


@pytest.mark.parametrize("ch", HIDDEN)
def test_text_drops_bidi_zero_width_and_c1(ch: str) -> None:
    c = common()
    assert c.text(f"report{ch}fdp.exe") == "reportfdp.exe"


@pytest.mark.parametrize("ch", [*HIDDEN, "\n"])
def test_is_url_rejects_hidden_characters_and_newline(ch: str) -> None:
    c = common()
    assert c.is_url("https://example.com/a") is True
    assert c.is_url(f"https://example.com/a{ch}") is False
    assert c.is_url(f"https://exa{ch}mple.com/") is False
