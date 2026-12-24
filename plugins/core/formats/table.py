"""Asistente de CSV, TSV, TXT y XLSX: vista previa y mapeo de columnas a entidades y enlaces."""

from typing import Any

from rastro_sdk import formats
from rastro_sdk.formats import (
    ImportSource,
    ParsedEntity,
    ParsedGraph,
    ParsedLink,
    Preview,
    importer,
)
from rastro_sdk.safe_io import DEFAULT_LIMITS, FormatError, Limits, Table, read_csv, read_xlsx

PREVIEW_ROWS = 20
# la vista previa de un XLSX descomprime como mucho esto, como la de mtgx (escaneo de F8, F33)
PREVIEW_LIMITS = Limits(zip_max_total=64 * 1024 * 1024)
MAX_MAPPING = 1000


def _bad(msg: str) -> FormatError:
    return FormatError("bad_mapping", f"Mapeo no válido: {msg}")


def _too_many(msg: str) -> FormatError:
    return FormatError("too_many_items", f"El fichero da {msg}: divídelo en varias importaciones")


def _sheet(src: ImportSource) -> str | None:
    mapped = src.mapping.get("sheet") if isinstance(src.mapping, dict) else None
    chosen = mapped or src.options.get("sheet")
    return chosen if isinstance(chosen, str) and chosen else None


def _read(src: ImportSource, max_rows: int | None = None) -> Table:
    if src.filename.lower().endswith(".xlsx"):
        limits = DEFAULT_LIMITS if max_rows is None else PREVIEW_LIMITS
        return read_xlsx(src.data, limits, sheet=_sheet(src), max_rows=max_rows)
    return read_csv(src.data, DEFAULT_LIMITS, max_rows=max_rows)


def _width(rows: list[list[str]]) -> int:
    return max((len(r) for r in rows), default=0)


@importer(
    id="core.table",
    display_name="Tabla (CSV, TSV, TXT, XLSX)",
    extensions=[".csv", ".tsv", ".txt", ".xlsx"],
    needs_mapping=True,
)
def parse(src: ImportSource) -> ParsedGraph:
    mapping = src.mapping
    if not isinstance(mapping, dict):
        raise _bad("falta el mapeo")
    _known(mapping, ROOT_KEYS, "el mapeo")
    if not isinstance(mapping.get("sheet"), str | None):
        raise _bad("sheet debe ser texto")
    table = _read(src)
    width = _width(table.rows)
    header = mapping.get("header", True)
    if not isinstance(header, bool):
        raise _bad("header debe ser verdadero o falso")
    ents, links = _validate(mapping, width)
    # las propiedades de cada entidad, agrupadas una vez: por fila cuesta lo que tiene de columnas
    props_of: dict[int, list[tuple[str, int]]] = {}
    for c in mapping["columns"]:
        if c["role"] == "property":
            props_of.setdefault(c["of"], []).append((c["name"], c["index"]))
    max_ents, max_links = formats.MAX_PARSED_ENTITIES, formats.MAX_PARSED_LINKS
    out = ParsedGraph()
    first = 2 if header else 1
    for n, row in enumerate(table.rows[1:] if header else table.rows, first):
        cells = [c.strip() for c in row] + [""] * (width - len(row))
        made: set[int] = set()
        for idx, col in ents.items():
            if not cells[idx]:
                continue
            made.add(idx)
            if len(out.entities) >= max_ents:
                raise _too_many(f"más de {max_ents} entidades")
            props = {name: cells[i] for name, i in props_of.get(idx, ()) if cells[i]}
            out.entities.append(
                ParsedEntity(
                    ref=f"r{n}c{idx}",
                    type_id=col["type_id"],
                    value=cells[idx],
                    properties=props,
                    row=n,
                )
            )
        for ln in links:
            if ln["source"] in made and ln["target"] in made:
                if len(out.links) >= max_links:
                    raise _too_many(f"más de {max_links} enlaces")
                out.links.append(
                    ParsedLink(
                        source=f"r{n}c{ln['source']}",
                        target=f"r{n}c{ln['target']}",
                        label=ln.get("label", ""),
                    )
                )
    return out


ROOT_KEYS = {"header", "sheet", "columns", "links"}
COLUMN_KEYS = {"index", "role", "type_id", "of", "name"}
LINK_KEYS = {"source", "target", "label"}


def _known(obj: dict[str, Any], allowed: set[str], where: str) -> None:
    """Un campo que no se conoce es un error, no algo que se ignora en silencio."""
    extra = sorted(str(k) for k in obj if k not in allowed)
    if extra:
        raise _bad(f"campos desconocidos en {where}: {', '.join(extra)[:120]}")


def _is_index(v: Any, width: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < width


def _validate(
    mapping: dict[str, Any], width: int
) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]]]:
    cols, links = mapping.get("columns"), mapping.get("links", [])
    if not isinstance(cols, list) or not cols:
        raise _bad("hace falta una lista de columnas")
    if not isinstance(links, list) or len(cols) > MAX_MAPPING or len(links) > MAX_MAPPING:
        raise _bad(f"como mucho {MAX_MAPPING} columnas y {MAX_MAPPING} enlaces")
    seen: dict[int, dict[str, Any]] = {}
    for c in cols:
        if not isinstance(c, dict) or not _is_index(c.get("index"), width):
            raise _bad(f"índice de columna fuera de rango: {c!r}"[:200])
        _known(c, COLUMN_KEYS, f"la columna {c['index']}")
        if c["index"] in seen:
            raise _bad(f"la columna {c['index']} está repetida")
        if c.get("role") not in ("entity", "property", "ignore"):
            raise _bad(f"rol desconocido en la columna {c['index']}")
        if c["role"] == "entity" and not (isinstance(c.get("type_id"), str) and c["type_id"]):
            raise _bad(f"la columna {c['index']} necesita type_id")
        seen[c["index"]] = c
    for c in cols:
        if c["role"] == "property":
            owner = seen.get(c.get("of"))
            if owner is None or owner["role"] != "entity":
                raise _bad(
                    f"la propiedad de la columna {c['index']} apunta a una que no es entidad"
                )
            if not (isinstance(c.get("name"), str) and c["name"]):
                raise _bad(f"la columna {c['index']} necesita name")
    for ln in links:
        ends = (ln.get("source"), ln.get("target")) if isinstance(ln, dict) else ()
        if isinstance(ln, dict):
            _known(ln, LINK_KEYS, "un enlace")
        if len(ends) != 2 or any(
            not _is_index(e, width) or seen.get(e, {}).get("role") != "entity" for e in ends
        ):
            raise _bad("los extremos de un enlace deben ser columnas de entidad")
        if not isinstance(ln.get("label", ""), str):
            raise _bad("la etiqueta de un enlace debe ser texto")
    return {i: c for i, c in seen.items() if c["role"] == "entity"}, links


@parse.preview
def preview(src: ImportSource) -> Preview:
    table = _read(src, PREVIEW_ROWS + 1)
    header = src.options.get("header", True)
    rows = table.rows
    width = _width(rows)
    if header and rows:
        columns = [
            (rows[0][i] if i < len(rows[0]) else "").strip() or f"Columna {i + 1}"
            for i in range(width)
        ]
        body = rows[1:]
    else:
        columns = [f"Columna {i + 1}" for i in range(width)]
        body = rows
    sheet = (_sheet(src) or table.sheets[0]) if table.sheets else None
    return Preview(
        columns=columns,
        rows=[r + [""] * (width - len(r)) for r in body[:PREVIEW_ROWS]],
        sheets=table.sheets,
        sheet=sheet,
    )
