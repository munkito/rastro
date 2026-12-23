"""Un resultado que el grafo rechazaría se descarta solo, sin tumbar el job (F2 del escaneo del
23/12/2026): el alta de los resultados es todo o nada, así que uno malo (un TXT en blanco, un
valor de más de 2.048 caracteres, una propiedad que no cumple su validación) perdía todos."""

from typing import Any

import pytest

from rastro_api.core.catalog.service import CatalogService, load_catalog_service
from rastro_sdk import OutEntity
from rastro_worker.execute import _valid_results


class Log:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def log(self, level: str, msg: str) -> None:
        self.lines.append((level, msg))


@pytest.fixture(scope="module")
def catalog() -> CatalogService:
    return load_catalog_service()


def valid(catalog: CatalogService, out: list[OutEntity], limit: int = 100) -> Any:
    wctx = Log()
    return _valid_results(out, None, catalog, limit, wctx), wctx.lines  # type: ignore[arg-type]


def test_los_validos_se_quedan_y_los_invalidos_se_descartan(catalog: CatalogService) -> None:
    good = [
        OutEntity("rastro.Phrase", "v=spf1 -all"),
        OutEntity("rastro.IPv4Address", "192.0.2.1"),
    ]
    bad = [
        OutEntity("rastro.Phrase", " "),
        OutEntity("rastro.Phrase", "a" * 2100),
        OutEntity("rastro.IPv4Address", "no-es-una-ip"),
    ]
    kept, lines = valid(catalog, [bad[0], good[0], bad[1], good[1], bad[2]])
    assert [(r.type_id, r.value) for r in kept] == [(g.type_id, g.value) for g in good]
    dropped = [m for lvl, m in lines if lvl == "warning" and "descartado" in m]
    assert len(dropped) == 3, lines
    assert all("a" * 100 not in m for m in dropped)  # el aviso no copia el valor entero


def test_propiedades_invalidas_descartan_el_resultado(catalog: CatalogService) -> None:
    too_many = {f"p{i}": i for i in range(1000)}
    kept, _ = valid(
        catalog,
        [
            OutEntity("rastro.Phrase", "uno", properties=too_many),
            OutEntity("rastro.Phrase", "dos", properties={"Mal-Nombre": 1}),
            OutEntity("rastro.Phrase", "tres", properties={"fuente": "x"}),
        ],
    )
    assert [r.value for r in kept] == ["tres"]


def test_el_limite_cuenta_solo_los_validos(catalog: CatalogService) -> None:
    out = [OutEntity("rastro.Phrase", " ")] * 5 + [
        OutEntity("rastro.Phrase", f"t{i}") for i in range(3)
    ]
    kept, _ = valid(catalog, out, limit=2)
    assert [r.value for r in kept] == ["t0", "t1"]
