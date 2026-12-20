"""Dos transforms pasivos y sin red para probar el protocolo remoto."""

from typing import Any

from rastro_sdk import transform
from rastro_sdk.results import InEntity, OutEntity

COMMON: dict[str, Any] = {"version": "1.0.0", "active": False, "timeout": 10.0}


@transform(
    id="ejemplo.saludo.dominio_a_saludo",
    input="rastro.Domain",
    outputs=["rastro.Phrase"],
    display_name="Saludo al dominio",
    description="Ejemplo: devuelve una frase con el dominio",
    settings={"prefijo": {"type": "string", "default": "Hola"}},
    **COMMON,
)
async def dominio_a_saludo(entity: InEntity, ctx: Any) -> list[OutEntity]:
    ctx.log("info", "1 resultado")
    return [
        ctx.entity(
            "rastro.Phrase", f"{ctx.settings['prefijo']} {entity.value}", link_label="saludo"
        )
    ]


@transform(
    id="ejemplo.saludo.frase_a_palabras",
    input="rastro.Phrase",
    outputs=["rastro.Phrase"],
    display_name="Contar palabras",
    description="Ejemplo: enriquece la frase con su número de palabras",
    **COMMON,
)
async def frase_a_palabras(entity: InEntity, ctx: Any) -> list[OutEntity]:
    # Mismo tipo y valor que la entrada: Rastro lo funde con ella (enriquecimiento).
    words = len(entity.value.split())
    return [ctx.entity("rastro.Phrase", entity.value, properties={"palabras": words})]
