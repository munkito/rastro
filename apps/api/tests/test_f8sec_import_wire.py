"""Escaneo de F8 (F1, F27): el padre no rehace sin tope lo que leyó el hijo. `decode` corta en
cuanto pasa de un presupuesto (entidades, enlaces, bytes por línea, propiedades, evidencias,
tipos) y la salida del hijo tiene un tope que cabe en la memoria del worker. Sin BD."""

import base64
import io
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from rastro_api.core.imports import parse_run, parse_wire
from rastro_api.core.imports.parse_wire import WireLimit, decode, read_lines
from rastro_sdk import formats


def _left(tmp: Path) -> list[Path]:
    return list(tmp.glob("rastro-import-*"))


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Sin Postgres ni Redis."""
    yield


def _ent(i: int, props: dict[str, object] | None = None) -> str:
    raw = {"k": "e", "ref": f"r{i}", "type_id": "rastro.Domain", "value": f"d{i}.example"}
    return json.dumps({**raw, "properties": props or {}})


def test_corta_al_pasar_del_tope_de_entidades(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "MAX_PARSED_ENTITIES", 3)
    assert len(decode([_ent(i) for i in range(3)]).entities) == 3
    with pytest.raises(WireLimit, match="entidades"):
        decode([_ent(i) for i in range(4)])


def test_corta_al_pasar_del_tope_de_enlaces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "MAX_PARSED_LINKS", 2)
    line = json.dumps({"k": "l", "source": "a", "target": "b"})
    with pytest.raises(WireLimit, match="enlaces"):
        decode([line] * 3)


def test_una_linea_demasiado_larga_se_rechaza_sin_leerla(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_LINE_CHARS", 200)
    with pytest.raises(WireLimit):
        decode([_ent(1, {"x": "a" * 300})])


def test_read_lines_no_lee_una_linea_entera_sin_tope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_LINE_CHARS", 100)
    f = io.StringIO(_ent(1, {"x": "a" * 10_000}) + "\n")
    got = next(read_lines(f))
    assert len(got) <= 101  # lo justo para saber que se pasa
    with pytest.raises(WireLimit):
        decode(read_lines(io.StringIO(_ent(1, {"x": "a" * 10_000}) + "\n")))


def test_una_evidencia_puede_ser_mas_larga_que_una_linea(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_LINE_CHARS", 100)
    body = b"x" * 1000
    line = parse_wire._dump({"k": "v", "sha": "0" * 64, "b64": base64.b64encode(body).decode()})
    got = decode(read_lines(io.StringIO(line + "\n")))
    assert got.evidences == {"0" * 64: body}


def test_una_linea_que_se_hace_pasar_por_evidencia_no_cuela(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(parse_wire, "MAX_LINE_CHARS", 100)
    fake = '{"k":"v","k":"e","ref":"a","type_id":"t","value":"' + "a" * 500 + '"}'
    with pytest.raises(parse_wire.BadOutput):
        decode(read_lines(io.StringIO(fake + "\n")))


def test_corta_al_pasar_del_presupuesto_de_evidencias(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_EVIDENCE_BYTES", 1500)
    lines = [
        parse_wire._dump(
            {"k": "v", "sha": str(i) * 64, "b64": base64.b64encode(b"x" * 1000).decode()}
        )
        for i in range(2)
    ]
    with pytest.raises(WireLimit, match="evidencias"):
        decode(lines)


def test_corta_al_pasar_del_presupuesto_de_propiedades(monkeypatch: pytest.MonkeyPatch) -> None:
    """El caso del escaneo: miles de filas con cientos de propiedades de un carácter."""
    monkeypatch.setattr(parse_wire, "MAX_NODES", 5_000)
    lines = [_ent(i, {f"c{j}": "x" for j in range(999)}) for i in range(10)]
    with pytest.raises(WireLimit, match="propiedades"):
        decode(lines)


def test_lo_anidado_en_una_propiedad_tambien_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_NODES", 5_000)
    lines = [_ent(i, {"l": [[] for _ in range(1000)]}) for i in range(10)]
    with pytest.raises(WireLimit):
        decode(lines)


def test_corta_al_pasar_del_tope_de_tipos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_TYPES", 2)
    line = json.dumps({"k": "t", "v": {"id": "x.T"}})
    assert len(decode([line] * 2).types_schema) == 2
    with pytest.raises(WireLimit, match="tipos"):
        decode([line] * 3)


def test_corta_al_pasar_del_presupuesto_de_texto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parse_wire, "MAX_ITEMS_CHARS", 1000)
    with pytest.raises(WireLimit):
        decode([json.dumps({"k": "w", "v": "a" * 100})] * 20)


def test_los_nombres_de_propiedad_repetidos_se_comparten() -> None:
    lines = [_ent(i, {"nombre_largo_de_columna": f"v{i}"}) for i in range(3)]
    a, b, _ = decode(lines).entities
    ka, kb = next(iter(a.properties)), next(iter(b.properties))
    assert ka == kb and ka is kb


def test_la_salida_del_hijo_cabe_en_el_worker() -> None:
    """El tope de escritura del hijo sale del presupuesto del padre, no de 4x la subida."""
    cap = parse_run.output_cap()
    assert cap < 256 * 1024 * 1024
    assert cap >= parse_wire.MAX_ITEMS_CHARS + parse_wire.MAX_EVIDENCE_BYTES * 4 // 3


async def test_parse_isolated_da_un_error_claro_al_pasar_del_presupuesto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.import_child_fixtures import write_format_package

    monkeypatch.setattr(parse_wire, "MAX_TYPES", 0)  # el importador hostil trae un tipo
    with pytest.raises(parse_run.ParseKilled, match="tipos"):
        await parse_run.parse_isolated(
            plugins_dir=write_format_package(tmp_path / "plugins"),
            format_id="ftest.hostil",
            data=b"ok",
            filename="x.hostil",
            mapping=None,
            options={},
            timeout=30,
            mem_mb=384,
            max_output_bytes=parse_run.output_cap(),
            tmp_dir=str(tmp_path),
        )
    assert _left(tmp_path) == []
