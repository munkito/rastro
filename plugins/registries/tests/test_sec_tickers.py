"""Analizador de `company_tickers.json` de la SEC."""

import json
from pathlib import Path
from typing import Any

import pytest
from registries_tests_helpers import dataset_module

from rastro_sdk.datasets import check_record

S = dataset_module("sec_tickers")
SAMPLE = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 1652044, "ticker": "GOOGL", "title": "Alphabet Inc."},
    "2": {"cik_str": 1652044, "ticker": "GOOG", "title": "Alphabet Inc."},
    "3": {"cik_str": 789019, "ticker": "msft", "title": "MICROSOFT CORP"},
    "4": {"cik_str": 1, "ticker": "BRK-B", "title": "Berkshire  Hathaway\tInc"},
    "5": {"cik_str": 1, "ticker": "BRK.A", "title": "Berkshire Hathaway Inc. (old)"},
}


def run(tmp_path: Path, content: Any) -> list[Any]:
    path = tmp_path / "company_tickers.json"
    path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
    return list(S.parse({"https://www.sec.gov/files/company_tickers.json": path}, {}, None))


def test_agrupa_por_cik(tmp_path: Path) -> None:
    recs = {r.key: r for r in run(tmp_path, SAMPLE)}
    assert sorted(recs) == ["0000000001", "0000320193", "0000789019", "0001652044"]
    google = recs["0001652044"]
    assert (google.name, google.kind, google.aliases) == ("Alphabet Inc.", "organization", ())
    assert google.data == {"cik": "0001652044", "tickers": ["GOOGL", "GOOG"]}
    assert recs["0000789019"].data["tickers"] == ["MSFT"]
    brk = recs["0000000001"]
    assert brk.name == "Berkshire Hathaway Inc" and brk.aliases == (
        "Berkshire Hathaway Inc. (old)",
    )
    assert brk.data["tickers"] == ["BRK-B", "BRK.A"]
    assert all(check_record(r) is None for r in recs.values())


def test_acepta_lista_y_cik_como_texto(tmp_path: Path) -> None:
    recs = run(tmp_path, [{"cik_str": "320193", "ticker": "AAPL", "title": "Apple Inc."}])
    assert [r.key for r in recs] == ["0000320193"]


@pytest.mark.parametrize(
    "row",
    [
        None,
        "texto",
        [],
        {},
        {"cik_str": 0, "ticker": "X", "title": "A"},
        {"cik_str": -5, "ticker": "X", "title": "A"},
        {"cik_str": True, "ticker": "X", "title": "A"},
        {"cik_str": 10**12, "ticker": "X", "title": "A"},
        {"cik_str": 1.5, "ticker": "X", "title": "A"},
        {"cik_str": "abc", "ticker": "X", "title": "A"},
        {"cik_str": 5, "ticker": "X", "title": ""},
        {"cik_str": 5, "ticker": "X", "title": "   "},
        {"cik_str": 5, "ticker": "X", "title": 7},
        {"cik_str": 5, "ticker": "X"},
    ],
)
def test_filas_mal_formadas_se_saltan(tmp_path: Path, row: Any) -> None:
    recs = run(tmp_path, {"0": row, "1": {"cik_str": 9, "ticker": "OK", "title": "Buena SA"}})
    assert [r.key for r in recs] == ["0000000009"]


def test_ticker_raro_se_ignora_pero_la_empresa_queda(tmp_path: Path) -> None:
    (rec,) = run(tmp_path, {"0": {"cik_str": 5, "ticker": "AB CD<script>", "title": "Rara SA"}})
    assert rec.data["tickers"] == []


@pytest.mark.parametrize(
    "content", [b"", b"no json", b"\xff\xfe", b"123", b'"x"', b"null", b"true"]
)
def test_fichero_que_no_es_la_lista_es_error(tmp_path: Path, content: bytes) -> None:
    with pytest.raises(S.TickersFormatError):
        run(tmp_path, content)


def test_sin_filas_validas_no_inventa(tmp_path: Path) -> None:
    # sin ninguna empresa válida es un error: el núcleo conserva la generación anterior
    for raw in ({}, {"0": {"cik_str": 0}}, [1, 2]):
        with pytest.raises(ValueError, match="ninguna empresa"):
            run(tmp_path, raw)


def test_nombre_enorme_se_recorta(tmp_path: Path) -> None:
    (rec,) = run(tmp_path, {"0": {"cik_str": 5, "ticker": "X", "title": "A" * 5000}})
    assert len(rec.name) == 512 and check_record(rec) is None


def test_muchos_tickers_tienen_tope(tmp_path: Path) -> None:
    rows = {str(i): {"cik_str": 5, "ticker": f"T{i}", "title": "Muchos SA"} for i in range(200)}
    (rec,) = run(tmp_path, rows)
    assert len(rec.data["tickers"]) == S.MAX_TICKERS


def test_cincuenta_mil_filas(tmp_path: Path) -> None:
    rows = {
        str(i): {"cik_str": i + 1, "ticker": f"T{i}", "title": f"Empresa {i} SA"}
        for i in range(50000)
    }
    assert len(run(tmp_path, rows)) == 50000
