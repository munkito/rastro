"""F6 (F5, F37): GraphML y mtgx se leen en tiempo lineal aunque se aniden nodos, y la vista previa
de mtgx no monta una etiqueta con millones de atributos."""

from typing import Any

import pytest
from fmt_helpers import importer, make_zip, src

from rastro_sdk import safe_guard
from rastro_sdk.safe_io import FormatError

GRAPHML = importer("core.graphml")
MTGX = importer("core.mtgx")
NS = 'xmlns="http://graphml.graphdrawing.org/xmlns"'
MT = 'xmlns:mtg="http://maltego.paterva.com/xml/mtgx"'
DEPTH = 300


def _count_calls(fn: Any, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls = [0]
    g = fn.__globals__
    real = g["_local"]

    def counting(tag: Any) -> str:
        calls[0] += 1
        return real(tag)  # type: ignore[no-any-return]

    monkeypatch.setitem(g, "_local", counting)
    return calls


def _count_finds(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Cuántos elementos recorre la búsqueda de la entidad de cada nodo."""
    calls = [0]
    g = MTGX.parse.__globals__
    real = g["_local"]

    def counting(tag: Any) -> str:
        calls[0] += 1
        return real(tag)  # type: ignore[no-any-return]

    monkeypatch.setitem(g, "_local", counting)
    return calls


def _nested_graphml() -> bytes:
    open_ = "".join(f'<node id="n{i}"><data key="k">v</data><data>' for i in range(DEPTH))
    close = "</data></node>" * DEPTH
    return f"<graphml {NS}><graph>{open_}{close}</graph></graphml>".encode()


def test_f6sec_f5_graphml_anidado_es_lineal(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _count_calls(GRAPHML.parse, monkeypatch)
    out = GRAPHML.parse(src(_nested_graphml(), "a.graphml"))
    assert len(out.entities) == DEPTH
    # lineal: unas decenas de llamadas por nodo; cuadrático serían ~DEPTH**2 / 2 = 45 000
    assert calls[0] < DEPTH * 40


def test_f6sec_f5_graphml_yed_sigue_leyendo_geometria() -> None:
    xml = (
        f'<graphml {NS} xmlns:y="http://www.yworks.com/xml/graphml"><graph>'
        '<node id="a"><data key="d"><y:ShapeNode><y:Geometry x="5" y="7"/>'
        "<y:NodeLabel>Hola</y:NodeLabel></y:ShapeNode></data></node></graph></graphml>"
    ).encode()
    ent = GRAPHML.parse(src(xml, "a.graphml")).entities[0]
    assert (ent.x, ent.y, ent.value) == (5.0, 7.0, "Hola")


def _nested_mtgx() -> bytes:
    open_ = "".join(f'<node id="n{i}"><data/><graph>' for i in range(DEPTH))
    close = "</graph></node>" * DEPTH
    return f"<graphml {NS} {MT}><graph>{open_}{close}</graph></graphml>".encode()


def test_f6sec_f5_mtgx_anidado_es_lineal(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _count_finds(monkeypatch)
    data = make_zip({"Graphs/G.graphml": _nested_mtgx()})
    MTGX.parse(src(data, "a.mtgx", mapping={"types": {}}))
    assert calls[0] < DEPTH * 40


def test_f6sec_f37_preview_mtgx_rechaza_etiqueta_con_muchos_atributos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(safe_guard, "MAX_TAG_ATTRS", 20)
    attrs = " ".join(f'a{i}=""' for i in range(50))
    xml = f"<graphml {NS} {MT}><graph><node {attrs}/></graph></graphml>".encode()
    assert MTGX.preview_func is not None
    with pytest.raises(FormatError) as exc:
        MTGX.preview_func(src(make_zip({"Graphs/G.graphml": xml}), "a.mtgx"))
    assert exc.value.code == "xml_too_big"
