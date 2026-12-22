"""Ayudas de las pruebas adversariales de BORME: carga del analizador y de `urls_for_day`."""

import tempfile
from pathlib import Path
from typing import Any

from adv_registries_helpers import PKG

from rastro_sdk.datasets import check_record
from rastro_sdk.datasets_spec import load_dataset_function

PARSE = load_dataset_function(PKG, "datasets/borme_acts.py:parse")
URLS = load_dataset_function(PKG, "datasets/borme_urls.py:urls_for_day")
BASE = "https://www.boe.es/diario_borme/xml.php?id="
INTERNAL = (KeyError, TypeError, IndexError, AttributeError, RecursionError, MemoryError)


def doc(
    body: str,
    *,
    ident: str = "BORME-A-2024-1-28",
    titulo: str = "MADRID",
    fecha: str = "20240102",
    extra: str = "",
) -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{extra}<documento><metadatos>'
        f"<identificador>{ident}</identificador><titulo>{titulo}</titulo>"
        f"<fecha_publicacion>{fecha}</fecha_publicacion></metadatos><texto>{body}</texto></documento>"
    )


def art(num: object, company: str, text: str) -> str:
    return f'<p class="articulo">{num} - {company}.</p><p class="parrafo">{text}</p>'


def parse(raw: str | bytes, ident: str = "BORME-A-2024-1-28", partition: str | None = "2024-01-02"):
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "doc.xml"
        f.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
        return list(PARSE({BASE + ident: f}, {}, partition))


def acts(rec: Any) -> list[dict[str, Any]]:
    return list(rec.data.get("acts", []))


def names(act: dict[str, Any]) -> list[str]:
    return [a["name"] for a in act.get("appointments", [])]


def all_valid(recs: list[Any]) -> None:
    for r in recs:
        assert check_record(r) is None, check_record(r)
    keys = [r.key for r in recs]
    assert len(keys) == len(set(keys)), "claves repetidas"
