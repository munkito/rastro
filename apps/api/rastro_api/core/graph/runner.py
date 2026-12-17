"""Ejecución pura de un lote de operaciones sobre un `GraphState` (todo o nada)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from rastro_api.core.graph import ops_entities, ops_links, ops_misc, restore
from rastro_api.core.graph.model import Effect
from rastro_api.core.graph.state import GraphState
from rastro_api.core.graph.validate import Problem

APPLIERS: dict[str, Callable[[GraphState, dict[str, Any]], None]] = {
    "add_entities": ops_entities.add_entities,
    "update_entity": ops_entities.update_entity,
    "delete": ops_misc.delete,
    "add_links": ops_links.add_links,
    "update_link": ops_links.update_link,
    "move": ops_misc.move,
    "restore": restore.restore,
}


@dataclass(frozen=True)
class IndexedOp:
    """Una operación nueva y su posición en la petición (para el `loc` de los errores)."""

    index: int
    type: str
    payload: dict[str, Any]


def run_batch(st: GraphState, ops: Sequence[IndexedOp]) -> list[list[Effect]]:
    """Aplica las operaciones en orden y devuelve los `effects` de cada una.

    Lanza `Problem` con `loc = ("ops", i, ...)` en la primera inválida, o `NeedMore` si falta
    algo por cargar. En ambos casos el estado se descarta: nada se ha escrito todavía.
    """
    out: list[list[Effect]] = []
    for op in ops:
        st.begin(op.index)
        try:
            APPLIERS[op.type](st, op.payload)
        except Problem as exc:
            raise exc.under("ops", op.index) from None
        out.append(st.effects)
    return out
