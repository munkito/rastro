"""Pruebas adversariales del contrato `active` de `@transform` (F6-01), escritas sin ver la implementación."""

from typing import Any

import pytest

from rastro_sdk import TransformSpecError, spec_of, transform
from rastro_sdk.results import InEntity
from rastro_sdk.testing import FakeContext

BASE: dict[str, Any] = dict(
    id="demo.adv.x",
    display_name="X",
    input="rastro.Domain",
    outputs=["rastro.IPv4Address"],
    description="d",
    source="s",
    version="1.0.0",
)


@pytest.mark.parametrize(
    "bad",
    [None, "true", "false", "True", "", 0, 1, 0.0, 1.0, [], [True], {}, object(), b"\x01"],
    ids=repr,
)
def test_active_no_booleano_se_rechaza_nombrando_active(bad: object) -> None:
    """Solo `True`/`False` valen: nada «parecido» a un booleano se acepta ni se convierte."""
    with pytest.raises(TransformSpecError, match="active"):
        transform(**BASE, active=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("ok", [True, False])
def test_active_booleano_se_expone_tal_cual(ok: bool) -> None:
    @transform(**BASE, active=ok)
    async def fn(entity: InEntity, ctx: FakeContext) -> list[Any]:
        return []

    assert spec_of(fn).active is ok


def test_active_es_obligatorio_aunque_el_resto_este_completo() -> None:
    with pytest.raises(TransformSpecError, match="active"):
        transform(**BASE)  # type: ignore[call-arg]


def test_error_de_active_no_registra_la_funcion() -> None:
    """Un decorador rechazado no deja una especificación a medias en la función."""

    async def fn(entity: InEntity, ctx: FakeContext) -> list[Any]:
        return []

    with pytest.raises(TransformSpecError):
        transform(**BASE, active="true")(fn)  # type: ignore[arg-type]
    with pytest.raises(Exception):
        spec_of(fn)


def test_active_con_subclase_de_int_no_se_cuela() -> None:
    """`numpy.bool_`-like: una subclase de int distinta de bool no es un booleano."""

    class Flag(int):
        pass

    with pytest.raises(TransformSpecError, match="active"):
        transform(**BASE, active=Flag(1))  # type: ignore[arg-type]
