"""Analizador del conjunto `registries.sec_tickers` (`company_tickers.json` de la SEC).

El fichero es `{"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, …}`: una fila
por ticker, así que una empresa con varias clases (GOOG, GOOGL) sale repetida. Se agrupa por CIK:
un registro por empresa con sus tickers en `data`. Una fila que no tiene la forma esperada se
salta; un fichero que no es ese objeto es un error (el núcleo deja la generación anterior).
"""

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from rastro_sdk.datasets import DatasetRecordIn, check_record

MAX_TICKERS = 50
MAX_CIK = 10**10 - 1
_TICKER_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")


class TickersFormatError(ValueError):
    """El fichero no es la lista de empresas de la SEC."""


def _rows(raw: Any) -> list[Any]:
    if isinstance(raw, dict):
        return list(raw.values())
    if isinstance(raw, list):
        return raw
    raise TickersFormatError("company_tickers.json: se esperaba un objeto con una fila por ticker")


def _row(row: Any) -> tuple[int, str, str] | None:
    if not isinstance(row, dict):
        return None
    cik, ticker, title = row.get("cik_str"), row.get("ticker"), row.get("title")
    if isinstance(cik, str) and cik.isdigit():
        cik = int(cik)
    if not isinstance(cik, int) or isinstance(cik, bool) or not 0 < cik <= MAX_CIK:
        return None
    if not isinstance(title, str) or not (name := " ".join(title.split())):
        return None
    ticker = ticker.strip().upper() if isinstance(ticker, str) else ""
    if not ticker or len(ticker) > 12 or not set(ticker) <= _TICKER_CHARS:
        ticker = ""
    return cik, name, ticker


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    """Un registro por CIK, con `data = {"cik": "0000320193", "tickers": ["AAPL"]}`."""
    for url in sorted(files):
        try:
            raw = json.loads(Path(files[url]).read_bytes())
        except (ValueError, OSError):
            raise TickersFormatError("company_tickers.json: JSON no válido") from None
        companies: dict[int, tuple[list[str], list[str]]] = {}
        for row in map(_row, _rows(raw)):
            if row is None:
                continue
            cik, name, ticker = row
            names, tickers = companies.setdefault(cik, ([], []))
            if name not in names:
                names.append(name)
            if ticker and ticker not in tickers and len(tickers) < MAX_TICKERS:
                tickers.append(ticker)
        if not companies:
            raise TickersFormatError("company_tickers.json: no trae ninguna empresa válida")
        for cik in sorted(companies):
            names, tickers = companies[cik]
            padded = f"{cik:010d}"
            rec = DatasetRecordIn(
                key=padded,
                name=names[0][:512],
                kind="organization",
                aliases=tuple(n[:512] for n in names[1:51]),
                data={"cik": padded, "tickers": tickers},
            )
            if check_record(rec) is None:
                yield rec
