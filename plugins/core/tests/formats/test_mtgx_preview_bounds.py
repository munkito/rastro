"""La vista previa de un .mtgx no monta el DOM entero: memoria y tiempo acotados (hallazgo F5)."""

import tracemalloc

import pytest
from fmt_helpers import importer, make_zip, src

from rastro_sdk.safe_io import FormatError

SPEC = importer("core.mtgx")
HEAD = (
    '<graphml xmlns="http://graphml.graphdrawing.org/xmlns" '
    'xmlns:mtg="http://maltego.paterva.com/xml/mtgx">'
)
ENT = '<node id="{i}"><data><mtg:MaltegoEntity type="maltego.Domain"/></data></node>'


def _nodes(n: int) -> str:
    return "".join(f'<node id="n{i * 7919 % 1000003}"/>' for i in range(n))


def _preview(xml: bytes) -> object:
    assert SPEC.preview_func is not None
    return SPEC.preview_func(src(make_zip({"Graphs/G.graphml": xml}), "a.mtgx"))


def _ns() -> dict[str, object]:
    """El espacio de nombres del plugin (no se registra en sys.modules)."""
    assert SPEC.preview_func is not None
    return SPEC.preview_func.__globals__


def test_cuenta_tipos_en_streaming() -> None:
    body = "".join(ENT.format(i=i) for i in range(50))
    pv = _preview((HEAD + "<graph>" + body + "</graph></graphml>").encode())
    assert pv.types_found == {"maltego.Domain": 50}  # type: ignore[attr-defined]


def test_memoria_acotada_con_muchos_elementos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(_ns(), "PREVIEW_DEADLINE", 600.0)  # tracemalloc frena mucho
    xml = (HEAD + "<graph>" + _nodes(300_000) + "</graph></graphml>").encode()
    data = make_zip({"Graphs/G.graphml": xml})
    assert SPEC.preview_func is not None
    tracemalloc.start()
    SPEC.preview_func(src(data, "a.mtgx"))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    # descomprimir el miembro cuesta ~2 copias; un DOM de 300 000 elementos, más de 30 MB
    assert peak < 2 * len(xml) + 8 * 1024 * 1024


def test_demasiados_elementos_se_rechazan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(_ns(), "PREVIEW_MAX_ELEMENTS", 1_000)
    xml = (HEAD + "<graph>" + _nodes(5_000) + "</graph></graphml>").encode()
    with pytest.raises(FormatError) as exc:
        _preview(xml)
    assert exc.value.code == "xml_too_big"


def test_anidamiento_profundo_se_rechaza() -> None:
    xml = (
        HEAD
        + "".join(f'<node id="{i * 7919}">' for i in range(5_000))
        + "</node>" * 5_000
        + "</graphml>"
    ).encode()
    with pytest.raises(FormatError) as exc:
        _preview(xml)
    assert exc.value.code == "xml_too_big"


def test_pasado_el_plazo_se_corta_solo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(_ns(), "PREVIEW_DEADLINE", -1.0)
    xml = (HEAD + "<graph>" + _nodes(5_000) + "</graph></graphml>").encode()
    with pytest.raises(FormatError) as exc:
        _preview(xml)
    assert exc.value.code == "preview_timeout"
