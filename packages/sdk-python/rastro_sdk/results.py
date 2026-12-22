"""Lo que recibe y devuelve un transform (PROMPT §6.1)."""

from dataclasses import dataclass, field
from typing import Any, Literal

LinkStyle = Literal["solid", "dashed", "dotted"]


@dataclass(frozen=True)
class InEntity:
    """La entidad de entrada, tal como está en el grafo."""

    type_id: str
    value: str
    properties: dict[str, Any] = field(default_factory=dict)
    id: str | None = None


@dataclass(frozen=True)
class OutEntity:
    """Una entidad de salida y el enlace que la une a la entrada (de la entrada a ella).

    `attribution` es la atribución propia de este resultado (p. ej. «Licencia del registro:
    CC-BY-4.0» cuando la licencia cambia de un registro a otro). El núcleo la añade, tras « · », a
    la de la fuente (`sources[].attribution`) en la procedencia de la entidad y de su enlace
    (F6b1-12); vacía, la procedencia lleva solo la de la fuente.
    """

    type_id: str
    value: str
    properties: dict[str, Any] = field(default_factory=dict)
    link_label: str = ""
    link_properties: dict[str, Any] = field(default_factory=dict)
    link_style: LinkStyle = "solid"
    link_color: str | None = None
    link_thickness: int = 1
    note: str = ""
    weight: int = 0
    bookmark: str | None = None
    attribution: str = ""
