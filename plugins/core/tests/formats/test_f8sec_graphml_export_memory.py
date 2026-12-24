"""GraphML: la exportación escribe el XML sobre la marcha (pasada dirigida del escaneo de F8).

Antes se construía un ElementTree entero, un objeto por nodo, enlace y dato: con propiedades
cortas ocupaba unas 28 veces el estado que mide el tope de la exportación (24 MiB de estado,
~700 MB en una API de 512 MiB). Ahora la memoria extra es del orden del propio fichero.
"""

import io
import tracemalloc
from typing import Any

import networkx as nx
from fmt_helpers import exporter, importer, src

from rastro_sdk.formats import ExportGraph

W = exporter("core.graphml").write
P = importer("core.graphml").parse


def _graph(ents: list[dict[str, Any]], links: list[dict[str, Any]] | None = None) -> ExportGraph:
    return ExportGraph(
        name="g",
        case_name="c",
        entities=ents,
        links=links or [],
        provenance=[],
        types=[],
        icons={},
        evidences=None,
        meta={},
    )


def _wide(n: int) -> ExportGraph:
    """Muchas propiedades cortas: lo que más objetos creaba por byte de estado."""
    ents = [
        {
            "id": f"e{i}",
            "type_id": "t",
            "value": "v",
            "x": 0.0,
            "y": 0.0,
            "weight": 1,
            "properties": {f"p{k}": k for k in range(100)},
        }
        for i in range(n)
    ]
    return _graph(ents)


def test_memoria_extra_del_orden_del_fichero() -> None:
    g = _wide(1500)
    tracemalloc.start()
    try:
        body = W(g)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak <= 3 * len(body), (peak, len(body))
    assert len(nx.read_graphml(io.BytesIO(body)).nodes) == 1500


def test_escapes_de_texto_y_atributos_ida_y_vuelta() -> None:
    raro = "a&b<c>d\"e'f\tg\nh\ri\x01j"
    ents = [
        {"id": 'n"1&<', "type_id": "t", "value": raro, "note": raro, "properties": {raro: raro}},
        {"id": "n2", "type_id": "t", "value": "", "properties": {}},
    ]
    links = [{"id": "l&1", "source_id": 'n"1&<', "target_id": "n2", "label": raro, "count": 2}]
    body = W(_graph(ents, links))
    assert b"\r" not in body
    g = nx.read_graphml(io.BytesIO(body))
    limpio = raro.replace("\x01", "")
    n1 = g.nodes['n"1&<']
    assert (n1["value"], n1["note"], n1[f"p:{limpio}"]) == (limpio, limpio, limpio)
    assert g.edges['n"1&<', "n2"]["label"] == limpio
    parsed = P(src(body, "x.graphml"))
    assert parsed.entities[0].value == limpio
    assert parsed.entities[0].properties == {limpio: limpio}
    assert parsed.links[0].count == 2


def test_grafo_vacio_y_enlace_sin_datos() -> None:
    assert len(nx.read_graphml(io.BytesIO(W(_graph([]))))) == 0
    ents = [{"id": "a", "type_id": "t", "value": "a"}, {"id": "b", "type_id": "t", "value": "b"}]
    links = [{"id": "l", "source_id": "a", "target_id": "b"}]
    g = nx.read_graphml(io.BytesIO(W(_graph(ents, links))))
    assert set(g.edges) == {("a", "b")}
