"""Endurecimiento del YAML y de los patrones: etiquetas explícitas, saltos finales (F5-E2)."""

import contextlib

import pytest

from rastro_sdk.formats import ID_RE as FORMAT_ID
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MachineError
from rastro_sdk.safe_yaml import SafeYamlError, safe_load
from rastro_sdk.serve import ID_RE as SERVE_ID
from rastro_sdk.transform import ID_RE as TRANSFORM_ID
from rastro_sdk.transform import RATE_RE, SEMVER_RE, TYPE_RE

TAGS = [
    "!!binary '***'",
    "!!set {a, b}",
    "!!omap [a: 1]",
    "!!pairs [a: 1]",
    "!!python/name:os.system",
    "!!python/object/apply:os.system ['id']",
    "!!timestamp Prueba",
    "!!bool maybe",
    "!!int abc",
    "!!float x",
]


@pytest.mark.parametrize("tag", TAGS)
def test_explicit_tags_only_machine_error(tag: str) -> None:
    text = f"display_name: {tag}\ninput: rastro.Domain\nsteps: [{{wait: 1}}]\n"
    with pytest.raises(MachineError):
        load_machine(text, source="custom")


@pytest.mark.parametrize("tag", TAGS)
def test_explicit_tags_safe_load_never_raises_other(tag: str) -> None:
    with contextlib.suppress(SafeYamlError):
        safe_load(f"a: {tag}\n")


@pytest.mark.parametrize(
    "rx, ok",
    [
        (TRANSFORM_ID, "a.b.c"),
        (TYPE_RE, "a.B"),
        (SEMVER_RE, "1.0.0"),
        (RATE_RE, "5/m"),
        (FORMAT_ID, "a.b"),
        (SERVE_ID, "abc_1"),
    ],
)
def test_sdk_patterns_reject_trailing_newline(rx, ok: str) -> None:  # type: ignore[no-untyped-def]
    assert rx.fullmatch(ok)
    assert not rx.fullmatch(ok + "\n")
