"""Escaneo de F6b-2 (pista): los textos de exposure sin marcas bidi ni de anchura cero."""

from types import ModuleType

import pytest
from exposure_tests_helpers import spec

HIDDEN = ["\u202e", "\u2066", "\u200b", "\u200f", "\u061c", "\ufeff", "\u2028"]


def common() -> ModuleType:
    g = spec("exposure.shodan.host").func.__globals__["text"].__globals__
    mod = ModuleType("exposure_common")
    mod.__dict__.update(g)
    return mod


@pytest.mark.parametrize("ch", HIDDEN)
def test_text_drops_bidi_and_zero_width(ch: str) -> None:
    assert common().text(f"nginx{ch}1.2") == "nginx1.2"
