"""Pruebas directas de los transforms del ejemplo remoto (sin servidor)."""

import importlib.util
from pathlib import Path

from rastro_sdk.results import InEntity
from rastro_sdk.testing import FakeContext

path = Path(__file__).parents[1] / "transforms" / "saludo.py"
spec = importlib.util.spec_from_file_location("ejemplo_saludo", path)
assert spec is not None and spec.loader is not None
saludo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(saludo)


async def test_saludo() -> None:
    ctx = FakeContext(settings={"prefijo": "Hola"})
    [out] = await saludo.dominio_a_saludo(InEntity("rastro.Domain", "example.com"), ctx)
    assert (out.type_id, out.value, out.link_label) == (
        "rastro.Phrase",
        "Hola example.com",
        "saludo",
    )


async def test_palabras() -> None:
    [out] = await saludo.frase_a_palabras(InEntity("rastro.Phrase", "uno dos tres"), FakeContext())
    assert out.value == "uno dos tres" and out.properties == {"palabras": 3}
